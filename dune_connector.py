# CHANGE LOG
# 2026-06-16  NEW: SchemaValidation — _validate_schema() added to both
#             fetch_latest() and fetch_deposits(). Called immediately after
#             DataFrame construction, before any column access. Missing columns
#             raise ValueError (not retried — schema drift is not transient).
#             Fixes N-9: df['exchange_wallet'] / df['receiver'] / df['sender']
#             had no column-presence guard and would be caught by the retry
#             loop, silently retried 3× with 14s sleep, then surface as
#             RuntimeError("Dune API failed after 3 attempts: 'exchange_wallet'")
#             with no indication of a schema change.
#             Empty DataFrames (0 rows) pass validation unconditionally — a
#             quiet day with no qualifying transactions is not an error.
# 2026-06-10  NEW: CexDeposit — added DEPOSIT_QUERY_SQL, fetch_deposits(),
#             and flow_direction column on fetch_latest() / fetch_deposits()
#             rows ('withdrawal' / 'deposit').
# 2026-06-10  NEW: CexDeposit v2 — fetch_deposits() now requires the saved
#             query DUNE_QUERY_ID_CEX_DEPOSITS (returns empty DF with a
#             warning when unset; no more inline run_sql). Both fetchers now
#             emit derived from_address / to_address columns for a
#             consistent schema. DEPOSIT_QUERY_SQL kept as the reference SQL
#             for the saved query, with known CEX cold-wallet exclusion.

import logging
import re
import sys
import time
from typing import Dict, List, Tuple
import pandas as pd
from dune_client.client import DuneClient
from dune_client.query import QueryBase
from core.config import config
from core.database import db
from entity_manager import EntityManager
from flow_classifier import FlowClassifier

logger = logging.getLogger("dune_connector")

# NEW: SchemaValidation — columns that MUST be present in a non-empty Dune result.
# Enumeration covers every column accessed between fetch and classify():
#   fetch_latest() / fetch_deposits(): exchange_wallet, receiver/sender
#       (crash before Fix 2 if missing — the actual N-9 failure points)
#   classify() _build_event() / _build_deposit_event(): symbol, amount, amount_usd
#       (protected by Fix 2's per-tx try/except, but included for completeness)
#   classify() null-hash guard: tx_hash
#   fetch_*() local filters: block_time, amount_usd (already column-guarded,
#       included in schema set so the validator catches renames of these too)
WITHDRAWAL_REQUIRED_COLUMNS: frozenset = frozenset({
    'block_time', 'exchange_wallet', 'receiver',
    'symbol', 'amount', 'amount_usd', 'tx_hash',
})
DEPOSIT_REQUIRED_COLUMNS: frozenset = frozenset({
    'block_time', 'exchange_wallet', 'sender',
    'symbol', 'amount', 'amount_usd', 'tx_hash',
})

