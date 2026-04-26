# Engineering Brief — Wallet Intelligence System: Feature Additions

---

## 1. What You Are Working On

You are being asked to extend an existing **on-chain blockchain forensics and fund-tracing system** built in Python. This system is used for serious financial crime investigations — the kind that produce evidence for law enforcement referrals, sanctions compliance reviews, and civil litigation. Think of it as a self-hosted, zero-cost alternative to tools like Chainalysis Reactor or TRM Labs.

The system consists of two production-grade Python modules:

- **`wallet_investigator.py`** — The core investigation class. Given a wallet address, it collects all normal, internal, and ERC-20 transactions via the Etherscan V2 API, enriches every counterparty address with known labels (CEX, DeFi, bridge, mixer), computes a full balance sheet and volume breakdown, builds a NetworkX transaction graph, detects behavioural patterns (bursts, automation, timing concentration), identifies cross-chain bridge deposits, and surfaces a structured list of risk flags. Supports Ethereum, BSC, Polygon, Arbitrum, Base, Optimism, and Avalanche in its `CHAIN_CONFIG` — however, see the API tier constraint below for which chains are actually queryable under the current free plan.

- **`multi_hop_tracer.py`** — A BFS-based multi-hop fund tracer. Starting from a seed wallet, it follows ETH and ERC-20 flows forward or backward across multiple wallet hops. It has a five-level halt hierarchy to avoid recursing into high-volume infrastructure (exchanges, DEX routers, etc.), detects spoof/homoglyph tokens, identifies peel chains, finds all paths to exchange endpoints, handles cross-chain bridge handoffs (Stage 2 for canonical bridges), and exports graph data alongside CSV outputs.

Both modules share a common data layer: `EtherscanClient`, `DataNormalizer`, `LabelEnricher`, `BridgeDetector`, `PatternDetector`, `GraphBuilder`, and `KNOWN_LABELS` / `BRIDGE_CONTRACTS` / `KNOWN_SELECTORS` dictionaries.

**All external data sources used must be free — no paid APIs, no subscriptions, no usage-gated keys.** The system already uses the free Etherscan V2 API (one key covers all supported chains), free Alchemy RPC endpoints, and the public Web3.py library.

> **⚠️ Critical API Tier Constraint — Read Before Touching Any Chain Logic:**
> The Etherscan V2 free plan only activates data access for **Ethereum, Arbitrum, and Polygon**. BSC, Base, Optimism, and Avalanche all require a paid Etherscan plan and are **not currently available**. This means:
> - Do not add logic that assumes BSC, Base, Optimism, or Avalanche API calls will succeed.
> - Any feature that queries a destination chain (e.g. Feature 5 — bridge correlation) must check that the target chain is within `{"ethereum", "arbitrum", "polygon"}` before making any API call, and must skip gracefully with a clear log message for all other chains.
> - The `CHAIN_CONFIG` dictionary in `wallet_investigator.py` may define these chains, and that is fine — their config entries serve RPC and label purposes. What must not happen is any new code treating their Etherscan endpoints as functional.
> - Do not remove BSC, Base, Optimism, or Avalanche from `CHAIN_CONFIG` — doing so would break existing RPC-only functionality for those chains. Simply gate all new Etherscan API calls behind a chain allowlist check.

---

## 2. Your First Mandatory Step — Full Project Scope

**Before writing a single line of new code**, you must:

1. Read both `wallet_investigator.py` and `multi_hop_tracer.py` in their entirety.
2. Map every class, every method, every shared constant, and every inter-module import.
3. Identify all existing integration points: which classes call which, which constants are shared, which DataFrames flow between methods, and what the expected column schemas are at each stage.
4. Note all existing risk flag rules, halt hierarchy levels, and the exact logic in `BridgeDetector.detect()`, `NodeClassifier.classify()`, and `PatternDetector`.
5. Run a mental regression test: for each feature you are about to add, confirm the exact line(s) of existing code it touches and why those touches cannot break existing behaviour.

Do not proceed to implementation until this scoping is complete. Output a brief internal summary of what you found before writing any code — this confirms you have read the system, not skimmed it.

---

## 3. Engineering Standards — Non-Negotiable

You are building this as a senior engineer at a Tier 1 investigation firm would. These standards apply to every line you write:

