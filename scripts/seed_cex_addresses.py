#!/usr/bin/env python3
"""
One-time seed script: pulls CEX wallet addresses from Dune's cex.addresses
Spellbook table and inserts them into the local addresses table linked to the
correct entity IDs.

Solves the root cause of from_entity = None in SignalEngine.score(): the
addresses table had no rows joined to exchange entities, so the -20
unknown_entity penalty fired on every Dune withdrawal row and no signal
ever exceeded the publish threshold.

Usage (run from project root):
    python scripts/seed_cex_addresses.py
"""

import os
import sys
import time
import logging
import re
import traceback
from collections import defaultdict

# ── Project root on sys.path before any local imports ──────────────────────
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

# Load .env from project root before core.config fires its validate() at import
from dotenv import load_dotenv
load_dotenv(os.path.join(PROJECT_ROOT, '.env'))

from dune_client.client import DuneClient

from core.config import config
from core.database import db

# ── Logging ─────────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s | %(levelname)-8s | %(message)s',
)
logger = logging.getLogger("seed_cex_addresses")

# ── Constants ────────────────────────────────────────────────────────────────
_ADDRESS_RE = re.compile(r'^0x[a-fA-F0-9]{40}$')
MAX_RETRIES = 3

SQL_WITH_ACTIVE = """
SELECT address, cex_name, distinct_name
FROM cex.addresses
WHERE blockchain = 'ethereum'
AND is_active = TRUE
"""

SQL_WITHOUT_ACTIVE = """
SELECT address, cex_name, distinct_name
FROM cex.addresses
WHERE blockchain = 'ethereum'
"""

# ── Helpers ──────────────────────────────────────────────────────────────────

def is_valid_address(addr: str) -> bool:
    return bool(_ADDRESS_RE.match(addr))


def normalize_address(raw) -> str | None:
    """Convert Dune address (varbinary bytes or hex string) to lowercase 0x string."""
    if not raw:
        return None
    if isinstance(raw, (bytes, bytearray)):
        addr = '0x' + raw.hex()
    elif isinstance(raw, str):
        addr = raw if raw.startswith('0x') else '0x' + raw
    else:
        addr = str(raw)
    addr = addr.lower()
    return addr if is_valid_address(addr) else None


# ── STEP 1: Dune fetch with exponential backoff ──────────────────────────────

def fetch_cex_addresses_from_dune(client: DuneClient) -> list:
    """
    Execute cex.addresses Spellbook query via run_sql().
    Tries with is_active filter first; falls back without it if the column
    doesn't exist on this Spellbook version.
    Uses 3-retry exponential backoff (2 / 4 / 8s) matching dune_connector.py.
    """
    sql_variants = [
        ('with is_active filter',    SQL_WITH_ACTIVE),
        ('without is_active filter', SQL_WITHOUT_ACTIVE),
    ]

    for variant_label, sql in sql_variants:
        last_exception = None
        is_active_error = False

        for attempt in range(MAX_RETRIES):
            try:
                logger.info(
                    f"Dune query ({variant_label}), attempt {attempt + 1}/{MAX_RETRIES}..."
                )
                results = client.run_sql(sql)

                # run_sql() returns a ResultsResponse even on FAILED execution;
                # get_rows() silently returns [] in that case. Check state explicitly.
                state_str = str(results.state).upper()
                if 'FAIL' in state_str or 'ERROR' in state_str:
                    raise RuntimeError(f"Query execution failed — state: {results.state}")

                rows = results.get_rows()
                logger.info(f"Dune returned {len(rows)} rows ({variant_label})")
                return rows

            except Exception as exc:
                last_exception = exc
                err_lower = str(exc).lower()

                # Detect is_active column-not-found errors from DuneSQL/Trino
                if 'is_active' in err_lower and any(
                    token in err_lower for token in
                    ('column', 'cannot be resolved', 'not found', 'unknown', 'invalid')
                ):
                    logger.warning(
                        f"is_active column not present in this Spellbook version "
                        f"({exc}) — will retry without filter"
                    )
                    is_active_error = True
                    break  # skip remaining retries; try next SQL variant

                if attempt < MAX_RETRIES - 1:
                    wait = 2 ** (attempt + 1)  # 2, 4, 8 seconds
                    logger.warning(
                        f"Attempt {attempt + 1} failed: {exc}. Retrying in {wait}s..."
                    )
                    time.sleep(wait)
                else:
                    logger.error(f"All {MAX_RETRIES} attempts failed for '{variant_label}'")

        if is_active_error:
            continue  # try next SQL variant
        if last_exception:
            raise RuntimeError(
                f"Dune API failed after {MAX_RETRIES} attempts: {last_exception}"
            )

    raise RuntimeError("All SQL variants exhausted without a successful result.")


# ── STEP 2: Entity lookup ────────────────────────────────────────────────────

