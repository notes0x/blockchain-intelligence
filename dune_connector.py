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

class DuneConnector:
    """
    Connects to Dune Analytics to fetch latest CEX withdrawal data
    and ingests it into the Intelligence Platform.
    """

    def __init__(self):
        self.client = DuneClient(api_key=config.dune_api_key)
        self.query_id = config.dune_query_id_cex_withdrawals
        self.em = EntityManager()
        self.classifier = FlowClassifier()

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

                # Apply local filters if query doesn't handle them
                if not df.empty and 'block_time' in df.columns:
                    df['block_time'] = pd.to_datetime(df['block_time'])
                    now = pd.Timestamp.now(tz='UTC')
                    df = df[df['block_time'] >= now - pd.Timedelta(hours=hours)]

                if not df.empty and 'amount_usd' in df.columns:
                    df = df[df['amount_usd'] >= min_usd]

                return df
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

    def ingest_results(self, df: pd.DataFrame) -> Dict[str, int]:
        """
        Process Dune results through the full pipeline.
        """
        if df.empty:
            logger.info("No new transactions to ingest.")
            return {'new_addresses': 0, 'signals_created': 0, 'enrichment_queued': 0}

        stats = {'new_addresses': 0, 'signals_created': 0, 'enrichment_queued': 0}
        
        # Convert DF to records for the classifier
        transactions = df.to_dict('records')
        
        # Step 1: Normalize addresses and persist raw transactions BEFORE classification
        for tx in transactions:
            # Normalize 'receiver'
            receiver = tx['receiver'].lower()
            address_obj = self.em.get_or_create_address(receiver, source='dune')

            # If receiver_name exists in Dune, we might want to update our best_label
            # if we don't have a high-confidence one yet
            if tx.get('receiver_name') and not address_obj.best_label:
                # This would be a logic extension in entity_manager
                pass

            # Step 2: Parse Exchange Info
            _, exchange_name = self._parse_exchange_from_wallet_col(tx['exchange_wallet'])
            tx['exchange_name'] = exchange_name

            # Step 2b: Persist raw transaction to entity_activity_log before classification.
            # Skipped if entity_id is None — entity_activity_log.entity_id is NOT NULL.
            if address_obj.entity_id is not None:
                try:
                    with db.get_connection() as conn:
                        with conn.cursor() as cur:
                            cur.execute(
                                """INSERT INTO entity_activity_log
                                   (entity_id, address, action_type, token_symbol,
                                    amount, amount_usd, counterparty_label,
                                    counterparty_address, tx_hash, block_time)
                                   VALUES (%s, %s, 'cex_withdrawal', %s, %s, %s, %s, %s, %s, %s)""",
                                (
                                    address_obj.entity_id,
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
                    stats['signals_created'] = stats.get('signals_created', 0)
                except Exception as e:
                    logger.warning(f"Failed to persist activity log for {receiver}: {e}")

        # Step 3: Classify Patterns
        flow_events = self.classifier.classify(transactions)
        
        # Note: Step 5 (Signal Engine) will handle the conversion of FlowEvents 
        # to SignalEvents and DB storage. For now, we've successfully ingested the raw data
        # and identified the patterns.
        
        stats['signals_created'] = len(flow_events)
        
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