- **Additive only.** You may add new classes, new methods, new constants, and new optional parameters with safe defaults. You must not rename, restructure, remove, or alter the logic of any existing class, method, or constant unless a targeted bug fix is explicitly required for a new feature to work — and even then, document the change precisely.
- **Backward-compatible signatures.** Every new parameter added to an existing method must have a safe default so all existing call sites continue to work without modification.
- **Fail-safe, never fail-hard.** Every new external call (HTTP, file download, filesystem) must be wrapped in try/except. If a new feature fails (e.g. price oracle is down, sanctions file not yet downloaded), the system must continue and log a clear warning. It must never crash the trace or investigation run.
- **Local caching is mandatory** for any data fetched from an external source (prices, sanctions lists). Use JSON files in a `_cache/` subdirectory relative to the script. Cache must have a configurable TTL (default: 24 hours for prices, 6 hours for sanctions). Never re-fetch data that is still fresh.
- **No new required dependencies beyond what pip can install for free.** Use `requests`, `pandas`, `networkx`, `web3`, `python-dotenv` — all already present. New pip packages (`reportlab`, `python-docx`) are acceptable if free and open-source. List them at the top of the file in a comment block: `# New dependencies: pip install reportlab python-docx`.
- **Column schema discipline.** If a new feature adds columns to an existing DataFrame (e.g. adding `usd_value` to the normal txs DataFrame), do so only in the enrichment step, never in `DataNormalizer`. The normalizer's output schema must remain stable.
- **Constants stay centralised.** Any new address lists (Railgun, Aztec, Umbra, OFAC-sourced addresses) must be added to `KNOWN_LABELS` in `wallet_investigator.py` following the exact existing format. Do not create parallel label dictionaries in other files.
- **Output directory convention.** All new file outputs (GEXF graphs, PDF reports, sanctions cache, price cache) must follow the existing convention: written to a per-investigation subdirectory named `{address[:8]}...{address[-4:]}` relative to the script directory, except cache files which go to `_cache/`.

---

## 4. Features to Add — Implementation Specifications

Implement all eight features below. They are ordered from least to most integration risk. Complete and test each before moving to the next.

---

### Feature 1 — Aztec / Railgun / Privacy Protocol Detection

**What:** Extend the existing mixer detection to cover ZK-based privacy protocols used as Tornado Cash alternatives post-sanction.

**How:** Research and add the following contract addresses to `KNOWN_LABELS` in `wallet_investigator.py` under `category: "mixer"`:
- Railgun: Proxy contract, Relay Adapt contract, all versioned deployment addresses on Ethereum mainnet
- Aztec Connect: RollupProcessor contract address
- Umbra Protocol: Stealth Key Registry, Umbra Router
- Privacy Pools (Vitalik-endorsed): deposit contract addresses

Use the exact same dict format as existing Tornado Cash entries:
```python
"0xADDRESS": {"label": "Railgun Proxy", "category": "mixer"},
```

**Integration check:** The existing `MIXER_INTERACTION` and `MIXER_INTERACTION_INTERNAL` risk flags in `get_risk_flags()` will fire automatically for these addresses — no flag logic changes needed. Verify this by tracing the code path from `KNOWN_LABELS` → `LabelEnricher.lookup()` → `get_risk_flags()`.

**Output change:** None. Existing report format unchanged.

---

### Feature 2 — OFAC / UN Sanctions Screening

**What:** A `SanctionsChecker` class that downloads the OFAC SDN list (free public CSV at `https://www.treasury.gov/ofac/downloads/sdn.csv`), extracts all Ethereum addresses, caches them locally, and cross-references every discovered address during a trace or investigation.

**Class definition:**
```python
class SanctionsChecker:
    def __init__(self, cache_dir: str = None, ttl_hours: int = 6): ...
    def _refresh_if_stale(self): ...          # download + cache SDN CSV
    def is_sanctioned(self, address: str) -> dict: ...  # returns {hit: bool, entity: str, program: str}
    def check_df(self, df: pd.DataFrame, address_col: str) -> pd.DataFrame: ...  # adds sanctioned_hit, sanctioned_entity cols
    def degrees_from_sanctioned(self, G: nx.DiGraph, address: str) -> int: ...  # BFS distance to nearest sanctioned node
```

**Integration points:**
- In `WalletInvestigator.get_risk_flags()`: after the existing mixer check, instantiate `SanctionsChecker` and check the target address and all counterparties. Add a `SANCTIONS_HIT` flag (severity: `"critical"`) if the target is directly sanctioned, and `SANCTIONS_PROXIMITY` flag (severity: `"high"`) if any counterparty is sanctioned.
- In `MultiHopTracer.trace()`: after BFS completes, run `sanctions_checker.check_df(hops_df, "address")` and annotate each hop. Add a `sanctioned` column to `hops_df`.
- In `WalletInvestigator.print_report()` and `MultiHopTracer.print_trace()`: add a `SANCTIONS SCREENING` section that lists any hits with entity name and OFAC program.