def build_entity_lookup() -> list[tuple[str, int]]:
    """
    Load confirmed exchange entities from DB and build a list of
    (key_string, entity_id) pairs, sorted by key length descending so that
    more specific names (e.g. 'coinbase prime') are matched before shorter
    prefixes (e.g. 'coinbase').

    Includes manual aliases for common Dune naming variations.
    """
    rows = db.fetch_all("""
        SELECT id, name
        FROM entities
        WHERE entity_type = 'exchange' AND is_confirmed = TRUE
    """)

    if not rows:
        raise RuntimeError(
            "No confirmed exchange entities found in DB. "
            "Run the entity seed step first."
        )

    # Base mapping from DB names
    name_to_id: dict[str, int] = {
        row['name'].lower(): row['id'] for row in rows
    }

    logger.info(
        f"Loaded {len(rows)} exchange entities: "
        + ', '.join(r['name'] for r in rows)
    )

    # Explicit aliases — Dune data uses several naming conventions
    aliases: dict[str, str] = {
        'okex':    'okx',       # OKX was formerly OKEx
        'ok ex':   'okx',
        'huobi':   'huobi',     # future-proofing; no-op if not in DB
        'htx':     'huobi',
    }

    for alias, canonical in aliases.items():
        if canonical in name_to_id and alias not in name_to_id:
            name_to_id[alias] = name_to_id[canonical]

    # Sort by key length descending — 'coinbase prime' (13) before 'coinbase' (8)
    lookup_items = sorted(name_to_id.items(), key=lambda x: len(x[0]), reverse=True)

    logger.info(f"Lookup table: {len(lookup_items)} keys → {len(set(v for _, v in lookup_items))} entities")
    return lookup_items


# ── STEP 3: Match rows ───────────────────────────────────────────────────────

def match_rows(
    dune_rows: list,
    lookup_items: list[tuple[str, int]],
) -> tuple[list, int, int]:
    """
    Returns (matched_list, skipped_no_entity, skipped_invalid_address).
    matched_list elements: (address, entity_id, cex_name, best_label)
    """
    matched = []
    skipped_no_entity = 0
    skipped_invalid_address = 0
    seen_addresses: set[str] = set()  # de-duplicate within this batch

    for row in dune_rows:
        address = normalize_address(row.get('address'))
        if not address:
            skipped_invalid_address += 1
            continue

        if address in seen_addresses:
            continue
        seen_addresses.add(address)

        cex_name     = (row.get('cex_name') or '').strip()
        distinct_name = (row.get('distinct_name') or '').strip()
        cex_name_lower = cex_name.lower()

        # Substring match — longer keys checked first to prevent 'coinbase'
        # from capturing 'coinbase prime' wallets
        entity_id = next(
            (eid for key, eid in lookup_items if key in cex_name_lower),
            None,
        )

        if entity_id is None:
            skipped_no_entity += 1
            continue

        best_label = distinct_name if distinct_name else (cex_name + ' wallet')
        matched.append((address, entity_id, cex_name, best_label))

    return matched, skipped_no_entity, skipped_invalid_address


# ── STEP 4: DB upsert ────────────────────────────────────────────────────────

def upsert_addresses(matched: list) -> int:
    """
    Bulk-upsert matched (address, entity_id, cex_name, best_label) tuples.
    Single transaction — rolls back on any error.
    Returns count of rows successfully inserted/updated.
    """
    inserted = 0
    with db.get_connection() as conn:
        try:
            with conn.cursor() as cur:
                for address, entity_id, _cex_name, best_label in matched:
                    cur.execute(
                        """
                        INSERT INTO addresses (
                            address, entity_id, chain, best_label, best_label_source,
                            address_type, confidence, is_cex_wallet, needs_review,
                            first_seen_at, last_active_at
                        )
                        VALUES (
                            %s, %s, 'ethereum', %s, 'dune',
                            'hot_wallet', 0.90, TRUE, FALSE,
                            NOW(), NOW()
                        )
                        ON CONFLICT (chain, address) DO UPDATE SET
                            entity_id        = EXCLUDED.entity_id,
                            is_cex_wallet    = TRUE,
                            best_label       = EXCLUDED.best_label,
                            best_label_source = 'dune',
                            needs_review     = FALSE
                        """,
                        (address, entity_id, best_label),
                    )
                    inserted += 1
            conn.commit()
        except Exception:
            conn.rollback()
            raise

    return inserted


# ── STEP 5 + 6: Summary and verification ─────────────────────────────────────

EXCHANGE_ORDER = [
    'Binance', 'Coinbase', 'Coinbase Prime', 'OKX',
    'Bybit', 'Kraken', 'Bitfinex', 'KuCoin', 'Gemini',
]


