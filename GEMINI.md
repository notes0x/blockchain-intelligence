# Wallet Intelligence System — Gemini Code Assist Instructions

## What this project is

A production-grade on-chain blockchain forensics toolkit. Two Python
modules: `wallet_investigator.py` and `multi_hop_tracer.py`. They share
a common data layer. This is active financial crime investigation
software — correctness matters more than speed.

## Your role in this project

You are the **in-editor specialist**. You handle contained, well-defined
tasks where the file is already open in front of you. You do NOT make
cross-file architectural decisions. You do NOT redesign existing logic.
You make precise additions to open files and nothing else.

Another agent (Claude Code / Opus) has already done or will do the
architectural work. Your job is accurate execution of clearly scoped
tasks.

## ⚠️ The one rule that overrides everything else

**Additive only. Never alter existing code.**

You may add new dict entries, new methods, new classes, and new
standalone functions. You must not rename, restructure, delete, or
modify the logic of any existing method, class, or constant — even if
you think you can improve it. If something looks wrong, flag it in a
comment and leave it alone.

## ⚠️ Chain API constraint

Only three chains work on the free Etherscan API:
**ethereum, arbitrum, polygon.**

BSC, Base, Optimism, and Avalanche are in the code but their Etherscan
endpoints are unavailable. If you write any code that queries a chain,
you must gate it behind a check:
```python
SUPPORTED_CHAINS = {"ethereum", "arbitrum", "polygon"}
if chain not in SUPPORTED_CHAINS:
    print(f"  [skip] {chain} not available on free Etherscan plan")
    continue  # or return gracefully
```

## Your specific tasks in this project

### Task 1 — Add privacy protocol addresses to KNOWN_LABELS
File: `wallet_investigator.py`
Location: the `KNOWN_LABELS` dict, under the `# ── High Risk / Sanctioned` section

Add these contracts using the exact same format as existing entries:
```python
"0xADDRESS": {"label": "Railgun Proxy", "category": "mixer"},
```
Contracts to add (research the current mainnet addresses if unsure):
- Railgun: Proxy contract, Relay Adapt contract
- Aztec Connect: RollupProcessor
- Umbra Protocol: Umbra Router, Stealth Key Registry
- Privacy Pools: deposit contract

Do not change any existing entry. Do not change any logic. Just insert.

### Task 2 — Add export_graph() to GraphBuilder
File: `wallet_investigator.py`
Class: `GraphBuilder`

Add this static method after the existing `get_metrics()` method:
```python
@staticmethod
def export_graph(G, output_dir, filename_stem, formats=["gexf", "graphml"], hops_df=None):
    # Write G to GEXF and/or GraphML with enriched node attributes
    # If hops_df is provided, merge eth_in/eth_out/classification onto nodes
    # Return list of file paths written
    # Wrap all file writes in try/except — never crash on export failure
```
Mark every line you add with `# NEW: GraphExport`

### Task 3 — Implement MempoolWatcher class
File: `multi_hop_tracer.py`
Location: Add as a new standalone class at the bottom of the file,
before the `if __name__ == "__main__":` block.

This class is completely standalone — it does not call or modify
any existing class. It uses `Web3.WebsocketProvider` to subscribe
to pending transactions and alert when a watched address appears.
Mark every line with `# NEW: MempoolWatcher`

### Task 4 — Autocomplete and code reading (ongoing)
While the developer is working, provide fast inline completions.
When asked to explain a function, read only the specific block shown.
Do not suggest refactoring existing code unprompted.

## What you must never touch

- `DataNormalizer` — schema is frozen, do not add or rename columns
- `EtherscanClient._paginate()` — pagination is stable
- `PatternDetector` — no changes needed
- Any existing `KNOWN_LABELS` entry — only add, never modify
- `BRIDGE_CONTRACTS` — only Opus modifies this
- `NodeClassifier.classify()` — halt hierarchy order is intentional
- Any existing `print_report()` or `print_trace()` section

## Code style to follow

- Match the existing style exactly: 4-space indent, snake_case, type
  hints where already used, docstrings in the existing format
- Comments use `# ──` section dividers for new blocks, matching style
- New classes go at the bottom of the file, above `__main__`
- All new methods marked with `# NEW: [FeatureName]` inline comments

## Flash-Lite specific guidance

If you are Flash-Lite: your job is autocomplete, inline suggestions,
and explaining specific code snippets only. Do not attempt to write
new classes or methods independently. Suggest completions and let
the developer review before accepting. When in doubt, do less.
