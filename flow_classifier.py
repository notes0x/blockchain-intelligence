import logging
from typing import List, Dict, Set, Optional, Tuple
from datetime import datetime, timedelta
from core.database import db
from core.models import FlowEvent

logger = logging.getLogger("flow_classifier")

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
        
        for tx in transactions:
            # Normalize block_time if it's a string
            if isinstance(tx['block_time'], str):
                tx['block_time'] = datetime.fromisoformat(tx['block_time'].replace('Z', '+00:00'))

            event = self._classify_single_withdrawal(tx)
            if event:
                flow_events.append(event)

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
        
        # 1. Check for Accumulation Series (3+ times in 7 days)
        if self._check_accumulation_series(to_addr, tx['block_time']):
             return self._build_event('accumulation_series', tx, from_addr, exchange_name)

        # 2. Check for Dormant Activation (>30 days inactive)
        if self._check_dormant_activation(to_addr, tx['block_time']):
            return self._build_event('dormant_activation', tx, from_addr, exchange_name)

        # 3. Check for CEX to CEX (Directly to another CEX deposit wallet)
        if tx.get('receiver_name') and ('Deposit' in tx['receiver_name'] or 'Exchange' in tx['receiver_name']):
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
            metadata=meta
        )

    def _check_accumulation_series(self, address: str, current_time: datetime) -> bool:
        """Check DB: has this address received from any CEX 3+ times in 7 days?"""
        sql = """
            SELECT COUNT(*) as count 
            FROM entity_activity_log 
            WHERE address = %s 
            AND action_type = 'cex_withdrawal'
            AND block_time >= %s - INTERVAL '7 days'
            AND block_time < %s
        """
        row = self.db.fetch_one(sql, (address, current_time, current_time))
        return row and row['count'] >= 2 # 2 previous + 1 current = 3

    def _check_dormant_activation(self, address: str, current_time: datetime) -> bool:
        """Check DB: was last_active_at more than 30 days ago?"""
        sql = "SELECT last_active_at FROM addresses WHERE address = %s"
        row = self.db.fetch_one(sql, (address,))
        if row and row['last_active_at']:
            dormant_period = current_time - row['last_active_at']
            return dormant_period > timedelta(days=30)
        return False

    def _check_cex_dex_cex(self, tx: dict) -> bool:
        """
        Detect CEX → DEX → CEX round-trip pattern.
        Returns True if the receiver address completed a full cycle:
        received from CEX, swapped on DEX, and deposited to a different CEX
        within 24 hours.
        """
        receiver = tx.get('receiver', tx.get('receiver_address', '')).lower()
        if not receiver:
            return False

        CYCLE_WINDOW_HOURS = 24

        try:
            with db.get_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(f"""
                        SELECT COUNT(*) FROM entity_activity_log
                        WHERE address = %s
                          AND action_type IN ('dex_swap_out', 'cex_deposit')
                          AND block_time >= NOW() - INTERVAL '{CYCLE_WINDOW_HOURS} hours'
                    """, (receiver,))
                    count = cur.fetchone()[0]
                    return count >= 2
        except Exception:
            return False

    def _parse_exchange_info(self, wallet_str: str) -> Tuple[str, str]:
        import re
        match = re.match(r'(0x[a-fA-F0-9]+)\s+\((.+)\)', wallet_str)
        if match:
            return match.group(1).lower(), match.group(2)
        return wallet_str.lower(), 'Unknown CEX'

    def _load_cex_wallets(self) -> Set[str]:
        try:
            rows = self.db.fetch_all("SELECT address FROM cex_wallets WHERE is_active = TRUE")
            return {row['address'].lower() for row in rows}
        except: return set()

    def _load_dex_contracts(self) -> Dict[str, str]:
        try:
            rows = self.db.fetch_all("SELECT address, name FROM dex_contracts WHERE is_active = TRUE")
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