**Fail-safe:** If the SDN download fails and no cache exists, log a warning and skip screening — do not abort the investigation.

---

### Feature 3 — DefiLlama USD Price Oracle

**What:** A `PriceOracle` class that fetches historical token prices from DefiLlama's free, keyless API (`https://coins.llama.fi/prices/historical/{timestamp}/ethereum:{contract_address}`) and caches results locally.

**Class definition:**
```python
class PriceOracle:
    def __init__(self, cache_dir: str = None, ttl_hours: int = 24): ...
    def get_eth_price(self, timestamp: pd.Timestamp) -> float | None: ...
    def get_token_price(self, contract_address: str, timestamp: pd.Timestamp) -> float | None: ...
    def enrich_normal_txs(self, df: pd.DataFrame) -> pd.DataFrame: ...   # adds usd_value col
    def enrich_erc20_txs(self, df: pd.DataFrame) -> pd.DataFrame: ...    # adds usd_value col
```

**Cache strategy:** Cache key = `f"{contract_address}:{timestamp.date()}"`. Store in `_cache/prices.json` as a flat dict. A daily granularity is sufficient for investigation use — do not fetch per-block prices.

**Integration points:**
- In `WalletInvestigator.investigate()`: after data collection, optionally enrich DataFrames if `enrich_usd=True` parameter is passed (default `False` to preserve existing behaviour for users who don't need it).
- In `WalletInvestigator.get_volume()`: if USD data is available, add `eth_in_usd`, `eth_out_usd` to the returned dict.
- In `WalletInvestigator.print_report()`: if USD values are present, display them in parentheses alongside ETH values — e.g. `ETH In: 0.83000 (~$2,100 USD)`.
- In `WalletInvestigator.get_balance_sheet()`: add USD equivalents to all balance sheet fields.
- Do NOT add `enrich_usd` to `MultiHopTracer` in this pass — BFS is already API-intensive. Flag it as a future addition.

**Fail-safe:** If DefiLlama returns no price for a given token/timestamp, set `usd_value = None` and continue. Never block a trace on a price fetch failure.

---

### Feature 4 — Heuristic Address Clustering

**What:** A `ClusterAnalyzer` class that applies the common-input-ownership heuristic to group wallets likely controlled by the same entity, using transaction data already collected during a trace.

**Class definition:**
```python
class ClusterAnalyzer:
    def __init__(self, enricher: LabelEnricher): ...
    def build_clusters(self, internal_df: pd.DataFrame) -> dict[str, int]: ...
    # Returns {address: cluster_id}. Two addresses share a cluster if they
    # both appear as `from` in internal txs of the same parent tx hash.
    def taint_clusters(self, clusters: dict, known_bad: set[str]) -> set[int]: ...
    # Returns cluster IDs that contain at least one known bad address.
    def cluster_report(self, clusters: dict, hops_df: pd.DataFrame) -> pd.DataFrame: ...
    # Returns DataFrame: cluster_id, addresses, contains_known_bad, size
```

**Integration points:**
- In `MultiHopTracer.trace()`: after BFS completes, collect all internal tx DataFrames across hops and pass them to `ClusterAnalyzer.build_clusters()`. Add a `cluster_id` column to `hops_df`.
- In `MultiHopTracer.print_trace()`: add a `CLUSTER ANALYSIS` section listing any multi-address clusters, flagging those that contain a known bad address.
- The existing `find_shared_funders()` method must remain unchanged — `ClusterAnalyzer` is a complementary addition, not a replacement.

---

### Feature 5 — Stage 3 Bridge Correlation (Amount + Timing)

**What:** Extend `BridgeDetector` with a `correlate_third_party()` method that, for each bridge event where `match_method == "amount_timing"`, queries the destination chain's Etherscan-compatible API for inbound transactions to the same wallet address within a configurable time window and amount tolerance.

**Method signature:**
```python
def correlate_third_party(
    self,
    bridge_df: pd.DataFrame,
    etherscan_clients: dict[str, EtherscanClient],
    # keys are chain names e.g. {"arbitrum": EtherscanClient(chain="arbitrum")}
    time_window_hours: int = 4,
    amount_tolerance: float = 0.15,  # tighter than Stage 1 — 15% for same-amount matching
) -> pd.DataFrame:
    # Returns bridge_df with new columns: correlated (bool), dest_tx_hash,
    # dest_timestamp, dest_amount, dest_chain_confirmed
```

**Logic:** For each row in `bridge_df` where `match_method == "amount_timing"` and `destination_chain != "multi"`: query the destination chain for incoming transactions to `wallet` within `[timestamp - 30min, timestamp + time_window_hours]`. Match on amount ± `amount_tolerance`. If matched, mark as correlated and record the destination tx hash.

> **⚠️ Chain Allowlist enforcement for this feature:** Only attempt cross-chain Etherscan queries for `destination_chain` values within `{"ethereum", "arbitrum", "polygon"}`. For any other chain (BSC, Base, Optimism, Avalanche), log a clear message — e.g. `"[chain_handoff] Skipping {chain} — not available on free Etherscan plan"` — and mark the bridge event as `correlated = False` with `dest_chain_confirmed = "unsupported_on_free_plan"`. Do not raise an exception and do not attempt the API call.

**Integration points:**
- Add `correlate_third_party()` to the existing `BridgeDetector` class. Do not modify `detect()` or `print_report()`.
- In `MultiHopTracer.chain_handoff()`: after same-address handoffs, call `correlate_third_party()` for remaining `amount_timing` events if destination-chain clients are available.
- `correlate_third_party()` must gracefully skip any chain for which no `EtherscanClient` is provided.

---

### Feature 6 — Graph Export (GEXF + GraphML)

**What:** Add a `export_graph()` method to `GraphBuilder` that exports the NetworkX graph with full node attribution for import into Gephi, Maltego Community Edition, or i2 Analyst's Notebook.

**Method signature:**
```python
@staticmethod
def export_graph(
    G: nx.DiGraph,
    output_dir: str,
    filename_stem: str,
    formats: list[str] = ["gexf", "graphml"],
    hops_df: pd.DataFrame = None,  # if provided, merges eth_in/eth_out/classification onto nodes
) -> list[str]:  # returns list of file paths written
```

**Node attributes to embed before export:**
- `label` (from LabelEnricher cache)
- `classification` (wallet / cex / defi / mixer / bridge / unknown_contract)
- `eth_in`, `eth_out` (from hops_df if provided)
- `is_cex`, `is_mixer`, `is_sanctioned` (booleans)
- `cluster_id` (if ClusterAnalyzer has been run)

**Integration points:**
- In `WalletInvestigator.investigate()`: call `GraphBuilder.export_graph()` at the end and save paths to the report dict under `"graph_exports"`.
- In `MultiHopTracer.trace()`: same — call `export_graph()` and include in the result dict.
- In both `print_report()` and `print_trace()`: print the exported file paths at the end of the report.
- In the `if __name__ == "__main__"` blocks of both files: the export is already triggered via `investigate()` / `trace()` — no additional code needed there.

---

### Feature 7 — Automated PDF Intelligence Report

**What:** A `ReportExporter` class that generates a formatted PDF intelligence report from the output of `WalletInvestigator.investigate()` or `MultiHopTracer.trace()`.

**New dependency:** `pip install reportlab`. Add to top-of-file comment: `# New dependency: pip install reportlab`.

**Class definition:**
```python
class ReportExporter:
    def __init__(self, output_dir: str): ...
    def export_investigation(self, report: dict, chain_cfg: dict) -> str: ...
    # Returns path to generated PDF
    def export_trace(self, result: dict, chain_cfg: dict) -> str: ...
    # Returns path to generated PDF
```

**PDF structure for `export_investigation()`:**
1. Cover page: target address, chain, generation timestamp, classification, known label
2. Executive summary: 3–5 sentence plain-English summary auto-generated from the risk flags and balance sheet
3. Balance sheet table: colour-coded (red for mixer flows, amber for unknown, green for labelled CEX/DeFi)
4. Risk flags table: severity column colour-coded (critical = dark red, high = red, medium = amber)
5. Top counterparties table: top 10 funders and top 10 recipients
6. Activity timeline: monthly tx count and volume bar chart (use ReportLab's drawing API — no matplotlib dependency)
7. Cross-chain bridge events table (if any)
8. Raw transaction appendix: first 200 rows of normal txs as a table

**PDF structure for `export_trace()`:**
1. Cover page: seed address, chain, direction, depth, generation timestamp
2. Summary statistics table
3. Hop-by-hop table: address, depth, classification, ETH in/out, halt reason
4. Risk/sanction flags section
5. Token flow summary table (signal tokens only)
6. Exchange paths section
7. Bridge events section
8. Graph export notice with file path

**Integration points:**
- In `WalletInvestigator.investigate()`: add optional parameter `export_pdf: bool = False`. If True, instantiate `ReportExporter` and call `export_investigation()`. Add `"pdf_report"` key to the returned report dict.
- In `MultiHopTracer.trace()`: same pattern with `export_pdf: bool = False`.
- In the `if __name__ == "__main__"` blocks: pass `export_pdf=True` by default so CLI runs always generate a report.

**Fail-safe:** If `reportlab` is not installed, catch `ImportError`, print a clear install instruction, and continue without generating the PDF.

---

### Feature 8 — Mempool Monitoring

**What:** A `MempoolWatcher` class that subscribes to pending transactions via Alchemy's free WebSocket endpoint and fires alerts when any address in a user-defined watchlist appears as `from` or `to` in a pending transaction.

**New dependency:** None. `web3.py` already supports WebSocket providers. Alchemy free tier includes WebSocket access — the user already has an Alchemy key configured.

**Class definition:**
```python
class MempoolWatcher:
    def __init__(self, wss_url: str, watchlist: list[str]): ...
    def start(
        self,
        on_alert: callable = None,
        # signature: on_alert(tx: dict, matched_address: str, direction: str)
        # If None, prints to stdout.
        log_file: str = None,  # optional path to append alerts as JSON lines
    ): ...
    # Blocking. Run in a thread: threading.Thread(target=watcher.start, daemon=True).start()
    def stop(self): ...
    def add_to_watchlist(self, address: str): ...
    def remove_from_watchlist(self, address: str): ...
```

**Alert format (printed and logged):**
```
[MEMPOOL ALERT] 2025-04-25 14:32:11 UTC
  Address  : 0x8924b17fd7512953949de703a7c97484e66e0bec  (direction: FROM)
  To       : 0x28c6c06298d514db089934071355e5743bf21d60  (Binance Hot Wallet 14)
  Value    : 1.24300 ETH
  Gas Price: 18.4 gwei
  Tx Hash  : 0x...
  Status   : PENDING
```

**Integration points:**
- `MempoolWatcher` is standalone — it does not integrate into `investigate()` or `trace()` because those are synchronous batch processes. It is designed to run alongside them.
- Add a CLI entry point in `multi_hop_tracer.py`: `python multi_hop_tracer.py watch <address1> [address2 ...]` starts the watcher on those addresses.
- Add a convenience method to `WalletInvestigator`: `def get_watchlist(self, report: dict) -> list[str]` — extracts all discovered addresses from a report and returns them as a watchlist for `MempoolWatcher`.

**Fail-safe:** If the WebSocket connection drops, implement exponential backoff reconnection (5s, 10s, 20s, 40s, max 60s). Log each reconnection attempt. Never crash silently.

---

## 5. Testing Protocol

After implementing all features, perform the following checks before considering the work complete:

1. **Regression test:** Run `wallet_investigator.py` on a known address (e.g. the existing `0xc7A253fD3C61CF69d043e6184c107dF4E29475B5`) with no new optional flags enabled. The output must be byte-for-byte identical to the pre-modification output for all sections that predate these changes.

2. **Feature smoke test:** Run with all new features enabled on the same address. Confirm each new section appears in the report without errors.

3. **Fail-safe test:** Temporarily point the DefiLlama URL at an invalid endpoint and confirm the investigation still completes with a warning, not a crash. Repeat for the sanctions download.

4. **Import test:** Confirm `from wallet_investigator import WalletInvestigator` and `from multi_hop_tracer import MultiHopTracer` still work with zero changes to the import line.

5. **Schema test:** Print `hops_df.columns.tolist()` before and after the trace. The columns that existed before must still exist, in the same position. New columns may be appended.

---

## 6. Deliverables

- Modified `wallet_investigator.py` — all changes clearly marked with `# NEW: [FeatureName]` inline comments
- Modified `multi_hop_tracer.py` — same comment convention
- `requirements_additions.txt` — only the net-new pip packages required (i.e. `reportlab`, `python-docx` if used)
- A brief change log at the top of each modified file listing what was added, what was not touched, and why

Do not deliver a rewrite. Deliver a surgical extension.