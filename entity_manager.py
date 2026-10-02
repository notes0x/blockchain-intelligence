import os
import json
import tempfile
import sys
import logging
import click
from typing import Optional, List, Dict
from datetime import datetime, timezone
from tabulate import tabulate

from core.database import db
from core.models import Entity, Address
from core.config import config

# Setup logging
logging.basicConfig(
    level=getattr(logging, config.log_level),
    format='%(asctime)s | %(levelname)-8s | %(name)-20s | %(message)s',
    handlers=[
        logging.FileHandler(config.log_file),
        logging.StreamHandler(sys.stdout)
    ]
)
logger = logging.getLogger("entity_manager")

class EntityManager:
    """
    Programmatic interface for entity and address management.
    """

    def get_entity_by_address(self, address: str, chain: str = "ethereum") -> Optional[Entity]:
        """Lookup entity by address."""
        address = address.lower()
        chain = chain.strip().lower()
        sql = """
            SELECT e.* 
            FROM entities e
            JOIN addresses a ON e.id = a.entity_id
            WHERE a.address = %s AND a.chain = %s
        """
        row = db.fetch_one(sql, (address, chain))
        if row:
            return Entity(**row)
        return None

    def get_or_create_address(
        self, address: str, source: str = 'dune', chain: str = "ethereum"
    ) -> Address:
        """
        Retrieves address if it exists, otherwise creates it with needs_review=True.
        Queues an enrichment job if newly created.
        """
        address = address.lower()
        chain = chain.strip().lower()

        # Idempotent create. ON CONFLICT keeps any existing row and avoids the
        # check-then-insert race (two callers both passing a prior SELECT).
        # rowcount is 1 when a new row was inserted, 0 on conflict. (We use
        # execute()+rowcount rather than RETURNING because db.fetch_one() does
        # not commit, so an INSERT issued through it would not persist.)
        inserted = db.execute(
            "INSERT INTO addresses (address, chain, best_label_source, needs_review) "
            "VALUES (%s, %s, %s, TRUE) ON CONFLICT (chain, address) DO NOTHING",
            (address, chain, source)
        )

        # Only queue an enrichment job for genuinely new addresses (preserves
        # prior behaviour). ON CONFLICT guards the unique-on-address constraint.
        if inserted:
            db.execute(
                """
                INSERT INTO enrichment_jobs (address, chain, triggered_by)
                SELECT %s, %s, %s
                WHERE NOT EXISTS (
                    SELECT 1 FROM enrichment_jobs
                    WHERE address = %s AND chain = %s AND status IN ('queued', 'running')
                )
                """,
                (address, chain, f"entity_manager_auto_{source}", address, chain)
            )

        row = db.fetch_one(
            "SELECT * FROM addresses WHERE address = %s AND chain = %s",
            (address, chain),
        )
        return Address(**row)

    def update_entity_position(self, entity_id: int, token_symbol: str,
                                amount: float, amount_usd: float,
                                action: str, price_usd: float):
        """
        Update entity_positions table. Recalculates avg_buy_price on each receive.
        action: 'receive' or 'send'
        """
        with db.get_connection() as conn:
            with conn.cursor() as cur:
                # Lock row for atomic update
                cur.execute("""
                    SELECT total_received, total_sent, total_cost_usd 
                    FROM entity_positions 
                    WHERE entity_id = %s AND token_symbol = %s 
                    FOR UPDATE
                """, (entity_id, token_symbol))
                current = cur.fetchone()

                if current:
                    total_received, total_sent, total_cost_usd = current
                    if action == 'receive':
                        new_received = float(total_received) + amount
                        new_cost = float(total_cost_usd) + amount_usd
                        new_avg = new_cost / new_received if new_received > 0 else 0
                        cur.execute("""
                            UPDATE entity_positions 
                            SET total_received = %s, total_cost_usd = %s, avg_buy_price_usd = %s, 
                                tx_count = tx_count + 1, last_tx_at = NOW(), updated_at = NOW()
                            WHERE entity_id = %s AND token_symbol = %s
                        """, (new_received, new_cost, new_avg, entity_id, token_symbol))
                    else:
                        new_sent = float(total_sent) + amount
                        # proceeds can be tracked separately if needed, 
                        # but cost basis usually stays same on send
                        cur.execute("""
                            UPDATE entity_positions 
                            SET total_sent = %s, tx_count = tx_count + 1, 
                                last_tx_at = NOW(), updated_at = NOW()
                            WHERE entity_id = %s AND token_symbol = %s
                        """, (new_sent, entity_id, token_symbol))
                else:
                    if action == 'receive':
                        cur.execute("""
                            INSERT INTO entity_positions 
                            (entity_id, token_symbol, total_received, total_cost_usd, 
                             avg_buy_price_usd, tx_count, first_tx_at, last_tx_at)
                            VALUES (%s, %s, %s, %s, %s, 1, NOW(), NOW())
                        """, (entity_id, token_symbol, amount, amount_usd, price_usd))
                    else:
                        cur.execute("""
                            INSERT INTO entity_positions 
                            (entity_id, token_symbol, total_sent, tx_count, 
                             first_tx_at, last_tx_at)
                            VALUES (%s, %s, %s, 1, NOW(), NOW())
                        """, (entity_id, token_symbol, amount))
            conn.commit()

    def log_entity_activity(self, entity_id: int, action_type: str,
                             token_symbol: str, amount: float,
                             amount_usd: float, counterparty_label: str,
                             tx_hash: str, block_time: datetime,
                             address: Optional[str] = None,
                             chain: str = "ethereum"):
        """Write to entity_activity_log"""
        sql = """
            INSERT INTO entity_activity_log 
            (entity_id, chain, address, action_type, token_symbol, amount, amount_usd,
             counterparty_label, tx_hash, block_time)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        """
        db.execute(sql, (
            entity_id, chain.strip().lower(), address, action_type, token_symbol, amount, amount_usd,
            counterparty_label, tx_hash, block_time
        ))

    def get_entity_history(self, entity_id: int, 
                            token: Optional[str] = None,
                            days: int = 30,
                            chain: Optional[str] = None) -> List[dict]:
        """Get activity log for an entity."""
        sql = """
            SELECT * FROM entity_activity_log 
            WHERE entity_id = %s 
            AND block_time > NOW() - INTERVAL '%s days'
        """
        params = [entity_id, days]
        if token:
            sql += " AND token_symbol = %s"
            params.append(token)
        if chain:
            sql += " AND chain = %s"
            params.append(chain.strip().lower())
        sql += " ORDER BY block_time DESC"
        return db.fetch_all(sql, tuple(params))

    def get_entity_position_with_pnl(self, entity_id: int,
                                      token_symbol: str,
                                      current_price: float) -> dict:
        """
        Calculates unrealized P&L.
        """
        sql = """
            SELECT * FROM entity_positions 
            WHERE entity_id = %s AND token_symbol = %s
        """
        pos = db.fetch_one(sql, (entity_id, token_symbol))
        if not pos:
            return {}
        
        net_holdings = float(pos['total_received']) - float(pos['total_sent'])
        avg_cost = float(pos['avg_buy_price_usd']) if pos['avg_buy_price_usd'] else 0
        current_value = net_holdings * current_price
        unrealized_pnl = current_value - (net_holdings * avg_cost)
        pnl_pct = (unrealized_pnl / (net_holdings * avg_cost) * 100) if (net_holdings * avg_cost) > 0 else 0
        
        return {
            'net_holdings': net_holdings,
            'avg_cost': avg_cost,
            'current_value': current_value,
            'unrealized_pnl_usd': unrealized_pnl,
            'unrealized_pnl_pct': pnl_pct,
            'first_tx_at': pos['first_tx_at'],
            'last_tx_at': pos['last_tx_at']
        }

    def search_entities(self, query: str) -> List[Entity]:
        """Fuzzy search entity names."""
        sql = "SELECT * FROM entities WHERE name ILIKE %s"
        rows = db.fetch_all(sql, (f"%{query}%",))
        return [Entity(**row) for row in rows]