# NEW: CexDeposit — reference SQL for the saved Dune query whose ID goes in
# DUNE_QUERY_ID_CEX_DEPOSITS. Inflows TO exchanges: the sender (f."from") is
# the interesting party, the exchange (f."to") is the receiver. Known CEX
# senders are excluded so exchange-internal shuffles never surface as
# deposits. Keep this constant in sync with the saved query on Dune.
DEPOSIT_QUERY_SQL = """
SELECT DISTINCT
    f.block_time,
    CONCAT(
        '0x' || lower(to_hex(f."to")),
        ' (',
        f.cex_name,
        ')'
    ) AS exchange_wallet,
    '0x' || lower(to_hex(f."from"))  AS sender,
    COALESCE(
        d.distinct_name,
        '0x' || lower(to_hex(f."from"))
    )                                AS sender_name,
    f.token_symbol                   AS symbol,
    f.amount,
    f.amount_usd,
    '0x' || lower(to_hex(f.tx_hash)) AS tx_hash
FROM cex.flows f
LEFT JOIN cex.addresses d
    ON  f."from"      = d.address
    AND d.blockchain  = 'ethereum'
WHERE f.blockchain   = 'ethereum'
  AND f.flow_type    = 'Inflow'
  AND f.token_symbol IN ('USDC', 'USDT', 'ETH')
  AND f.block_time   >= NOW() - INTERVAL '{{hours}}' HOUR
  AND f.block_month  >= CAST(
          DATE_TRUNC('month', NOW() - INTERVAL '{{hours}}' HOUR)
          AS DATE
      )
  AND f.amount_usd   >= CAST({{min_usd}} AS DOUBLE)
  -- Exclude senders that are known CEX wallets (exchange-internal flows)
  AND NOT EXISTS (
      SELECT 1
      FROM cex.addresses cw
      WHERE cw.address    = f."from"
        AND cw.blockchain = 'ethereum'
  )
  -- Exclude known CEX cold wallets MISSING from cex.addresses. These feed
  -- exchange hot wallets (cold -> hot) and would otherwise surface as
  -- false-positive deposits. Mirrored in flow_classifier.CEX_INTERNAL_SENDERS.
  AND f."from" NOT IN (
      0xb166b43b24c2e42a12b2f788ae0efa536a914530  -- Coinbase cold wallet
  )
  AND (
      d.distinct_name IS NULL
      OR (
          LOWER(d.distinct_name) NOT LIKE '%coinbase%'
          AND LOWER(d.distinct_name) NOT LIKE '%binance%'
          AND LOWER(d.distinct_name) NOT LIKE '%kraken%'
          AND LOWER(d.distinct_name) NOT LIKE '%okx%'
          AND LOWER(d.distinct_name) NOT LIKE '%bitfinex%'
          AND LOWER(d.distinct_name) NOT LIKE '%bybit%'
          AND LOWER(d.distinct_name) NOT LIKE '%kucoin%'
          AND LOWER(d.distinct_name) NOT LIKE '%gemini%'
          AND LOWER(d.distinct_name) NOT LIKE '%huobi%'
          AND LOWER(d.distinct_name) NOT LIKE '%crypto.com%'
          AND LOWER(d.distinct_name) NOT LIKE '%circle%'
          AND LOWER(d.distinct_name) NOT LIKE '%tether%'
          AND LOWER(d.distinct_name) NOT LIKE '%hot wallet%'
          AND LOWER(d.distinct_name) NOT LIKE '%cold wallet%'
          AND LOWER(d.distinct_name) NOT LIKE '%deposit%'
          AND LOWER(d.distinct_name) NOT LIKE '%treasury%'
      )
  )
  AND (
      LOWER(f.cex_name) LIKE '%binance%'
   OR LOWER(f.cex_name) LIKE '%coinbase%'
   OR LOWER(f.cex_name) LIKE '%okx%'
   OR LOWER(f.cex_name) LIKE '%okex%'
   OR LOWER(f.cex_name) LIKE '%bybit%'
   OR LOWER(f.cex_name) LIKE '%kraken%'
   OR LOWER(f.cex_name) LIKE '%bitfinex%'
   OR LOWER(f.cex_name) LIKE '%kucoin%'
   OR LOWER(f.cex_name) LIKE '%gemini%'
  )
ORDER BY f.amount_usd DESC
"""

