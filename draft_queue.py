import sys
import os
import logging
import click
import subprocess
import tempfile
import json
from datetime import datetime
from tabulate import tabulate
from typing import Optional

from core.database import db
from core.models import SignalEvent, Entity
from core.config import config
from core.reporting import (
    build_signal_report,
    signal_evidence_digest,
    validate_claim_evidence,
)
from tweet_generator import TweetGenerator
from entity_manager import EntityManager

# Setup logging
logging.basicConfig(
    level=getattr(logging, config.log_level),
    format='%(asctime)s | %(levelname)-8s | %(name)-20s | %(message)s',
    handlers=[
        logging.FileHandler(config.log_file),
        logging.StreamHandler(sys.stdout)
    ]
)
logger = logging.getLogger("draft_queue")

class DraftQueue:
    def __init__(self):
        self.em = EntityManager()
        self.generator = TweetGenerator()

    def get_pending_drafts(self, status: str = 'drafted', min_score: int = 0):
        sql = """
            SELECT id, score, pattern_type, from_entity_name, to_entity_name, 
                   token_symbol, amount_usd, tweet_status, created_at
            FROM signal_events
            WHERE tweet_status = %s AND score >= %s
            ORDER BY score DESC, created_at DESC
        """
        return db.fetch_all(sql, (status, min_score))

    def get_signal(self, signal_id: int) -> Optional[dict]:
        return db.fetch_one("SELECT * FROM signal_events WHERE id = %s", (signal_id,))

    def approve_signal(self, signal_id: int):
        signal = db.fetch_one("SELECT * FROM signal_events WHERE id = %s", (signal_id,))
        if not signal:
            raise ValueError(f"Signal {signal_id} not found")
        signal = dict(signal)
        latest = db.fetch_one(
            """
            SELECT draft_snapshot, details_json
            FROM signal_workflow_events
            WHERE signal_id = %s AND chain = %s AND event_type = 'draft_saved'
            ORDER BY created_at DESC, id DESC LIMIT 1
            """,
            (signal_id, signal.get("chain") or "ethereum"),
        )
        if not latest or latest.get("draft_snapshot") != signal.get("tweet_draft"):
            raise ValueError("Save and source-review the current draft before approval")
        details = latest.get("details_json") or {}
        if isinstance(details, str):
            details = json.loads(details)
        context = signal.get("context_json")
        if isinstance(context, str):
            context = json.loads(context)
        report = build_signal_report(signal)
        evidence_hash = signal_evidence_digest(report["evidence"])
        if details.get("evidence_sha256") != evidence_hash:
            raise ValueError("Signal evidence changed since review; refresh and review again")
        claims = validate_claim_evidence(
            signal.get("tweet_draft") or "",
            report["evidence"],
            details.get("claim_evidence"),
            analyst_reviewed=details.get("analyst_reviewed") is True,
        )
        numeric_valid, reason = TweetGenerator._validate_draft(
            signal.get("tweet_draft") or "", context or {}
        )
        if not numeric_valid or claims["status"] != "passed":
            raise ValueError(
                f"Draft is not ready for approval: {reason if not numeric_valid else claims['reason']}"
            )
        changed = db.execute(
            """
            WITH changed AS (
                UPDATE signal_events
                SET tweet_status = 'approved', updated_at = NOW()
                WHERE id = %s AND tweet_status = 'drafted' AND tweet_draft = %s
                RETURNING id, chain, tweet_draft
            )
            INSERT INTO signal_workflow_events
                (signal_id, chain, event_type, actor, draft_snapshot, evidence_json, details_json)
            SELECT id, chain, 'approved', 'local_analyst', tweet_draft, %s::jsonb, %s::jsonb
            FROM changed
            """,
            (
                signal_id,
                signal.get("tweet_draft"),
                json.dumps(report["evidence"], default=str),
                json.dumps({"validation_status": "passed", "claim_evidence": claims["claims"]}),
            ),
        )
        if isinstance(changed, int) and changed == 0:
            raise ValueError("Draft changed during approval; reload and review it again")

    def reject_signal(self, signal_id: int, reason: str):
        signal = db.fetch_one(
            "SELECT chain, tweet_draft FROM signal_events WHERE id = %s", (signal_id,)
        )
        if not signal:
            raise ValueError(f"Signal {signal_id} not found")
        signal = dict(signal)
        changed = db.execute(
            """
            WITH changed AS (
                UPDATE signal_events
                SET tweet_status = 'rejected', rejection_reason = %s, updated_at = NOW()
                WHERE id = %s AND tweet_status NOT IN ('published', 'ignored')
                RETURNING id, chain, tweet_draft
            )
            INSERT INTO signal_workflow_events
                (signal_id, chain, event_type, actor, draft_snapshot, details_json)
            SELECT id, chain, 'rejected', 'local_analyst', tweet_draft, %s::jsonb
            FROM changed
            """,
            (reason, signal_id, json.dumps({"reason": reason})),
        )
        if isinstance(changed, int) and changed == 0:
            raise ValueError("Published or ignored signals cannot be rejected")

    def update_draft(self, signal_id: int, draft: str):
        signal = db.fetch_one(
            "SELECT chain FROM signal_events WHERE id = %s", (signal_id,)
        )
        if not signal:
            raise ValueError(f"Signal {signal_id} not found")
        changed = db.execute(
            """
            WITH changed AS (
                UPDATE signal_events
                SET tweet_draft = %s, tweet_status = 'drafted', updated_at = NOW()
                WHERE id = %s AND tweet_status <> 'published'
                RETURNING id, chain, tweet_draft
            )
            INSERT INTO signal_workflow_events
                (signal_id, chain, event_type, actor, draft_snapshot, details_json)
            SELECT id, chain, 'draft_saved', 'local_analyst', tweet_draft,
                   '{"validation_status":"unverified","note":"CLI edits require citation review in the dashboard"}'::jsonb
            FROM changed
            """,
            (draft, signal_id),
        )
        if isinstance(changed, int) and changed == 0:
            raise ValueError("Published drafts cannot be edited")

    def get_stats(self):
        stats = {}
        # Today's signals
        res = db.fetch_one("SELECT COUNT(*) as c FROM signal_events WHERE created_at >= CURRENT_DATE")
        stats['signals_today'] = res['c']
        
        # Approval rate
        res = db.fetch_all("SELECT tweet_status, COUNT(*) as c FROM signal_events GROUP BY tweet_status")
        stats['status_counts'] = {r['tweet_status']: r['c'] for r in res}
        
        # Top entities
        res = db.fetch_all("""
            SELECT from_entity_name, COUNT(*) as c 
            FROM signal_events 
            WHERE from_entity_id IS NOT NULL 
            GROUP BY from_entity_name 
            ORDER BY c DESC LIMIT 5
        """)
        stats['top_from_entities'] = res
        
        return stats