# ── known_labels_supplement.json helpers ──  # NEW: LabelManager
# The supplement file is the file-based half of the KNOWN_LABELS risk
# dictionary loaded by wallet_investigator.py. It lives next to this module
# at the project root. Writes must preserve every existing entry and land
# atomically (temp file + os.replace) so a crash mid-write can never leave a
# truncated dictionary that breaks the investigator's import-time load.

SUPPLEMENT_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)),
    "known_labels_supplement.json",
)


def load_supplement() -> Dict[str, dict]:
    """Load known_labels_supplement.json. Returns {} if the file is absent."""
    if not os.path.exists(SUPPLEMENT_PATH):
        return {}
    with open(SUPPLEMENT_PATH) as f:
        return json.load(f)


def write_supplement(data: Dict[str, dict]) -> None:
    """
    Atomically write the supplement dict back to disk. Writes to a temp file
    in the same directory then os.replace()s it into place, so readers never
    observe a partially written file.
    """
    directory = os.path.dirname(SUPPLEMENT_PATH)
    fd, tmp_path = tempfile.mkstemp(dir=directory, suffix=".json.tmp")
    try:
        # indent=2 with insertion order preserved (no sort_keys) matches the
        # seed file's existing format, so existing entries stay byte-stable and
        # the diff is limited to the entry being added/removed.
        with os.fdopen(fd, "w") as f:
            json.dump(data, f, indent=2)
        os.replace(tmp_path, SUPPLEMENT_PATH)
    except Exception:
        # Clean up the temp file on any failure; never leave debris behind.
        if os.path.exists(tmp_path):
            os.remove(tmp_path)
        raise


