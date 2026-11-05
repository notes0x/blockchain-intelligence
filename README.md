# Blockchain Intelligence & Forensics System

Python toolkit for on-chain wallet investigation, multi-hop fund tracing, and automated exchange flow monitoring across EVM chains.

Built for professional blockchain intelligence analysis, this system combines deep-dive forensic tools, an automated discovery platform, and an interactive **web dashboard** for graph analysis, exposure scoring, and case management.

> **581 Python tests · 140 frontend tests · production frontend build verified.** See [`REFERENCE.md`](REFERENCE.md) for the full command reference and the v6 feature list.

---

## The Combined Usage Workflow

**L2 Alerts You → L1 Investigates the Cluster → You Publish Context Nobody Else Has**

This is the canonical description of the system's core value:
1.  **Discovery (Layer 2):** The automated platform monitors exchange flows, classifies patterns, and scores signals. When a significant event occurs, L2 generates a high-score signal and a tweet draft.
2.  **Investigation (Layer 1):** The operator uses the forensic tools to "drill down" into flagged addresses, mapping history and identifying links to known clusters (exploiters, funds, etc.).
3.  **Differentiation:** By combining these layers, you move beyond simple "Whale Alerts" to provide deep, multi-hop context that identifies the *actors* and *intent* behind the flows.

---

## Layer 1: Investigation Tools (Forensics)

Independent modules designed for surgical, deep-dive investigations.

### `wallet_investigator.py`
Full-stack wallet profiler. Given a wallet address, produces a structured intelligence report covering identity, volume, counterparties, risk flags, and transaction graph metrics.

### `multi_hop_tracer.py`
BFS-based multi-hop fund tracer. Follows ETH flows forward (where did money go?) or backward (where did money come from?) across multiple hops with intelligent halt logic to avoid expanding into infrastructure.

Trace transaction retrieval uses explicit Etherscan `page`/`offset` requests
(1,000 records per request) for normal, internal, and ERC-20 transfers. The
dashboard and CLI allow an optional block range, an optional per-type seed
record cap, and disabling ERC-20 history. Defaults retain full-range,
unlimited-seed, token-enabled behavior; downstream hops remain capped at
30,000 records per type. Each extra page consumes API quota and is
rate-limited. A completed page scan is not a guarantee of provider-side
completeness, and hitting a local cap is reported as possible truncation.

---

## Layer 2: Intelligence Platform (Monitoring)

An automated pipeline for discovering and reporting significant market movements.

- **`main.py`**: The central orchestrator. Fetches from Dune, classifies flows, scores signals, and generates drafts.
- **`flow_classifier.py`**: Detects 7 behavior patterns (Accumulation, Dormancy, CEX-Dex-CEX, etc.).
- **`signal_engine.py`**: Scores events (0-100) based on reputation and size.
- **`tweet_generator.py`**: Generates drafts using Claude (claude-sonnet-4-20250514).
- **`enrichment.py`**: Automated address labeling via Etherscan and Arkham Intelligence.
- **`draft_queue.py`**: Terminal CLI for reviewing, editing, and approving tweet drafts.

---

## Web Dashboard

A Flask API + React/D3 frontend (`dashboard/`) that surfaces the whole toolkit — investigation, tracing, monitoring, triage, and case management — in the browser.

```bash
cd dashboard && python app.py          # serves at http://localhost:5000
# after any frontend (.jsx/.css) change:
cd dashboard/frontend && npx vite build
```

The dashboard binds to `127.0.0.1` by default for a single trusted analyst.
To expose it on a trusted private network, explicitly set `DASHBOARD_HOST`
(for example, `DASHBOARD_HOST=0.0.0.0`) and restrict access with host firewall
rules; the dashboard does not provide user authentication.

**Tabs:** Monitor · Triage · Signals · Investigate · Trace · Compare · Cases · Control

### Connected analyst workflow

Select an active case in the dashboard header to attach monitor alerts, triage
results, signals, and completed investigation summaries as case snapshots.
Saved investigation summaries can be viewed from their stored snapshot or
rerun as a new investigation. From the investigation result, **Save
Investigation to Case** lets you select an existing case or create a new one
without leaving the result; the completed summary is attached as a snapshot.
Saved traces can be reopened from the case.
Cases support editable description, seed wallet/chain, priority, status, and
notes. Archiving hides a case from the active list without deleting evidence;
archived cases can be restored. Case creation, metadata edits, and archive
changes are recorded in an append-only case activity history. Navigation
carries chain and address together when known; legacy monitor/triage rows
without chain provenance remain marked as unknown and do not auto-launch an
investigation.
Existing databases need migrations `008_workflow_case_artifacts.sql` and
`009_case_archive_and_seed_chain.sql` and
`010_case_audit_events.sql` for current case workflow support.

### Investigation Experience (v6)