class DuneConnector:
    """
    Connects to Dune Analytics to fetch latest CEX withdrawal data
    and ingests it into the Intelligence Platform.
    """

    def __init__(self):
        self.client = DuneClient(api_key=config.dune_api_key)
        self.query_id = config.dune_query_id_cex_withdrawals
        self.deposit_query_id = getattr(config, 'dune_query_id_cex_deposits', 0)  # NEW: CexDeposit
        self.em = EntityManager()
        self.classifier = FlowClassifier()

    @staticmethod
    def _validate_schema(df: pd.DataFrame, required: frozenset, query_type: str) -> None:
        """
        NEW: SchemaValidation — verify all required columns are present.
        Must be called immediately after DataFrame construction, before any
        column access, so that a schema change fails loudly and immediately
        rather than surfacing as a confusing KeyError three retries later.

        Empty DataFrames pass unconditionally: 0 rows means "quiet day / no
        qualifying transactions", which is normal and must not abort the run.

        Raises ValueError (not RuntimeError) so the caller's retry loop can
        distinguish schema errors (re-raised immediately, not retried) from
        transient network/API errors (retried with backoff as usual).
        """
        if df.empty:
            return
        missing = required - set(df.columns)
        if missing:
            raise ValueError(
                f"[DuneSchemaError] {query_type} returned unexpected schema — "
                f"missing column(s): {sorted(missing)}. "
                f"This looks like a Dune query schema change, not a transient "
                f"API error. Aborting this pipeline run. "
                f"Expected: {sorted(required)}, got: {sorted(df.columns)}"
            )

    def fetch_latest(self, hours: int = 24, min_usd: float = 500_000) -> pd.DataFrame:
        """
        Execute the CEX withdrawal query on Dune.
        Returns a DataFrame with the results.
        """
        logger.info(f"Fetching Dune results for query {self.query_id} (last {hours}h, min ${min_usd})")
        
        # In a real scenario, we might use parameters if the Dune query supports them
        # query = QueryBase(query_id=int(self.query_id), params=[...])
        # results = self.client.refresh(query)
        
        # For the MVP, we assume the query is either pre-run or we fetch the latest result
        MAX_RETRIES = 3
        last_exception = None

        for attempt in range(MAX_RETRIES):
            try:
                results = self.client.get_latest_result(int(self.query_id))
                df = pd.DataFrame(results.get_rows())

                # NEW: SchemaValidation — must come before any column access.
                # ValueError is re-raised below without retry (not transient).
                self._validate_schema(df, WITHDRAWAL_REQUIRED_COLUMNS, 'fetch_latest')

                # Apply local filters if query doesn't handle them
                if not df.empty and 'block_time' in df.columns:
                    df['block_time'] = pd.to_datetime(df['block_time'])
                    now = pd.Timestamp.now(tz='UTC')
                    df = df[df['block_time'] >= now - pd.Timedelta(hours=hours)]

                if not df.empty and 'amount_usd' in df.columns:
                    df = df[df['amount_usd'] >= min_usd]

                # NEW: CexDeposit — tag direction so downstream steps can
                # distinguish withdrawal rows from deposit rows after concat,
                # and derive from_address / to_address for a schema consistent
                # with fetch_deposits()
                if not df.empty:
                    df = df.copy()
                    df['flow_direction'] = 'withdrawal'
                    df['from_address'] = df['exchange_wallet'].str.extract(
                        r'(0x[a-fA-F0-9]{40})'
                    ).iloc[:, 0].str.lower()
                    df['to_address'] = df['receiver'].str.lower()

                return df
            except ValueError:  # NEW: SchemaValidation — not a transient error; don't retry
                raise
            except Exception as e:
                last_exception = e
                if attempt < MAX_RETRIES - 1:
                    wait = 2 ** (attempt + 1)  # 2, 4, 8 seconds
                    print(
                        f"[dune_connector] Attempt {attempt + 1} failed: {e}. "
                        f"Retrying in {wait}s...",
                        file=sys.stderr
                    )
                    time.sleep(wait)

        raise RuntimeError(
            f"Dune API failed after {MAX_RETRIES} attempts: {last_exception}"
        )

    # NEW: CexDeposit
    def fetch_deposits(self, hours: int = 24, min_usd: float = 500_000) -> pd.DataFrame:
        """
        Execute the saved CEX deposit (inflow) query on Dune via
        config.dune_query_id_cex_deposits. Same retry/backoff and local
        filters as fetch_latest(). Columns mirror fetch_latest() but with
        sender/sender_name instead of receiver/receiver_name. All rows carry
        flow_direction = 'deposit' plus derived from_address (sender) and
        to_address (exchange) columns.

        Returns an empty DataFrame with a warning when the query ID is not
        configured — deposit detection is simply disabled, never fatal.
        """
        if not self.deposit_query_id:
            logger.warning(
                "DUNE_QUERY_ID_CEX_DEPOSITS not set — skipping deposit fetch"
            )
            return pd.DataFrame()

        logger.info(
            f"Fetching Dune deposit results for query {self.deposit_query_id} "
            f"(last {hours}h, min ${min_usd})"
        )

        MAX_RETRIES = 3
        last_exception = None

        for attempt in range(MAX_RETRIES):
            try:
                query = QueryBase(query_id=int(self.deposit_query_id))
                results = self.client.run_query(query)

                # Defensive FAILED-state check; run_query usually raises on
                # execution failure, but state can carry a failure marker
                state = getattr(results, 'state', None)
                if state is not None and 'FAIL' in str(state).upper():
                    raise RuntimeError(f"Dune execution failed: {state}")

                df = pd.DataFrame(results.get_rows())

                # NEW: SchemaValidation — must come before any column access.
                # ValueError is re-raised below without retry (not transient).
                self._validate_schema(df, DEPOSIT_REQUIRED_COLUMNS, 'fetch_deposits')

                # Apply local filters if query doesn't handle them
                if not df.empty and 'block_time' in df.columns:
                    df['block_time'] = pd.to_datetime(df['block_time'])
                    now = pd.Timestamp.now(tz='UTC')
                    df = df[df['block_time'] >= now - pd.Timedelta(hours=hours)]

                if not df.empty and 'amount_usd' in df.columns:
                    df = df[df['amount_usd'] >= min_usd]

                df = df.copy()
                df['flow_direction'] = 'deposit'
                if not df.empty:
                    df['from_address'] = df['sender'].str.lower()
                    df['to_address'] = df['exchange_wallet'].str.extract(
                        r'(0x[a-fA-F0-9]{40})'
                    ).iloc[:, 0].str.lower()
                return df
            except ValueError:  # NEW: SchemaValidation — not a transient error; don't retry
                raise
            except Exception as e:
                last_exception = e
                if attempt < MAX_RETRIES - 1:
                    wait = 2 ** (attempt + 1)  # 2, 4, 8 seconds
                    print(
                        f"[dune_connector] Deposit attempt {attempt + 1} failed: {e}. "
                        f"Retrying in {wait}s...",
                        file=sys.stderr
                    )
                    time.sleep(wait)

        raise RuntimeError(
            f"Dune deposit query failed after {MAX_RETRIES} attempts: {last_exception}"
        )

    def ingest_results(self, df: pd.DataFrame) -> Dict[str, int]:
        """
        Process Dune results through the full pipeline.
        """
        if df.empty:
            logger.info("No new transactions to ingest.")
            return {'new_addresses': 0, 'flow_events_classified': 0, 'enrichment_queued': 0}

        stats = {'new_addresses': 0, 'flow_events_classified': 0, 'enrichment_queued': 0}
        
        # Convert DF to records for the classifier
        transactions = df.to_dict('records')
        
        # Step 1: Normalize addresses and persist raw transactions BEFORE classification
        for tx in transactions:
            # Normalize 'receiver'
            receiver = tx['receiver'].lower()
            address_obj = self.em.get_or_create_address(
                receiver, source='dune', chain='ethereum'
            )

            # If receiver_name exists in Dune, we might want to update our best_label
            # if we don't have a high-confidence one yet
            if tx.get('receiver_name') and not address_obj.best_label:
                # This would be a logic extension in entity_manager
                pass

            # Step 2: Parse Exchange Info
            _, exchange_name = self._parse_exchange_from_wallet_col(tx['exchange_wallet'])
            tx['exchange_name'] = exchange_name

            # Step 2b: Persist raw transaction to entity_activity_log before classification.
            # entity_id is now optional (nullable) — written for all addresses regardless
            # of entity linkage so _check_accumulation_series and _check_cex_dex_cex are
            # data-driven rather than permanently False. ON CONFLICT DO NOTHING on the
            # (address, action_type, tx_hash) unique constraint provides re-run safety:
            # a second pipeline pass over an overlapping Dune window is a no-op.
            # Skip rows with no tx_hash — they can't be deduplicated and are untraceable.
            if tx.get('tx_hash'):
                try:
                    with db.get_connection() as conn:
                        with conn.cursor() as cur:
                            cur.execute(
                                """INSERT INTO entity_activity_log
                                   (entity_id, address, action_type, token_symbol,
                                    amount, amount_usd, counterparty_label,
                                    counterparty_address, tx_hash, block_time)
                                   VALUES (%s, %s, 'cex_withdrawal', %s, %s, %s, %s, %s, %s, %s)
                                   ON CONFLICT (address, action_type, tx_hash) DO NOTHING""",
                                (
                                    address_obj.entity_id,  # NULL when not entity-linked (now allowed)
                                    receiver,
                                    tx.get('symbol'),
                                    tx.get('amount'),
                                    tx.get('amount_usd'),
                                    exchange_name,
                                    tx.get('exchange_wallet'),
                                    tx.get('tx_hash'),
                                    tx.get('block_time'),
                                )
                            )
                            conn.commit()
                except Exception as e:
                    logger.warning(f"Failed to persist activity log for {receiver}: {e}")

        # Step 3: Classify Patterns
        flow_events = self.classifier.classify(transactions)
        
        # Note: Step 5 (Signal Engine) will handle the conversion of FlowEvents 
        # to SignalEvents and DB storage. For now, we've successfully ingested the raw data
        # and identified the patterns.
        
        stats['flow_events_classified'] = len(flow_events)
        
        # Count queued enrichments (simplified check)
        # In a real run, get_or_create_address would handle the DB insert
        
        logger.info(f"Ingestion complete: {stats}")
        return stats

    def _parse_exchange_from_wallet_col(self, wallet_str: str) -> Tuple[str, str]:
        """
        "0x28C6c... (Binance)" → ("0x28c6c...", "Binance")
        """
        match = re.match(r'(0x[a-fA-F0-9]+)\s+\((.+)\)', wallet_str)
        if match:
            return match.group(1).lower(), match.group(2)
        return wallet_str.lower(), 'Unknown'

    def run_pipeline(self, hours: int = 24, min_usd: float = 500_000) -> Dict[str, int]:
        """Fetch latest results and ingest them."""
        df = self.fetch_latest(hours=hours, min_usd=min_usd)
        return self.ingest_results(df)
