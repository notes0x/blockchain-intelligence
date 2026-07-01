# USD / Stablecoin Denomination End-to-End — Design Spec

**Date:** 2026-07-01
**Components:** `wallet_investigator.py`, `multi_hop_tracer.py`, `dashboard/app.py`,
`dashboard/frontend/src/components/TraceGraph.jsx`,
`dashboard/frontend/src/components/graph/NodeInvestigationPanel.jsx`
**Status:** Approved for planning

---

## 1. Goal

Wire USD / stablecoin denomination end-to-end through the dashboard's investigate
and trace paths, so a wallet with token/stablecoin flow shows dollar figures
(edge labels, node inflow/outflow) instead of ETH-only numbers, while every
existing caller (CLI, tests, dashboard defaults without the new params) keeps
byte-for-byte identical behavior.

## 2. What already exists (confirmed by reading the code)

- `PriceOracle` in `wallet_investigator.py` (~L1462) — DefiLlama historical
  prices, cached to `_cache/prices.json` at 24h granularity, `enrich_normal_txs()`
  / `enrich_erc20_txs()` add a `usd_value` column. `investigate(..., enrich_usd=False)`
  (~L2622) already threads it end-to-end and is already fail-safe (try/except
  around the enrichment call).
- The CLI (`__main__`, ~L2949) has **no argparse and no `--enrich-usd` flag** —
  just positional `sys.argv[1]`/`sys.argv[2]` for address/chain, and
  `export_pdf=True` is hardcoded.
- `multi_hop_tracer.trace()` (~L394) filters ETH edges on `value_eth >= min_eth`
  (normal txs ~L554, internal txs ~L588, next-hop queueing ~L627). ERC-20
  transfers are fetched when `trace_tokens=True` (default) and used for two
  things only: (a) queueing the next BFS hop, (b) a separate `token_flows`
  summary table (`combined_token_df`, keyed by `hop_address`/`hop_depth`).
  **Token transfers are never added to the graph `G` as edges** — the rendered
  graph and the `trace_{short}_{direction}.csv` edge file are ETH-only today.
  Stablecoins already get a `min_token_usd` (~L738) heuristic for the summary
  table (1:1 USD proxy), but that's unrelated to graph edges.
- `dashboard/app.py`: `/api/investigate` (L470) builds a bare `[python,
  wallet_investigator.py, address, chain]` command — no USD flag. `/api/trace`
  (L493-514) passes `min_eth` only, no USD/asset awareness. `/api/trace/result`
  passes CSV columns straight through to JSON (so new CSV columns need no
  server-side code change to reach the frontend). `_to_cache_edge()` (~L593)
  already defensively reads `e.get("token", "ETH")` — the schema anticipated a
  `token` field that nothing populates yet.
- `core/price_oracle.py` — a **second, unrelated** `PriceOracle` (Layer 2, spot
  CoinGecko prices, 5-min TTL, JSON shape `{timestamp, prices: {SYM: price}}`),
  used by `/api/trace/edges`' `_current_eth_price()`. **Bug found during
  investigation:** this writes to the exact same file path,
  `_cache/prices.json`, as `wallet_investigator.PriceOracle` (Layer 1, JSON
  shape `{"coinid:date": price}`, 24h TTL) — each one's write silently
  clobbers the other's cache format. Pre-existing, not introduced by this
  work, but this task actively exercises both paths together for the first
  time, so it's fixed as part of this change (see §3.1).
