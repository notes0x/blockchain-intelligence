# Blockchain Intelligence Toolkit — Reference Guide

A complete command reference for `wallet_investigator.py` and `multi_hop_tracer.py`.

---

## `wallet_investigator.py`

**Ethereum (default)**
```bash
python wallet_investigator.py 0xADDRESS
```

**Other chains**
```bash
python wallet_investigator.py 0xADDRESS arbitrum
python wallet_investigator.py 0xADDRESS polygon
python wallet_investigator.py 0xADDRESS base
python wallet_investigator.py 0xADDRESS optimism
python wallet_investigator.py 0xADDRESS bsc
python wallet_investigator.py 0xADDRESS avalanche
```

---

## `multi_hop_tracer.py`

**Syntax**
```bash
python multi_hop_tracer.py <address> <direction> <depth> <min_eth> <chain>
```

**Forward trace — follow where money went**
```bash
# Ethereum, depth 2, min 0.1 ETH
python multi_hop_tracer.py 0xADDRESS forward 2 0.1

# Ethereum, depth 3, min 1 ETH (for high-value cases)
python multi_hop_tracer.py 0xADDRESS forward 3 1.0

# Ethereum, depth 1, min 0.01 ETH (shallow, wide net)
python multi_hop_tracer.py 0xADDRESS forward 1 0.01
```

**Backward trace — find where money came from**
```bash
# Ethereum, depth 2, min 0.1 ETH
python multi_hop_tracer.py 0xADDRESS backward 2 0.1

# Ethereum, depth 3, min 1 ETH
python multi_hop_tracer.py 0xADDRESS backward 3 1.0
```

**Other chains**
```bash
python multi_hop_tracer.py 0xADDRESS forward 2 0.1 arbitrum
python multi_hop_tracer.py 0xADDRESS forward 2 0.1 polygon
python multi_hop_tracer.py 0xADDRESS forward 2 0.1 base
python multi_hop_tracer.py 0xADDRESS forward 2 0.1 optimism
python multi_hop_tracer.py 0xADDRESS forward 2 0.1 bsc
python multi_hop_tracer.py 0xADDRESS forward 2 0.1 avalanche

# Backward on other chains
python multi_hop_tracer.py 0xADDRESS backward 2 0.1 arbitrum
python multi_hop_tracer.py 0xADDRESS backward 2 0.1 polygon
```

---

## Label Management

`entity_manager.py label` writes a label to **both** PostgreSQL (the
`addresses` table) and `known_labels_supplement.json`, so the label is
recognised by the pipeline *and* by `wallet_investigator.py` output.

### Add a label (whales / institutions from Lookonchain)
```bash
python entity_manager.py label add \
  --address 0xADDRESS \
  --label "K3 Capital" \
  --category whale \
  --source lookonchain \
  --confidence 0.80
```

### Add a label (with explicit chain)
```bash
python entity_manager.py label add \
  --address 0xADDRESS \
  --label "Entity Name" \
  --category exchange \
  --source investigator \
  --confidence 0.95 \
  --chain ethereum \
  --is-cex
```

### List recently added investigator labels
```bash
python entity_manager.py label list
```
Shows last 20 addresses where best_label_source = 'investigator',
ordered by created_at DESC.

### Remove a label
```bash
python entity_manager.py label remove --address 0xADDRESS
```
Removes from known_labels_supplement.json only.
The DB row is never deleted — sets needs_review = TRUE instead.
Reports gracefully if address is not found in either location.

### Get help on all label subcommands
```bash
python entity_manager.py label --help
python entity_manager.py label add --help
```

### When to use CLI vs dashboard button

| Situation | Use |
|-----------|-----|
| Exchange hot wallet, cold wallet, deposit funder | `entity_manager.py label add --is-cex` |
| Whale or institution from Lookonchain | `entity_manager.py label add --source lookonchain` |
| Quick label while reviewing signals in browser | Dashboard LABEL ADDRESS button |
| Need both DB + wallet_investigator.py to recognise it | `entity_manager.py label add` (CLI only) |

