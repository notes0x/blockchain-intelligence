# Independent Investigator Audit — "Blockchain Intelligence v2.0"

**Date:** 2026-07-01
**Scope:** Investigation *experience* only. Architecture, security, scalability, infrastructure, database design, and code quality are explicitly out of scope (audited separately).
**Lens:** A professional blockchain investigator who uses Chainalysis, TRM Labs, Breadcrumbs, Arkham, GraphSense, and Nansen daily.
**Usage context:** Personal / single-analyst internal tool. Team collaboration is **out of scope for this audit** (may be revisited if this is ever scaled to a team).

> One-line verdict: A strong single-analyst investigation console. It nails the "run a trace and read a graph" loop, but three gaps hold back real casework speed: **ETH-only denomination (no USD / stablecoin tracing), no entity clustering/collapse, and no exposure math or report output.** Fixing those moves it from "impressive personal tool" to "genuinely faster than opening Breadcrumbs."

---

## 1. Investigation Workflow

**"Where did the money come from?" / "Where did it go?"** — This is the platform's strongest area. From the Trace tab: enter address → pick `backward` (source) / `forward` (destination) / `both` → set depth → set minimum → run. The BFS + D3 graph is legitimately good, and right-click → *Trace forward/backward* from any node lets you walk hops without retyping. Competitive with commercial tools here.

Three things slow it down:

- **The trace filter is denominated in ETH** ([../dashboard/app.py#L499](../dashboard/app.py#L499), `min_eth`). Real laundering today is USDT/USDC. Setting a "0.1 minimum" filters on the wrong asset. Edge weights, node inflow/outflow, and the node panel are **all ETH** ([../dashboard/frontend/src/components/graph/NodeInvestigationPanel.jsx#L59-L63](../dashboard/frontend/src/components/graph/NodeInvestigationPanel.jsx#L59-L63)). A commercial tool shows `$1.2M USDT` on the wire; this shows `12.4 ETH` or nothing.
- **No USD in the dashboard investigate path.** The CLI supports `--enrich-usd`, but the dashboard invocation is bare ([../dashboard/app.py#L470](../dashboard/app.py#L470)). The primary UI never shows dollar values.
- **"Investigate" returns a terminal transcript, not a record.** The Investigate tab streams raw `wallet_investigator.py` stdout into a faux terminal, then regex-parses those lines into the ScoreCard ([../dashboard/frontend/src/components/ScoreCard.jsx#L37-L120](../dashboard/frontend/src/components/ScoreCard.jsx#L37-L120)). This is brittle — any change to the script's print format silently breaks the card — and it means the "intelligence report" is text-scraping, not structured data.

**Clicks / context-switching:** The signal → investigate → trace → save-to-case handoff works, and address prefill carries across tabs ([../dashboard/frontend/src/App.jsx#L103-L117](../dashboard/frontend/src/App.jsx#L103-L117)). But **Investigate and Trace are separate tabs that don't share a surface.** In Reactor, the entity profile and the graph are one view. Here, structured wallet intel lives in one tab (terminal) and the graph in another — constant back-and-forth.

**What should always be visible but isn't:** USD totals; the case you're currently working in (there is no "active case" context — you re-pick the target case on every save); and running exposure to risky categories. The header shows monitor status and a signal ticker — ambient, not investigative state.

---

## 2. Investigation UX (capability matrix)

| Capability | State | Notes |
|---|---|---|
| Bookmark investigations | ⚠️ Partial | localStorage history (last 10) in Investigate + a watchlist. Per-browser, not durable. |
| Save investigation state | ✅ | Trace autosaves to localStorage; case snapshots persist server-side. |
| Resume later | ✅ | Reopen a case snapshot. |
| Compare two wallets side-by-side | ❌ | No split/compare view. |
| Compare two entities | ❌ | None. |
| Merge investigations | ⚠️ | Can merge *trace graphs* (context-menu trace merges hops). Cannot merge two cases. |
| Annotate wallets | ✅ | Canvas note labels + manual labels + watchlist. |
| Annotate transactions | ❌ | Edge panel is read-only; no per-tx note/tag. |
| Attach notes | ⚠️ | Case-level free-text notes only; not per-node, not per-finding. |
| Investigation timelines | ⚠️ | Graph has a temporal scrubber (play/pause/speed, [../dashboard/frontend/src/components/graph/useTimeline.js](../dashboard/frontend/src/components/graph/useTimeline.js)) — that's a *transaction* timeline, not a *case activity* timeline. |
| Replay historical investigations | ⚠️ | Reopening a snapshot is a static restore, not a replay of steps taken. |
| Undo mistakes | ✅ | Canvas undo/redo (labels/images/pins), scoped to annotations. |
| Export evidence | ⚠️ | PNG screenshot + downloadable CSV/GEXF + manual images on canvas. No report. |
| Build case files | ⚠️ | Cases exist but hold **only trace snapshots** — signal/label/note artifact types are defined then rejected ([../dashboard/app.py#L1864-L1906](../dashboard/app.py#L1864-L1906)). |
| Track investigation progress | ⚠️ | Case has `status`/`priority`; no task/step tracking. |

**Biggest single risk even for solo use:** a large amount of investigative work lives in `localStorage` — investigate history, node positions, hidden categories, last trace. That is per-browser, per-machine, and wiped on a cache clear. For your own long-running cases this is a data-loss hazard, not just a team problem.

---

## 3. Graph Analysis

The D3 graph is the most mature component and the reason to keep investing. Present: fit/recenter, node search by address/label, PNG screenshot, evidence images, note labels, undo/redo, temporal playback, highlight modes (mixers/exchanges/bridges/sanctioned/scam/high-value/watchlist — dims non-matches, [../dashboard/frontend/src/components/graph/useHighlightMode.js#L7-L15](../dashboard/frontend/src/components/graph/useHighlightMode.js#L7-L15)), category hide-filters, minimap, multi-tx edge fan-out with animated flow dots.

**Missing — and it's the stuff that defines Chainalysis/Breadcrumbs:**

- **No entity collapsing/grouping.** The headline gap. No way to collapse an exchange's many hot/deposit wallets into one "Binance" node, bundle a bridge's contracts, or group a cluster. ("Collapse" in the code just closes fullscreen — [../dashboard/frontend/src/components/TraceGraph.jsx#L1755](../dashboard/frontend/src/components/TraceGraph.jsx#L1755).) Without it, any depth-≥2 trace through an exchange becomes a hairball.
- **No suspicious-path highlighting.** Highlight modes dim by category; you cannot say "show the path from the hack address to a CEX deposit" or "highlight the wire carrying the stolen funds." Path-finding is core to stolen-funds work.
- **No path comparison.**
- **Edge labels are ETH weight + tx count** — no USD, no asset, no value annotation on the wire.
- **Scalability of the view:** force layout + per-tx edge expansion will choke before the node counts a real laundering case reaches, and there's no aggregation valve (see clustering) to relieve it.

**Would you get overwhelmed?** On a small targeted trace, no — it's pleasant. On anything touching an exchange or mixer at depth ≥ 2, **yes, immediately**, because there's no collapse/cluster to tame it.

---

## 4. Entity Intelligence

The Node Intelligence panel ([../dashboard/frontend/src/components/graph/NodeInvestigationPanel.jsx](../dashboard/frontend/src/components/graph/NodeInvestigationPanel.jsx)) is the second-strongest surface: label, category, risk score (0–100 bar), risk flags, sanctioned badge, graph activity (inflow/outflow/balance/tx count/in-out degree/first-last seen), and DB signals. Good foundation.

Against a full entity-page checklist:

| Field | Present? |
|---|---|
| risk score | ✅ |
| confidence score | ❌ (exists in DB — `confidence` on entities/addresses/labels — but **not surfaced** in the panel) |
| first / last seen | ✅ (computed from graph edges) |
| activity timeline | ⚠️ (signals list, not a timeline) |
| labels | ✅ |
| aliases | ❌ |
| associated wallets (cluster) | ❌ (no clustering) |
| counterparties | ⚠️ (in ScoreCard/terminal, ETH-only; not in node panel) |
| sanctions | ✅ |
| exposure (direct/indirect %) | ❌ — **major gap** |
| connected investigations | ❌ |
| notes | ❌ (no per-entity notes) |
| tags | ⚠️ (labels/watchlist approximate this) |

**The two that matter most and are absent: exposure and confidence.** "This wallet has 34% indirect exposure to a sanctioned mixer" is the sentence that ends an investigation. The tool cannot produce it — and it already stores `confidence` but doesn't show it.

---

## 5. Evidence Collection (defensibility)

Even for personal use, if a case is ever escalated (to an exchange, a partner, or law enforcement), the output needs to stand up.

- **Report generation: none from the UI.** No PDF, no structured report export. The CLI has `--export-pdf` but the dashboard never invokes it. Today, "evidence" = a PNG screenshot of the canvas + raw CSV/GEXF downloads + images you manually dragged on.
- **Immutable reports: none.** Snapshots are editable state restores, not sealed exhibits.
- **Citations:** you can copy a tx hash; there's no "cite this transaction into a report," because there's no report.

A screenshot with hand-placed images is not a defensible exhibit. Commercial tools emit a timestamped report with the graph, an exposure breakdown, and a transaction table. This emits a `.png`.

---

## 6. Decision Speed (experienced investigator, common cases)

Estimates assume a competent analyst. "CA/BC" = Chainalysis / Breadcrumbs.

| Investigation | This platform | CA/BC | Why slower |
|---|---|---|---|
| Phishing (trace victim → cash-out) | 25–45 min | 5–10 min | ETH filter misses the stablecoin drain; no exchange clustering; manual hop-walking |
| Stolen funds (multi-hop to CEX) | 45–90 min | 10–20 min | No path-finding, no clustering → hairball; no USD to spot the big wire |
| Exchange deposit attribution | 15–30 min | 2–5 min | No entity clustering; eyeball CEX tags per-wallet |
| Sanctions exposure | 20–40 min *(and still can't quantify it)* | 3–5 min | No exposure %; only a binary OFAC hit + risk flag |
| Mixer usage | 15–25 min | 5 min | Detects mixer interaction; can't measure how much went through |
| Laundering pattern | 60–120 min | 15–30 min | Stablecoin blindness + no clustering + no path tools compound |
| Bridge analysis | 30–60 min | 10 min | Bridge events captured, but cross-chain continuity is manual; no clustered bridge node |
| Smart-money analysis | Not really supported | 10–20 min | No PnL, token holdings, or portfolio view (Nansen/Arkham territory) |

**Rough multiplier: 3–5× slower** on bread-and-butter cases. On sanctions/laundering it's not just slower — it **can't produce the deliverable** (quantified exposure, sealed report).

---

## 7. Scorecard (0–10, investigator effectiveness)

| Dimension | Score | Comment |
|---|---:|---|
| Investigator productivity | 4 | Good for a solo power user; fights you at scale. |
| Investigation speed | 4 | Fast to *start* a trace; slow to *finish* a case. |
| Usability | 6 | Clean, coherent, genuinely nice graph interactions. |
| Discoverability | 5 | Tool tray + context menus discoverable; the cross-tab model isn't obvious. |
| Cognitive load | 4 | Low on small traces; high once clustering is needed and absent. |
| Graph usability | 6 | Strong core, capped hard by no clustering/paths. |
| Evidence generation | 2 | Screenshots + CSV; no report. |
| Workflow efficiency | 4 | localStorage + tab-switching + ETH filters add friction. |

**Weighted overall (single-analyst use): ~5/10 today — with a clear path to ~8/10** once denomination, clustering, and reporting land.

**What genuinely works and should not be lost:** the trace graph's interaction quality, the node intelligence panel's structure, temporal playback, and the signal → investigate → trace → case handoff. The bones of a strong personal investigation tool are here.

---

## 8. Everything That Should Be Fixed

Ranked by impact on *your* investigation speed and output quality, not engineering effort. Tier 1 items are the ones that materially change how fast you close a case.

### Tier 1 — Highest leverage (do these first)

1. **USD + native ERC-20 / stablecoin tracing, end-to-end.**
   - Trace, filter, edge weight, and node inflow/outflow should be expressible in USD.
   - Replace / augment the ETH-only `min_eth` filter ([../dashboard/app.py#L499](../dashboard/app.py#L499)) with a USD threshold and asset awareness.
   - Wire USD enrichment into the dashboard investigate call (the CLI already supports `--enrich-usd`; the dashboard invocation is bare — [../dashboard/app.py#L470](../dashboard/app.py#L470)).
   - Surface token/stablecoin flows in the graph and node panel, not just ETH ([NodeInvestigationPanel.jsx#L59-L63](../dashboard/frontend/src/components/graph/NodeInvestigationPanel.jsx#L59-L63)).

2. **Entity clustering + collapse/expand on the graph.**
   - Collapse an exchange/bridge/contract group into a single node; expand on demand.
   - This is the single biggest readability + speed win, and it directly relieves the graph-scalability ceiling.

3. **Indirect exposure engine.**
   - Compute direct/indirect % exposure to sanctioned / mixer / illicit categories per address and surface it in the node panel. This is the number an investigation actually needs to conclude.

4. **Report generation (immutable, timestamped PDF/HTML).**
   - Graph image + transaction table + exposure summary + notes → a single exportable, sealed report.
   - Hook up the existing CLI `--export-pdf` capability, or build a dedicated report route.

### Tier 2 — Substantial workflow gains

5. **Move investigation state off `localStorage` and onto the server.**
   - Investigate history, node positions, hidden categories, last trace are currently per-browser and cache-clear-fragile ([InvestigateTab.jsx history](../dashboard/frontend/src/components/InvestigateTab.jsx#L17-L24), TraceGraph positions/filters). This is a real data-loss risk for long cases.

6. **Replace terminal-scraping in Investigate with a structured intelligence API.**
   - The ScoreCard regex-parses stdout ([ScoreCard.jsx#L37-L120](../dashboard/frontend/src/components/ScoreCard.jsx#L37-L120)) — brittle to any print-format change. Return structured JSON and render from that.

7. **Shortest-path / suspicious-path highlighting** between two addresses (e.g., hack address → CEX deposit).

8. **Unify Investigate + Trace into one working surface**, or embed the node intelligence panel directly in the Investigate view — eliminate the tab round-trip.

9. **Surface the `confidence` score** you already store, in the node panel alongside risk score.

10. **Expand case artifacts beyond `trace_snapshot`.**
    - Lift the phase restriction so signals, address labels, and notes can be attached to a case ([../dashboard/app.py#L1864-L1906](../dashboard/app.py#L1864-L1906)) — a case is currently just snapshots + one free-text field.

### Tier 3 — Quality-of-life & completeness

11. **Side-by-side compare** of two wallets / two entities.

12. **Per-node and per-transaction notes and tags**, folded into the case file (edge panel is read-only today).

13. **Entity aliases** in the node panel.

14. **"Active case" context** in the header so saves and annotations attach to the case you're working in without re-selecting it.

15. **Connected investigations** on the node panel ("this address also appears in case #12").

16. **Case activity timeline** (distinct from the transaction scrubber) — a record of the steps taken in an investigation, to support replay.

### Explicitly out of scope (per current direction)

- Multi-user features — assignment, comments, mentions, locking, ownership, per-user audit trail, reviewer approval. **Deferred** unless/until this is scaled to a team. (If evidence is ever handed to an external party, revisit report-level chain-of-custody in Tier 1 item #4.)

---

*End of audit.*
