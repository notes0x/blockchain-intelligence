# Breadcrumbs-style Trace Graph — Design Spec

**Date:** 2026-06-23
**Component:** `dashboard/frontend/src/components/TraceGraph.jsx` (+ new `graph/` modules)
**Status:** Approved for planning

---

## 1. Goal

Reshape the Fund Flow Graph to imitate the Breadcrumbs investigation UX:
directional arrow edges with a money-flow color theme, a left tool palette,
inline per-node expansion, a minimap/zoom-% control, and — most importantly — a
live force-directed layout with collision avoidance, root-centered radial
placement, and stable, non-jumping behavior after expansion.

This is a reshape of the existing graph, not a rewrite. All current behavior is
preserved (see §8).

## 2. Resolved decisions

These were settled during brainstorming and are not open for re-litigation during
implementation:

- **Layout model:** Auto-layout (force sim) owns arrangement, but final settled /
  dragged positions persist to `localStorage` and restore on reload (sim starts
  pre-settled from saved coords → no opening jump).
- **Anti-jump on expansion:** freeze existing nodes during the expansion reheat;
  only new nodes relax; release frozen nodes in `simulation.on("end", …)` — **not**
  a fixed timer.
- **`forceRadial` scope:** applies **only** to freshly-expanded nodes that have no
  saved position. Saved-position nodes load as `fx/fy` seeds and are exempt, so a
  manually-arranged graph never drifts toward the rings on reheat.
- **Edge colors:** green outgoing (`#22C55E` family) + teal/cyan incoming. Locked.
  Bidirectional (BOTH) is a core workflow; arrowhead direction alone is too subtle
  on dense graphs.
- **Inline "+" expander:** hover the "+" → reveals a 3-way chooser (← in / → out /
  ↔ both); each calls the existing `onTrace(addr, dir)` merge path.
- **Palette tools (all functional):** fit-to-view + recenter, search-in-graph,
  screenshot/PNG, freeze/unfreeze.
- **Phasing:** Phase 0 (merge-path bug fixes, isolated commit) → B (visual) →
  A (layout) → C (chrome) → D (expander).

## 3. Architecture / module split

The current file is 1765 lines and doing too much. New pieces go in focused
modules; `TraceGraph.jsx` remains the orchestrator that owns the D3 selections.

- `graph/forceLayout.js` — builds & configures the `forceSimulation`, the
  expansion freeze/reheat/release logic, and the saved-position reconciliation.
- `graph/Toolbar.jsx` — left vertical tool palette; calls into graph actions via
  refs/callbacks.
- `graph/Minimap.jsx` — bottom-right overview + zoom-% control.
- `graph/edgeMarkers.js` — arrowhead `<marker>` defs and edge color/stroke styling.

## 4. Phase 0 — merge-path bug fixes (isolated commit, before any visual code)

Standalone commit in `TraceTab.jsx`, no visual changes mixed in, so a later
visual regression can't be confused with a merge-path change.

- Remove the 6 leftover `[DIAG …]` console.log statements.
- **Bug #1 — fallback `useEffect` race:** the fallback graph-fetch effect fires on
  forward-completion (`willFire: true` while `edgesLen:0, fetchedRef:false`) and
  runs a non-BOTH-aware `setEdges`. Fix: guard it so it does not fire while a
  BOTH-mode phase is in progress or while `handleDone` is mid-fetch (set
  `fetchedRef` synchronously before the await, or gate on `bothPhaseRef`).
- **Bug #2 — dead `isBackwardPhase` branch:** `runTrace("backward")` nulls
  `bothPhaseRef.current` before the backward job completes, so the dedicated
  backward-merge branch is unreachable and backward edges lose their
  `traceDir:"backward"` tag. Fix: preserve the phase marker through the backward
  leg so completion routes through the tagged-merge branch.

**Verification:** run BOTH mode end-to-end; confirm backward edges arrive tagged
`traceDir:"backward"` and the fallback effect does not double-fetch.

## 5. Phase B — edge visual language (arrows + flow theme)

