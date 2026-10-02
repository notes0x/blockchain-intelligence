# Blockchain Intelligence Toolkit — Database & Operations Reference

This is a practical companion to `REFERENCE.md` and `blockchain_intelligence_reference_v5.docx`.
It focuses on the **PostgreSQL database** (`onchain_intel`) — what each table is for,
how to safely add or update data, and a library of queries you'll use repeatedly.

---

## 1. Connecting to the database

```bash
# Password-based (used throughout this session)
PGPASSWORD=<your_local_password> psql -h localhost -U postgres -d onchain_intel -c "YOUR SQL HERE;"

# Or interactive shell
PGPASSWORD=<your_local_password> psql -h localhost -U postgres -d onchain_intel
```

Inside the interactive shell:
- `\dt` — list all tables
- `\d addresses` — describe a table's columns
- `\q` — quit

---

## 2. The Core Tables — What Each One Is For

| Table | Purpose | Who writes to it |
|---|---|---|
| `addresses` | The master label/identity record for any address — one row per address | `seed_cex_addresses.py`, `seed_risk_labels.py`, `enrichment.py`, manual INSERTs, `entity_manager.py` |
| `address_labels` | History of every label ever applied to an address (multiple sources can coexist) | Same as above |
| `entities` | Named entities (Coinbase, Wintermute, etc.) — the "who" behind addresses | `entity_manager.py add_entity()` |
| `entity_positions` | Tracks an entity's known holdings/positions over time | `entity_manager.py position pnl` |
| `signal_events` | Every signal your pipeline generates (withdrawals + deposits) | `signal_engine.py` (via `main.py run`) |
| `entity_activity_log` | Audit trail of entity-related actions | `dune_connector.py`, `entity_manager.py` |
| `cex_wallets` / `dex_contracts` | Reference lists used by `flow_classifier.py` for pattern matching | `seed_cex_addresses.py`, manual |
| `enrichment_jobs` | Queue of addresses awaiting Etherscan/Arkham label lookups | `signal_engine.py`, `main.py enrich` |

**Golden rule:** `addresses` is the single source of truth for "what is this address?"
Everything else (signals, triage, dashboard labels) reads from it via `LEFT JOIN`.

---

## 3. Adding or Updating an Address — THE SAFE PATTERN

Every time you identify a new address during investigation (like the Circle deposit
addresses, Coinbase cold wallets, etc. from this session), use this exact pattern.
**Always use `ON CONFLICT` — never a plain `INSERT`** or you'll get a duplicate-key error
on any address that already exists.

```sql
INSERT INTO addresses (
    address, chain, best_label, best_label_source,
    address_type, confidence, is_cex_wallet, needs_review,
    first_seen_at, last_active_at
)
VALUES (
    '0xLOWERCASE_ADDRESS_HERE',
    'ethereum',
    'Human Readable Label',
    'investigator',          -- see source priority table below
    'hot_wallet',             -- see address_type values below
    0.95,                     -- 0.0–1.0, how confident are you?
    TRUE,                     -- is this exchange infrastructure?
    FALSE,                    -- does it still need review?
    NOW(),
    NOW()
)
ON CONFLICT (address) DO UPDATE SET
    best_label = EXCLUDED.best_label,
    best_label_source = EXCLUDED.best_label_source,
    address_type = EXCLUDED.address_type,
    is_cex_wallet = EXCLUDED.is_cex_wallet,
    needs_review = FALSE;
```

### `best_label_source` priority (highest wins on conflict)

| Source | When to use it |
|---|---|
| `investigator` | **You** manually confirmed it (Etherscan/Arkham label, your own investigation) — highest trust |
| `etherscan` | Pulled automatically via Etherscan enrichment |
| `arkham` | Pulled automatically via Arkham (when API key available) |
| `dune` | From `seed_cex_addresses.py` / `seed_risk_labels.py` bulk imports |
| `inferred` | System guessed based on behavior pattern — lowest trust |

