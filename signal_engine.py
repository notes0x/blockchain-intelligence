# CHANGE LOG
# 2026-06-16  NEW: ActivityLog — process_flow_event() writes
#             entity_activity_log for every qualifying FlowEvent (post
#             infrastructure-filter, before score gate) so
#             _check_accumulation_series and _check_cex_dex_cex are
#             data-driven across pipeline runs. Fixes N-6: main.py never
#             calls ingest_results(), so the write in dune_connector was
#             unreachable. Pattern-type → action-type mapping: all
#             withdrawal patterns → 'cex_withdrawal' for to_address;
#             'cex_deposit' → 'cex_deposit' for from_address.
#             Separate connection + explicit commit (intentional) — see
#             code comment and FIXES_ROUND3.md for transaction semantics.
# 2026-06-14  NEW: Idempotency — INSERT into signal_events now uses
#             ON CONFLICT (chain, tx_hash) DO NOTHING. process_flow_event() returns
#             None (logging "already exists, skipping") instead of crashing on
#             dict(None) when a signal for the tx already exists, and skips the
#             enrichment enqueue on that path. Backs the
#             signal_events_chain_tx_hash_unique constraint.
# 2026-06-10  NEW: CexDeposit — deposit scoring weights (cex_deposit,
#             deposit_after_withdrawal, large_deposit_exit), deposit-specific
#             scoring block in score(), and deposit prompt context keys in
#             assemble_context().
# 2026-06-10  NEW: CycleDetection — _build_cycle_context() connects a deposit
#             signal to the wallet's most recent prior withdrawal signal
#             (90-day window) and merges the cycle context into context_json
#             before INSERT. Deposit prompt keys aligned with the v2
#             pattern_cex_deposit.txt template (tx_hash, cycle_detected).

import json
import logging
from typing import List, Dict, Optional, Tuple
from datetime import datetime, timezone, timedelta
from psycopg2.extras import RealDictCursor
from core.database import db
from core.models import FlowEvent, Entity, SignalEvent
from core.config import config
from entity_manager import EntityManager
from watchlist import watchlist as _watchlist

logger = logging.getLogger("signal_engine")

# NEW: InfrastructureFilter — stablecoin issuers and operational treasury addresses
# that should never appear as signal targets regardless of USD size.
INFRASTRUCTURE_ADDRESSES = {
    # Tether / USDT issuer & treasury ops
    "0xc6cde7c39eb2f0f0095f41570af89efc2c1ea828",
    "0x5754284f345afc66a98fbb0a0ae71e0f007b949",
    "0xea6df897fc8ea83d2b81391abec672ae1cfbae1c",  # Tether addr — false signal 2026-06-08
    # Circle / USDC issuer & treasury ops
    "0x55fe002aeff02f77364de339a1292923a15844b8",
    "0x8153f77678a0da73ce592d6e2e519e4eab0ae6c6",
}