Note: The dashboard LABEL ADDRESS button writes to PostgreSQL only.
`entity_manager.py label add` writes to both PostgreSQL AND
known_labels_supplement.json. Use the CLI when you want
wallet_investigator.py to display the label in its output.

---

## Database — Useful Queries

### Check recently added manual labels
```bash
PGPASSWORD=0814 psql -h localhost -U postgres -d onchain_intel -c "
SELECT 
    address,
    best_label,
    best_label_source,
    address_type,
    confidence,
    created_at
FROM addresses
WHERE best_label_source IN ('lookonchain', 'arkham', 'investigator')
ORDER BY created_at DESC
LIMIT 10;
"
```

### Check if a specific address is labelled
```bash
PGPASSWORD=0814 psql -h localhost -U postgres -d onchain_intel -c "
SELECT address, best_label, best_label_source, confidence
FROM addresses
WHERE address = '0xYOUR_ADDRESS_HERE';
"
```

### Check for duplicate signals (should always return 0 rows)
```bash
PGPASSWORD=0814 psql -h localhost -U postgres -d onchain_intel -c "
SELECT tx_hash, COUNT(*) FROM signal_events
GROUP BY tx_hash HAVING COUNT(*) > 1;
"
```

### Signal pipeline summary for today
```bash
PGPASSWORD=0814 psql -h localhost -U postgres -d onchain_intel -c "
SELECT pattern_type, COUNT(*) AS count,
       SUM(amount_usd)::bigint AS total_usd,
       AVG(score)::int AS avg_score
FROM signal_events
WHERE created_at >= CURRENT_DATE
GROUP BY pattern_type
ORDER BY total_usd DESC;
"
```

### Tweet draft queue (ready to review)
```bash
PGPASSWORD=0814 psql -h localhost -U postgres -d onchain_intel -c "
SELECT id, pattern_type, score, amount_usd,
       from_entity_name, LEFT(tweet_draft, 100) AS draft_preview
FROM signal_events
WHERE tweet_status = 'drafted'
ORDER BY score DESC
LIMIT 10;
"
```

### Enrichment queue depth
```bash
PGPASSWORD=0814 psql -h localhost -U postgres -d onchain_intel -c "
SELECT status, COUNT(*) FROM enrichment_jobs
GROUP BY status ORDER BY count DESC;
"
```

### Address label history (full audit trail)
```bash
PGPASSWORD=0814 psql -h localhost -U postgres -d onchain_intel -c "
SELECT address, label, source, confidence, source_url, created_at
FROM address_labels
WHERE address = '0xYOUR_ADDRESS_HERE'
ORDER BY created_at DESC;
"
```

### Full wallet activity (last 30 days)
```bash
PGPASSWORD=0814 psql -h localhost -U postgres -d onchain_intel -c "
SELECT id, pattern_type, score, block_time,
       from_entity_name, token_symbol, amount_usd, tweet_status
FROM signal_events
WHERE (LOWER(from_address) = LOWER('0xYOUR_ADDRESS_HERE')
   OR  LOWER(to_address)   = LOWER('0xYOUR_ADDRESS_HERE'))
  AND created_at >= NOW() - INTERVAL '30 days'
ORDER BY created_at DESC;
"
```

---

## Parameter Guidance

| Parameter | What it controls | Recommended values |
|-----------|-----------------|-------------------|
| `direction` | Forward = where did money go. Backward = where did it come from | Start with backward on unknown wallets |
| `depth` | How many hops to follow | 2 for most investigations. 3 for deep traces. Never go above 3 without a high min_eth |
| `min_eth` | Minimum ETH value to follow | 0.1 for general use. 1.0 for high-value cases. 0.01 only for small wallets |
| `chain` | Which blockchain | Defaults to ethereum if omitted |

---

## Typical Investigation Workflow