- `TraceGraph.jsx`: edge amounts render via `formatEdgeAmount(weight, symbol =
  "ETH")` (~L66, comment: *"Edge amounts are ETH (trace weights), not USD —
  format accordingly"*), used for the hover tooltip (~L873) and the hover-only
  pair label (~L909). `links.push()` (~L634) only carries `weight`, `tx_hash`,
  `block_time`, `traceDir` — no token/usd fields yet.
- `NodeInvestigationPanel.jsx`: `fmtEth()` (~L59) is the only formatter;
  inflow/outflow (~L175-176) sum `parseFloat(e.weight)` with no USD path.
- No existing tests exercise `multi_hop_tracer.py` or `wallet_investigator.py`
  directly (`tests/` has no `test_multi_hop_tracer.py`). `test_api_endpoints.py`
  covers `/api/trace/edges`, `/api/node/intelligence`, and 400/404 cases for
  `/api/investigate` and `/api/trace`, but not their spawned `cmd` contents.

## 3. Design

### 3.1 Cache collision fix (prerequisite)

`wallet_investigator.PriceOracle.CACHE_FILE` changes from `"prices.json"` to
`"prices_historical.json"`. One-line change, marked `# NEW: Feature3`.
`core/price_oracle.py` is untouched (keeps `_cache/prices.json`). No behavior
change to either oracle's TTL or public API — purely removes the collision.

### 3.2 Layer 1 — `wallet_investigator.py`

Add a `--enrich-usd` flag to the `__main__` block, detected via
`"--enrich-usd" in sys.argv` (matching the file's existing positional-argv
style; not a switch to argparse, since none exists today and introducing one
would be a larger, unrelated refactor). Passed straight to the existing
`investigate(enrich_usd=...)` parameter — no changes to `investigate()` itself
needed since it's already fail-safe and additive.

### 3.3 Layer 1 — `multi_hop_tracer.py`

New parameter: `trace(..., min_usd: float = None)`.

- **`min_usd is None` (default):** behavior is unchanged from today — ETH-only
  edges filtered by `min_eth`, no token edges added to `G`, no new columns
  populated with real values. This is what preserves backward compatibility
  for every existing caller.
- **`min_usd` provided:**
  - For each candidate normal/internal ETH tx that already passes `min_eth`,
    look up the historical ETH price at the tx's timestamp via
    `wallet_investigator.PriceOracle` (imported, not reimplemented — same
    cache/TTL semantics as `enrich_usd`). Compute `usd_value = value_eth *
    price`. Edge is kept if `usd_value >= min_usd`; if the price lookup fails
    (wrapped in try/except, matching CLAUDE.md's fail-safe convention), fall
    back to the existing `value_eth >= min_eth` rule so a price-API outage
    never silently drops real edges.
  - ERC-20 transfers already computed in `erc20_df` (when `trace_tokens=True`,
    unchanged default) are priced the same way: stablecoins (existing
    `stablecoins` set, ~L738) get `usd_value ≈ value_norm` (1:1 proxy, already
    used for the summary table); other tokens go through
    `PriceOracle.get_token_price()`. Transfers passing the `usd_value >=
    min_usd` check (or the existing `min_token_usd` fallback when price is
    unavailable) are added to `G` as **new edges** — `from`, `to`,
    `weight`=token amount, `token`=symbol, `tx_hash`, `block`, `usd_value`,
    `tx_count`, `transactions` — mirroring the existing ETH edge aggregation
    pattern (weight sum + tx_count + transactions list on repeated pairs).
    This is the first time token transfers become graph edges; gating it
    entirely behind `min_usd` being set keeps every caller that doesn't pass
    it unaffected.
- CSV edge rows in `__main__` gain two additive columns: `token` (default
  `"ETH"`) and `usd_value` (empty when unavailable) — always written
  regardless of `min_usd`, so the CSV schema is stable and downstream readers
  (`dashboard/app.py`, already defensively reading `token` with a default) work
  whether or not USD was requested.
- CLI gains an optional 6th positional argument, `min_usd` (empty string =
  `None`), consistent with the file's existing positional style:
  `python multi_hop_tracer.py <address> [direction] [depth] [min_eth] [chain] [min_usd]`.

Return contract (`{"seed", "chain", "direction", "hops", "graph", "summary",
"bridge_events", "token_flows", "unknown_high_volume"}`) is unchanged — no
keys renamed or removed.

### 3.4 Dashboard — `dashboard/app.py`

- `/api/investigate`: append `--enrich-usd` to the spawned `cmd` unless the
  request body explicitly sets `"enrich_usd": false`. Primary UI path gets USD
  by default; still fail-safe because `investigate()`'s enrichment try/except
  is untouched.
- `/api/trace`: read optional `min_usd` from the request JSON body; append it
  as the 6th CLI argument (empty string if absent, preserving old behavior)
  when invoking `multi_hop_tracer.py`.
- `/api/trace/result`: no code change needed for the new fields — CSV columns
  already pass straight through to the JSON response (`"edges": edges` at
  ~L653), so `token`/`usd_value` ride along automatically once the tracer
  writes them.

### 3.5 Frontend

- `TraceGraph.jsx`: `links.push()` (~L634) carries `token: e.token || "ETH"`
  and `usd_value: e.usd_value ?? null` through. `pairSummary` (~L882) and the
  per-node `totalEth` accumulator (~L630) gain a parallel `totalUsd`
  accumulation (only summing edges where `usd_value` is present). A new small
  `formatUsdAmount()` helper (same K/M scaling style as `formatEdgeAmount`)
  renders `$X` in the hover tooltip (~L873) and hover-only pair label (~L909)
  when **every** transaction aggregated into that pair/tooltip has a
  `usd_value`; otherwise falls back to the existing ETH-only string unchanged.
- `NodeInvestigationPanel.jsx`: new `fmtUsd()` alongside `fmtEth()` (~L59).
  Inflow/Outflow rows (~L175-176, ~L300-301) sum `usd_value` across that
  direction's edges; if every edge in the direction has a `usd_value`, render
  `$X (Y ETH)`, else render the existing ETH-only string unchanged (fails
  safe to today's display when price data is missing for any edge in the
  set).

## 4. Error handling

All new external calls (historical price lookups in the tracer) are wrapped
in try/except per CLAUDE.md's Layer 1 rule — failure logs a warning and the
edge falls back to ETH-only inclusion logic, never crashes the trace or drops
data silently. Frontend falls back to ETH-only display per-row/per-pair when
`usd_value` is absent, rather than showing `$NaN` or blank.

## 5. Testing

- New `tests/test_multi_hop_tracer.py`: unit tests for the extracted
  USD-inclusion filter/pricing helper functions (kept as module-level pure
  functions precisely so they're testable without a live `Web3`/Etherscan
  connection — `MultiHopTracer.__init__` requires real connectivity), plus a
  regression check that `min_usd=None` produces the same edge shape as today.
- `tests/test_api_endpoints.py`: extend to assert `--enrich-usd` appears in
  the `/api/investigate` spawned `cmd`, and that `min_usd` is threaded into
  the `/api/trace` spawned `cmd` when provided in the request body.
- Frontend: no test runner is configured (`package.json` only has
  `dev`/`build`/`preview`); verified via `npx vite build` succeeding, per the
  acceptance criteria — not unit tests.

## 6. Acceptance criteria (from the original task)

- `python -m pytest tests/ -q` passes.
- `cd dashboard/frontend && npx vite build` succeeds.
- A dashboard trace with a USD threshold returns edges carrying USD values in
  the CSV/JSON, and the node panel + edge labels display `$` figures for a
  wallet with token flow, falling back to ETH cleanly when price data is
  missing.
