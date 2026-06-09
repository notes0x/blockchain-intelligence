# Wallet Intelligence System — Gemini Code Assist Instructions

---

## What this project is

A production-grade on-chain blockchain forensics and intelligence platform.

It has two layers:

**Layer 1 — Investigation Tools (existing, stable)**
Two Python modules: `wallet_investigator.py` and `multi_hop_tracer.py`.
They share a common data layer. This is active financial crime investigation
software — correctness matters more than speed.

**Layer 2 — Intelligence Platform (new, being built)**
A system that monitors exchange flows, maintains a persistent entity
database, detects publishable onchain signals, and generates
Lookonchain-style tweet drafts automatically.
Full spec: `docs/BRIEF_PART1.md` and `docs/BRIEF_PART2.md`

---

## ════════════════════════════════════════════
## SECTION A — EXISTING FILES (wallet_investigator.py, multi_hop_tracer.py)
## ════════════════════════════════════════════

## Your role for existing files

You are the **in-editor specialist**. You handle contained, well-defined
tasks where the file is already open in front of you. You do NOT make
cross-file architectural decisions. You do NOT redesign existing logic.
You make precise additions to open files and nothing else.

Another agent (Claude Code / Opus) has already done or will do the
architectural work. Your job is accurate execution of clearly scoped
tasks.

## ⚠️ The one rule that overrides everything else for existing files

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

## Your specific tasks for existing files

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

## What you must never touch in existing files

- `DataNormalizer` — schema is frozen, do not add or rename columns
- `EtherscanClient._paginate()` — pagination is stable
- `PatternDetector` — no changes needed
- Any existing `KNOWN_LABELS` entry — only add, never modify
- `BRIDGE_CONTRACTS` — only Opus modifies this
- `NodeClassifier.classify()` — halt hierarchy order is intentional
- Any existing `print_report()` or `print_trace()` section

---

## ════════════════════════════════════════════
## SECTION B — NEW INTELLIGENCE PLATFORM (build from spec)
## ════════════════════════════════════════════

## Your role for new files

For all new files listed below, you are the **full builder**.
You have complete scope to create, architect, and implement.
Read the full spec before writing any code.

**Before starting any new file, read in this order:**
1. `docs/BRIEF_PART1.md` — architecture, schema, all module specs, build order
2. `docs/BRIEF_PART2.md` — prompt templates, API specs, test fixtures, edge cases

## Integration with existing tools

The new platform integrates with existing tools via **direct imports**,
not subprocess calls. This is possible because everything lives in the
same project.

```python
# enrichment.py — correct integration pattern
from wallet_investigator import WalletInvestigator
from multi_hop_tracer import MultiHopTracer

# Use them directly when needed:
investigator = WalletInvestigator(address)
findings = investigator.run()
# Write findings to entity store
```

Never use subprocess.run() to call wallet_investigator.py or
multi_hop_tracer.py. Always import directly.

## New files to build (in this order)

```
db/schema.sql
db/seeds/known_exchanges.sql
core/__init__.py
core/config.py
core/database.py
core/models.py
entity_manager.py
flow_classifier.py
dune_connector.py
signal_engine.py
prompts/pattern_a_cex_withdrawal_hold.txt
prompts/pattern_b_cex_to_cex.txt
prompts/pattern_c_cex_dex_hold.txt
prompts/pattern_d_cex_dex_cex.txt
prompts/pattern_e_cex_defi.txt
prompts/pattern_f_accumulation_series.txt
prompts/pattern_g_dormant_activation.txt
tweet_generator.py
enrichment.py
draft_queue.py
main.py
tests/test_flow_classifier.py
tests/test_signal_engine.py
tests/test_tweet_generator.py
README.md
```

## Current build status

Update this checklist as each step is completed:

- [x] Step 1 — Foundation (schema.sql, seeds, core/)
- [x] Step 2 — Entity Manager
- [x] Step 3 — Flow Classifier
- [x] Step 4 — Dune Connector
- [x] Step 5 — Signal Engine
- [x] Step 6 — Tweet Generator (prompts + generator)
- [x] Step 7 — Enrichment
- [x] Step 8 — Draft Queue
- [x] Step 9 — Integration + main.py
- [x] Step 10 — Tests

## Hard constraints for new files

These override anything else:

1. **No ORM.** Raw psycopg2 only. No SQLAlchemy, no Django ORM.
2. **No web framework.** CLI only. No Flask, FastAPI, Django.
3. **No async/await.** Synchronous code only. httpx sync client.
4. **No auto-publishing.** Tweets are drafts only. Never auto-post.
5. **No auto-entity-merging.** Entity merges are human CLI actions only.
6. **No hardcoded secrets.** All API keys via .env only.
7. **Addresses always lowercase.** Normalize on every insert.
8. **Never delete records.** Mark inactive/superseded. History is permanent.
9. **No subprocess calls** to wallet_investigator.py or multi_hop_tracer.py.
   Import them directly.

## Starting a new session on the intelligence platform

Tell Gemini at the start of each session:
> "Read docs/BRIEF_PART1.md and docs/BRIEF_PART2.md.
>  We are currently on Step [X]. Continue from where we left off."

---

## Code style (applies to all files)

- Match the existing style exactly: 4-space indent, snake_case, type
  hints where already used, docstrings in the existing format
- Comments use `# ──` section dividers for new blocks, matching style
- New classes go at the bottom of the file, above `__main__`
- All new methods in existing files marked with `# NEW: [FeatureName]`
- New standalone files do not need the `# NEW:` marker

## Flash-Lite specific guidance

If you are Flash-Lite: your job is autocomplete, inline suggestions,
and explaining specific code snippets only. Do not attempt to write
new classes or methods independently. Suggest completions and let
the developer review before accepting. When in doubt, do less.
This applies to both existing files and new intelligence platform files.