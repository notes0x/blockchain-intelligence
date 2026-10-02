#!/usr/bin/env python3
"""
One-time seed script: pulls high-risk addresses (mixers, scams, exploiters,
sanctioned entities) from Dune's labels.owner_addresses table and writes them
into:

  1. The local PostgreSQL addresses + address_labels tables
  2. known_labels_supplement.json in the project root, which
     wallet_investigator.py merges into KNOWN_LABELS at startup

Usage (run from project root):
    python scripts/seed_risk_labels.py
"""

import os
import sys
import time
import json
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
logger = logging.getLogger("seed_risk_labels")

# ── Constants ────────────────────────────────────────────────────────────────
_ADDRESS_RE = re.compile(r'^0x[a-fA-F0-9]{40}$')
MAX_RETRIES = 3

SUPPLEMENT_PATH = os.path.join(PROJECT_ROOT, 'known_labels_supplement.json')

CATEGORY_ORDER = ['mixer', 'scam', 'high_risk', 'sanctioned', 'researcher']

SQL = """
SELECT
    '0x' || lower(to_hex(address)) AS address,
    name,
    CASE
        WHEN lower(name) LIKE '%tornado%' THEN 'mixer'
        WHEN lower(name) LIKE '%phishing%'
          OR lower(name) LIKE '%fake%'
          OR lower(name) LIKE '%scam%' THEN 'scam'
        WHEN lower(name) LIKE '%exploit%'
          OR lower(name) LIKE '%hack%'
          OR lower(name) LIKE '%heist%'
          OR lower(name) LIKE '%drainer%' THEN 'high_risk'
        WHEN lower(name) LIKE '%sanctions%'
          OR lower(name) LIKE '%sanctioned%'
          OR lower(name) LIKE '%ofac%' THEN 'sanctioned'
    END AS category
FROM labels.owner_addresses
left join labels.owner_details using (owner_key)
WHERE blockchain = 'ethereum'
  AND (
      lower(name) LIKE '%tornado%'
   OR lower(name) LIKE '%phishing%'
   OR lower(name) LIKE '%sanctions%'
   OR lower(name) LIKE '%sanctioned%'
   OR lower(name) LIKE '%ofac%'
   OR lower(name) LIKE '%exploit%'
   OR lower(name) LIKE '%hack%'
   OR lower(name) LIKE '%heist%'
   OR lower(name) LIKE '%scam%'
   OR lower(name) LIKE '%fake%'
   OR lower(name) LIKE '%drainer%'
  )
ORDER BY category, name
"""

# ── Helpers ──────────────────────────────────────────────────────────────────

def is_valid_address(addr: str) -> bool:
    return bool(_ADDRESS_RE.match(addr))


# ── STEP 1: Dune fetch with exponential backoff ──────────────────────────────

def fetch_risk_labels_from_dune(client: DuneClient) -> list:
    """
    Execute the labels.owner_addresses risk query via run_sql().
    Uses 3-retry exponential backoff (2 / 4 / 8s) matching dune_connector.py.
    """
    last_exception = None

    for attempt in range(MAX_RETRIES):
        try:
            logger.info(f"Dune query (risk labels), attempt {attempt + 1}/{MAX_RETRIES}...")
            results = client.run_sql(SQL)

            # run_sql() returns a ResultsResponse even on FAILED execution;
            # get_rows() silently returns [] in that case. Check state explicitly.
            state_str = str(results.state).upper()
            if 'FAIL' in state_str or 'ERROR' in state_str:
                raise RuntimeError(f"Query execution failed — state: {results.state}")

            rows = results.get_rows()
            logger.info(f"Dune returned {len(rows)} rows")
            return rows

        except Exception as exc:
            last_exception = exc
            if attempt < MAX_RETRIES - 1:
                wait = 2 ** (attempt + 1)  # 2, 4, 8 seconds
                logger.warning(
                    f"Attempt {attempt + 1} failed: {exc}. Retrying in {wait}s..."
                )
                time.sleep(wait)
            else:
                logger.error(f"All {MAX_RETRIES} attempts failed")

    raise RuntimeError(
        f"Dune API failed after {MAX_RETRIES} attempts: {last_exception}"
    )


