# CHANGE LOG
# 2026-06-16  FIX: _check_cex_dex_cex() — replaced combined COUNT(*) >= 2
#             with CASE WHEN aggregates requiring swaps >= 1 AND deposits >= 1.
#             The old combined count would produce false positives once Round 3
#             populates cex_deposit rows: two deposits alone would reach
#             count 2 and be mislabelled as a laundering cycle. The new
#             query requires genuine presence of BOTH action types.
#             NOTE: dex_swap_out rows are still never written by any current
#             writer — the method returns False for all live traffic (correct
#             fail-closed behavior; follow-up N-5 tracks the Dune query needed
#             to supply dex_swap_out data).
# 2026-06-10  NEW: CexDeposit — added _check_cex_deposit() and a cex_deposit
#             branch in _classify_single_withdrawal(). Deposit rows
#             (flow_direction == 'deposit') classify as cex_deposit
#             regardless of other pattern checks; the FlowEvent is built
#             with from_address = depositing wallet, to_address = exchange.
# 2026-06-10  NEW: CexDeposit v2 — CEX_INTERNAL_SENDERS set + skip of
#             exchange-internal deposit senders (cold wallet -> hot wallet
#             flows are false positives, not external actors).
# 2026-06-11  NEW: CexToCexMembership — extracted _check_cex_to_cex() and
#             _name_suggests_cex(); Pattern B now also fires when the
#             receiver address is in self.cex_wallets, not only when
#             receiver_name contains 'Deposit'/'Exchange'.

import logging
from typing import List, Dict, Set, Optional, Tuple
from datetime import datetime, timedelta
from core.database import db
from core.models import FlowEvent

logger = logging.getLogger("flow_classifier")

# NEW: CexDeposit — known CEX cold/operational wallets that are MISSING from
# Dune's cex.addresses table. They send to exchange hot wallets (cold -> hot)
# and would otherwise surface as false-positive deposit signals. Lesson from
# manual investigation, 2026-06-10. Mirrored in the saved Dune query
# (dune_connector.DEPOSIT_QUERY_SQL) as defense-in-depth.
CEX_INTERNAL_SENDERS = {
    "0xb166b43b24c2e42a12b2f788ae0efa536a914530",  # Coinbase cold wallet
}

# NEW: FunderHeuristic — known CEX deposit-address funder wallets. These fund
# newly-generated per-customer deposit addresses with small ETH amounts for gas.
# An address whose FIRST inbound transaction came from one of these is very
# likely an exchange-generated deposit address, even if Dune/Etherscan haven't
# tagged it yet. Lesson from manual investigation, 2026-06-17.
KNOWN_CEX_DEPOSIT_FUNDERS = {
    "0x9430801ebaf509ad49202aabc5f5bc6fd8a3daf8",  # Binance: Deposit Funder 1
}