# ── Module-level importable functions ──
# These can be called directly by pipeline code without subprocess.

def add_entity(name: str, entity_type: str, confirmed: bool = False,
               confidence: float = 0.5, notes: str = None) -> int:
    """
    Insert a new entity record. Returns the new entity id.
    Raises ValueError if entity_type is not a valid value.
    """
    valid_types = {
        "exchange", "market_maker", "institution", "whale",
        "protocol", "fund", "retail", "unknown"
    }
    if entity_type not in valid_types:
        raise ValueError(f"Invalid entity_type '{entity_type}'. "
                         f"Must be one of: {valid_types}")
    with db.get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """INSERT INTO entities (name, entity_type, is_confirmed,
                   confidence, notes, created_at, updated_at)
                   VALUES (%s, %s, %s, %s, %s, NOW(), NOW())
                   RETURNING id""",
                (name, entity_type, confirmed, confidence, notes)
            )
            entity_id = cur.fetchone()[0]
            conn.commit()
    return entity_id


def assign_address(address: str, entity_id: int, label: str,
                   source: str = "investigator",
                   confidence: float = 0.95,
                   chain: str = "ethereum") -> None:
    """
    Assign an address to an entity. Updates addresses.entity_id and
    inserts a new active label in address_labels.
    Address is always stored lowercase.
    """
    address = address.lower()
    chain = chain.strip().lower()
    with db.get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """INSERT INTO addresses (address, chain, entity_id, best_label,
                   best_label_source, confidence, needs_review, first_seen_at)
                   VALUES (%s, %s, %s, %s, %s, %s, FALSE, NOW())
                   ON CONFLICT (chain, address) DO UPDATE SET
                     entity_id = EXCLUDED.entity_id,
                     best_label = EXCLUDED.best_label,
                     best_label_source = EXCLUDED.best_label_source,
                     confidence = EXCLUDED.confidence,
                     needs_review = FALSE""",
                (address, chain, entity_id, label, source, confidence)
            )
            cur.execute(
                """INSERT INTO address_labels
                   (chain, address, label, source, confidence, is_active, created_at)
                   VALUES (%s, %s, %s, %s, %s, TRUE, NOW())""",
                (chain, address, label, source, confidence)
            )
            conn.commit()