# ── STEP 2: Validate and extract rows ────────────────────────────────────────

def extract_valid_rows(dune_rows: list) -> tuple[list, int]:
    """
    Returns (valid_list, skipped_invalid).
    valid_list elements: dicts with keys address, name, risk_category.
    De-duplicates by address within this batch (first row wins — rows are
    already ordered by category, name from the SQL).
    """
    valid = []
    skipped = 0
    seen_addresses: set[str] = set()

    for row in dune_rows:
        address = row.get('address')
        name = (row.get('name') or '').strip()
        # SQL aliases the CASE as `category`; tolerate `risk_category` too
        category = row.get('category') or row.get('risk_category')

        if (
            not address
            or not isinstance(address, str)
            or not address.startswith('0x')
            or len(address) != 42
            or category is None
        ):
            skipped += 1
            continue

        address = address.lower()
        if not is_valid_address(address):
            skipped += 1
            continue

        if address in seen_addresses:
            continue
        seen_addresses.add(address)

        # Whitehat override — rescuers are researchers, not criminals
        if 'whitehat' in name.lower():
            category = 'researcher'

        valid.append({
            'address': address,
            'name': name[:255],  # best_label / label columns are varchar(255)
            'risk_category': category,
        })

    return valid, skipped


# ── STEP 3: DB upsert ────────────────────────────────────────────────────────

INSERT_ADDRESS_SQL = """
INSERT INTO addresses (
    address, chain, best_label, best_label_source,
    address_type, confidence, is_cex_wallet,
    needs_review, first_seen_at, last_active_at
)
VALUES (
    %(address)s,
    'ethereum',
    %(name)s,
    'dune',
    CASE
        WHEN %(risk_category)s = 'mixer' THEN 'contract'
        ELSE 'unknown'
    END,
    0.85,
    FALSE,
    FALSE,
    NOW(),
    NOW()
)
ON CONFLICT (chain, address) DO UPDATE SET
    best_label = CASE
        WHEN addresses.best_label_source IN ('investigator', 'etherscan')
        THEN addresses.best_label  -- never overwrite higher-quality labels
        ELSE EXCLUDED.best_label
    END,
    best_label_source = CASE
        WHEN addresses.best_label_source IN ('investigator', 'etherscan')
        THEN addresses.best_label_source
        ELSE 'dune'
    END
"""

# address_labels has no unique constraint beyond its serial PK, so
# ON CONFLICT DO NOTHING alone cannot dedupe re-runs — the NOT EXISTS
# guard prevents duplicate (address, label, source) rows piling up.
INSERT_LABEL_SQL = """
INSERT INTO address_labels (
    chain, address, label, source, category, confidence,
    is_active, created_at
)
SELECT
    'ethereum', %(address)s, %(name)s, 'dune',
    %(risk_category)s, 0.85, TRUE, NOW()
WHERE NOT EXISTS (
    SELECT 1 FROM address_labels
    WHERE chain = 'ethereum' AND address = %(address)s
      AND label = %(name)s AND source = 'dune'
)
ON CONFLICT DO NOTHING
"""

# Sync category on rows the NOT EXISTS guard skips — e.g. the whitehat
# override recategorising an existing high_risk row as researcher.
UPDATE_LABEL_CATEGORY_SQL = """
UPDATE address_labels
SET category = %(risk_category)s
WHERE address = %(address)s AND label = %(name)s AND source = 'dune'
  AND chain = 'ethereum'
  AND category IS DISTINCT FROM %(risk_category)s
"""


def upsert_rows(valid_rows: list) -> tuple[int, int]:
    """
    Bulk-upsert validated rows into addresses + address_labels.
    Single transaction — rolls back on any error.
    Returns (rows written, existing label rows whose category changed).
    """
    written = 0
    category_updates = 0
    with db.get_connection() as conn:
        try:
            with conn.cursor() as cur:
                for row in valid_rows:
                    cur.execute(INSERT_ADDRESS_SQL, row)
                    cur.execute(UPDATE_LABEL_CATEGORY_SQL, row)
                    category_updates += cur.rowcount
                    cur.execute(INSERT_LABEL_SQL, row)
                    written += 1
            conn.commit()
        except Exception:
            conn.rollback()
            raise

    return written, category_updates


