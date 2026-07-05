# Graph Visibility Workspace — Design

**Date:** 2026-07-05
**Status:** Approved
**Scope:** Dashboard frontend only (`dashboard/frontend/`). Zero backend changes.

## Problem

Once a trace completes, the graph is a static output. Analysts cannot remove
noise: if a wallet fans out to five counterparties and only one matters, the
other four branches stay on screen. The edge list is a read-only table and
there is no node list at all. Refining the view currently means re-running the
trace with tighter parameters.

## Goal

Turn the post-trace graph into an exploratory workspace: hide/show individual
nodes and transactions, prune whole branches, and drive all of it from the
graph, the edge list, or a new node list — **without mutating the underlying
trace data**, which stays intact so any hidden item can be restored.

## Non-goals

- Pre-trace scoping (latest-N / block-range / date-range trace limits). That
  is a separate full-stack effort with its own spec, using the agreed
  split-by-intent semantics (N-presets scope the seed's fetch only;
  block/time windows apply globally at every hop).
- Any change to trace results, backend endpoints, `multi_hop_tracer.py`, or
  the reachability filter in `app.py`.
- Undo stacks. V1 restore paths are: per-item toggles in the lists, and
  "restore all".

## Prior art this builds on (not duplicated)

- **Category filter** — `TraceGraph.jsx` `applyCategoryFilters()` already
  hides nodes by type via `display:none` over `selRef` selections, no rebuild.
- **Timeline filter** — `useTimeline.js` `applyTimeline()` dims by `opacity`.
  It composes with `display`-based hiding and is untouched.
- **Segment filter** — edge list already filters by trace segment.
- **Node context menu** — existing right-click menu is the extension point.
- **stateSync.js** — write-through localStorage + `/api/state/<key>` store
  used for session persistence.

## Approach decision

Chosen: **unified visibility resolver, no rebuild**. A pure module computes
the visible set; TraceGraph applies it to the live D3 selections in one place.

Rejected: filtering the `edges` array in React state and rebuilding the graph
per toggle (restarts the force simulation, jolts positions, slow at the
500-edge cap); a purely imperative D3 layer (hidden state would live outside
React, so list checkboxes and snapshot persistence could not bind to it).

## Design

### 1. Visibility model — `dashboard/frontend/src/components/graph/visibility.js`

Pure functions, no React, no D3 (same pattern as `useTimeline.js`,
`pathHighlight.js`). Unit-tested in `visibility.test.js`.

**State** (owned by `TraceTab`, alongside `edges`):

```js
hiddenNodes: Set<string>   // lowercase addresses hidden by the analyst
hiddenEdges: Set<string>   // edge keys hidden by the analyst
```

**Edge identity:** `edgeKey(edge, index)` → `edge.tx_hash` when non-empty,
else `` `${from}|${to}|${index}` `` (lowercased addresses). Index is the
edge's position in the full `edges` array, which is append-only across
segment merges, so keys are stable within a session and a saved snapshot.

**Resolution:** `resolveVisibility(edges, hiddenNodes, hiddenEdges, seed)` →
`{ visibleNodeIds: Set, visibleEdgeKeys: Set }` under these rules, applied in
order:

