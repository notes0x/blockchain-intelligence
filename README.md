# blockchain-intelligence

Python toolkit for on-chain wallet investigation and fund tracing across EVM chains.

Built for blockchain intelligence analysis — not for hobbyists. Designed around the workflows used by professional investigation firms.

---

## Tools

### `wallet_investigator.py`
Full-stack wallet profiler. Given a wallet address, produces a structured intelligence report covering identity, volume, counterparties, risk flags, activity timeline, and transaction graph metrics.

### `multi_hop_tracer.py`
BFS-based multi-hop fund tracer. Follows ETH flows forward (where did money go?) or backward (where did money come from?) across multiple hops with intelligent halt logic to avoid expanding into exchanges, DeFi protocols, and high-volume infrastructure.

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

All chains use the single Etherscan V2 endpoint (`https://api.etherscan.io/v2/api`) routed by `chainid`. One API key covers everything.

---

## Installation

```bash
git clone https://github.com/notes0x/blockchain-intelligence.git
cd blockchain-intelligence
pip install -r requirements.txt
cp .env.example .env
# Edit .env and add your API keys
```

---

## Configuration

Copy `.env.example` to `.env` and fill in your keys:

```env
# Etherscan API V2 — single key covers all supported chains
ETHERSCAN_API_KEY=your_etherscan_api_key

# RPC endpoints
ALCHEMY_MAINNET_URL=https://eth-mainnet.g.alchemy.com/v2/your_key
BSC_RPC_URL=https://bsc-dataseed.binance.org/
POLYGON_RPC_URL=https://polygon-bor-rpc.publicnode.com
ARBITRUM_RPC_URL=https://arb1.arbitrum.io/rpc
BASE_RPC_URL=https://mainnet.base.org
OPTIMISM_RPC_URL=https://mainnet.optimism.io
AVALANCHE_RPC_URL=https://api.avax.network/ext/bc/C/rpc
```

RPC URLs for BSC, Polygon, Arbitrum, Base, Optimism, and Avalanche are free public endpoints — no account required. Only `ALCHEMY_MAINNET_URL` requires a key (free tier at alchemy.com).

---

## Usage

### Wallet Investigator

```bash
# Ethereum (default)
python tools/wallet_investigator.py 0xADDRESS

# Specific chain
python tools/wallet_investigator.py 0xADDRESS arbitrum
python tools/wallet_investigator.py 0xADDRESS polygon
```

**Output:**
- Intelligence report printed to terminal
- CSV exports saved to `0xADDRESS.../` folder:
  - `output_..._normal.csv` — all normal transactions
  - `output_..._internal.csv` — internal transactions
  - `output_..._erc20.csv` — ERC-20 token transfers

### Multi-Hop Tracer

```bash
# Backward trace — where did funding come from?
python tools/multi_hop_tracer.py 0xADDRESS backward 3 0.001

# Forward trace — where did funds go?
python tools/multi_hop_tracer.py 0xADDRESS forward 2 0.01

# On a specific chain
python tools/multi_hop_tracer.py 0xADDRESS backward 3 0.001 arbitrum
```

Arguments: `address direction max_depth min_eth [chain]`

**Output:**
- Hop-by-hop breakdown printed to terminal
- Exchange path analysis
- Edge list CSV saved to `0xADDRESS.../` folder

### Import as Module

```python
from tools.wallet_investigator import WalletInvestigator

inv    = WalletInvestigator(chain="ethereum")
report = inv.investigate("0xADDRESS")
inv.print_report(report)

# Access raw data
report["counterparties"]   # pandas DataFrame
report["graph"]            # networkx DiGraph
report["risk_flags"]       # list of dicts
report["raw_data"]         # normal / internal / erc20 DataFrames
```

```python
from tools.multi_hop_tracer import MultiHopTracer

tracer = MultiHopTracer(chain="ethereum")
result = tracer.trace("0xADDRESS", max_depth=3, direction="backward", min_eth=0.001)
tracer.print_trace(result)

# Detect peel chains
chains = tracer.detect_peel_chain(result["graph"], result["hops"])

# Find shared funders across a cluster
shared = tracer.find_shared_funders(["0xADDR1", "0xADDR2", "0xADDR3"])
```

