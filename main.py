# CHANGE LOG
# 2026-06-14  NEW: Idempotency — run_pipeline() summary now reports
#             signals_skipped_duplicate (engine.skipped_duplicates), the count
#             of signals skipped via ON CONFLICT (tx_hash) DO NOTHING on re-runs.
# 2026-06-10  NEW: CexDeposit — run_pipeline() now also fetches deposit
#             (inflow) rows, standardises them to the withdrawal column
#             format, classifies the combined set, and reports
#             withdrawals_processed / deposits_processed in the summary.

import time
import sys
import logging
import click
import pandas as pd  # NEW: CexDeposit
import schedule
from tabulate import tabulate
from typing import Dict

from core.config import config
from core.database import db
from core.models import SignalEvent
from dune_connector import DuneConnector
from flow_classifier import FlowClassifier
from signal_engine import SignalEngine
from enrichment import Enricher
from entity_manager import EntityManager
from core.price_oracle import oracle

# Setup logging
def setup_logging():
    import os
    os.makedirs('logs', exist_ok=True)
    
    formatter = logging.Formatter(
        '%(asctime)s | %(levelname)-8s | %(name)-20s | %(message)s',
        datefmt='%Y-%m-%d %H:%M:%S'
    )
    
    file_handler = logging.FileHandler(config.log_file)
    file_handler.setLevel(logging.DEBUG)
    file_handler.setFormatter(formatter)
    
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setLevel(logging.INFO)
    console_handler.setFormatter(formatter)
    
    root_logger = logging.getLogger()
    root_logger.setLevel(getattr(logging, config.log_level))
    # Drop any handlers already attached to root (e.g. a logging.basicConfig()
    # call at import time in entity_manager) so each line is emitted once, not
    # twice. (audit Low #6)
    root_logger.handlers.clear()
    root_logger.addHandler(file_handler)
    root_logger.addHandler(console_handler)

setup_logging()
logger = logging.getLogger("main")

def run_pipeline(hours: int = 24, min_usd: float = 500_000, dry_run: bool = False):
    """
    Full pipeline run:
    1. Fetch from Dune
    2. Classify flows
    3. Score signals and save
    4. Generate tweet drafts
    5. Print summary
    """
    logger.info(f"Starting pipeline run | hours={hours} | min_usd={min_usd} | dry_run={dry_run}")
    
    # Update token prices
    oracle.fetch_all()
    
    try:
        # Initialize components
        em = EntityManager()
        connector = DuneConnector()
        # For classifier, we need sets of cex/dex addresses. 
        # Since FlowClassifier usually loads them from DB, we ensure it's initialized correctly.
        classifier = FlowClassifier(db) 
        engine = SignalEngine(db, em)

        # 1. Fetch
        df = connector.fetch_latest(hours=hours, min_usd=min_usd)
        logger.info(f"Dune returned {len(df)} rows")

        # --- DEPOSIT DETECTION --- # NEW: CexDeposit
        deposit_df = pd.DataFrame()
        if config.dune_query_id_cex_deposits:
            try:
                deposit_df = connector.fetch_deposits(
                    hours=hours,
                    min_usd=min_usd
                )
                logger.info(
                    f"Dune returned {len(deposit_df)} deposit rows"
                )
            except Exception as dep_err:
                logger.warning(
                    f"[main] Deposit fetch failed (non-blocking): "
                    f"{dep_err}"
                )

        # NEW: CexDeposit — combine withdrawal and deposit DataFrames.
        # Deposit rows already carry from_address (sender, the interesting
        # party) and to_address (exchange) from fetch_deposits(); only the
        # column names are standardised to the withdrawal schema here.
        if not deposit_df.empty:
            if 'sender' in deposit_df.columns:
                deposit_df = deposit_df.rename(columns={
                    'sender': 'receiver',
                    'sender_name': 'receiver_name'
                })
            combined_df = pd.concat(
                [df, deposit_df],
                ignore_index=True
            )
            logger.info(
                f"Combined: {len(df)} withdrawals + "
                f"{len(deposit_df)} deposits = {len(combined_df)} total"
            )
        else:
            combined_df = df

        if combined_df.empty:
            logger.info("No new transactions to process.")
            return {}

        # 2. Ingest & Classify
        # Note: dune_connector.ingest_results() usually handles the full chain
        # as per spec, but we'll follow the main.py run_pipeline spec from BRIEF Part 2.
        transactions = combined_df.to_dict('records')
        flow_events = classifier.classify(transactions)
        logger.info(f"Classifier found {len(flow_events)} flow events")

        if dry_run and flow_events:
            from collections import Counter
            pattern_counts = Counter(e.pattern_type for e in flow_events)
            scored_preview = []
            for event in flow_events[:50]:  # preview first 50 only
                try:
                    from_entity = engine.em.get_entity_by_address(event.from_address)
                    to_entity   = engine.em.get_entity_by_address(event.to_address)
                    score, factors = engine.score(event, from_entity, to_entity)
                    scored_preview.append((score, event.pattern_type,
                                           event.total_amount_usd))
                except Exception as ex:
                    scored_preview.append((0, f"ERROR: {ex}",
                                           event.total_amount_usd))
            scored_preview.sort(reverse=True)
            print("\n--- DRY RUN SCORE PREVIEW (first 50 events) ---")
            print(f"Pattern distribution: {dict(pattern_counts)}")
            print(f"Top 10 scores:")
            for score, pattern, usd in scored_preview[:10]:
                print(f"  score={score:3d}  pattern={pattern:<30s}"
                      f"  usd=${usd:,.0f}")
            above_threshold = sum(
                1 for s, _, _ in scored_preview if s >= 40
            )
            above_high_priority = sum(
                1 for s, _, _ in scored_preview if s >= 65
            )
            print(f"Above publish threshold (40): {above_threshold} "
                  f"of {len(scored_preview)} previewed")
            print(f"Above high priority (65):     {above_high_priority} "
                  f"of {len(scored_preview)} previewed")
            print("--- END PREVIEW ---\n")

        # 3. Score and Save
        signal_ids = []
        signals_failed = 0  # NEW: EventResilience
        for event in flow_events:
            if not dry_run:
                try:  # NEW: EventResilience — one failing event must not abort the loop
                    signal_id = engine.process_flow_event(event)
                    if signal_id:
                        signal_ids.append(signal_id)
                except Exception as ev_err:  # NEW: EventResilience
                    logger.warning(
                        f"[run_pipeline] Failed to process event tx={event.tx_hash}: {ev_err}"
                    )
                    signals_failed += 1  # NEW: EventResilience

        # Summary
        pending_res = db.fetch_one(
            "SELECT COUNT(*) as c FROM signal_events WHERE tweet_status = 'pending'"
        )
        signals_pending = int(pending_res['c']) if pending_res else 0

        summary = {
            'dune_rows': len(combined_df),
            'withdrawals_processed': len(df),          # NEW: CexDeposit
            'deposits_processed': len(deposit_df),     # NEW: CexDeposit
            'flow_events': len(flow_events),
            'signals_created': len(signal_ids),
            'signals_skipped_duplicate': engine.skipped_duplicates,  # NEW: Idempotency
            'signals_pending': signals_pending,
            'signals_failed': signals_failed,          # NEW: EventResilience
        }
        
        logger.info(f"Pipeline complete: {summary}")
        
        # Print summary table
        table = [[k, v] for k, v in summary.items()]
        print("\nPIPELINE RUN SUMMARY")
        print(tabulate(table, tablefmt="grid"))
        
        return summary

    except Exception as e:
        logger.exception(f"Pipeline failed: {e}")
        return {}