def resolve_address(address: str, entity_id: int,
                    confirmed: bool = True,
                    chain: str = "ethereum") -> None:
    """
    Mark a needs_review address as resolved after investigation.
    Sets needs_review=False and links to the confirmed entity.
    """
    address = address.lower()
    chain = chain.strip().lower()
    with db.get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """UPDATE addresses SET
                     entity_id = %s,
                     needs_review = FALSE,
                     last_active_at = NOW()
                   WHERE address = %s AND chain = %s""",
                (entity_id, address, chain)
            )
            conn.commit()


# NEW: Layer1Bridge — Investigation write-back
def write_investigation_to_db(
    report: dict,
    entity_name: str,
    entity_type: str,
    confirmed: bool = False,
    confidence: float = 0.85,
    signal_event_id: int = None,
    chain: Optional[str] = None,
) -> dict:
    """
    Persist a WalletInvestigator.investigate() result to the Layer 2 database.

    Steps:
      1. Extract address, label, and risk flags from report.
      2. Upsert entity — reuse existing if name already present.
      3. Upsert addresses row and link to entity.
      4. Deactivate previous investigator labels, then insert a new active
         label with category derived from risk flags and identity.
      5. Optionally wire a signal_event_id to the entity (to_entity_id).

    Parameters
    ----------
    report           : dict returned by WalletInvestigator.investigate()
    entity_name      : human-readable name for the entity record
    entity_type      : one of the valid entity_type values (see add_entity)
    confirmed        : whether the entity is confirmed (default False)
    confidence       : label confidence score 0–1 (default 0.85)
    signal_event_id  : optional signal_events.id to link to this entity

    Returns
    -------
    dict with entity_id, address, label, category, flags_count.
    Returns {} on failure (fail-safe — never raises).
    """
    try:
        address  = report["address"].lower()
        chain    = str(chain or report.get("chain") or "ethereum").strip().lower()
        identity = report.get("identity", {})
        flags    = [f["rule"] for f in report.get("risk_flags", [])]

        # Derive label: entity_name param → known label → ENS → short address.
        label = (
            entity_name
            or identity.get("label")
            or identity.get("ens")
            or address[:10] + "..."
        )

        # Derive category from risk flags (most severe first),
        # then fall back to the identity category from KNOWN_LABELS.
        # Severity order: sanctioned → mixer → high_risk → identity → unknown
        category = (
            "sanctioned"  if "SANCTIONS_HIT" in flags
            else "mixer"  if any(
                r in flags for r in ("MIXER_INTERACTION", "MIXER_INTERACTION_INTERNAL")
            )
            else "high_risk" if "PASSTHROUGH_PATTERN" in flags
            else identity.get("category") or "unknown"
        )

        # Step 1: upsert entity — check by name to avoid duplicates.
        existing = db.fetch_one(
            "SELECT id FROM entities WHERE name = %s", (entity_name,)
        )
        if existing:
            entity_id = existing["id"]
            db.execute(
                "UPDATE entities SET updated_at = NOW() WHERE id = %s",
                (entity_id,)
            )
        else:
            entity_id = add_entity(
                name=entity_name,
                entity_type=entity_type,
                confirmed=confirmed,
                confidence=confidence,
                notes=f"Auto-created from investigation of {chain}:{address}",
            )

        # Steps 2–5: address upsert, label rotation, and optional signal link
        # in a single transaction for atomicity.
        with db.get_connection() as conn:
            with conn.cursor() as cur:
                # Upsert addresses row — link to entity and set best_label.
                cur.execute(
                    """INSERT INTO addresses
                       (address, chain, entity_id, best_label, best_label_source,
                        confidence, needs_review, first_seen_at)
                       VALUES (%s, %s, %s, %s, 'investigator', %s, FALSE, NOW())
                       ON CONFLICT (chain, address) DO UPDATE SET
                         entity_id          = EXCLUDED.entity_id,
                         best_label         = EXCLUDED.best_label,
                         best_label_source  = 'investigator',
                         confidence         = EXCLUDED.confidence,
                         needs_review       = FALSE,
                         last_active_at     = NOW()""",
                    (address, chain, entity_id, label, confidence)
                )
                # Deactivate previous investigator labels (is_active → FALSE)
                # — old rows are retained for audit, never deleted.
                cur.execute(
                    """UPDATE address_labels SET is_active = FALSE
                       WHERE chain = %s AND address = %s
                         AND source = 'investigator'
                         AND is_active = TRUE""",
                    (chain, address)
                )
                # Insert new active label with derived category.
                cur.execute(
                    """INSERT INTO address_labels
                       (chain, address, label, source, category, confidence,
                        is_active, created_at)
                       VALUES (%s, %s, %s, 'investigator', %s, %s, TRUE, NOW())""",
                    (chain, address, label, category, confidence)
                )
                # Optionally wire the signal event to this entity.
                if signal_event_id is not None:
                    cur.execute(
                        """UPDATE signal_events
                           SET to_entity_id = %s
                           WHERE id = %s AND to_entity_id IS NULL""",
                        (entity_id, signal_event_id)
                    )
                conn.commit()

        logger.info(
            f"write_investigation_to_db: entity_id={entity_id} "
            f"address={chain}:{address} label='{label}' "
            f"category='{category}' flags={len(flags)}"
        )
        return {
            "entity_id":   entity_id,
            "address":     address,
            "chain":       chain,
            "label":       label,
            "category":    category,
            "flags_count": len(flags),
        }

    except Exception as e:
        logger.warning(
            f"write_investigation_to_db failed for "
            f"{report.get('address', '?')}: {e}"
        )
        return {}


