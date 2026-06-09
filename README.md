# Blockchain Intelligence & Forensics System

Python toolkit for on-chain wallet investigation, multi-hop fund tracing, and automated exchange flow monitoring across EVM chains.

Built for professional blockchain intelligence analysis, this system combines deep-dive forensic tools with an automated discovery platform.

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

### Database Initialization (for Layer 2)
```bash
psql -h localhost -U postgres -d onchain_intel -f db/schema.sql
psql -h localhost -U postgres -d onchain_intel -f db/seeds/known_exchanges.sql
```

---

## Configuration

### Environment Variables (.env)
```env
# API Keys
ETHERSCAN_API_KEY=your_key
DUNE_API_KEY=your_key
ARKHAM_API_KEY=your_key
ANTHROPIC_API_KEY=your_key

# RPC Endpoints
ALCHEMY_MAINNET_URL=wss://eth-mainnet.g.alchemy.com/v2/your_key
BSC_RPC_URL=https://bsc-dataseed.binance.org/
POLYGON_RPC_URL=https://polygon-bor-rpc.publicnode.com
ARBITRUM_RPC_URL=https://arb1.arbitrum.io/rpc
BASE_RPC_URL=https://mainnet.base.org
OPTIMISM_RPC_URL=https://mainnet.optimism.io
AVALANCHE_RPC_URL=https://api.avax.network/ext/bc/C/rpc
```

---

## Usage Guide

### Layer 1: Manual Forensics
```bash
# Profile a wallet
python wallet_investigator.py 0xADDRESS [chain]

# Trace funds (backward/forward)
python multi_hop_tracer.py 0xADDRESS backward 3 0.001 [chain]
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