@click.group()
def cli():
    """Tweet Draft Queue Management CLI."""
    pass

@cli.command(name="show")
@click.option("--status", default="drafted", help="Filter by status (pending, drafted, approved, rejected)")
@click.option("--min-score", default=0, type=int, help="Minimum signal score")
def show(status, min_score):
    """Show all pending drafts, sorted by score."""
    dq = DraftQueue()
    drafts = dq.get_pending_drafts(status, min_score)
    
    if not drafts:
        click.echo(f"No drafts found with status '{status}' and min score {min_score}.")
        return

    table = []
    for d in drafts:
        table.append([
            d['id'], d['score'], d['pattern_type'], 
            f"{d['from_entity_name'] or '?' } -> {d['to_entity_name'] or '?'}",
            f"{d['amount_usd']:,.0f} USD" if d['amount_usd'] else "N/A",
            d['tweet_status'],
            d['created_at'].strftime("%Y-%m-%d %H:%M")
        ])
    
    click.echo(tabulate(table, headers=["ID", "Score", "Pattern", "Flow", "Value", "Status", "Created"]))

@cli.command(name="review")
@click.option("--id", "signal_id", required=True, type=int, help="Signal ID to review")
def review(signal_id):
    """Review a specific signal and its draft."""
    dq = DraftQueue()
    signal = dq.get_signal(signal_id)
    
    if not signal:
        click.echo(f"Signal #{signal_id} not found.")
        return

    ctx = signal['context_json'] or {}
    
    # Header
    click.echo("=" * 60)
    click.echo(f"SIGNAL #{signal['id']} | Score: {signal['score']} | Pattern: {signal['pattern_type']} | {signal['severity'].upper()}")
    click.echo("=" * 60)
    
    # Transaction Info
    click.echo(f"Time:        {signal['block_time']} UTC")
    click.echo(f"From:        {signal['from_address']} ({signal['from_entity_name'] or 'unknown'})")
    click.echo(f"To:          {signal['to_address']} ({signal['to_entity_name'] or 'unknown'})")
    click.echo(f"Token:       {signal['token_symbol']}")
    click.echo(f"Amount:      {ctx.get('formatted_amount', signal['amount'])}")
    click.echo(f"USD Value:   {ctx.get('formatted_usd', f'${signal['amount_usd']:,.2f}' if signal['amount_usd'] else 'N/A')}")
    click.echo(f"TX Hash:     {signal['tx_hash']}  → https://etherscan.io/tx/{signal['tx_hash']}")
    
    # Entity Context
    click.echo("\nENTITY CONTEXT:")
    if signal['from_entity_id']:
        ent = db.fetch_one("SELECT * FROM entities WHERE id = %s", (signal['from_entity_id'],))
        if ent:
            click.echo(f"Entity:      {ent['name']} | {ent['entity_type']} | {'confirmed' if ent['is_confirmed'] else 'unconfirmed'} | confidence: {ent['confidence']}")
            
            # Position Data (re-calculate if possible)
            pos = dq.em.get_entity_position_with_pnl(ent['id'], signal['token_symbol'], current_price=0) # current_price 0 for simple holdings
            if pos:
                click.echo(f"Holdings:    {pos['net_holdings']:,.2f} {signal['token_symbol']}")
                if pos['avg_cost']:
                    click.echo(f"Avg cost:    ${pos['avg_cost']:,.2f}")
            
            # Last active
            res = db.fetch_one("SELECT MAX(block_time) as last_active FROM entity_activity_log WHERE entity_id = %s", (ent['id'],))
            if res and res['last_active']:
                click.echo(f"Last active: {res['last_active']}")
    else:
        click.echo("No entity context available.")

    # Draft Tweet
    click.echo("\n" + "-" * 60)
    click.echo("DRAFT TWEET:")
    click.echo("-" * 60)
    click.echo(signal['tweet_draft'] or "[NO DRAFT GENERATED]")
    click.echo("-" * 60)
    
    # Interactive loop
    while True:
        choice = click.prompt(
            "[A]pprove  [E]dit  [R]eject  [G]enerate new  [S]kip  [Q]uit", 
            type=str, default="S"
        ).upper()
        
        if choice == "A":
            try:
                dq.approve_signal(signal_id)
            except ValueError as exc:
                click.echo(f"Approval blocked: {exc}", err=True)
            else:
                click.echo(f"Signal #{signal_id} approved.")
                break
        elif choice == "R":
            reason = click.prompt("Reason for rejection", type=str)
            dq.reject_signal(signal_id, reason)
            click.echo(f"Signal #{signal_id} rejected.")
            break
        elif choice == "E":
            new_draft = edit_text(signal['tweet_draft'] or "")
            if new_draft != signal['tweet_draft']:
                dq.update_draft(signal_id, new_draft)
                click.echo("Draft updated.")
                signal['tweet_draft'] = new_draft
                # Re-display draft
                click.echo("\nNEW DRAFT TWEET:")
                click.echo("-" * 60)
                click.echo(new_draft)
                click.echo("-" * 60)
        elif choice == "G":
            click.echo("Regenerating draft...")
            from core.models import SignalEvent as ModelSignalEvent
            sig_model = ModelSignalEvent(**signal)
            new_draft = dq.generator.generate(sig_model)
            if new_draft:
                signal['tweet_draft'] = new_draft
                click.echo("\nREGENERATED DRAFT TWEET:")
                click.echo("-" * 60)
                click.echo(new_draft)
                click.echo("-" * 60)
        elif choice == "S":
            break
        elif choice == "Q":
            sys.exit(0)