# ── CLI Implementation ──

@click.group()
def cli():
    """Entity and Address Management CLI."""
    pass

@cli.group()
def entity():
    """Entity operations."""
    pass

@entity.command(name="add")
@click.option("--name", required=True)
@click.option("--type", default="unknown")
@click.option("--confirmed", is_flag=True)
@click.option("--confidence", default=0.5, type=float)
@click.option("--twitter", help="Twitter handle")
def entity_add(name, type, confirmed, confidence, twitter):
    """Add a new entity."""
    sql = """
        INSERT INTO entities (name, entity_type, is_confirmed, confidence, twitter_handle)
        VALUES (%s, %s, %s, %s, %s) RETURNING id
    """
    res = db.fetch_one(sql, (name, type, confirmed, confidence, twitter))
    click.echo(f"Created entity '{name}' with ID: {res['id']}")

@entity.command(name="get")
@click.argument("query")
def entity_get(query):
    """Fuzzy search entities by name."""
    em = EntityManager()
    entities = em.search_entities(query)
    if not entities:
        click.echo("No entities found.")
        return
    
    table = []
    for e in entities:
        table.append([e.id, e.name, e.entity_type, e.is_confirmed, e.confidence])
    click.echo(tabulate(table, headers=["ID", "Name", "Type", "Confirmed", "Conf"]))

@entity.command(name="merge")
@click.option("--from-id", required=True, type=int)
@click.option("--into-id", required=True, type=int)
def entity_merge(from_id, into_id):
    """Merge duplicate entities."""
    with db.get_connection() as conn:
        with conn.cursor() as cur:
            # Reassign addresses
            cur.execute("UPDATE addresses SET entity_id = %s WHERE entity_id = %s", (into_id, from_id))
            # Reassign activity log
            cur.execute("UPDATE entity_activity_log SET entity_id = %s WHERE entity_id = %s", (into_id, from_id))
            # Reassign signals
            cur.execute("UPDATE signal_events SET from_entity_id = %s WHERE from_entity_id = %s", (into_id, from_id))
            cur.execute("UPDATE signal_events SET to_entity_id = %s WHERE to_entity_id = %s", (into_id, from_id))
            # Soft delete: mark source entity inactive rather than deleting
            cur.execute(
                """UPDATE entities SET
                     is_confirmed = FALSE,
                     notes = COALESCE(notes || ' | ', '') || %s,
                     updated_at = NOW()
                   WHERE id = %s""",
                (f"MERGED INTO entity {into_id} — soft deleted, do not use", from_id)
            )
        conn.commit()
    click.echo(f"Merged entity {from_id} into {into_id}")