---

## Intelligence Report Structure

```
IDENTITY        balance, nonce, contract status, ENS name, known label
ACTIVITY WINDOW first seen, last seen, active days
VOLUME          ETH in/out, internal flows, fees paid, unique tokens
COUNTERPARTIES  top funders, top recipients, bidirectional relationships
RISK FLAGS      automated heuristic detections (see below)
TIMELINE        monthly transaction bar chart
GRAPH SUMMARY   node/edge count, betweenness centrality
```

### Risk Flags

| Flag                        | Severity | Description                                              |
|-----------------------------|----------|----------------------------------------------------------|
| `MIXER_INTERACTION`         | High     | Direct transaction with known mixer (Tornado Cash etc.)  |
| `MIXER_INTERACTION_INTERNAL`| High     | Mixer interaction via internal transaction (contract-mediated) |
| `PASSTHROUGH_PATTERN`       | High     | >85% of inflows forwarded out, low nonce                 |
| `TRANSACTION_BURST`         | Medium   | 8+ transactions within a 60-minute window               |
| `SINGLE_FUNDER`             | Medium   | All ETH received from a single address                   |
| `LOW_NONCE`                 | Medium   | Wallet has sent ≤3 transactions total                    |
| `LIKELY_AUTOMATED`          | Medium   | Median interval between transactions <30 seconds         |

---

## Multi-Hop Tracer — Halt Logic

The tracer uses a cost-ordered halt hierarchy to avoid expanding into infrastructure nodes:

```
1. Known label match     → halt immediately, 0 API calls
2. ENS keyword match     → halt, 1 RPC call
3. High-volume contract  → halt if 10,000+ txs, 1 API call
4. High-volume wallet    → halt if nonce > 50,000, 1 RPC call
5. max_nodes limit       → stop BFS expansion
6. max_depth limit       → stop BFS expansion
```

Known halt categories: `cex`, `defi`, `bridge`, `mixer`

---

## Known Labels Database

`KNOWN_LABELS` in `wallet_investigator.py` contains labeled addresses across categories:

| Category | Examples                                                     |
|----------|--------------------------------------------------------------|
| `cex`    | Binance, Bybit, Coinbase, Kraken, OKX, Gate.io               |
| `defi`   | Uniswap V2/V3/Universal, 1inch, Curve, Aave, Compound, Lido  |
| `bridge` | Polygon Bridge, Stargate, Wormhole, LiFi, Relay Solver       |
| `mixer`  | Tornado Cash Router, 1/10/100 ETH pools                      |

Extend `KNOWN_LABELS` as you encounter new addresses in investigations. This is your primary intelligence asset — the more labels you add, the more useful every subsequent investigation becomes.

---

## Architecture

```
wallet_investigator.py
├── CHAIN_CONFIG          — chain IDs, RPC env vars, explorer names
├── KNOWN_LABELS          — labeled address database
├── KNOWN_SELECTORS       — function selector → human-readable name
├── EtherscanClient       — paginated API client with rate limiting
├── DataNormalizer        — raw API response → clean DataFrames
├── LabelEnricher         — address → label + ENS resolution
├── PatternDetector       — burst detection, interval analysis
├── GraphBuilder          — transaction graph + centrality metrics
└── WalletInvestigator    — main orchestration class

multi_hop_tracer.py
├── VolumeAwareEtherscanClient  — extends EtherscanClient with probe
├── NodeClassifier              — halt decision logic
├── MultiHopTracer              — BFS engine + analysis methods
```

---

## Requirements

```
web3>=6.0.0
pandas>=2.0.0
numpy>=1.24.0
networkx>=3.0
requests>=2.28.0
python-dotenv>=1.0.0
```

Python 3.10+ required (uses `match` type hints and `list[dict]` syntax).

---

## Notes

- All outputs are saved per-investigation into a folder named `0xADDRESS.../` in the working directory
- Checkpoint CSVs are written during pagination of large wallets — safe to delete after a run
- `KNOWN_LABELS` addresses are all lowercase — the scripts handle checksum conversion internally
- The `.env` file is gitignored — never commit API keys
- Investigation output CSVs are gitignored — never commit raw data