def edit_text(initial_text: str) -> str:
    """Opens $EDITOR to edit text."""
    editor = os.environ.get('EDITOR', 'nano')
    with tempfile.NamedTemporaryFile(suffix=".txt", mode='w+', delete=False) as tf:
        tf.write(initial_text)
        tf_path = tf.name
    
    try:
        subprocess.run([editor, tf_path], check=True)
        with open(tf_path, 'r') as f:
            edited_text = f.read().strip()
        return edited_text
    finally:
        os.remove(tf_path)

@cli.command(name="approve")
@click.option("--id", "signal_id", required=True, type=int)
def approve(signal_id):
    """Approve a draft only after evidence-linked analyst review."""
    dq = DraftQueue()
    try:
        dq.approve_signal(signal_id)
    except ValueError as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(f"Signal #{signal_id} approved.")

@cli.command(name="reject")
@click.option("--id", "signal_id", required=True, type=int)
@click.option("--reason", required=True)
def reject(signal_id, reason):
    """Set status to rejected."""
    dq = DraftQueue()
    dq.reject_signal(signal_id, reason)
    click.echo(f"Signal #{signal_id} rejected.")

@cli.command(name="approve-all")
@click.option("--min-score", required=True, type=int)
def approve_all(min_score):
    """Auto-approve all drafts above a minimum score."""
    dq = DraftQueue()
    drafts = dq.get_pending_drafts(min_score=min_score)
    if not drafts:
        click.echo(f"No drafts found with score >= {min_score}")
        return
    
    approved = 0
    for d in drafts:
        try:
            dq.approve_signal(d['id'])
        except ValueError as exc:
            click.echo(f"Signal #{d['id']} not approved: {exc}", err=True)
        else:
            approved += 1
    click.echo(f"Approved {approved} of {len(drafts)} drafts.")

@cli.command(name="stats")
def stats():
    """Show draft queue statistics."""
    dq = DraftQueue()
    s = dq.get_stats()
    
    click.echo("DRAFT QUEUE STATISTICS")
    click.echo("-" * 30)
    click.echo(f"Signals today:      {s['signals_today']}")
    click.echo("\nStatus Breakdown:")
    for status, count in s['status_counts'].items():
        click.echo(f"  {status:12}: {count}")
    
    click.echo("\nTop Entities (Source):")
    for ent in s['top_from_entities']:
        click.echo(f"  {ent['from_entity_name']:20}: {ent['c']} signals")

if __name__ == "__main__":
    cli()
