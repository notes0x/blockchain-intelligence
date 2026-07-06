# Dashboard UX: Dispatcher Home + Phase-Aware Focus Workspace

**Date:** 2026-07-06
**Status:** Approved by user (brainstorming session)
**Scope:** `dashboard/frontend/` ONLY. No backend changes — no new Flask routes, no Layer 1/Layer 2 touches, no schema changes. All new endpoints consumed are ones the frontend already calls today (`/api/status`, `/api/system/status`, `/api/signals`, cases APIs). All new state lives in React + localStorage.

---

## Problem

The dashboard is tool-centric: eight flat tabs, landing on Control (an ops screen). Inside work tabs (Trace, Investigate, Compare) every pane — input form, console log, graph, node list, intel panels, save-to-case — renders at once and keeps its screen space forever, regardless of what the analyst is doing. The only focus affordance is the graph fullscreen expand. Two root problems:

1. **No information hierarchy over time.** The UI doesn't know what phase of work the analyst is in (setup → running → analyzing), so stale panes (form, console) crowd the results.
2. **No entry-point narrative.** Opening the app doesn't answer "what needs my attention, what was I doing, what do I want to do?"

The analyst's entry pattern genuinely varies day to day (triage / resume / fresh start), so the landing screen must be a **dispatcher**, not a feed. Focus behavior **depends on the tool** (Trace is graph-first, Investigate is report-first), so a one-size focus mode is out; each tab declares its own defaults.

## Chosen approach

**Phase-aware workspace + dispatcher Home** (Approach B of three considered; manual-only collapse was rejected because the analyst would repeat the same collapses every run; a full docking workspace was rejected as flexibility ≠ focus and it fights existing D3 sizing logic). Delivery is incremental — four independently shippable slices.

---

## Part 1 — Home tab (dispatcher landing)

### Routing

- New `home` tab: first entry in `TABS` in `App.jsx`, rendered by new `HomeTab.jsx`.
- `parseHash()` fallback changes from `"control"` to `"home"` — Home is the default route. No other nav changes.

### Layout

Three lanes. Quick Start full-width on top (keyboard-first); Needs Attention and Resume side by side below, equal weight.

```
┌──────────────────────────────────────────────────────────────┐
│  QUICK START                                                 │
│  [ 0x… paste an address                    ] [INVESTIGATE ▾] │
│  actions: Investigate · Trace → · Trace ← · Compare · Label  │
├──────────────────────────────┬───────────────────────────────┤
│  NEEDS ATTENTION             │  RESUME                       │
│  ⚠ Monitor OFFLINE  [start]  │  ▸ Case #12 "CEX drain"  2h   │
│  ● 7 pending signals ≥65     │  ▸ Trace 0x7500…b76a fwd  1d  │
│    Binance → $2.1M  s:82     │  ▸ Invest. 0x6982…d8ec    2d  │
│    …top 5, click → Signals   │  ▸ Compare (2 addrs)      4d  │
└──────────────────────────────┴───────────────────────────────┘
```