class SignalEngine:
    """
    Scores FlowEvents and assembles tweet-ready context objects.
    Saves qualifying signals to signal_events table.
    """

    HIGH_PRIORITY_THRESHOLD = 65  # NEW: InfrastructureFilter — enqueue at priority 10 above this

    def __init__(self, db_conn=None, entity_manager=None):
        self.db = db_conn or db
        self.em = entity_manager or EntityManager()
        self.weights = self._load_weights()
        # NEW: Idempotency — per-instance count of signals skipped because a
        # signal for the same tx_hash already existed (ON CONFLICT DO NOTHING).
        # main.run_pipeline() reads this after the event loop for the summary.
        self.skipped_duplicates = 0

    def _load_weights(self) -> Dict[str, int]:
        return {
            'known_entity_confirmed':   45,
            'known_entity_inferred':    25,
            'both_entities_known':      10,
            'dormant_activation':       35,
            'accumulation_series_3':    20,
            'accumulation_series_5+':   35,
            'dex_then_cex':             20,
            'multi_hop_pattern':        15,
            'defi_deployment':          15,
            'usd_500k_1m':              10,
            'usd_1m_5m':                20,
            'usd_5m_20m':               30,
            'usd_over_20m':             45,
            'unknown_entity':          -20,
            'routine_cex_to_cex':      -25,
            'deposit_wallet_receiver': -30,
            'low_confidence_label':    -10,
            # NEW: CexDeposit
            'cex_deposit':              15,   # base bonus for deposit pattern
            'deposit_after_withdrawal': 25,   # same wallet previously withdrew
            'large_deposit_exit':       20,   # deposit > $10M suggests exit
            'watchlist_floor':          75,
        }

    def process_flow_event(self, event: FlowEvent) -> Optional[int]:
        """
        Full pipeline for one FlowEvent: Score, Assemble, Save.
        """
        chain = (event.chain or "ethereum").strip().lower()
        # NEW: InfrastructureFilter — skip stablecoin issuers / treasury ops
        if event.to_address.lower() in INFRASTRUCTURE_ADDRESSES:
            logger.info(
                f"[SignalEngine] Skipping infrastructure address "
                f"{event.to_address} — stablecoin issuer or operational flow"
            )
            return None

        # 1. Resolve entities
        from_entity = self.em.get_entity_by_address(event.from_address, chain)
        to_entity = self.em.get_entity_by_address(event.to_address, chain)

        # NEW: ActivityLog — write entity_activity_log for every qualifying
        # FlowEvent so _check_accumulation_series and _check_cex_dex_cex are
        # data-driven across pipeline runs. Placed before the score gate: all
        # $500K+ non-infrastructure FlowEvents are logged, not just those that
        # score above config.publish_threshold.
        #
        # TRANSACTION SEMANTICS — intentional design choice, documented here:
        # This write uses a SEPARATE connection and explicit commit, wrapped in
        # its own try/except. The entity_activity_log is non-critical telemetry.
        # A log failure must not roll back the signal_events save that follows —
        # which is why the two operations are independent transactions, not a
        # single atomic block. If the log write fails, we warn and continue;
        # the signal is still saved.
        if event.tx_hash:
            try:
                if event.pattern_type == 'cex_deposit':
                    act_address      = event.from_address
                    act_action_type  = 'cex_deposit'
                    act_entity_id    = from_entity.id if from_entity else None
                    act_counterparty = event.to_address
                else:
                    act_address      = event.to_address
                    act_action_type  = 'cex_withdrawal'
                    act_entity_id    = to_entity.id if to_entity else None
                    act_counterparty = event.from_address
                with self.db.get_connection() as _conn:
                    with _conn.cursor() as _cur:
                        _cur.execute(
                            """INSERT INTO entity_activity_log
                               (entity_id, chain, address, action_type, token_symbol,
                                amount, amount_usd, counterparty_label,
                                counterparty_address, tx_hash, block_time)
                               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                               ON CONFLICT (chain, address, action_type, tx_hash) DO NOTHING""",
                            (
                                act_entity_id,
                                chain,
                                act_address,
                                act_action_type,
                                event.token_symbol,
                                event.total_amount,
                                event.total_amount_usd,
                                event.metadata.get('exchange_name'),
                                act_counterparty,
                                event.tx_hash,
                                event.block_time,
                            )
                        )
                        _conn.commit()
            except Exception as _e:
                logger.warning(
                    f"[SignalEngine] Failed to write activity log for "
                    f"{event.tx_hash}: {_e}"
                )

        # 2. Score
        score, factors = self.score(event, from_entity, to_entity)

        # Watchlist floor — watched addresses always score at least 75
        _from_watched = _watchlist.contains(event.from_address, chain)
        _to_watched   = _watchlist.contains(event.to_address, chain)
        is_watched    = _from_watched or _to_watched
        if is_watched:
            pre_floor = score
            score     = max(score, self.weights['watchlist_floor'])
            if score != pre_floor:
                factors.append(
                    f"+WATCHLIST: score raised from {pre_floor} → {score} (floor)"
                )
            logger.info(
                f"[SignalEngine] Watchlist match — "
                f"from_watched={_from_watched} to_watched={_to_watched} "
                f"score={score}"
            )

        # 3. If above publish threshold, save signal
        # Watched addresses bypass the normal threshold (use gate of 35)
        _gate = 35 if is_watched else config.publish_threshold
        if score >= _gate:
            context = self.assemble_context(event, from_entity, to_entity, score, factors)
            if is_watched:
                context['watchlist_match'] = True
                wl_entry = _watchlist.get_entry(
                    event.from_address if _from_watched else event.to_address,
                    chain,
                )
                if wl_entry:
                    context['watchlist_label'] = wl_entry.get('label', '')
                    context['watchlist_notes'] = wl_entry.get('notes', '')

            # NEW: CycleDetection — if this deposit completes a capital flow
            # cycle (prior withdrawal signal for the same wallet), merge the
            # cycle context into context_json before INSERT so the tweet
            # generator can connect the lifecycle.
            if event.pattern_type == 'cex_deposit':
                cycle_context = self._build_cycle_context(event.from_address)
                if cycle_context:
                    context = {**context, **cycle_context}

            # NEW: Idempotency — ON CONFLICT (chain, tx_hash) DO NOTHING makes
            # re-running the pipeline over overlapping windows safe. The
            # chain-aware unique constraint guarantees one signal per
            # transaction per chain; a conflict means it already exists and
            # RETURNING yields no row (fetchone() -> None).
            sql = """
                INSERT INTO signal_events
                (chain, pattern_type, score, tx_hash, block_time, from_address, to_address,
                 token_symbol, amount, amount_usd, from_entity_id, to_entity_id,
                 from_entity_name, to_entity_name, context_json)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (chain, tx_hash) DO NOTHING
                RETURNING id
            """
            with self.db.get_connection() as conn:
                with conn.cursor(cursor_factory=RealDictCursor) as cur:
                    cur.execute(sql, (
                        chain, event.pattern_type, score, event.tx_hash, event.block_time,
                        event.from_address, event.to_address, event.token_symbol,
                        event.total_amount, event.total_amount_usd,
                        from_entity.id if from_entity else None,
                        to_entity.id if to_entity else None,
                        context['from_entity_name'],
                        context['to_entity_name'],
                        json.dumps(context)
                    ))
                    row = cur.fetchone()  # NEW: Idempotency — None on conflict
                conn.commit()

            # NEW: Idempotency — signal for this tx_hash already exists; skip
            # the enrichment enqueue and any further processing. This is the
            # expected, non-error path on pipeline re-runs.
            if row is None:
                self.skipped_duplicates += 1  # NEW: Idempotency
                logger.info(
                    f"Signal for tx {event.tx_hash} already exists, skipping"
                )
                return None

            res = dict(row)

            # NEW: EnrichmentQueue — enqueue receiver for Etherscan enrichment
            try:
                with self.db.get_connection() as eq_conn:
                    with eq_conn.cursor() as eq_cur:
                        eq_cur.execute(
                            """INSERT INTO enrichment_jobs
                               (address, chain, status, priority, triggered_by, queued_at)
                               VALUES (%s, %s, 'queued', %s, 'signal_engine', NOW())
                               ON CONFLICT DO NOTHING""",
                            (event.to_address.lower(), chain,
                             10 if score >= self.HIGH_PRIORITY_THRESHOLD else 5)
                        )
                        eq_conn.commit()
            except Exception as enrich_err:
                logger.warning(
                    f"[SignalEngine] Failed to enqueue {event.to_address} "
                    f"for enrichment: {enrich_err}"
                )

            logger.info(f"Signal created: ID={res['id']} | Pattern={event.pattern_type} | Score={score}")
            return res['id']
        
        return None

    # NEW: CycleDetection
    def _build_cycle_context(self, from_address: str) -> dict:
        """
        Check if this deposit completes a withdrawal→deposit cycle.
        Returns context dict if cycle found, empty dict otherwise.
        """
        try:
            with self.db.get_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute("""
                        SELECT
                            id,
                            from_entity_name,
                            amount_usd,
                            token_symbol,
                            block_time,
                            created_at
                        FROM signal_events
                        WHERE LOWER(to_address) = LOWER(%s)
                          AND pattern_type != 'cex_deposit'
                          AND created_at >= NOW() - INTERVAL '90 days'
                        ORDER BY created_at DESC
                        LIMIT 1
                    """, (from_address,))
                    row = cur.fetchone()
                    if row:
                        created = row[5]
                        # created_at is timestamptz (tz-aware) — naive
                        # utcnow() subtraction would raise and silently
                        # void every cycle via the except below
                        if created is None:
                            days = None
                        elif created.tzinfo is not None:
                            days = (datetime.now(timezone.utc) - created).days
                        else:
                            days = (datetime.utcnow() - created).days
                        return {
                            'cycle_detected': True,
                            'prior_withdrawal_signal_id': row[0],
                            'prior_exchange': row[1] or 'unknown exchange',
                            'prior_amount_usd': float(row[2] or 0),
                            'prior_token': row[3] or 'unknown',
                            'days_between': days
                        }
        except Exception:
            pass
        return {}

    def score(self, event: FlowEvent, from_entity: Optional[Entity], to_entity: Optional[Entity]) -> Tuple[int, List[str]]:
        score = 0
        factors = []
        
        # Entity factors
        if from_entity and from_entity.is_confirmed:
            score += self.weights['known_entity_confirmed']
            factors.append(f"+{self.weights['known_entity_confirmed']}: confirmed entity ({from_entity.name})")
        elif from_entity:
            score += self.weights['known_entity_inferred']
            factors.append(f"+{self.weights['known_entity_inferred']}: inferred entity ({from_entity.name})")
        else:
            score += self.weights['unknown_entity']
            factors.append(f"{self.weights['unknown_entity']}: unknown entity")
            
        if from_entity and to_entity:
            score += self.weights['both_entities_known']
            factors.append(f"+{self.weights['both_entities_known']}: both entities known")

        # Size factors
        usd = event.total_amount_usd
        if usd >= 20_000_000:
            score += self.weights['usd_over_20m']
            factors.append(f"+{self.weights['usd_over_20m']}: amount > $20M")
        elif usd >= 5_000_000:
            score += self.weights['usd_5m_20m']
            factors.append(f"+{self.weights['usd_5m_20m']}: amount > $5M")
        elif usd >= 1_000_000:
            score += self.weights['usd_1m_5m']
            factors.append(f"+{self.weights['usd_1m_5m']}: amount > $1M")
        elif usd >= 500_000:
            score += self.weights['usd_500k_1m']
            factors.append(f"+{self.weights['usd_500k_1m']}: amount > $500K")

        # Pattern factors
        if event.pattern_type == 'dormant_activation':
            score += self.weights['dormant_activation']
            factors.append(f"+{self.weights['dormant_activation']}: dormant wallet activation")
        elif event.pattern_type == 'accumulation_series':
            score += self.weights['accumulation_series_3']
            factors.append(f"+{self.weights['accumulation_series_3']}: accumulation series detected")

        # Penalties
        if event.pattern_type == 'cex_to_cex':
            score += self.weights['routine_cex_to_cex']
            factors.append(f"{self.weights['routine_cex_to_cex']}: routine CEX-to-CEX transfer")
            
        if event.metadata.get('to_is_deposit_wallet'):
            score += self.weights['deposit_wallet_receiver']
            factors.append(f"{self.weights['deposit_wallet_receiver']}: receiver is deposit wallet")

        # --- DEPOSIT-SPECIFIC SCORING --- # NEW: CexDeposit
        if event.pattern_type == 'cex_deposit':
            score += self.weights.get('cex_deposit', 0)
            factors.append(f"+{self.weights['cex_deposit']}: cex_deposit")

            # Bonus if USD value is large (exit signal).
            # Note: FlowEvent carries total_amount_usd (not amount_usd).
            if event.total_amount_usd >= 10_000_000:
                score += self.weights.get('large_deposit_exit', 0)
                factors.append(
                    f"+{self.weights['large_deposit_exit']}: "
                    f"large_deposit_exit (>=$10M)"
                )

            # Bonus if this wallet previously appeared as a
            # withdrawal receiver (completing a lifecycle cycle)
            try:
                with self.db.get_connection() as conn:
                    with conn.cursor() as cur:
                        cur.execute("""
                            SELECT COUNT(*) FROM signal_events
                            WHERE LOWER(to_address) = LOWER(%s)
                              AND pattern_type != 'cex_deposit'
                              AND created_at >= NOW() - INTERVAL '90 days'
                        """, (event.from_address,))
                        prior = cur.fetchone()[0]
                        if prior > 0:
                            score += self.weights.get(
                                'deposit_after_withdrawal', 0
                            )
                            factors.append(
                                f"+{self.weights['deposit_after_withdrawal']}: "
                                f"deposit_after_withdrawal ({prior} prior signals)"
                            )
            except Exception:
                pass

        return max(0, min(100, score)), factors

    def assemble_context(self, event: FlowEvent, from_entity: Optional[Entity], to_entity: Optional[Entity], score: int, factors: List[str]) -> Dict:
        # Resolve names
        from_name = self._resolve_display_name(event.from_address, from_entity)
        to_name = self._resolve_display_name(event.to_address, to_entity)
        
        # Position & PNL (from from_entity or to_entity depending on context)
        # Usually from the receiver (to_addr) if they are the one accumulating
        target_entity = to_entity or from_entity
        position_data = None
        if target_entity:
            # Note: We need a price feed here. For now using last amount_usd/amount as current price.
            price = event.total_amount_usd / event.total_amount if event.total_amount > 0 else 0
            position_data = self.em.get_entity_position_with_pnl(target_entity.id, event.token_symbol, price)

        history = self.em.get_entity_history(target_entity.id, days=30) if target_entity else []

        ctx = {
            'pattern_type': event.pattern_type,
            'score': score,
            'score_factors': factors,
            'from_address_short': event.from_address[:6],
            'to_address_short': event.to_address[:6],
            'from_entity_name': from_name,
            'to_entity_name': to_name,
            'exchange_name': event.metadata.get('exchange_name', 'CEX'),
            'token_symbol': event.token_symbol,
            'formatted_amount': f"{event.total_amount:,.0f} ${event.token_symbol}",
            'formatted_usd': self._format_usd(event.total_amount_usd),
            'block_time_human': self._humanize_time(event.block_time),
            'etherscan_tx_url': f"https://etherscan.io/tx/{event.tx_hash}",
            
            # Context sections
            'position_context': self._format_pnl_context(position_data),
            'history_summary': self._summarize_history(history, event.token_symbol),
            'last_active_human': self._humanize_time(target_entity.last_active_at) if target_entity and hasattr(target_entity, 'last_active_at') else None
        }

        # NEW: CexDeposit — keys consumed by prompts/pattern_cex_deposit.txt.
        # cycle_detected defaults False; process_flow_event() overrides it
        # (plus prior_exchange / prior_amount_usd / days_between) when
        # _build_cycle_context() finds a prior withdrawal for this wallet.
        if event.pattern_type == 'cex_deposit':
            ctx['cex_name'] = ctx['exchange_name']
            ctx['from_address'] = event.from_address
            ctx['amount'] = f"{event.total_amount:,.0f}"
            ctx['amount_usd_formatted'] = ctx['formatted_usd']
            ctx['tx_hash'] = event.tx_hash
            ctx['cycle_detected'] = False

        return ctx

    def _resolve_display_name(self, address: str, entity: Optional[Entity]) -> str:
        if entity and entity.is_confirmed:
            return entity.name
        if entity:
            return f"{entity.name} (suspected)"
        return address[:6]

    def _format_usd(self, amount: float) -> str:
        if amount >= 1_000_000_000: return f"${amount/1_000_000_000:.1f}B"
        if amount >= 1_000_000: return f"${amount/1_000_000:.1f}M"
        if amount >= 1_000: return f"${amount/1_000:.0f}K"
        return f"${amount:.0f}"

    def _humanize_time(self, dt: datetime) -> str:
        if not dt: return "unknown"
        # Relative time logic simplified
        return dt.strftime("%B %d, %Y")

    def _format_pnl_context(self, pos: Optional[Dict]) -> str:
        if not pos or 'unrealized_pnl_usd' not in pos:
            return ""
        pnl = pos['unrealized_pnl_usd']
        direction = "gain" if pnl >= 0 else "loss"
        return f"sitting on an unrealized {direction} of {self._format_usd(abs(pnl))} ({pos['unrealized_pnl_pct']:.1f}%)"

    def _summarize_history(self, history: List[Dict], symbol: str) -> str:
        if not history: return ""
        # Return summary of last 3 relevant txs
        return f"Previously active with {symbol} in the last 30 days."

    # NEW: Layer1Bridge
    def _trigger_layer1_investigation(
        self,
        address: str,
        entity_name: str,
        entity_type: str = "unknown",
        signal_event_id: int = None,
    ) -> dict:
        """
        Run a Layer 1 WalletInvestigator investigation for a high-score signal
        address and persist the results via write_investigation_to_db.

        Uses core.layer1_bridge for the import — no subprocess, no os.system.
        Lazy imports guard against circular-import risks at class definition time.
        Fail-safe: always returns {} on any error and never raises.

        Parameters
        ----------
        address          : wallet address to investigate
        entity_name      : human-readable entity name for the DB record
        entity_type      : valid entity_type value (see entity_manager.add_entity)
        signal_event_id  : optional signal_events.id to wire to_entity_id
        """
        try:  # NEW: Layer1Bridge
            from core.layer1_bridge import get_wallet_investigator  # NEW: Layer1Bridge
            from entity_manager import write_investigation_to_db    # NEW: Layer1Bridge

            WalletInvestigator = get_wallet_investigator()          # NEW: Layer1Bridge
            inv    = WalletInvestigator()                           # NEW: Layer1Bridge
            report = inv.investigate(address)                       # NEW: Layer1Bridge

            result = write_investigation_to_db(                     # NEW: Layer1Bridge
                report=report,                                      # NEW: Layer1Bridge
                entity_name=entity_name,                            # NEW: Layer1Bridge
                entity_type=entity_type,                            # NEW: Layer1Bridge
                signal_event_id=signal_event_id,                    # NEW: Layer1Bridge
            )                                                       # NEW: Layer1Bridge
            logger.info(                                            # NEW: Layer1Bridge
                f"_trigger_layer1_investigation: {address} → "      # NEW: Layer1Bridge
                f"entity_id={result.get('entity_id')} "             # NEW: Layer1Bridge
                f"category={result.get('category')} "               # NEW: Layer1Bridge
                f"flags={result.get('flags_count')}"                # NEW: Layer1Bridge
            )                                                       # NEW: Layer1Bridge
            return result                                           # NEW: Layer1Bridge
        except Exception as e:                                      # NEW: Layer1Bridge
            logger.warning(                                         # NEW: Layer1Bridge
                f"_trigger_layer1_investigation failed for {address}: {e}"  # NEW: Layer1Bridge
            )                                                       # NEW: Layer1Bridge
            return {}                                               # NEW: Layer1Bridge