@cli.group()
def address():
    """Address operations."""
    pass

@address.command(name="add")
@click.option("--address", required=True)
@click.option("--entity-id", type=int)
@click.option("--label")
@click.option("--source", default="investigator")
@click.option("--confidence", default=0.95, type=float)
@click.option("--chain", default="ethereum", help="Chain (default: ethereum)")
def address_add(address, entity_id, label, source, confidence, chain):
    """Add/Register an address."""
    address = address.lower()
    chain = chain.strip().lower()
    sql = """
        INSERT INTO addresses (address, chain, entity_id, best_label, best_label_source, confidence, needs_review)
        VALUES (%s, %s, %s, %s, %s, %s, FALSE)
        ON CONFLICT (chain, address) DO UPDATE SET
            entity_id = EXCLUDED.entity_id,
            best_label = EXCLUDED.best_label,
            best_label_source = EXCLUDED.best_label_source,
            confidence = EXCLUDED.confidence,
            needs_review = FALSE
    """
    db.execute(sql, (address, chain, entity_id, label, source, confidence))
    click.echo(f"Registered address {chain}:{address}")

@address.command(name="review")
@click.option("--chain", default=None, help="Optionally filter by chain")
def address_review(chain):
    """Show addresses needing review."""
    if chain:
        rows = db.fetch_all(
            "SELECT chain, address, best_label, best_label_source FROM addresses "
            "WHERE needs_review = TRUE AND chain = %s",
            (chain.strip().lower(),),
        )
    else:
        rows = db.fetch_all(
            "SELECT chain, address, best_label, best_label_source FROM addresses "
            "WHERE needs_review = TRUE"
        )
    if not rows:
        click.echo("No addresses need review.")
        return
    click.echo(tabulate(rows, headers="keys"))

@address.command("assign")
@click.option("--address", required=True, help="Wallet address")
@click.option("--entity-id", required=True, type=int, help="Entity ID")
@click.option("--label", required=True, help="Label for this address")
@click.option("--chain", default="ethereum", help="Chain (default: ethereum)")
@click.option("--source", default="investigator",
              help="Label source (default: investigator)")
@click.option("--confidence", default=0.95, type=float,
              help="Confidence score 0-1 (default: 0.95)")
def address_assign(address, entity_id, label, chain, source, confidence):
    """Assign an address to an existing entity."""
    assign_address(address, entity_id, label, source, confidence, chain)
    click.echo(f"[OK] {chain}:{address.lower()} assigned to entity {entity_id}")

@address.command("resolve")
@click.option("--address", required=True, help="Wallet address")
@click.option("--entity-id", required=True, type=int, help="Entity ID")
@click.option("--chain", default="ethereum", help="Chain (default: ethereum)")
@click.option("--confirmed", is_flag=True, default=True,
              help="Mark as confirmed (default: True)")
def address_resolve(address, entity_id, chain, confirmed):
    """Mark a needs_review address as resolved after investigation."""
    resolve_address(address, entity_id, confirmed, chain)
    click.echo(f"[OK] {chain}:{address.lower()} resolved → entity {entity_id}")

@address.command("ingest-investigation")  # NEW: Layer1Bridge
@click.option("--address", required=True, help="Target wallet address to investigate")
@click.option("--entity-name", required=True, help="Entity name for the DB record")
@click.option("--entity-type", default="unknown",
              help="Entity type: exchange, whale, institution, etc. (default: unknown)")
@click.option("--confirmed", is_flag=True, default=False,
              help="Mark entity as confirmed (default: False)")