- Add `<marker>` arrowhead defs (one per color) in `edgeMarkers.js`; apply
  `marker-end` to every link path. Endpoints already clip to the node boundary via
  `bezierPath`, so arrows land on the node edge.
- Outgoing edges → green; incoming (`traceDir:"backward"`) → teal/cyan.
- Keep existing animated flow dots and ETH+date edge labels.
- Update the legend's edge swatches to match.

**Verification:** forward trace shows green arrows pointing away from seed; BOTH
trace shows teal arrows pointing toward seed; arrowheads sit on node boundaries.

## 6. Phase A — force layout engine

- Persistent `forceSimulation` in `forceLayout.js` with: `forceLink`
  (distance ∝ hop depth), `forceManyBody`, `forceCollide` (radius = node radius +
  pad → guarantees no overlap), weak centering, and `forceRadial` keyed to hop
  depth — applied **only** to new, unsaved nodes (§2).
- Root pinned to center via `fx/fy`.
- New nodes pre-seeded at `parent.x/y + small jitter`.
- **Expansion:** freeze all existing nodes (`fx/fy = current`), reheat
  (`alphaTarget` bump), let only new nodes settle; on `simulation.on("end")`
  release the frozen nodes (clear the temporary `fx/fy`, keeping root + pinned).
- **Persistence:** on load, saved positions → `x/y` + brief `fx/fy` seed so the sim
  starts settled, then release (except pinned/root). On `end`/drag, debounce-save
  (500ms) positions to `localStorage`. **Store absolute `x/y` directly — not the
  old seed-relative `rdx/rdy` offsets.** Because root is always pinned to canvas
  center, seed-relative offsets are effectively absolute anyway, and mixing the two
  coordinate systems against the new sim would create a subtle, hard-to-debug
  mismatch. Reconcile on load by reading the saved `x/y` straight into the initial
  `fx/fy` seed.

**Verification:** expand a node → existing graph stays put, new branch grows from
parent; no overlap; reload restores positions with no opening jump; a
hand-arranged graph does not drift on subsequent expansion.

## 7. Phase C — palette, minimap, zoom-%, pin

- `Toolbar.jsx` left palette: select · fit-to-view · recenter-on-seed · search ·
  screenshot(PNG) · freeze/unfreeze. The existing "+ Label" note tool moves here.
  **Remove the existing top-right "+ Label" button; the palette version replaces it
  entirely** (do not leave both).
- Search: highlight + pan/zoom to + pulse the matching node.
- Screenshot: serialize SVG → canvas → PNG download.
- Freeze: stop/start the sim (snowflake toggle).
- `Minimap.jsx`: **static (non-draggable) overview v1** with a viewport rectangle;
  zoom-% readout + `+`/`−` bound to `d3.zoom`. Draggable viewport is a later
  upgrade, not v1.
- Pin: per-node lock toggle → fixes `fx/fy`, shows a lock icon, excludes the node
  from rebalancing.

**Verification:** each tool performs its action; minimap reflects pan/zoom;
zoom-% updates live; pinned nodes stay fixed across expansions.

## 8. Phase D — inline "+" expander

- Small "+" badge per node, shown on hover; hovering it reveals a ← in / → out /
  ↔ both chooser.
- Each option calls the existing `onTrace(addr, dir)` merge path; "both" runs the
  forward-then-backward sequence from that node.
- New nodes appear around the clicked parent via the Phase A pre-seeding.

**Verification:** hovering the "+" reveals the chooser; clicking a direction option
expands that node one hop and merges; new nodes grow from the parent; existing
graph stays stable.

## 9. Preserved behavior (must not regress)

BOTH-mode merge, analyst marks, category filters, custom text labels, context
menu, DB labelling modal, fullscreen/expand, incoming/outgoing filter,
localStorage label persistence.

## 10. Risks

- **Sim vs saved-position reconciliation** is the highest-risk area (§6); the
  `forceRadial`-exemption and pre-settled seeding are the mitigations.
- **Screenshot of foreignObject content** (HTML labels) may not serialize to
  canvas cleanly; fall back to SVG-only export if needed.
- File size: keep extraction disciplined so `TraceGraph.jsx` shrinks rather than
  grows.
