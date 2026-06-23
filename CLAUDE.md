# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

---

## What this project is

A production-grade on-chain blockchain forensics and intelligence platform. Two distinct layers share the same repo:

**Layer 1 — Investigation Tools** (`wallet_investigator.py`, `multi_hop_tracer.py`)
Single-wallet deep investigation and BFS-based multi-hop fund tracing. The source of truth for all on-chain data collection. Stable — additive changes only.

**Layer 2 — Intelligence Platform** (`core/`, `entity_manager.py`, `signal_engine.py`, `flow_classifier.py`, `chain_monitor.py`, `tweet_generator.py`, `enrichment.py`, `draft_queue.py`)
Persistent entity database, real-time monitoring, signal detection, and Lookonchain-style tweet draft generation.

**Dashboard** (`dashboard/app.py` + `dashboard/frontend/`)
Flask API + React/D3 frontend that surfaces all of the above through a single web UI.

---

## Commands

```bash
# Activate virtualenv (always required for Python work)
source /home/digitalhub/work/venv/bin/activate

# Run all tests
python -m pytest tests/ -q

# Run a single test file
python -m pytest tests/test_signal_engine.py -v

# Run a single test by name
python -m pytest tests/test_flow_classifier.py -v -k "test_cex_withdrawal"

# Layer 1 CLI — investigation
python wallet_investigator.py 0xADDRESS ethereum
python wallet_investigator.py 0xADDRESS ethereum --enrich-usd --export-pdf

# Layer 1 CLI — multi-hop trace
python multi_hop_tracer.py 0xADDRESS forward 3 0.001 ethereum

# Real-time monitor
python chain_monitor.py                          # all detectors
python chain_monitor.py --steps 1               # known-address only
python chain_monitor.py --velocity-min-eth 0.5  # suppress low-value velocity alerts

# Dashboard — start (from repo root or dashboard/)
bash dashboard/start.sh
# Or manually:
cd dashboard && python app.py   # serves at http://localhost:5000

# Frontend — build (required after any .jsx/.css change)
cd dashboard/frontend && npx vite build

# Frontend — dev server (hot reload, proxies API to Flask)
cd dashboard/frontend && npx vite
```

---

## Architecture

### Data flow

```
Etherscan API ──► wallet_investigator.py ──► CSV + GEXF per address
                                              (0xABCD.../  output dir)
                                         ──► PostgreSQL (via Layer 2)

chain_monitor.py ──► alerts/chain_monitor_alerts.csv
                 ──► signal_engine.py ──► signal_events table
                                      ──► tweet_generator.py ──► draft_queue.py

dashboard/app.py reads CSV files + PostgreSQL ──► React frontend
```

### Layer 1 — `wallet_investigator.py`

All shared constants live here and are imported by `multi_hop_tracer.py`:
- `KNOWN_LABELS` — the single source of truth for address classification. Halts BFS expansion AND drives risk flags. `BRIDGE_CONTRACTS` overlaps intentionally; do not deduplicate.
- `CHAIN_CONFIG` — contains all chains including BSC/Base/Optimism/Avalanche. Only Ethereum, Arbitrum, and Polygon have active Etherscan API access (free plan). Gate all Etherscan calls with `ETHERSCAN_ALLOWED_CHAINS`.
- Class pipeline: `EtherscanClient` → `DataNormalizer` → `LabelEnricher` → `PatternDetector` → `GraphBuilder` → `ReportExporter`
- `NodeClassifier.classify()` halt hierarchy is ordered cheapest→most expensive API call. Do not reorder.
- `DataNormalizer` output schema is frozen. New columns (usd_value, cluster_id, sanctioned_hit) are added only in downstream enrichment steps.

### Layer 1 — `multi_hop_tracer.py`

- Imports all shared constants and classes from `wallet_investigator.py`
- `VolumeAwareEtherscanClient` extends `EtherscanClient` with a single-page probe to detect high-volume addresses before committing to full fetches
- `MultiHopTracer.trace()` returns `{"graph": nx.DiGraph, "hops_df": pd.DataFrame, "bridge_events": pd.DataFrame}`
- The networkx graph keeps aggregated weights for analysis; the CSV output expands to one row per transaction (for frontend multi-edge rendering)
- Edge attributes: `weight` (summed ETH), `tx_count`, `transactions` (list of individual tx dicts), `tx_hash`, `block`
- Output goes to `{address[:8]}...{address[-4:]}/` subdirectory; cache to `_cache/`

### Layer 2 — Intelligence Platform

**Core modules** (`core/`):
- `core/config.py` — all env vars via `.env`; absolute paths resolved on import
- `core/database.py` — `Database` singleton with psycopg2 `ThreadedConnectionPool`; use `db.execute()`, `db.fetch_one()`, `db.fetch_all()`, `db.fetch_df()`
- `core/models.py` — `@dataclass` models: `Entity`, `Address`, `FlowEvent`, `SignalEvent`