@click.option("--confidence", default=0.85, type=float,
              help="Confidence score 0-1 (default: 0.85)")
@click.option("--chain", default="ethereum",
              help="Chain to investigate (default: ethereum)")
def address_ingest_investigation(  # NEW: Layer1Bridge
    address, entity_name, entity_type, confirmed, confidence, chain
):
    """Run a Layer 1 investigation and write results to the database."""
    try:
        from core.layer1_bridge import get_wallet_investigator
        WalletInvestigator = get_wallet_investigator()
        inv = WalletInvestigator(chain=chain)
        click.echo(f"[+] Investigating {address} on {chain.upper()}...")
        report = inv.investigate(address)
        result = write_investigation_to_db(
            report=report,
            entity_name=entity_name,
            entity_type=entity_type,
            confirmed=confirmed,
            confidence=confidence,
            chain=chain,
        )
        if result:
            click.echo(f"[OK] Entity ID      : {result['entity_id']}")
            click.echo(f"[OK] Address        : {result['address']}")
            click.echo(f"[OK] Label          : {result['label']}")
            click.echo(f"[OK] Category       : {result['category']}")
            click.echo(f"[OK] Risk flags     : {result['flags_count']}")
        else:
            click.echo("[!!] write_investigation_to_db returned empty — check logs.")
    except Exception as e:
        click.echo(f"[!!] ingest-investigation failed: {e}")
        raise SystemExit(1)

@cli.group()
def queue():
    """Review queue operations."""
    pass

@queue.command(name="show")
@click.option("--limit", default=20)
@click.option("--chain", default=None, help="Optionally filter by chain")
def queue_show(limit, chain):
    """Show all addresses pending review."""
    sql = (
        "SELECT chain, address, best_label, best_label_source, created_at "
        "FROM addresses WHERE needs_review = TRUE"
    )
    params = []
    if chain:
        sql += " AND chain = %s"
        params.append(chain.strip().lower())
    sql += " LIMIT %s"
    params.append(limit)
    rows = db.fetch_all(sql, tuple(params))
    click.echo(tabulate(rows, headers="keys"))

@cli.group()
def position():
    """Position and P&L operations."""
    pass

@position.command("pnl")
@click.option("--entity-id", required=True, type=int, help="Entity ID")
@click.option("--token", required=True, help="Token symbol e.g. ETH")
def position_pnl(entity_id, token):
    """Show current P&L position for an entity and token."""
    em = EntityManager()
    # current_price=0 gives net_holdings/avg_cost without live market value
    result = em.get_entity_position_with_pnl(entity_id, token, current_price=0)
    if not result:
        click.echo(f"No position found for entity {entity_id} token {token}")
        return
    click.echo(f"Entity      : {entity_id}")
    click.echo(f"Token       : {token}")
    click.echo(f"Net Holdings: {result.get('net_holdings', 0):.4f}")
    click.echo(f"Avg Cost    : ${result.get('avg_cost', 0):,.2f}")
    click.echo(f"Unreal P&L  : ${result.get('unrealized_pnl_usd', 0):,.2f} "
               f"({result.get('unrealized_pnl_pct', 0):.1f}%)")
    click.echo(f"First TX    : {result.get('first_tx_at', 'N/A')}")
    click.echo(f"Last TX     : {result.get('last_tx_at', 'N/A')}")

@cli.group()  # NEW: LabelManager
def label():
    """Label operations — write to both the DB and known_labels_supplement.json."""
    pass


@label.command(name="add")  # NEW: LabelManager
@click.option("--address", required=True, help="Wallet address (stored lowercase)")
@click.option("--label", "label_text", required=True, help="Human-readable label")
@click.option("--category", default="unknown",
              help="Label category, e.g. exchange | mixer | high_risk (default: unknown)")
@click.option("--source", default="investigator",
              help="best_label_source (default: investigator)")
@click.option("--confidence", default=0.95, type=float,
              help="Confidence score 0-1 (default: 0.95)")