def print_summary(
    total_from_dune: int,
    matched: list,
    skipped_no_entity: int,
    skipped_invalid_address: int,
    inserted: int,
    entity_id_to_name: dict[int, str],
) -> None:
    counts_by_name: dict[str, int] = defaultdict(int)
    for _addr, entity_id, _cex, _label in matched:
        name = entity_id_to_name.get(entity_id, f'entity_{entity_id}')
        counts_by_name[name] += 1

    print()
    print("=" * 60)
    print("SUMMARY")
    print("=" * 60)
    print(f"  Total addresses from Dune:  {total_from_dune}")
    print(f"  Matched to entities:        {len(matched)}")
    print(f"  Skipped (no entity match):  {skipped_no_entity}")
    print(f"  Skipped (invalid address):  {skipped_invalid_address}")
    print(f"  Inserted/updated in DB:     {inserted}")
    print()
    print("  Breakdown by exchange:")
    for name in EXCHANGE_ORDER:
        count = counts_by_name.get(name, 0)
        print(f"    {name:<16}: {count:>5} addresses")
    # Extras not in the standard list
    for name, count in sorted(counts_by_name.items()):
        if name not in EXCHANGE_ORDER:
            print(f"    {name:<16}: {count:>5} addresses")


def print_verification() -> None:
    print()
    print("=" * 60)
    print("VERIFICATION — Exchange entity wallet counts")
    print("=" * 60)
    ver_rows = db.fetch_all("""
        SELECT e.name, COUNT(a.address) AS wallet_count
        FROM entities e
        LEFT JOIN addresses a ON a.entity_id = e.id
        WHERE e.entity_type = 'exchange'
        GROUP BY e.name
        ORDER BY wallet_count DESC
    """)
    print(f"  {'Exchange':<22}  {'Wallet Count':>12}")
    print(f"  {'-'*22}  {'-'*12}")
    for r in ver_rows:
        print(f"  {r['name']:<22}  {r['wallet_count']:>12}")
    print()


# ── Main ─────────────────────────────────────────────────────────────────────

def main() -> None:
    print("=" * 60)
    print("CEX Address Seeder")
    print("Dune cex.addresses (Spellbook) → PostgreSQL addresses table")
    print("=" * 60)

    # STEP 1
    print("\n[STEP 1] Querying Dune cex.addresses Spellbook table...")
    client = DuneClient(api_key=config.dune_api_key)
    try:
        dune_rows = fetch_cex_addresses_from_dune(client)
    except Exception as exc:
        print(f"\n[!!] STEP 1 FAILED — Dune fetch error:\n")
        traceback.print_exc()
        sys.exit(1)

    total_from_dune = len(dune_rows)
    print(f"  Total rows returned: {total_from_dune}")

    if total_from_dune == 0:
        print("[!!] Dune returned 0 rows. Cannot proceed — check query or API credits.")
        sys.exit(1)

    # STEP 2
    print("\n[STEP 2] Loading entity → ID mapping from database...")
    try:
        lookup_items = build_entity_lookup()
    except Exception as exc:
        print(f"\n[!!] STEP 2 FAILED — Entity lookup error:\n")
        traceback.print_exc()
        sys.exit(1)

    # Build reverse map for summary output
    entity_id_to_name: dict[int, str] = {}
    ent_rows = db.fetch_all(
        "SELECT id, name FROM entities WHERE entity_type = 'exchange' AND is_confirmed = TRUE"
    )
    for r in ent_rows:
        entity_id_to_name[r['id']] = r['name']

    print(f"  Exchange entities loaded: {len(entity_id_to_name)}")

    # STEP 3
    print("\n[STEP 3] Matching Dune rows to entity IDs...")
    matched, skipped_no_entity, skipped_invalid_address = match_rows(
        dune_rows, lookup_items
    )
    print(f"  Matched:                 {len(matched)}")
    print(f"  Skipped (no entity):     {skipped_no_entity}")
    print(f"  Skipped (bad address):   {skipped_invalid_address}")

    if not matched:
        print(
            "\n[!!] Zero rows matched. Possible causes:\n"
            "  1. cex_name values in Dune don't contain any of the lookup keys.\n"
            "  2. All addresses failed validation.\n"
            "  Run with DEBUG logging to inspect raw cex_name values."
        )
        # Print a sample of cex_names seen for diagnosis
        seen_names = set()
        for row in dune_rows[:50]:
            cex = (row.get('cex_name') or '').strip()
            if cex:
                seen_names.add(cex)
        if seen_names:
            print(f"\n  Sample cex_name values from Dune ({len(seen_names)} unique):")
            for n in sorted(seen_names)[:20]:
                print(f"    '{n}'")
        sys.exit(1)

    # STEP 4
    print("\n[STEP 4] Upserting into addresses table (single transaction)...")
    try:
        inserted = upsert_addresses(matched)
    except Exception as exc:
        print(f"\n[!!] STEP 4 FAILED — DB upsert error (transaction rolled back):\n")
        traceback.print_exc()
        sys.exit(1)

    print(f"  Inserted/updated: {inserted}")

    # STEP 5
    print_summary(
        total_from_dune, matched, skipped_no_entity, skipped_invalid_address,
        inserted, entity_id_to_name,
    )

    # STEP 6
    print_verification()


if __name__ == "__main__":
    main()