**Quick Start**
- One omnibox: paste address, pick action (Investigate / Trace forward / Trace backward / Compare / Label). Default action = Investigate; last-used action remembered in localStorage.
- Enter routes through the existing `navigateTo(tab, address, autoTraceDirection)` in `App.jsx` — including the existing auto-trace path. The Label action instead opens the existing `LabelModal` (App.jsx's `labelModalAddress` state, as the header button does) prefilled with the omnibox address.
- Basic 0x-address validation before enabling actions.
- Below the omnibox: an action directory — every platform capability as one clickable line with a one-sentence description, deep-linking to its tab.

**Needs Attention**
- Monitor running/offline from `/api/status` (already polled by `App.jsx`); offline shows a start affordance using the existing control endpoint that ControlTab already calls.
- Pending signal count + top 5 pending signals by score from `/api/signals?status=pending&min_score=65` (already fetched for the header ticker). Each row deep-links to Signals with the address filter applied (existing `signalAddressFilter` mechanism).
- Degrades gracefully when Layer 2 / DB is unavailable: lane shows monitor status only, never an error wall.

**Resume**
- Open cases from the existing cases API (same one CasesTab uses). Click → `#cases/{id}` (existing deep-link mechanism).
- Recent activity: a frontend-only ledger. Whenever a trace / investigation / compare completes, the owning tab appends `{type, address(es), chain, direction?, timestamp}` to a localStorage list capped at 20 entries (oldest dropped). Click re-opens the tool prefilled via `navigateTo`. Survives Flask restarts (the in-memory `jobs` dict doesn't). Zero backend changes.

**Design rule:** everything on Home is clickable and takes you somewhere. No charts, no stats wallpaper, no ticker duplication. If it can't be clicked, it doesn't earn a place.

---

## Part 2 — `CollapsiblePane` primitive + phase model

### The primitive

New shared component `dashboard/frontend/src/components/CollapsiblePane.jsx`:

- Two states: **expanded** (children render as today) and **strip** (a slim ~28px header bar: chevron, title, and a one-line live summary supplied by the tab — e.g. the console strip shows the last log line; the form strip shows `0x7500…b76a · forward · 3 hops`). Collapsing never removes situational awareness.
- Click anywhere on the strip to expand; chevron consistent everywhere.
- Pure wrapper: existing pane JSX (form markup, `LogPanel`, `NodeListPanel`, `ScoreCard`, …) moves inside unchanged, keeping diffs mechanical in the 2k-line tab files.
- Controlled component: `open`, `onToggle`, `title`, `summary` props; the tab owns the state.

### The phase model

Each work tab derives (not stores) a phase from state it already holds (`job`, stream-done flags, results loaded):

- `setup` — no job yet.
- `running` — job in flight.
- `results` — data landed.

On a phase **transition**, the tab applies its declared default layout for the new phase.

### Override rule

- Any pane the analyst manually toggles since the last transition is left alone by subsequent automation in that session.
- A manual toggle is also **persisted per-tab per-phase** in localStorage as the new default: open the console once in Trace results-phase, and Trace results-phase keeps it open from then on. The automation never fights the analyst's hand twice.

### Explicitly untouched

Graph fullscreen expand, all D3 sizing logic, `selRef` live-selection machinery, saved node positions (`rdx`/`rdy`). `CollapsiblePane` only changes whether a pane occupies space; the graph already handles container resize.

---

## Part 3 — Per-tab phase defaults

**Trace** (flagship, ships first):

| Phase | Form | Console | Graph + NodeListPanel | Save-to-Case |
|---|---|---|---|---|
| setup | expanded | hidden | empty state | hidden |
| running | strip | expanded | hidden | hidden |
| results | strip | strip (last line) | everything | strip |

**Investigate:** setup = form expanded; running = LiveStream expanded, form strip; results = ScoreCard + InvestigateIntelPanel dominant, form and stream strips.

**Compare:** setup = two address inputs expanded; results = side-by-side panels dominant, inputs strips. No meaningful running phase.

**Monitor / Triage / Signals / Cases / Control:** untouched — list-style screens without the multi-pane problem.

---

## Rollout slices (each independently shippable and revertible)

1. **Home tab** — new files (`HomeTab.jsx` + subcomponents); `App.jsx` edits limited to the TABS entry, default route, and render branch.
2. **`CollapsiblePane` + TraceTab** — the primitive plus wrapping TraceTab's panes; proves the phase model.
3. **InvestigateTab** — same treatment.
4. **CompareTab** — same treatment.

Slice gate: each slice ends with `npx vite build` and a hands-on check of the flows it touched. If slice 2 feels wrong in daily use, slices 3–4 wait for tuning.

## Error handling

- All Home fetches wrapped; any lane whose data source fails renders its empty/degraded state, never breaks the page.
- localStorage reads defensive (try/parse/fallback) as elsewhere in the codebase.

## Testing

- Phase-derivation and override-persistence logic factored into plain functions with unit tests alongside the existing `src/components/graph/*.test.js` pattern.
- Manual verification per slice: run dashboard, exercise trace end-to-end (setup → running → results), confirm collapse transitions, manual override stickiness, and Home deep links.

## Out of scope

- Any backend / Flask / Layer 1 / Layer 2 change.
- Nav regrouping, header redesign, Monitor/Triage/Signals/Cases/Control changes.
- Docking/resizable panels.