@click.option("--chain", default="ethereum", help="Chain (default: ethereum)")
@click.option("--is-cex", is_flag=True, default=False,
              help="Mark as exchange-owned infrastructure (is_cex_wallet = TRUE)")
def label_add(address, label_text, category, source, confidence, chain, is_cex):
    """Add/update a label in BOTH the addresses table and the supplement JSON."""
    address = address.lower()
    chain = chain.strip().lower()
    # Exchange infrastructure gets a hot_wallet type; everything else stays
    # 'unknown' unless a later enrichment pass refines it.
    address_type = "hot_wallet" if is_cex else "unknown"

    # 1) PostgreSQL addresses table — the safe ON CONFLICT DO UPDATE pattern
    #    from database_reference_guide.md §3. last_active_at is bumped on
    #    update so an existing row reflects this touch.
    db.execute(
        """INSERT INTO addresses (
               address, chain, best_label, best_label_source,
               address_type, confidence, is_cex_wallet, needs_review,
               first_seen_at, last_active_at
           )
           VALUES (%s, %s, %s, %s, %s, %s, %s, FALSE, NOW(), NOW())
           ON CONFLICT (chain, address) DO UPDATE SET
               best_label        = EXCLUDED.best_label,
               best_label_source = EXCLUDED.best_label_source,
               address_type      = EXCLUDED.address_type,
               confidence        = EXCLUDED.confidence,
               is_cex_wallet     = EXCLUDED.is_cex_wallet,
               needs_review      = FALSE,
               last_active_at    = NOW()""",
        (address, chain, label_text, source, address_type, confidence, is_cex),
    )

    # 2) known_labels_supplement.json — add/update entry, preserve the rest,
    #    write back atomically.
    supplement = load_supplement()
    supplement_key = address if chain == "ethereum" else f"{chain}:{address}"
    supplement[supplement_key] = {"label": label_text, "category": category}
    write_supplement(supplement)

    click.echo(f"[DB]   {chain}:{address[:6]}... → {label_text} ({source}, {confidence})")
    click.echo(f"[JSON] known_labels_supplement.json → {len(supplement)} entries")


@label.command(name="list")  # NEW: LabelManager
def label_list():
    """Show the 20 most recent investigator-sourced addresses."""
    rows = db.fetch_all(
        """SELECT chain, address, best_label, confidence, created_at
           FROM addresses
           WHERE best_label_source = 'investigator'
           ORDER BY created_at DESC
           LIMIT 20"""
    )
    if not rows:
        click.echo("No investigator-sourced addresses found.")
        return
    click.echo(tabulate(rows, headers="keys"))


@label.command(name="remove")  # NEW: LabelManager
@click.option("--address", required=True, help="Wallet address (stored lowercase)")
@click.option("--chain", default="ethereum", help="Chain (default: ethereum)")
def label_remove(address, chain):
    """
    Remove a label from known_labels_supplement.json ONLY.

    The DB row is never deleted — it is flagged needs_review = TRUE so the
    address resurfaces in the review queue rather than silently vanishing.
    """
    address = address.lower()
    chain = chain.strip().lower()

    supplement = load_supplement()
    supplement_key = address if chain == "ethereum" else f"{chain}:{address}"
    if supplement_key in supplement:
        del supplement[supplement_key]
        write_supplement(supplement)
        click.echo(f"[JSON] removed {address[:6]}... → {len(supplement)} entries")
    else:
        click.echo(f"[JSON] {address[:6]}... not in supplement — nothing removed")

    # Never DELETE from addresses — just re-queue it for review.
    updated = db.execute(
        "UPDATE addresses SET needs_review = TRUE WHERE address = %s AND chain = %s",
        (address, chain),
    )
    if updated:
        click.echo(f"[DB]   {address[:6]}... → needs_review = TRUE")
    else:
        click.echo(f"[DB]   {address[:6]}... not in addresses table")


if __name__ == "__main__":
    cli()