⚠️ **Mistake to avoid:** Never write `best_label_source = 'investigator'` for a guess.
This source is treated as authoritative and will **never be overwritten** by automated
enrichment (`enrichment.py`'s `_resolve_best_label()` respects this priority order).
If you're wrong, you have to fix it manually later.

### `address_type` — common values

```
hot_wallet        cold_storage      deposit_wallet
contract          unknown           mixer
```

### Always lowercase the address

Every query and join in this system assumes lowercase hex addresses.
If you paste an address from Etherscan (which uses mixed case / checksum format),
lowercase it first:

```sql
-- WRONG
'0xB166b43B24c2e42A12b2F788Ae0EFA536A914530'

-- RIGHT
'0xb166b43b24c2e42a12b2f788ae0efa536a914530'
```

---

## 4. Also Logging to `address_labels` (Optional but Recommended)

`addresses` holds the *current best* label. `address_labels` keeps *history* —
useful when multiple sources disagree or you want an audit trail.

```sql
INSERT INTO address_labels (
    address, label, source, category, confidence, is_active, created_at
)
VALUES (
    '0xlowercase_address',
    'Human Readable Label',
    'investigator',
    'exchange',          -- category: exchange | mixer | scam | high_risk | sanctioned | deposit_wallet | hot_wallet | cold_storage
    0.95,
    TRUE,
    NOW()
)
ON CONFLICT DO NOTHING;   -- if no unique constraint, add a WHERE NOT EXISTS guard instead
```

---

## 5. Adding Entities (Coinbase, Wintermute, etc.)

Use `entity_manager.py` — never write directly to the `entities` table by hand.
The CLI validates `entity_type` and keeps `entity_positions` / `entity_activity_log` consistent.

```bash
# Create a new entity
python entity_manager.py address assign \
  --address 0xlowercase_address \
  --entity-name "Wintermute" \
  --entity-type market_maker \
  --confidence 0.9

# Look up what entity an address resolves to
python entity_manager.py address resolve --address 0xlowercase_address
```

### Valid `entity_type` values

```
exchange        market_maker     institution
whale           protocol         fund
retail          unknown
```

### After a full wallet_investigator.py run — push results into Layer 2

```bash
python entity_manager.py address ingest-investigation \
  --address 0xADDRESS \
  --chain ethereum \
  --entity-name "Label You Determined" \
  --entity-type unknown \
  --confidence 0.7
```

This writes the investigation summary into `addresses`, `address_labels`, and
`entity_activity_log` in one step — the same path `signal_engine._trigger_layer1_investigation()`
uses automatically for high-score signals.

---

## 6. KNOWN_LABELS — the in-memory risk dictionary

Separate from the database. `wallet_investigator.py` loads:
1. ~118 hardcoded entries (highest priority, never overwritten)
2. `known_labels_supplement.json` (currently 6,844 entries from Dune risk labels)

**To add a new high-confidence risk address permanently:**

Edit `known_labels_supplement.json` directly (it's just JSON):

```json
{
  "0xlowercase_address": {
    "label": "Some Exploit: Description",
    "category": "high_risk"
  },
  "polygon:0xlowercase_address": {
    "label": "Chain-specific attribution",
    "category": "high_risk"
  }
}
```

Unqualified keys are Ethereum labels. Other-chain entries must use
`chain:address`; the chain-aware dashboard resolver selects the matching key
and never falls back to an Ethereum attribution for another chain. The legacy
Layer 1 `LabelEnricher` still uses address-only lookups and does not yet
consume namespaced entries.

Valid `category` values for KNOWN_LABELS: `mixer`, `scam`, `high_risk`, `sanctioned`, `researcher`.

⚠️ Hardcoded entries in `wallet_investigator.py` itself always win — the supplement
loader only adds addresses **not already present**. If you need to override a
hardcoded entry, edit the source file directly (rare).

To re-pull the full 6,844-address risk set from Dune from scratch:
```bash
python scripts/seed_risk_labels.py
```

---

## 7. Useful Query Library

### 7.1 — Check if an address is already known

```sql
SELECT address, best_label, best_label_source, address_type,
       is_cex_wallet, needs_review
FROM addresses
WHERE address = '0xlowercase_address';
```

### 7.2 — Find all unlabelled high-score signals (your daily triage starting point)

```sql
SELECT se.id, se.pattern_type, se.score, se.amount_usd,
       se.from_address, se.to_address, se.tweet_status,
       a.best_label
FROM signal_events se
LEFT JOIN addresses a ON se.to_address = a.address
WHERE se.score >= 65
  AND se.tweet_status NOT IN ('ignored', 'published')
  AND a.best_label IS NULL
ORDER BY se.score DESC, se.created_at DESC
LIMIT 20;
```

### 7.3 — Full activity history for a specific wallet (last 30 days)

```sql
SELECT id, pattern_type, score, block_time,
       from_address, to_address, from_entity_name,
       token_symbol, amount_usd, tweet_status, tx_hash
FROM signal_events
WHERE (
    LOWER(from_address) = LOWER('0xaddress')
    OR LOWER(to_address) = LOWER('0xaddress')
)
  AND tweet_status != 'ignored'
  AND created_at >= NOW() - INTERVAL '30 days'
ORDER BY created_at DESC;
```

### 7.4 — Wallet lifecycle summary (withdrawn vs deposited, last 30 days)

```sql
SELECT
    SUM(CASE WHEN LOWER(to_address) = LOWER('0xaddress')
             THEN amount_usd ELSE 0 END) AS total_withdrawn,
    SUM(CASE WHEN LOWER(from_address) = LOWER('0xaddress')
             AND pattern_type = 'cex_deposit'
             THEN amount_usd ELSE 0 END) AS total_deposited
FROM signal_events
WHERE (
    LOWER(from_address) = LOWER('0xaddress')
    OR LOWER(to_address) = LOWER('0xaddress')
)
  AND created_at >= NOW() - INTERVAL '30 days';
```

### 7.5 — Pipeline run summary for today

```sql
SELECT
    pattern_type,
    COUNT(*) AS signal_count,
    SUM(amount_usd) AS total_usd,
    AVG(score)::int AS avg_score
FROM signal_events
WHERE created_at >= CURRENT_DATE
GROUP BY pattern_type
ORDER BY total_usd DESC;
```

### 7.6 — All signals involving a known entity

```sql
SELECT se.id, se.pattern_type, se.score, se.amount_usd,
       se.created_at, se.tx_hash
FROM signal_events se
WHERE se.from_entity_name ILIKE '%coinbase%'
   OR se.to_entity_name ILIKE '%coinbase%'
ORDER BY se.created_at DESC
LIMIT 25;
```

### 7.7 — Check for duplicate signals (should always return 0 rows now)

```sql
SELECT tx_hash, COUNT(*)
FROM signal_events
GROUP BY tx_hash
HAVING COUNT(*) > 1;
```

### 7.8 — Tweet draft queue (ready to review)

```sql
SELECT id, pattern_type, score, amount_usd, token_symbol,
       from_entity_name, tweet_draft, tx_hash
FROM signal_events
WHERE tweet_status = 'drafted'
ORDER BY score DESC, created_at DESC;
```

### 7.9 — Address breakdown by label source (data quality check)

```sql
SELECT best_label_source, COUNT(*) AS address_count
FROM addresses
GROUP BY best_label_source
ORDER BY address_count DESC;
```

### 7.10 — Find addresses still needing review

```sql
SELECT address, best_label, address_type, confidence
FROM addresses
WHERE needs_review = TRUE
ORDER BY confidence DESC
LIMIT 50;
```

---

## 8. Common Mistakes — Checklist Before You Run Anything

- [ ] **Address is lowercase** — every address in every table is lowercase. Mixed-case from Etherscan will silently create a "new" duplicate row that joins never match.
- [ ] **Used `ON CONFLICT`** — plain INSERTs will crash on existing addresses.
- [ ] **`best_label_source = 'investigator'` only when YOU verified it** — this source overrides everything and is never auto-corrected.
- [ ] **Don't touch `signal_events` manually** unless fixing a known data issue (e.g. dedup) — it has a `UNIQUE(tx_hash)` constraint and is written by `signal_engine.py`.
- [ ] **`is_cex_wallet = TRUE`** only for actual exchange-owned infrastructure (hot wallets, cold wallets, deposit addresses) — not for users who happen to interact with exchanges.
- [ ] **Entities go through `entity_manager.py`**, not raw `INSERT INTO entities`.
- [ ] **Before bulk operations**, run the read-only `SELECT` version first and check row counts.
- [ ] **Backups are cheap** — `CREATE TABLE x_backup AS SELECT * FROM x WHERE ...` before any DELETE/UPDATE affecting >10 rows. Drop it once you've verified the result.

---

## 9. Quick Reference Card

```
┌─────────────────────────────────────────────────────────────────┐
│ NEW ADDRESS FOUND DURING INVESTIGATION                            │
├─────────────────────────────────────────────────────────────────┤
│ 1. Lowercase it                                                   │
│ 2. INSERT ... ON CONFLICT DO UPDATE into addresses                │
│    best_label_source = 'investigator'                            │
│ 3. (Optional) Also INSERT into address_labels for history         │
│ 4. If it's a named entity → entity_manager.py address assign     │
│ 5. If it's high-risk → add to known_labels_supplement.json       │
└─────────────────────────────────────────────────────────────────┘

┌─────────────────────────────────────────────────────────────────┐
│ DAILY WORKFLOW                                                    │
├─────────────────────────────────────────────────────────────────┤
│ 1. Control tab → RUN PIPELINE                                     │
│ 2. Signals tab → review high-score pending signals (Query 7.2)   │
│ 3. Investigate unknowns → wallet_investigator.py / Investigate tab│
│ 4. Label findings (Section 3) so they don't reappear             │
│ 5. Generate tweets with analyst notes for confirmed signals       │
│ 6. Control tab → RUN TRIAGE for chain_monitor backlog            │
└─────────────────────────────────────────────────────────────────┘
```

---

*This document complements `REFERENCE.md` (CLI commands) and
`blockchain_intelligence_reference_v5.docx` (operational procedures,
tmux, post-build steps). Keep all three in sync when the system changes.*

---

## 9. File-Based Data Stores (not PostgreSQL)

Some platform state lives in JSON files rather than the database. These are shared
between Layer 1 and Layer 2 and must be treated with the same care as DB tables.

### `watchlist.json`

**Location:** `/home/digitalhub/work/notebooks/py_analysis/watchlist.json`

**Purpose:** Persistent watchlist of addresses that receive elevated treatment in both
`chain_monitor.py` (Step 1 injection) and `signal_engine.py` (floor score 75, gate bypass).

**Schema:**
```json
{
  "version": 2,
  "updated_at": "2026-06-20T10:00:00+00:00",
  "addresses": {
    "0xlowercase_address": {
      "address": "0xlowercase_address",
      "chain": "ethereum",
      "label":    "Human readable label",
      "category": "high_risk",
      "notes":    "Why this address was added",
      "added_by": "dashboard | investigator | chain_monitor",
      "added_at": "2026-06-20T10:00:00+00:00"
    },
    "polygon:0xlowercase_address": {
      "address": "0xlowercase_address",
      "chain": "polygon",
      "label": "Chain-specific watch entry",
      "category": "high_risk",
      "notes": "",
      "added_by": "dashboard",
      "added_at": "2026-06-20T10:00:00+00:00"
    }
  }
}
```

Legacy version 1 entries without chain metadata are interpreted as Ethereum.
Non-Ethereum entries use `chain:address` keys so one address can be watched
independently on multiple chains. `chain_monitor.py` currently consumes only
Ethereum entries.

**Access rules:**
- **Read:** Via `from watchlist import watchlist` — always use the singleton, never `open()` directly
- **Write:** Via `watchlist.add()` / `watchlist.remove()` — or the Flask API (which calls the same methods)
- **Never:** Edit `watchlist.json` manually while `chain_monitor.py` is running

**Hot-reload behaviour:**
- `chain_monitor.py` checks `os.path.getmtime()` every 30 blocks (~6 min on mainnet)
- `signal_engine.py` checks every 15 seconds via throttled `contains()` calls
- Changes made via the dashboard API are visible to both processes within their next check cycle — no restart required

**Difference from `addresses` table:**
The `addresses` DB table is the label/identity store for the intelligence pipeline.
`watchlist.json` is an operational control — it tells the live monitor and signal engine
to treat certain addresses with heightened sensitivity. An address can be in both.