```bash
# Step 1 — Profile the address
python wallet_investigator.py 0xTARGET

# Step 2 — Trace backward to find funding source
python multi_hop_tracer.py 0xTARGET backward 2 0.1

# Step 3 — Trace forward to find where funds went
python multi_hop_tracer.py 0xTARGET forward 2 0.1

# Step 4 — If bridge detected, continue on destination chain
python wallet_investigator.py 0xTARGET arbitrum
python multi_hop_tracer.py 0xTARGET forward 2 0.1 arbitrum

# Step 5 — Profile any high-retention wallets found in the trace
python wallet_investigator.py 0xHOPADDRESS
```

---

## Things to Remember

- Always run `wallet_investigator.py` first on any address — it gives you the full picture before you commit to a trace
- Increase `min_eth` before increasing `depth` — `depth=3 min_eth=0.01` will run for hours and produce noise
- If a trace hits the 30,000 record cap on a hop, run `wallet_investigator.py` directly on that address for full data
- Check `unknown_high_volume_ethereum.csv` after every trace and add identified addresses to `KNOWN_LABELS`
- BSC, Base, Optimism and Avalanche require a paid Etherscan plan to activate

---

## Output Files

### `wallet_investigator.py`
| File | Contents |
|------|----------|
| `output_..._normal.csv` | All normal transactions |
| `output_..._internal.csv` | All internal transactions |
| `output_..._erc20.csv` | All ERC-20 transfers |
| `bridge_events_....csv` | Bridge deposits detected (if any) |

### `multi_hop_tracer.py`
| File | Contents |
|------|----------|
| `trace_..._forward.csv` | Graph edge list (from, to, weight) |
| `bridge_events_..._forward.csv` | Bridge deposits across all hops |
| `token_flows_..._forward.csv` | All token flows including spam |
| `token_flows_..._forward_signal.csv` | Filtered signal tokens only |
| `unknown_high_volume_ethereum.csv` | Addresses that hit the volume cap |

> All files are saved to a subfolder named after the target address, located next to the scripts.
> Re-running the same direction overwrites previous output files — rename or move them first if you need to preserve multiple runs.

---

## Supported Chains

| Chain | Key | Native Token | Explorer | Notes |
|-------|-----|-------------|----------|-------|
| Ethereum | `ethereum` | ETH | Etherscan | Free tier |
| Arbitrum | `arbitrum` | ETH | Arbiscan | Free tier |
| Polygon | `polygon` | MATIC | Polygonscan | Free tier |
| Base | `base` | ETH | Basescan | Paid plan required |
| Optimism | `optimism` | ETH | Optimistic Etherscan | Paid plan required |
| BNB Smart Chain | `bsc` | BNB | BscScan | Paid plan required |
| Avalanche | `avalanche` | AVAX | Snowscan | Paid plan required |

---

## New in June 2026

### Manual Address Labelling (dashboard)
Label any address directly from the dashboard without
touching the terminal. Click the 🏷 LABEL ADDRESS button
in the nav bar, or the Label button next to any address
in the Signals, Monitor, Triage, or Investigate tabs.
Supports sources: lookonchain, investigator, arkham,
etherscan, dune, inferred.

### Control Tab (dashboard)
Start/stop chain monitor, run pipeline, enrichment,
and triage from the browser.
Navigate to: http://localhost:5000/#control

### Signals Tab (dashboard)
Manual tweet generation with analyst notes injection.
Navigate to: http://localhost:5000/#signals
Click "Generate Tweet" on any signal to add context.
Direction filter chips: Withdrawals / Deposits.
Related Activity panel shows full wallet lifecycle.

### CEX Deposit Detection
python main.py run --hours 24 --min-usd 500000
Now detects both withdrawals AND deposits. Deposit
signals appear in the Signals tab with a → indicator.
Lifecycle cycle detection connects prior withdrawals
to new deposit signals automatically.

### Automated Test Suite
Run: python -m pytest tests/ -v
272 tests, completes in ~6 seconds, no live services needed.

### Risk Label Database
6,844 high-risk addresses in KNOWN_LABELS.
Refresh: python scripts/seed_risk_labels.py