- **USD / stablecoin denomination** — trace and filter in dollars (`min_usd`); `$` values on edges and node inflow/outflow; ERC-20/stablecoin transfers become first-class graph edges.
- **Interactive fund-flow graph** — D3 force graph with **entity clustering** (collapse an exchange's many wallets into one super-node), **shortest-path highlighting** between two addresses, a temporal scrubber, and per-node / per-transaction annotations.
- **Indirect exposure engine** — direct/indirect % exposure to **sanctioned / mixer / high-risk** categories, per address.
- **Sealed reports** — one-click timestamped HTML report (graph + exposure + transaction table + notes) with a SHA-256 integrity hash and an append-only chain-of-custody manifest.
- **Case files** — attach trace snapshots, notes, address labels, and signals; an **active-case** header context; **connected-investigation** lookups ("this address also appears in case #12"); and a **case activity timeline**.
- **Side-by-side compare** of two wallets/entities with a field-level difference view.
- **Entity intelligence panel** — label, category, risk score, **confidence**, **aliases**, sanctioned status, and exposure, from a structured API (no terminal-scraping).
- **Signal calibration feedback** — mark a detected signal useful or noisy from its detail panel; feedback is saved as review history without changing its score.
- **Durable state** — investigate history, node positions, cluster state, and cases persist server-side (survive a browser cache clear).

---

## Supported Chains

| Chain     | Status     | Notes                            |
|-----------|------------|----------------------------------|
| Ethereum  | ✅ Free     | Etherscan V2 free tier           |
| Arbitrum  | ✅ Free     | Etherscan V2 free tier           |
| Polygon   | ✅ Free     | Etherscan V2 free tier           |
| BSC       | ⚠️ Paid    | Requires Etherscan V2 Pro plan   |
| Base      | ⚠️ Paid    | Requires Etherscan V2 Pro plan   |
| Optimism  | ⚠️ Paid    | Requires Etherscan V2 Pro plan   |
| Avalanche | ⚠️ Paid    | Requires Etherscan V2 Pro plan   |

---

## Installation & Setup

```bash
git clone https://github.com/notes0x/blockchain-intelligence.git
cd blockchain-intelligence
pip install -r requirements.txt
cp .env.example .env
# Edit .env and add your API keys
```

### Database Initialization (for Layer 2 + the dashboard's case features)
```bash
psql -h localhost -U postgres -d onchain_intel -f db/schema.sql
psql -h localhost -U postgres -d onchain_intel -f db/cases_schema.sql
psql -h localhost -U postgres -d onchain_intel -f db/seeds/known_exchanges.sql
psql -h localhost -U postgres -d onchain_intel -f db/migrations/001_canonical_evidence.sql
psql -h localhost -U postgres -d onchain_intel -f db/migrations/002_evidence_reviews.sql
psql -h localhost -U postgres -d onchain_intel -f db/migrations/003_web_evidence_case_artifacts.sql
psql -h localhost -U postgres -d onchain_intel -f db/migrations/004_web_contradiction_reviews.sql
psql -h localhost -U postgres -d onchain_intel -f db/migrations/005_signal_reviews.sql
psql -h localhost -U postgres -d onchain_intel -f db/migrations/006_chain_aware_address_identity.sql
psql -h localhost -U postgres -d onchain_intel -f db/migrations/007_signal_draft_workflow.sql
psql -h localhost -U postgres -d onchain_intel -f db/migrations/008_workflow_case_artifacts.sql
psql -h localhost -U postgres -d onchain_intel -f db/migrations/009_case_archive_and_seed_chain.sql
```
> The dashboard works without a database (Layer 2 routes degrade gracefully),
> but case management, entity intelligence, signal feedback, and signals require it.
> Apply migrations `008_workflow_case_artifacts.sql` and
> `009_case_archive_and_seed_chain.sql` to existing databases before using all
> current case workflow features.

---

## Configuration

### Environment Variables (.env)
```env
# API Keys
ETHERSCAN_API_KEY=your_key
DUNE_API_KEY=your_key
ARKHAM_API_KEY=your_key
ANTHROPIC_API_KEY=your_key

# Optional Tavily key for authenticated search; keyless mode is used otherwise.
WEB_SEARCH_ENDPOINT=https://api.tavily.com/search
WEB_SEARCH_API_KEY=
WEB_INTELLIGENCE_LLM_ENABLED=false

# RPC Endpoints
ALCHEMY_MAINNET_URL=wss://eth-mainnet.g.alchemy.com/v2/your_key
BSC_RPC_URL=https://bsc-dataseed.binance.org/
POLYGON_RPC_URL=https://polygon-bor-rpc.publicnode.com
ARBITRUM_RPC_URL=https://arb1.arbitrum.io/rpc
BASE_RPC_URL=https://mainnet.base.org
OPTIMISM_RPC_URL=https://mainnet.optimism.io
AVALANCHE_RPC_URL=https://api.avax.network/ext/bc/C/rpc
```

Web intelligence uses Tavily's `POST /search` REST API. Without
`WEB_SEARCH_API_KEY`, it uses Tavily's keyless Search mode; adding an API key
enables authenticated quota. Set `WEB_SEARCH_ENDPOINT` to an empty value to
disable the provider. Web search is manually triggered from an investigation
and sends the wallet address as the query. Model-assisted extractive quotation
is disabled by default; setting
`WEB_INTELLIGENCE_LLM_ENABLED=true` enables optional Anthropic assistance.
Public Intelligence search may select exact quotations linked to persisted
evidence IDs. Cross-source comparison is a separate, explicit **RUN AI
COMPARISON** action after results load; it sends selected persisted snippets
to the model only when clicked. Comparison candidates require exact quotes
from two cited sources and analyst review. The model does not decide which
source is correct or change identity labels. Analyst decisions on flagged
pairs are stored append-only with optional investigation and active-case
references, and reappear on later comparisons. Both AI features require
Anthropic structured tool outputs; malformed or uncited output is rejected
rather than interpreted as a no-conflict result.

---

## Usage Guide

### Layer 1: Manual Forensics
```bash
# Profile a wallet (add --enrich-usd for USD values + a structured JSON summary)
python wallet_investigator.py 0xADDRESS [chain] [--enrich-usd]

# Trace funds (backward/forward). Optional 6th arg = USD threshold:
# when set, edges are priced in USD and stablecoins/ERC-20s are traced too.
python multi_hop_tracer.py 0xADDRESS backward 3 0.001 [chain] [min_usd]

# Include the seed's opposite-direction transfers only in two-edge candidate
# matching (does not change BFS expansion or the exported trace graph).
python multi_hop_tracer.py 0xADDRESS forward 2 10 ethereum \
  --include-seed-opposite-direction-candidates

# Bound fetch scope, limit seed records per transaction type, and skip ERC-20
python multi_hop_tracer.py 0xADDRESS forward 2 20 ethereum \
  --start-block 21000000 --end-block 26140000 \
  --seed-record-cap 5000 --no-token-tracing
```

### Layer 2: Automated Monitoring
```bash
# Run one single pipeline cycle
python main.py run

# Start 24/7 automated scheduler
python main.py schedule-run --interval 30

# Review and manage tweet drafts
python draft_queue.py show
python draft_queue.py review --id <SIGNAL_ID>
```

### Web Dashboard
```bash
cd dashboard && python app.py          # http://localhost:5000
```
Investigate an address, run a trace, collapse entity clusters, read exposure %,
highlight the path between two wallets, and save everything into a case — all in
the browser. See [`REFERENCE.md`](REFERENCE.md) for the full feature and API reference.

---

## Forensic Details (Layer 1)

### Intelligence Report Structure
- **IDENTITY**: Balance, nonce, contract status, ENS name, known labels.
- **ACTIVITY**: First/last seen, active days window.
- **VOLUME**: ETH in/out, internal flows, fees paid, unique tokens.
- **RISK FLAGS**: Automated heuristic detections (e.g., `MIXER_INTERACTION`, `PASSTHROUGH_PATTERN`).
- **GRAPH**: GEXF/GraphML exports for visual analysis in Gephi/Maltego.

### Tracer Halt Logic
Hierarchy to avoid infrastructure nodes:
1. Known label match (`cex`, `defi`, `bridge`, `mixer`)
2. ENS keyword match
3. High-volume contract (10,000+ txs)
4. High-volume wallet (nonce > 50,000)

---

## Intelligence Assets

### Known Labels Database
`KNOWN_LABELS` in `wallet_investigator.py` is the primary intelligence asset. It contains labeled addresses for exchanges, DeFi protocols, bridges, and mixers.

### Address Enrichment
Layer 2 automatically expands this database by querying Arkham and Etherscan during the monitoring pipeline.

---

## Hard Constraints
*   **No ORM**: Raw `psycopg2` only.
*   **Synchronous**: No `async/await` for investigation traceability.
*   **Human-in-the-Loop**: All automated alerts must pass through `draft_queue.py`.
*   **Permanent History**: No record deletion; mark inactive to preserve forensic audit trails.

---

## Testing

```bash
python -m pytest tests/ -q                    # 494 backend tests (~6s, no live services)
cd dashboard/frontend && npm test             # 83 frontend tests (Node's built-in runner)
```

## Documentation

- **[`REFERENCE.md`](REFERENCE.md)** — complete CLI, parameter, output-file, and dashboard-API reference (start here).
- **[`database_reference_guide.md`](database_reference_guide.md)** — schema overview and ready-to-use SQL for triage/investigation.
- **`blockchain_intelligence_reference_v6.docx`** — full operational manual (setup, tmux, command reference, and the v6 investigation-experience upgrades).

## License

See [`LICENSE`](LICENSE).