@click.group()
def cli():
    """Onchain Intelligence Platform CLI."""
    pass

@cli.command()
@click.option("--hours", default=24, help="Lookback hours for Dune query")
@click.option("--min-usd", default=500000.0, help="Minimum USD threshold")
@click.option("--dry-run", is_flag=True, help="Don't save to DB or call Claude")
def run(hours, min_usd, dry_run):
    """Run one full pipeline cycle."""
    run_pipeline(hours, min_usd, dry_run)

@cli.command()
@click.option("--interval", default=30, help="Poll interval in minutes")
def schedule_run(interval):
    """Run on a repeating interval."""
    click.echo(f"Starting scheduler. Running pipeline every {interval} minutes.")
    schedule.every(interval).minutes.do(run_pipeline)
    
    # Run once at startup
    run_pipeline()
    
    while True:
        schedule.run_pending()
        time.sleep(1)

@cli.command()
@click.option("--batch", default=20, help="Batch size for enrichment")
def enrich(batch):
    """Process enrichment queue only."""
    enricher = Enricher()
    enricher.process_queue(batch_size=batch)

@cli.command()
def stats():
    """Print today's summary stats."""
    res = db.fetch_one("SELECT COUNT(*) as c FROM signal_events WHERE created_at >= CURRENT_DATE")
    signals = res['c']
    
    res = db.fetch_one("SELECT COUNT(*) as c FROM signal_events WHERE tweet_status = 'approved' AND created_at >= CURRENT_DATE")
    approved = res['c']
    
    res = db.fetch_one("SELECT COUNT(*) as c FROM enrichment_jobs WHERE status = 'completed' AND completed_at >= CURRENT_DATE")
    enriched = res['c']

    print("\nTODAY'S ACTIVITY")
    print("-" * 30)
    print(f"Signals Detected:   {signals}")
    print(f"Drafts Approved:    {approved}")
    print(f"Addresses Enriched: {enriched}")

if __name__ == "__main__":
    cli()