1. The **primary seed** (the graph's `seedAddress`) is never hidden,
   regardless of the input sets. Segment seeds from expansions are ordinary
   nodes and fully hideable/prunable.
2. An edge is visible iff its key is not in `hiddenEdges` **and** neither
   endpoint is in `hiddenNodes`.
3. A non-seed node not connected to the seed through visible edges
   (undirected reachability) is auto-hidden, even if never explicitly
   hidden — this covers both zero-edge leaves and whole components cut off
   by hiding a bridge edge. Undirected (not directed) reachability is
   load-bearing: backward-trace nodes point INTO the seed and must stay
   visible.

**Pruning:** `computePruneSet(edges, rootNode, seed, hiddenNodes, hiddenEdges)`
→ `{ nodes: Set, edges: Set }`:

- Remove `rootNode`, then compute **undirected** reachability from the primary
  seed over currently-visible edges. Everything not reached — plus `rootNode`
  itself and all its incident edges — is the prune set.
- Undirected reachability handles forward, backward, and combined traces
  uniformly, and works at **any hop depth across merged segments**: in a
  trace A→B expanded to B→C→D, pruning B removes B, C, D and every edge among
  them; pruning C removes only C and D. A node that remains reachable through
  another visible path survives.
- The caller adds the returned sets into `hiddenNodes` / `hiddenEdges`
  (materialized at click time — restore-all or per-item toggles bring items
  back; no live dependency on the prune root).

### 2. Single applier in TraceGraph

`applyCategoryFilters()` generalizes into `applyVisibility()` — the **only**
writer of the `display` attribute. Its `isHidden(id)` test is the OR of the
category test (unchanged logic, still sourced from `hiddenCatsRef`) and
membership in the resolved manual-hidden set. It writes `display` on: `node`,
`label`, `labelRect`, `badge`, `sanctText`, `entityBadge`, `link`, `linkHit`,
**and `dot`** (flow dots on hidden edges must stop animating — today
`applyCategoryFilters` does not touch `sel.dot`; the new applier fixes that
for category hides too).

It is re-run wherever `applyCategoryFilters()` runs today (after every graph
rebuild, `TraceGraph.jsx:1550`) and whenever the hidden sets change. Timeline
(`opacity`) and highlight appliers are untouched and continue to compose.

Hidden sets reach TraceGraph as props from TraceTab (mirrored into a ref for
use inside D3 callbacks, same pattern as `hiddenCatsRef`).

### 3. Entry points (all mutate the same TraceTab-owned state)

- **Node context menu** (existing menu): add *Hide node* and *Prune branch
  from here*. Both disabled (with tooltip) on the primary seed.
- **Edge right-click** on the existing invisible `linkHit` targets: small
  context menu with *Hide transaction*.
- **Edge list** (`TraceTab.jsx`): new leading eye-toggle column. Hidden rows
  stay in the table, dimmed (opacity ~0.35), so they can be found and
  restored. Header bulk controls: *hide < [X] ETH* (numeric input + apply),
  *invert*, *restore all*. Bulk ops act on the currently filtered view
  (i.e. they respect the active segment filter).
- **Node list** (new component `graph/NodeListPanel.jsx`, rendered beside the
  edge list as a collapsible panel): one row per discovered address, derived
  from `edges` — short address (via `CopyAddress`), known label, category,
  visible-tx count, eye toggle. Hidden and auto-orphaned rows render dimmed.
  Row hover highlights the node in the graph (prop-driven, applied via
  `selRef`); clicking the address opens the investigate flow. Sortable by
  tx count / category.
- **Guard rail**: a pill overlay on the graph canvas next to the category
  filter overlay — `4 NODES · 12 TX HIDDEN — RESTORE ALL` — rendered only
  when `hiddenNodes.size + hiddenEdges.size > 0`. One click restores
  everything manual (category filter state is separate and unaffected).

### 4. Persistence

Hidden sets serialize as arrays inside the same two payloads that already
carry `edges`:

- **Session** — the `last_trace` state saved through `stateSync.js`:
  `state.hiddenNodes`, `state.hiddenEdges`. Restored on reload with the rest
  of the trace session.
- **Case snapshots** — added to the snapshot payload where `edges`,
  parameters, and layout are saved in `TraceTab.jsx`; applied on case
  reopen. Layout-only saves (existing behavior) also carry current hidden
  state — visibility is part of the analyst's curated view.

Missing keys on old sessions/snapshots deserialize to empty sets — fully
backward compatible. Trace/segment merges never touch the hidden sets;
starting a brand-new trace (new seed, non-merge) clears them.

### 5. Invariants

- The `edges` array is never filtered or mutated by any visibility feature.
- `display` has exactly one writer (`applyVisibility`); `opacity` remains the
  timeline/highlight channel.
- Dashboard works with `L2_AVAILABLE=false` — nothing here touches the DB.

### 6. Error handling

- Unknown keys in restored hidden sets (e.g. edges dropped from a re-run
  trace) are ignored harmlessly — resolution only intersects with edges that
  exist, so stale keys are inert and need no cleanup pass.
- `computePruneSet` on a disconnected graph (already-hidden bridges) is safe:
  reachability starts at the seed over visible edges by definition.

### 7. Testing

`visibility.test.js` (same runner/pattern as the twelve existing
`graph/*.test.js` files):

- `edgeKey`: tx_hash present / missing / duplicated tx_hash rows.
- `resolveVisibility`: hidden endpoint hides edge; orphan auto-hide; primary
  seed immunity; segment seed **not** immune; empty sets → all visible.
- `computePruneSet`: linear chain A→B→C→D pruning B and C; diamond (multi-path
  node survives pruning one path); prune across merged segments; prune with
  pre-existing hidden edges.

Manual verification: run a depth-2+ trace, hide/prune from all four entry
points, confirm restore-all, reload the page (session restore), save + reopen
a case (snapshot restore), and `npx vite build` passes.