class FlowClassifier:
    """
    Takes raw transaction data (likely CEX withdrawals) and classifies 
    them into one of seven flow patterns.
    """

    def __init__(self, db_conn=None):
        self.db = db_conn or db
        self.cex_wallets: Set[str] = self._load_cex_wallets()
        self.dex_contracts: Dict[str, str] = self._load_dex_contracts()
        self.defi_contracts: Dict[str, str] = self._load_defi_contracts()

    def classify(self, transactions: List[dict]) -> List[FlowEvent]:
        """
        Main entry point. Takes a flat list of transactions (CEX withdrawals),
        and classifies each one by looking at the receiver's context.
        """
        if not transactions:
            return []

        flow_events = []
        skipped_malformed = 0

        for tx in transactions:
            try:
                # Reject un-traceable transactions before producing a FlowEvent.
                # NULL tx_hash bypasses signal_events' ON CONFLICT (tx_hash)
                # idempotency guard — every pipeline re-run would insert a new row.
                if not tx.get('tx_hash'):
                    receiver = tx.get('receiver', f"keys={list(tx.keys())[:5]}")
                    logger.warning(f"Skipping transaction with null tx_hash (receiver={receiver})")
                    skipped_malformed += 1
                    continue

                # Normalize block_time if it's a string
                if isinstance(tx['block_time'], str):
                    tx['block_time'] = datetime.fromisoformat(tx['block_time'].replace('Z', '+00:00'))

                event = self._classify_single_withdrawal(tx)
                if event:
                    flow_events.append(event)
            except Exception as e:
                tx_id = tx.get('tx_hash') or f"keys={list(tx.keys())[:5]}"
                logger.warning(f"Skipping malformed transaction ({tx_id}): {e}")
                skipped_malformed += 1

        if skipped_malformed:
            logger.warning(f"classify() skipped {skipped_malformed} malformed transaction(s)")

        # Sort by USD value descending
        flow_events.sort(key=lambda x: x.total_amount_usd, reverse=True)
        return flow_events

    def _classify_single_withdrawal(self, tx: dict) -> FlowEvent:
        """
        Classifies a single CEX withdrawal transaction.
        """
        # Parse from/to
        from_addr, exchange_name = self._parse_exchange_info(tx['exchange_wallet'])
        to_addr = tx['receiver'].lower()

        # NEW: CexDeposit — if flow_direction is 'deposit', classify as
        # cex_deposit regardless of other pattern checks. The other checks
        # below are withdrawal-centric (they treat tx['receiver'] as a CEX
        # withdrawal receiver) and would misclassify deposit rows.
        if self._check_cex_deposit(tx):
            # NEW: CexDeposit — exchange-internal senders (a CEX's own
            # wallets feeding its hot wallets) are not external actors.
            # Skip them entirely: no FlowEvent, no signal.
            sender = to_addr  # for deposit rows, tx['receiver'] carries the sender
            if sender in self.cex_wallets or sender in CEX_INTERNAL_SENDERS:
                logger.info(
                    f"Skipping exchange-internal deposit from {sender} "
                    f"(CEX cold/operational wallet)"
                )
                return None
            return self._build_deposit_event(tx, from_addr, exchange_name)

        # 1. Check for Accumulation Series (3+ times in 7 days)
        if self._check_accumulation_series(to_addr, tx['block_time']):
             return self._build_event('accumulation_series', tx, from_addr, exchange_name)

        # 2. Check for Dormant Activation (>30 days inactive)
        if self._check_dormant_activation(to_addr, tx['block_time']):
            return self._build_event('dormant_activation', tx, from_addr, exchange_name)

        # 3. Check for CEX to CEX (Directly to another CEX deposit wallet)
        # NEW: CexToCexMembership — also matches receivers in cex_wallets
        if self._check_cex_to_cex(tx.get('receiver_name'), to_addr):
             return self._build_event('cex_to_cex', tx, from_addr, exchange_name,
                                     metadata={'to_is_deposit_wallet': True})

        # 4a. Check for CEX -> DEX -> CEX round-trip (Pattern D)
        if self._check_cex_dex_cex(tx):
            return self._build_event('cex_dex_cex', tx, from_addr, exchange_name)

        # 4b. Check for CEX -> DEX hold (Pattern C)
        if to_addr in self.dex_contracts:
            return self._build_event('cex_dex_hold', tx, from_addr, exchange_name,
                                     dex_involved=self.dex_contracts[to_addr])

        # 5. Check for CEX -> DeFi
        if to_addr in self.defi_contracts:
            return self._build_event('cex_defi', tx, from_addr, exchange_name,
                                     defi_involved=self.defi_contracts[to_addr])

        # Default: CEX Withdrawal Hold
        # TODO: Pattern A hold window not yet enforced.
        # HOLD_WINDOW_HOURS = 4 is defined but no outbound check is performed.
        # This means Pattern A fires on every unmatched CEX withdrawal.
        # Fix requires a follow-up DB query per receiver address.
        HOLD_WINDOW_HOURS = 4  # noqa: F841
        return self._build_event('cex_withdrawal_hold', tx, from_addr, exchange_name)

    # NEW: CexToCexMembership
    def _name_suggests_cex(self, receiver_name: Optional[str]) -> bool:
        """True when the Dune receiver_name marks a CEX-owned wallet."""
        return bool(receiver_name) and (
            'Deposit' in receiver_name or 'Exchange' in receiver_name
        )

    # NEW: CexToCexMembership
    def _check_cex_to_cex(self, receiver_name: Optional[str],
                          receiver_address: str) -> bool:
        """
        Pattern B: withdrawal lands directly on another CEX-owned wallet.
        Fires on either signal — a CEX-flavoured Dune receiver_name, or
        membership of the receiver address in the cex_wallets set loaded
        from the DB in __init__.
        """
        return (
            self._name_suggests_cex(receiver_name)
            or receiver_address.lower() in self.cex_wallets
        )

    # NEW: CexDeposit
    def _check_cex_deposit(self, tx: dict) -> bool:
        """
        Detect when a wallet deposits to a CEX.
        The sender is the interesting party.
        """
        return tx.get('flow_direction') == 'deposit'

    # NEW: CexDeposit
    def _build_deposit_event(self, tx: dict, exchange_addr: str, exchange_name: str) -> FlowEvent:
        """
        Build a FlowEvent for a deposit TO a CEX. Direction is inverted vs
        withdrawals: from_address = depositing wallet (the interesting party,
        carried in tx['receiver'] after main.py standardisation),
        to_address = the exchange wallet. signal_engine relies on
        event.from_address being the depositor for prior-withdrawal lookups
        and cycle detection.
        """
        meta = {'exchange_name': exchange_name, 'flow_direction': 'deposit'}

        return FlowEvent(
            pattern_type='cex_deposit',
            transactions=[tx],
            from_address=tx['receiver'].lower(),
            to_address=exchange_addr,
            from_label=tx.get('receiver_name'),
            to_label=exchange_name,
            token_symbol=tx['symbol'],
            total_amount=tx['amount'],
            total_amount_usd=tx['amount_usd'],
            block_time=tx['block_time'],
            tx_hash=tx['tx_hash'],
            metadata=meta,
            chain=str(tx.get('chain') or 'ethereum').strip().lower(),
        )

    def _build_event(self, pattern: str, tx: dict, from_addr: str, exchange_name: str,
                    dex_involved: Optional[str] = None,
                    defi_involved: Optional[str] = None,
                    metadata: Optional[dict] = None) -> FlowEvent:
        
        meta = metadata or {}
        meta['exchange_name'] = exchange_name
        
        return FlowEvent(
            pattern_type=pattern,
            transactions=[tx],
            from_address=from_addr,
            to_address=tx['receiver'].lower(),
            from_label=exchange_name,
            to_label=tx.get('receiver_name'),
            token_symbol=tx['symbol'],
            total_amount=tx['amount'],
            total_amount_usd=tx['amount_usd'],
            dex_involved=dex_involved,
            defi_protocol_involved=defi_involved,
            block_time=tx['block_time'],
            tx_hash=tx['tx_hash'],
            metadata=meta,
            chain=str(tx.get('chain') or 'ethereum').strip().lower(),
        )

    def _check_accumulation_series(self, address: str, current_time: datetime) -> bool:
        """Check DB: has this address received from any CEX 3+ times in 7 days?"""
        sql = """
            SELECT COUNT(*) as count 
            FROM entity_activity_log 
            WHERE address = %s AND chain = 'ethereum'
            AND action_type = 'cex_withdrawal'
            AND block_time >= %s - INTERVAL '7 days'
            AND block_time < %s
        """
        row = self.db.fetch_one(sql, (address, current_time, current_time))
        return row and row['count'] >= 2 # 2 previous + 1 current = 3

    def _check_dormant_activation(self, address: str, current_time: datetime) -> bool:
        """Check DB: was last_active_at more than 30 days ago?"""
        sql = (
            "SELECT last_active_at FROM addresses "
            "WHERE address = %s AND chain = 'ethereum'"
        )
        row = self.db.fetch_one(sql, (address,))
        if row and row['last_active_at']:
            dormant_period = current_time - row['last_active_at']
            return dormant_period > timedelta(days=30)
        return False

    def _check_cex_dex_cex(self, tx: dict) -> bool:
        """
        Detect CEX → DEX → CEX round-trip pattern.
        Returns True only when BOTH a dex_swap_out row AND a cex_deposit row
        exist for the receiver address within the 24-hour window.

        REQUIRES both action types — a combined COUNT(*) >= 2 is not sufficient.
        Once the Round 3 activity-log write populates cex_deposit rows, two
        deposits alone would reach count 2, producing false positives that
        mislabel repeat deposits as a laundering cycle.

        CURRENT DATA GAP: no pipeline path writes dex_swap_out rows. This
        method correctly returns False for all live traffic until a new Dune
        query capturing outbound DEX-swap senders is added. Follow-up: N-5.
        """
        receiver = tx.get('receiver', tx.get('receiver_address', '')).lower()
        if not receiver:
            return False

        CYCLE_WINDOW_HOURS = 24

        try:
            with self.db.get_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(f"""
                        SELECT
                            SUM(CASE WHEN action_type = 'dex_swap_out' THEN 1 ELSE 0 END),
                            SUM(CASE WHEN action_type = 'cex_deposit'  THEN 1 ELSE 0 END)
                        FROM entity_activity_log
                        WHERE address = %s AND chain = 'ethereum'
                          AND action_type IN ('dex_swap_out', 'cex_deposit')
                          AND block_time >= NOW() - INTERVAL '{CYCLE_WINDOW_HOURS} hours'
                    """, (receiver,))
                    row      = cur.fetchone()
                    swaps    = row[0] or 0
                    deposits = row[1] or 0
                    return swaps >= 1 and deposits >= 1
        except Exception:
            return False

    def _parse_exchange_info(self, wallet_str: str) -> Tuple[str, str]:
        import re
        match = re.match(r'(0x[a-fA-F0-9]+)\s+\((.+)\)', wallet_str)
        if match:
            return match.group(1).lower(), match.group(2)
        return wallet_str.lower(), 'Unknown CEX'

    def _load_cex_wallets(self) -> Set[str]:
        # FIX: the dedicated cex_wallets table is never populated (no seeder
        # writes to it). The CEX address registry lives in addresses.is_cex_wallet,
        # filled by scripts/seed_cex_addresses.py. Read from there so the
        # cex_to_cex membership check (and the deposit internal-sender skip)
        # actually have data. See fix/cex-wallets-source.
        try:
            rows = self.db.fetch_all(
                "SELECT address FROM addresses "
                "WHERE is_cex_wallet = TRUE AND chain = 'ethereum'"
            )
            return {row['address'].lower() for row in rows}
        except: return set()

    def _load_dex_contracts(self) -> Dict[str, str]:
        try:
            rows = self.db.fetch_all(
                "SELECT address, name FROM dex_contracts "
                "WHERE is_active = TRUE AND chain = 'ethereum'"
            )
            return {row['address'].lower(): row['name'] for row in rows}
        except: return {}

    def _load_defi_contracts(self) -> Dict[str, str]:
        """Load known DeFi protocol contract addresses.
        Uses a hardcoded seed set of major DeFi protocols so Pattern E can fire.
        Replace with a DB query when a defi_contracts table is added.
        """
        DEFI_SEED_ADDRESSES = {
            "0x7d2768de32b0b80b7a3454c06bdac94a69ddc7a9": "Aave V2 LendingPool",
            "0x87870bca3f3fd6335c3f4ce8392d69350b4fa4e2": "Aave V3 Pool",
            "0x3d9819210a31b4961b30ef54be2aed79b9c9cd3b": "Compound Comptroller",
            "0x5f4ec3df9cbd43714fe2740f5e3616155c5b8419": "Compound cETH",
            "0xae7ab96520de3a18e5e111b5eaab095312d7fe84": "Lido stETH",
            "0xc18360217d8f7ab5e7c516566761ea12ce7f9d72": "ENS",
        }
        return DEFI_SEED_ADDRESSES