**Key Layer 2 modules**:
- `entity_manager.py` — upserts entities/addresses; never auto-merges (human CLI action only)
- `flow_classifier.py` — classifies `FlowEvent` instances into named patterns (pattern_a through pattern_g)
- `signal_engine.py` — scores `FlowEvent`s, inserts `signal_events` with `ON CONFLICT (tx_hash) DO NOTHING`; also handles CEX deposit cycle detection
- `tweet_generator.py` — assembles prompt context and calls Claude API; drafts only, never auto-posts
- `chain_monitor.py` — WebSocket block subscription; detector plugin pattern (KnownAddr → FanIn → Velocity → SpoofWatcher); each block fetched exactly once, all detectors share the same normalised tx dicts

**Database**: PostgreSQL `onchain_intel` db. Schema at `db/schema.sql`. Tables: `entities`, `addresses`, `address_labels`, `flow_events`, `signal_events`, `entity_activity_log`, `draft_queue`.
- Addresses always stored lowercase
- Records are never deleted — mark inactive/superseded
- `signal_events` has `UNIQUE(tx_hash)` — idempotent pipeline

### Dashboard — `dashboard/app.py`

Flask app that **never imports from or modifies toolkit scripts directly** — it spawns them as subprocesses for investigation/trace jobs and reads their CSV output. Layer 2 modules are imported directly.

Key patterns:
- Job management: `jobs` dict (in-memory), `jobs_lock` threading lock, `_drain_subprocess()` reads stdout into `job["output"]`
- SSE streaming: `/api/investigate/stream/<job_id>` and `/api/trace/stream/<job_id>` use `stream_with_context`
- `/api/trace/result/<job_id>` reads `trace_{short}_{direction}.csv` → JSON; direction filter applied server-side for defence in depth
- Node type lookup: `get_node_type(addr)` checks `_KNOWN_LABELS` (imported from `wallet_investigator`)
- `L2_AVAILABLE` flag — all Layer 2 routes are gated; dashboard works without a DB connection

### Dashboard — Frontend (`dashboard/frontend/`)

React 18 + D3 v7, built with Vite. No TypeScript. Tailwind for utility classes.

Key component: `src/components/TraceGraph.jsx`
- `buildGraph()` is the D3 entry point; called from two `useEffect` hooks (normal view and expanded fullscreen)
- `bezierPath()` and `bezierMidpoint()` both accept `curveOffset` for multi-tx edge fan-out
- Multi-tx edges: `MULTI_TX_SPACING = 55px`; pairCount/pairIndex assigns symmetric offsets before D3 resolves source/target
- Animated flow dots use `<animateMotion>` with `<mpath href="#ep-{graphId}-{i}">` referencing the link path IDs
- Node positions saved to `localStorage` as seed-relative offsets (`rdx`/`rdy`) so they restore correctly across canvas sizes
- `selRef.current` stores live D3 selections for category filter and analyst mark updates without graph rebuild

---

## Model role assignments

This project is developed across multiple AI models. The model is switched mid-session with `/model`:

| Model | Role |
|-------|------|
| `opus` | Architectural lead — multi-file integration, schema changes, hops_df mutations, regression checks |
| `sonnet` | Class designer — new isolated classes, append-only edits to print_report/print_trace, iterative builds |
| `haiku` | Research only — address lookups, syntax questions, no file edits |

**Sonnet rule**: if a task requires reading both `wallet_investigator.py` and `multi_hop_tracer.py` simultaneously to understand an integration point, switch to Opus first.

---

## Critical constraints

### API
Only **Ethereum, Arbitrum, and Polygon** have active Etherscan V2 API access (free plan). BSC, Base, Optimism, and Avalanche entries remain in `CHAIN_CONFIG` for RPC purposes only. Gate every Etherscan call:
```python
if chain not in ETHERSCAN_ALLOWED_CHAINS:  # {"ethereum", "arbitrum", "polygon"}
    # skip gracefully with a log message
```

### Layer 1 — never touch
- `DataNormalizer` methods — schema is frozen
- `EtherscanClient._paginate()` — pagination is stable
- `PatternDetector` — no changes
- `KNOWN_SELECTORS` — not part of current build
- `NodeClassifier.classify()` halt order — cheapest first, intentional
- Existing `print_report()` and `print_trace()` sections — append only, never reorder

### Engineering rules (all code)
1. **Additive only** in Layer 1. New classes/methods/parameters only. Document every touch with `# NEW: [FeatureName]`.
2. **Backward-compatible signatures** — every new parameter needs a safe default.
3. **Fail-safe** — every new external call wrapped in try/except; failure logs a warning and continues.
4. **No ORM** in Layer 2 — raw psycopg2 only.
5. **No async/await** — synchronous throughout.
6. **No subprocess calls** to `wallet_investigator.py` or `multi_hop_tracer.py` from Layer 2 — import directly.
7. **Cache all external data** — prices to `_cache/prices.json` (24h TTL), sanctions to `_cache/sanctions_eth.json` (6h TTL).
8. Mark every Layer 1 addition with `# NEW: [FeatureName]`.

### Output conventions
- Investigation/trace output: `{address[:8]}...{address[-4:]}/` subdirectory
- Cache: `_cache/`
- Logs: `logs/`
- `ds` (repo root) is a raw DB query dump — do not commit it