# ── STEP 4: Write known_labels_supplement.json ───────────────────────────────

def write_supplement_json(valid_rows: list) -> int:
    """
    Write {address: {label, category}} to the project root so
    wallet_investigator.py can merge it into KNOWN_LABELS at startup.
    """
    supplement = {
        row['address']: {
            'label': row['name'],
            'category': row['risk_category'],
        }
        for row in valid_rows
    }
    with open(SUPPLEMENT_PATH, 'w') as f:
        f.write(json.dumps(supplement, indent=2))
    return len(supplement)


# ── STEP 5: Summary ──────────────────────────────────────────────────────────

def print_summary(
    total_from_dune: int,
    valid_rows: list,
    skipped_invalid: int,
    written_db: int,
    written_json: int,
) -> None:
    counts_by_category: dict[str, int] = defaultdict(int)
    for row in valid_rows:
        counts_by_category[row['risk_category']] += 1

    print()
    print("=" * 60)
    print("SUMMARY")
    print("=" * 60)
    print(f"Total rows from Dune: {total_from_dune}")
    print(f"Valid addresses processed: {len(valid_rows)}")
    print(f"Skipped (invalid): {skipped_invalid}")
    print()
    print(f"Written to PostgreSQL: {written_db}")
    print(f"Written to known_labels_supplement.json: {written_json}")
    print()
    print("Breakdown:")
    for category in CATEGORY_ORDER:
        print(f"  {category:<11}: {counts_by_category.get(category, 0)} addresses")
    # Extras not in the standard list
    for category, count in sorted(counts_by_category.items()):
        if category not in CATEGORY_ORDER:
            print(f"  {category:<11}: {count} addresses")


# ── Main ─────────────────────────────────────────────────────────────────────

def main() -> None:
    print("=" * 60)
    print("Risk Label Seeder")
    print("Dune labels.owner_addresses → PostgreSQL + KNOWN_LABELS supplement")
    print("=" * 60)

    # STEP 1
    print("\n[STEP 1] Querying Dune labels.owner_addresses table...")
    client = DuneClient(api_key=config.dune_api_key)
    try:
        dune_rows = fetch_risk_labels_from_dune(client)
    except Exception:
        print("\n[!!] STEP 1 FAILED — Dune fetch error:\n")
        traceback.print_exc()
        sys.exit(1)

    total_from_dune = len(dune_rows)
    print(f"  Total rows returned: {total_from_dune}")

    if total_from_dune == 0:
        print("[!!] Dune returned 0 rows. Cannot proceed — check query or API credits.")
        sys.exit(1)

    # STEP 2
    print("\n[STEP 2] Validating addresses and extracting risk categories...")
    valid_rows, skipped_invalid = extract_valid_rows(dune_rows)
    print(f"  Valid:               {len(valid_rows)}")
    print(f"  Skipped (invalid):   {skipped_invalid}")

    if not valid_rows:
        print("\n[!!] Zero valid rows after validation. Nothing to write.")
        sys.exit(1)

    # STEP 3
    print("\n[STEP 3] Upserting into addresses + address_labels (single transaction)...")
    try:
        written_db, category_updates = upsert_rows(valid_rows)
    except Exception:
        print("\n[!!] STEP 3 FAILED — DB upsert error (transaction rolled back):\n")
        traceback.print_exc()
        sys.exit(1)

    print(f"  Inserted/updated: {written_db}")
    print(f"  Existing label rows recategorised: {category_updates}")

    # STEP 4
    print("\n[STEP 4] Writing known_labels_supplement.json to project root...")
    try:
        written_json = write_supplement_json(valid_rows)
    except Exception:
        print("\n[!!] STEP 4 FAILED — JSON write error:\n")
        traceback.print_exc()
        sys.exit(1)

    print(f"  Wrote {written_json} entries to {SUPPLEMENT_PATH}")

    # STEP 5
    print_summary(
        total_from_dune, valid_rows, skipped_invalid, written_db, written_json,
    )


if __name__ == "__main__":
    main()
