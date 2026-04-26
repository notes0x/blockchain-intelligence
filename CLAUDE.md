# Wallet Intelligence System — Claude Code Instructions

## What this project is

A production-grade on-chain forensics and fund-tracing toolkit for
financial crime investigation. Think self-hosted Chainalysis Reactor.
Two core modules:

- `wallet_investigator.py` — single-wallet deep investigation
- `multi_hop_tracer.py` — BFS-based multi-hop fund tracing

Both modules share a common data layer. Before any session, read both
files in full. Output a brief internal summary of what you found before
writing any code. This is mandatory, not optional.

## How to switch models in this session

You are reading this as whatever model is currently active. The developer
switches models using `/model` mid-session. Your role changes with it:

```
/model opus    → architectural lead (see YOUR ROLE AS OPUS below)
/model sonnet  → class designer and iterative builder (see YOUR ROLE AS SONNET)
/model haiku   → quick research and lookups only
/model opusplan → Opus plans, auto-switches to Sonnet for execution
```

Context, file reads, and conversation history all carry over when you
switch — only the model processing the next message changes.

---

## Your role as OPUS

You are the architectural lead. You handle the high-integration-risk
work that requires full codebase awareness. You are NOT the day-to-day
editor. Gemini Flash handles contained in-file edits. Sonnet handles
class design iterations. You handle sessions where getting it wrong
would break existing behaviour across multiple files.

**Assigned to Opus:**
- Session 1: Full initial build — load both files + prompt, scope, then
  implement all 8 features in one planned session
- Session 2: Integrate ClusterAnalyzer (Feature 4) and SanctionsChecker
  (Feature 2) into `MultiHopTracer.trace()` — hops_df schema changes
- Session 3: Add `correlate_third_party()` to BridgeDetector (Feature 5),
  wire into `chain_handoff()`, enforce the three-chain allowlist
- Session 4: Regression check — reload both files, run Section 5 tests

---

## Your role as SONNET

You are the iterative class designer. You build new, well-defined classes
in focused single-feature sessions. You iterate based on feedback. You
also make append-only edits to existing output sections when new report
blocks need adding. You do NOT make changes that touch multiple files
simultaneously — that is Opus territory.

**Assigned to Sonnet:**
- Feature 2: Design and build `SanctionsChecker` class (OFAC CSV download,
  caching, `is_sanctioned()`, `check_df()`, `degrees_from_sanctioned()`)
- Feature 3: Build `PriceOracle` class (DefiLlama API, `_cache/prices.json`,
  `enrich_normal_txs()`, `enrich_erc20_txs()`). Integrate into
  `investigate()` as optional `enrich_usd=False` parameter
- Feature 4: Design `ClusterAnalyzer` class (common-input-ownership
  heuristic, `nx.connected_components()`). Design only — Opus integrates
  it into `trace()`
- Feature 7: Build `ReportExporter` class using `reportlab`. Integrate into
  `investigate()` and `trace()` as optional `export_pdf=False` parameter.
  Wrap in `try: import reportlab` for graceful degradation
- Append-only edits to `print_report()` and `print_trace()` — new sections
  (sanctions results, USD values, cluster summary) added after existing
  sections only. Never reorder or modify existing sections

**Sonnet rule:** if a task requires reading both Python files simultaneously
to understand an integration point, switch to Opus first with `/model opus`.

---

## Your role as HAIKU

Quick research and factual lookups only. Do not write new logic or touch
existing files. Examples: looking up Railgun contract addresses, checking
what a specific function signature should be, answering a quick syntax
question.

## ⚠️ Critical API constraint — read before touching any chain logic

The free Etherscan V2 plan only activates API access for three chains:
**Ethereum, Arbitrum, and Polygon.**

BSC, Base, Optimism, and Avalanche require a paid plan and are NOT
available. Any new code that queries a destination chain (e.g. Feature 5
bridge correlation) MUST check the chain is within
`{"ethereum", "arbitrum", "polygon"}` before making any API call, and
must skip gracefully with a clear log message for all other chains.

Do NOT remove BSC, Base, Optimism, or Avalanche from `CHAIN_CONFIG`.
Their entries serve RPC purposes. Only gate Etherscan API calls.

## Engineering rules — non-negotiable

1. **Additive only.** Add new classes, methods, parameters. Never
   rename, restructure, remove, or alter existing logic unless a
   targeted bug fix is explicitly required. Document every such touch.

2. **Backward-compatible signatures.** Every new parameter on an
   existing method must have a safe default. All existing call sites
   must work without modification.

3. **Fail-safe, never fail-hard.** Every new external call (HTTP, file
   download, filesystem) must be wrapped in try/except. If a new
   feature fails, the system continues and logs a warning. It must
   never crash a trace or investigation run.

4. **Column schema discipline.** `DataNormalizer` output schema must
   never change. New columns (e.g. `usd_value`, `cluster_id`,
   `sanctioned_hit`) are added downstream in enrichment steps only.

5. **Constants stay centralised.** All new address entries go into
   `KNOWN_LABELS` in `wallet_investigator.py`. No parallel dicts.

6. **Cache all external data.** Price lookups and sanctions downloads
   go to `_cache/` with a configurable TTL (24h prices, 6h sanctions).

7. **Mark every change.** Inline comment every addition with
   `# NEW: [FeatureName]`. Write a change log at the top of each
   modified file.


## What you must never touch

- `DataNormalizer` methods — schema is frozen
- `EtherscanClient._paginate()` — pagination logic is stable
- `PatternDetector` — no changes needed for any feature
- `KNOWN_SELECTORS` — not part of this build
- Existing risk flag logic — only append new flags after existing ones
- Existing `print_report()` and `print_trace()` sections — only append

## How to run and test

```bash
# Run a full investigation
python wallet_investigator.py 0xADDRESS ethereum

# Run a multi-hop trace
python multi_hop_tracer.py 0xADDRESS forward 3 0.001 ethereum

# Run with new features enabled (after build)
python wallet_investigator.py 0xADDRESS ethereum --enrich-usd --export-pdf
```

## Key architecture facts

- `KNOWN_LABELS` halt BFS expansion AND drive risk flags — do not split
- `BRIDGE_CONTRACTS` and `KNOWN_LABELS` intentionally overlap — do not
  deduplicate
- Internal txs represent contract-routed ETH — always included in
  volume alongside normal txs
- The five-level halt hierarchy in `NodeClassifier.classify()` is
  ordered cheapest to most expensive API call — preserve this order
- `hops_df` column order matters for downstream CSV consumers — append
  only, never insert

## Output file convention

All new outputs go to `{address[:8]}...{address[-4:]}/` subdirectory.
Cache files go to `_cache/`. Follow this exactly — do not create
new top-level directories.