### Funder Heuristic Enrichment (Stage 4)
Automatically labels unknown EOAs as likely CEX deposit
addresses when their first inbound transaction came from
a known exchange deposit-address funder.
Add new funders in flow_classifier.py → KNOWN_CEX_DEPOSIT_FUNDERS

### Layer 1 → Layer 2 Write-back
python entity_manager.py address ingest-investigation \
  --address 0xADDRESS \
  --chain ethereum \
  --entity-name "Label" \
  --entity-type unknown \
  --confidence 0.7

### Signal Deduplication
signal_events has UNIQUE(tx_hash) constraint.
Pipeline re-runs will skip already-inserted signals
and report signals_skipped_duplicate in the summary.

---

## Documentation

- **`database_reference_guide.md`** — Database schema overview, safe patterns for
  adding/updating addresses and entities, and a library of ready-to-use SQL queries
  for daily triage and investigation. **Start here** if you're querying the database
  or adding new labels.
- **`blockchain_intelligence_reference_v5.docx`** — Full operational manual:
  environment setup, tmux procedures, CLI command reference for
  `wallet_investigator.py` and `multi_hop_tracer.py`, post-build steps.

## Known Issues

- **Duplicate logging output**: every log line currently prints twice due to
  `setup_logging()` registering handlers more than once. Cosmetic only — does not
  affect data integrity. Not yet fixed.

---

## `watchlist.py` — Watchlist Manager

The watchlist is a shared file (`watchlist.json`) that both `chain_monitor.py` and
`signal_engine.py` read from. Addresses on the watchlist:

- Get a **floor score of 75** in `signal_engine.py` (even if they'd score lower)
- **Bypass the publish threshold** — signals are saved at a gate of 35 instead of the normal threshold
- Are **injected into chain_monitor's Step 1 watchset** at startup and hot-reloaded every 30 blocks
- Can be added/removed **live from the dashboard** without restarting either process

### Python API (direct use)

```python
from watchlist import watchlist   # module-level singleton

# Add an address
watchlist.add("0xADDRESS", label="Suspected drainer", category="high_risk", notes="flagged 2026-06-20")

# Check membership
watchlist.contains("0xADDRESS")   # True/False

# Get full entry
watchlist.get_entry("0xADDRESS")  # {"label": ..., "category": ..., "added_at": ..., ...}

# Remove
watchlist.remove("0xADDRESS")

# All entries
watchlist.get_all()               # { addr: {metadata}, ... }

# Force reload from disk (chain_monitor does this automatically every 30 blocks)
watchlist.reload_if_changed()
```

### Dashboard API

| Method | Endpoint | Purpose |
|--------|----------|---------|
| `GET` | `/api/watchlist` | List all watched addresses |
| `POST` | `/api/watchlist/add` | Add an address |
| `DELETE` | `/api/watchlist/<address>` | Remove an address |
| `GET` | `/api/watchlist/check/<address>` | Check if an address is watched |

**POST body:**
```json
{
  "address":  "0x...",
  "label":    "Suspected drainer",
  "category": "high_risk",
  "notes":    "Flagged from Signals tab — large unexplained outflow"
}
```

### watchlist.json location

```
/home/digitalhub/work/notebooks/py_analysis/watchlist.json
```

Do not edit this file manually while `chain_monitor.py` is running — use the API or Python
singleton instead. The file is safe to inspect with `cat watchlist.json | python -m json.tool`.

---

## API Reference — Dashboard Endpoints (complete)

| Method | Endpoint | Purpose |
|--------|----------|---------|
| `GET` | `/api/signals` | All signal events |
| `GET` | `/api/signals/<id>` | Single signal |
| `GET` | `/api/addresses/<address>` | Address label lookup |
| `POST` | `/api/addresses/label` | Manually label an address |
| `GET` | `/api/watchlist` | List all watched addresses |
| `POST` | `/api/watchlist/add` | Add address to watchlist |
| `DELETE` | `/api/watchlist/<address>` | Remove from watchlist |
| `GET` | `/api/watchlist/check/<address>` | Check watch status |
| `GET` | `/api/entities` | All entities |
| `GET` | `/api/enrichment/queue` | Enrichment job queue |