# Graph Visibility Workspace Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let analysts hide/prune individual nodes, edges, and whole branches of a completed trace graph — from the graph, the edge list, or a new node list — without mutating trace data, with state persisted in the session and case snapshots.

**Architecture:** A new pure module `graph/visibility.js` computes visible node/edge sets from `(edges, hiddenNodes, hiddenEdges, seed)`. `TraceTab` owns the two hidden Sets and all mutation handlers; `TraceGraph`'s existing `applyCategoryFilters()` generalizes into `applyVisibility()` — the single writer of the D3 `display` attribute (categories + manual hides + flow dots). Edge list and a new NodeListPanel are checkbox views over the same state. No graph rebuild on toggle.

**Tech Stack:** React 18, D3 v7, Vite 5, Node built-in test runner (`node --test`). No new dependencies.

**Spec:** `docs/superpowers/specs/2026-07-05-graph-visibility-workspace-design.md`

## Global Constraints

- Frontend only: every change is under `dashboard/frontend/src/`. Zero backend changes.
- The `edges` array is NEVER filtered or mutated by visibility features — hiding is a view.
- `display` attr has exactly one writer (`applyVisibility`); `opacity` stays the timeline/highlight channel (`useTimeline.js` untouched).
- The primary seed (`seedAddress`) can never be hidden or pruned. Segment seeds from expansions are ordinary, prunable nodes.
- All addresses compared lowercase.
- Pure modules have no React/D3 imports and get `node --test` tests (pattern: `graph/pathHighlight.test.js`).
- After any `.jsx` change: `cd dashboard/frontend && npx vite build` must pass.
- Work on branch `feature/graph-visibility-workspace` (from `main`).
- Note: `graph/pathHighlight.js` already exports an `edgeKey(e)` — do NOT reuse or shadow it; this feature's key function is named `visEdgeKey`.

---

### Task 1: `visibility.js` pure module (TDD)

**Files:**
- Create: `dashboard/frontend/src/components/graph/visibility.js`
- Test: `dashboard/frontend/src/components/graph/visibility.test.js`

**Interfaces:**
- Consumes: nothing (pure).
- Produces (used by Tasks 2–5):
  - `visEdgeKey(edge, index) -> string` — `edge._visKey` if present, else `tx_hash`, else `` `${from}|${to}|${index}` `` (addresses lowercased).
  - `resolveVisibility(edges, hiddenNodes, hiddenEdges, seed) -> { visibleNodeIds: Set, visibleEdgeKeys: Set, orphanedNodeIds: Set }` — node visibility is UNDIRECTED reachability from the seed over visible edges (as implemented; supersedes the incident-edge draft below)
  - `computePruneSet(edges, rootNode, seed, hiddenNodes, hiddenEdges) -> { nodes: Set, edges: Set }`
  - All Sets contain lowercase strings.

- [ ] **Step 1: Write the failing tests**

```js
// dashboard/frontend/src/components/graph/visibility.test.js
// Unit tests for visibility.js — pure, no DOM/D3, runs under Node's
// built-in test runner: `node --test src/components/graph/visibility.test.js`
import { test, describe } from "node:test";
import assert from "node:assert/strict";
import { visEdgeKey, resolveVisibility, computePruneSet } from "./visibility.js";

// Seed A fans out to B and X; B continues to C then D (A→B→C→D, A→X).
function chainGraph() {
  return [
    { from: "A", to: "B", weight: 1, tx_hash: "h1" },
    { from: "B", to: "C", weight: 2, tx_hash: "h2" },
    { from: "C", to: "D", weight: 3, tx_hash: "h3" },
    { from: "A", to: "X", weight: 5, tx_hash: "h4" },
  ];
}

// Diamond: A→B→D and A→C→D — D reachable through two paths.
function diamondGraph() {
  return [
    { from: "A", to: "B", weight: 1, tx_hash: "d1" },
    { from: "B", to: "D", weight: 1, tx_hash: "d2" },
    { from: "A", to: "C", weight: 1, tx_hash: "d3" },
    { from: "C", to: "D", weight: 1, tx_hash: "d4" },
  ];
}

describe("visEdgeKey", () => {
  test("uses tx_hash when present", () => {
    assert.equal(visEdgeKey({ from: "A", to: "B", tx_hash: "0xAB" }, 0), "0xAB");
  });
  test("falls back to from|to|index when tx_hash missing/empty", () => {
    assert.equal(visEdgeKey({ from: "0xAA", to: "0xBB", tx_hash: "" }, 7), "0xaa|0xbb|7");
  });
  test("prefers a precomputed _visKey", () => {
    assert.equal(visEdgeKey({ _visKey: "K", from: "A", to: "B", tx_hash: "h" }, 0), "K");
  });
});

describe("resolveVisibility", () => {
  test("empty hidden sets -> everything visible, no orphans", () => {
    const r = resolveVisibility(chainGraph(), new Set(), new Set(), "A");
    assert.deepEqual([...r.visibleNodeIds].sort(), ["a", "b", "c", "d", "x"]);
    assert.equal(r.visibleEdgeKeys.size, 4);
    assert.equal(r.orphanedNodeIds.size, 0);
  });
  test("hiding a node hides its incident edges", () => {
    const r = resolveVisibility(chainGraph(), new Set(["x"]), new Set(), "A");
    assert.ok(!r.visibleNodeIds.has("x"));
    assert.ok(!r.visibleEdgeKeys.has("h4"));
    assert.ok(r.visibleEdgeKeys.has("h1"));
  });
  test("hiding an edge orphans a leaf endpoint (auto-hide)", () => {
    const r = resolveVisibility(chainGraph(), new Set(), new Set(["h4"]), "A");
    assert.ok(!r.visibleNodeIds.has("x"));
    assert.ok(r.orphanedNodeIds.has("x"));
  });
  test("primary seed is immune to hiding", () => {
    const r = resolveVisibility(chainGraph(), new Set(["a"]), new Set(), "A");
    assert.ok(r.visibleNodeIds.has("a"));
    assert.ok(r.visibleEdgeKeys.has("h1")); // seed's edges survive too
  });
  test("seed stays visible even when all its edges are hidden", () => {
    const r = resolveVisibility(chainGraph(), new Set(), new Set(["h1", "h4"]), "A");
    assert.ok(r.visibleNodeIds.has("a"));
  });
  test("a node hidden by name is not double-counted as orphan", () => {
    const r = resolveVisibility(chainGraph(), new Set(["d"]), new Set(), "A");
    assert.ok(!r.visibleNodeIds.has("d"));
    assert.ok(!r.orphanedNodeIds.has("d"));
  });
});

describe("computePruneSet", () => {
  test("pruning B on a chain takes B, C, D and their edges", () => {
    const p = computePruneSet(chainGraph(), "B", "A", new Set(), new Set());
    assert.deepEqual([...p.nodes].sort(), ["b", "c", "d"]);
    assert.deepEqual([...p.edges].sort(), ["h1", "h2", "h3"]);
  });
  test("pruning mid-chain C takes only C and D (multi-hop across segments)", () => {
    const p = computePruneSet(chainGraph(), "C", "A", new Set(), new Set());
    assert.deepEqual([...p.nodes].sort(), ["c", "d"]);
    assert.deepEqual([...p.edges].sort(), ["h2", "h3"]);
  });
  test("diamond: node reachable via another path survives", () => {
    const p = computePruneSet(diamondGraph(), "B", "A", new Set(), new Set());
    assert.deepEqual([...p.nodes].sort(), ["b"]);
    assert.deepEqual([...p.edges].sort(), ["d1", "d2"]);
    assert.ok(!p.nodes.has("d")); // D survives via A→C→D
  });
  test("pruning the primary seed is a no-op", () => {
    const p = computePruneSet(chainGraph(), "A", "A", new Set(), new Set());
    assert.equal(p.nodes.size, 0);
    assert.equal(p.edges.size, 0);
  });
  test("respects pre-existing hidden edges (already-cut bridge)", () => {
    // h2 (B→C) already hidden: C,D already invisible; pruning B takes only B+h1.
    const p = computePruneSet(chainGraph(), "B", "A", new Set(), new Set(["h2"]));
    assert.deepEqual([...p.nodes].sort(), ["b"]);
    assert.deepEqual([...p.edges].sort(), ["h1"]);
  });
});
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd dashboard/frontend && node --test src/components/graph/visibility.test.js`
Expected: FAIL — `Cannot find module './visibility.js'`

- [ ] **Step 3: Write the implementation**

```js
// dashboard/frontend/src/components/graph/visibility.js
// NEW: VisibilityWorkspace — pure visibility model for the trace graph.
// No React, no D3. Rules (see spec 2026-07-05):
//   1. The primary seed is never hidden, regardless of input sets.
//   2. An edge is visible iff its key is not hidden AND neither endpoint is hidden.
//   3. A non-seed node with zero visible incident edges is auto-hidden (orphan).
// All ids/keys are lowercase strings. The edges array is never mutated.

const lc = (s) => (s || "").toLowerCase();

/** Stable identity for one transaction row. Prefers a precomputed _visKey,
 * then tx_hash, then a positional composite (stable within a session because
 * the edges array is append-only across segment merges). */
export function visEdgeKey(edge, index) {
  if (edge?._visKey) return edge._visKey;
  if (edge?.tx_hash) return edge.tx_hash;
  return `${lc(edge?.from)}|${lc(edge?.to)}|${index}`;
}

/** Resolve which nodes/edges are visible given the analyst's hidden sets. */
export function resolveVisibility(edges, hiddenNodes, hiddenEdges, seed) {
  const seedL = lc(seed);
  const isNodeHidden = (id) => id !== seedL && hiddenNodes.has(id); // rule 1

  const visibleEdgeKeys = new Set();
  const nodesWithVisibleEdge = new Set();
  const allNodeIds = new Set([seedL]);

  (edges || []).forEach((e, i) => {
    const from = lc(e.from), to = lc(e.to);
    if (from) allNodeIds.add(from);
    if (to) allNodeIds.add(to);
    const key = visEdgeKey(e, i);
    if (hiddenEdges.has(key)) return;            // rule 2a
    if (isNodeHidden(from) || isNodeHidden(to)) return; // rule 2b
    visibleEdgeKeys.add(key);
    nodesWithVisibleEdge.add(from);
    nodesWithVisibleEdge.add(to);
  });

  const visibleNodeIds = new Set([seedL]);
  const orphanedNodeIds = new Set();
  allNodeIds.forEach((id) => {
    if (id === seedL) return;
    if (isNodeHidden(id)) return;               // explicitly hidden, not an orphan
    if (nodesWithVisibleEdge.has(id)) visibleNodeIds.add(id);
    else orphanedNodeIds.add(id);               // rule 3
  });

  return { visibleNodeIds, visibleEdgeKeys, orphanedNodeIds };
}

/** Everything reachable ONLY through rootNode: remove root, take undirected
 * reachability from the seed over currently-visible edges; whatever is cut
 * off — plus root and its incident edges — is the prune set. Works at any
 * hop depth across merged trace segments (undirected handles fwd/back/both). */
export function computePruneSet(edges, rootNode, seed, hiddenNodes, hiddenEdges) {
  const seedL = lc(seed), rootL = lc(rootNode);
  if (rootL === seedL) return { nodes: new Set(), edges: new Set() };

  const { visibleNodeIds, visibleEdgeKeys } = resolveVisibility(edges, hiddenNodes, hiddenEdges, seed);
  if (!visibleNodeIds.has(rootL)) return { nodes: new Set(), edges: new Set() };

  // Adjacency over visible edges, excluding those touching root.
  const adj = new Map(); // id -> Set(id)
  const link = (a, b) => {
    if (!adj.has(a)) adj.set(a, new Set());
    adj.get(a).add(b);
  };
  (edges || []).forEach((e, i) => {
    const key = visEdgeKey(e, i);
    if (!visibleEdgeKeys.has(key)) return;
    const from = lc(e.from), to = lc(e.to);
    if (from === rootL || to === rootL) return;
    link(from, to); link(to, from);
  });

  // BFS from seed.
  const reached = new Set([seedL]);
  const queue = [seedL];
  while (queue.length) {
    const cur = queue.shift();
    (adj.get(cur) || []).forEach((nxt) => {
      if (!reached.has(nxt)) { reached.add(nxt); queue.push(nxt); }
    });
  }

  const prunedNodes = new Set();
  visibleNodeIds.forEach((id) => {
    if (id !== seedL && !reached.has(id)) prunedNodes.add(id);
  });
  const prunedEdges = new Set();
  (edges || []).forEach((e, i) => {
    const key = visEdgeKey(e, i);
    if (!visibleEdgeKeys.has(key)) return;
    const from = lc(e.from), to = lc(e.to);
    if (prunedNodes.has(from) || prunedNodes.has(to)) prunedEdges.add(key);
  });
  return { nodes: prunedNodes, edges: prunedEdges };
}
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd dashboard/frontend && node --test src/components/graph/visibility.test.js`
Expected: PASS — all tests, 0 failures. Also run the whole suite: `npm test` → all existing tests still pass.

- [ ] **Step 5: Commit**

```bash
git add dashboard/frontend/src/components/graph/visibility.js dashboard/frontend/src/components/graph/visibility.test.js
git commit -m "feat: pure visibility model (hide/orphan/prune) for trace graph"
```

---

### Task 2: TraceTab owns hidden state, keyed edges, persistence

**Files:**
- Modify: `dashboard/frontend/src/components/TraceTab.jsx`

**Interfaces:**
- Consumes: `visEdgeKey`, `computePruneSet` from `./graph/visibility.js` (Task 1).
- Produces (used by Tasks 3–5):
  - `keyedEdges` — `useMemo` copy of `edges` where every element carries `_visKey`; **this** (not raw `edges`) is what gets passed to `TraceGraph`, `EdgeTable`, and `NodeListPanel`.
  - State: `hiddenNodes: Set<string>`, `hiddenEdges: Set<string>`.
  - Handlers with exact signatures:
    `toggleNodeHidden(addr: string)`, `toggleEdgeHidden(key: string)`,
    `hideEdgeKeys(keys: string[])`, `pruneBranch(addr: string)`,
    `restoreAllHidden()`.

- [ ] **Step 1: Add state + keyed edges + handlers**

In `TraceTab.jsx`, import at top (near the `stateSync.js` import):

```js
import { visEdgeKey, computePruneSet } from "./graph/visibility.js"; // NEW: VisibilityWorkspace
```

Below the existing `const [edges, setEdges] = useState([]);` (line ~133) add:

```js
// NEW: VisibilityWorkspace — analyst-hidden nodes/edges. Pure view state:
// the edges array itself is never filtered or mutated.
const [hiddenNodes, setHiddenNodes] = useState(() => new Set());
const [hiddenEdges, setHiddenEdges] = useState(() => new Set());

// Every consumer (graph, edge list, node list) needs the SAME stable edge
// identity; computing _visKey once here avoids index drift between the raw
// edges array and TraceGraph's cluster-collapsed copy.
const keyedEdges = useMemo(
  () => edges.map((e, i) => (e._visKey ? e : { ...e, _visKey: visEdgeKey(e, i) })),
  [edges]
);

// Evaluated at call time (event handlers), so it is safe regardless of where
// graphSeed/address are declared in the component body.
const seedLower = () => (graphSeed || address.trim() || "").toLowerCase();

function toggleNodeHidden(addr) {
  const a = (addr || "").toLowerCase();
  if (!a || a === seedLower()) return; // primary seed is immune
  setHiddenNodes((prev) => {
    const next = new Set(prev);
    if (next.has(a)) next.delete(a); else next.add(a);
    return next;
  });
}

function toggleEdgeHidden(key) {
  if (!key) return;
  setHiddenEdges((prev) => {
    const next = new Set(prev);
    if (next.has(key)) next.delete(key); else next.add(key);
    return next;
  });
}

function hideEdgeKeys(keys) {
  if (!keys?.length) return;
  setHiddenEdges((prev) => {
    const next = new Set(prev);
    keys.forEach((k) => next.add(k));
    return next;
  });
}

function pruneBranch(addr) {
  const { nodes, edges: cut } = computePruneSet(
    keyedEdges, addr, seedLower(), hiddenNodes, hiddenEdges
  );
  if (!nodes.size && !cut.size) return;
  setHiddenNodes((prev) => new Set([...prev, ...nodes]));
  setHiddenEdges((prev) => new Set([...prev, ...cut]));
}

function restoreAllHidden() {
  setHiddenNodes(new Set());
  setHiddenEdges(new Set());
}
```

(If `useMemo` is not already imported from react in this file, add it to the react import.)

- [ ] **Step 2: Persist into the session (`blockchain_last_trace`)**

`blockchain_last_trace` is written from many call sites, so do NOT touch each one. Add a patch-in-place effect right after the handlers:

```js
// NEW: VisibilityWorkspace — persist hidden sets into the existing last_trace
// autosave (localStorage + server write-through) without touching its many
// write sites: patch the current record whenever the sets change.
useEffect(() => {
  try {
    const prev = JSON.parse(localStorage.getItem("blockchain_last_trace") || "null");
    if (!prev) return;
    prev.hiddenNodes = [...hiddenNodes];
    prev.hiddenEdges = [...hiddenEdges];
    persistLastTrace(prev);
  } catch {}
}, [hiddenNodes, hiddenEdges]);
```

(`persistLastTrace` is the existing helper at the top of the file that writes localStorage + `pushServerState`.)

- [ ] **Step 3: Restore + reset paths**

Three existing code paths set `setEdges(...)`; give each the matching hidden-set behavior:

1. **Session restore** (the block near line ~223 doing `setEdges(state.edges || [])`): add
   ```js
   setHiddenNodes(new Set(state.hiddenNodes || []));   // NEW: VisibilityWorkspace
   setHiddenEdges(new Set(state.hiddenEdges || []));
   ```
2. **Case snapshot restore** (block near line ~303 doing `setEdges(caseSnapshot.edges || [])`): add
   ```js
   setHiddenNodes(new Set(caseSnapshot.hiddenNodes || [])); // NEW: VisibilityWorkspace
   setHiddenEdges(new Set(caseSnapshot.hiddenEdges || []));
   ```
3. **Brand-new trace** (the non-merge reset near line ~408 doing `setEdges([])`): add
   ```js
   setHiddenNodes(new Set());   // NEW: VisibilityWorkspace — new seed, fresh view
   setHiddenEdges(new Set());
   ```
   Do NOT clear on merge/expansion traces (`mergeRef.current` truthy) — an expansion must keep the analyst's pruning.

- [ ] **Step 4: Case snapshot save payload**

In `handleSaveToCase` (payload object at line ~543), add two fields after `images:`:

```js
hiddenNodes: [...hiddenNodes],   // NEW: VisibilityWorkspace — curated view is part of the snapshot
hiddenEdges: [...hiddenEdges],
```

Note: these participate in `contentSignature`, so a visibility change counts as a substantive change (appends a new snapshot rather than updating in place). That is intended — a differently-pruned graph is different analyst content.

- [ ] **Step 5: Pass keyed edges + new props down**

- In the `<TraceGraph ...>` JSX (line ~1339): change `edges={edges}` to `edges={keyedEdges}` and add:
  ```jsx
  hiddenNodes={hiddenNodes}
  hiddenEdges={hiddenEdges}
  onToggleNodeHidden={toggleNodeHidden}
  onPruneBranch={pruneBranch}
  onToggleEdgeHidden={toggleEdgeHidden}
  onRestoreHidden={restoreAllHidden}
  ```
- In the `<EdgeTable ...>` JSX (line ~1359): change `edges={edges}` to `edges={keyedEdges}` and add:
  ```jsx
  hiddenEdges={hiddenEdges}
  onToggleEdge={toggleEdgeHidden}
  onHideEdges={hideEdgeKeys}
  onRestoreAll={restoreAllHidden}
  ```
  (TraceGraph/EdgeTable accept-and-ignore unknown props until Tasks 3–4 land, so build stays green.)

- [ ] **Step 6: Build and commit**

Run: `cd dashboard/frontend && npx vite build`
Expected: build succeeds, no errors.

```bash
git add dashboard/frontend/src/components/TraceTab.jsx
git commit -m "feat: TraceTab owns hide/prune state with session + snapshot persistence"
```

---

### Task 3: TraceGraph — unified applyVisibility, context menus, restore pill

**Files:**
- Modify: `dashboard/frontend/src/components/TraceGraph.jsx`

**Interfaces:**
- Consumes: props from Task 2 (`hiddenNodes`, `hiddenEdges`, `onToggleNodeHidden`, `onPruneBranch`, `onToggleEdgeHidden`, `onRestoreHidden`); `resolveVisibility` from `./graph/visibility.js`; incoming `edges` prop elements now carry `_visKey`.
- Produces: TraceGraph prop `hoverHighlightAddr: string|null` (lowercase address) — Task 5 wires it from the node list's row hover.

- [ ] **Step 1: Accept props + refs**

Add the new props to the component signature with safe defaults:

```js
hiddenNodes = new Set(), hiddenEdges = new Set(),
onToggleNodeHidden, onPruneBranch, onToggleEdgeHidden, onRestoreHidden,
```

Import: `import { resolveVisibility } from "./graph/visibility.js";`

Next to the existing `hiddenCatsRef` (line ~472) add:

```js
// NEW: VisibilityWorkspace — mirror props into refs for use inside D3 handlers
const hiddenNodesRef = useRef(hiddenNodes);
const hiddenEdgesRef = useRef(hiddenEdges);
useEffect(() => {
  hiddenNodesRef.current = hiddenNodes;
  hiddenEdgesRef.current = hiddenEdges;
  applyVisibility();
}, [hiddenNodes, hiddenEdges]);
```

- [ ] **Step 2: Carry `_visKey` onto link datums**

In the `links.push({...})` inside `buildGraph` (line ~787), add one field:

```js
_visKey: e._visKey || "",   // NEW: VisibilityWorkspace — "" on cluster-aggregated edges (not individually hideable from the graph)
```

- [ ] **Step 3: Generalize `applyCategoryFilters` → `applyVisibility`**

Replace the body of `applyCategoryFilters()` (lines ~570–594) with a renamed function; keep a one-line alias so existing call sites don't break, then update the call at the end of `buildGraph` (line ~1550) and in `toggleCategory` to call `applyVisibility()`:

```js
// NEW: VisibilityWorkspace — SINGLE writer of the `display` attribute.
// Merges category hides (existing) + manual node/edge hides + orphan
// auto-hiding into one resolution. Timeline/highlights keep using opacity.
function applyVisibility() {
  const s = selRef.current;
  if (!s) return;
  const hiddenCats = hiddenCatsRef.current;
  const resolved = resolveVisibility(
    edges, hiddenNodesRef.current, hiddenEdgesRef.current, s.seed
  );
  // Cluster super-nodes (EntityClustering) are synthetic — they never appear
  // in the raw edges array, so resolveVisibility would misread them as
  // orphans. They stay governed by the category filter only; their datum is
  // identifiable by `_clusterKey`.
  const isHiddenDatum = (d) => {
    const id  = d?.id ?? d;                    // accepts a node datum or a bare id
    const idL = (id || "").toLowerCase();
    if (idL === s.seed) return false;                       // seed always visible
    if (hiddenCats.has(s.nodeTypeMap.get(id) || "unknown")) return true; // category
    if (d && typeof d === "object" && d._clusterKey) return false; // cluster: category only
    return !resolved.visibleNodeIds.has(idL);               // manual hide or orphan
  };
  const edgeHidden = (d) => {
    // d.source/d.target are node datums after D3 resolves them, bare id
    // strings before — isHiddenDatum accepts both shapes.
    if (isHiddenDatum(d.source) || isHiddenDatum(d.target)) return true;
    return d._visKey ? !resolved.visibleEdgeKeys.has(d._visKey) : false;
  };
  const nodeDisplay = (d) => (isHiddenDatum(d) ? "none" : null);
  const linkDisplay = (d) => (edgeHidden(d) ? "none" : null);
  s.node.attr("display", nodeDisplay);
  s.label.attr("display", nodeDisplay);
  s.labelRect.attr("display", nodeDisplay);
  s.badge?.attr("display", nodeDisplay);
  s.sanctText?.attr("display", nodeDisplay);
  s.entityBadge?.attr("display", nodeDisplay);
  s.link.attr("display", linkDisplay);
  s.linkHit?.attr("display", linkDisplay);
  s.edgeLabel?.attr("display", linkDisplay);  // labels of hidden edges go too
  s.dot?.attr("display", linkDisplay);        // flow dots must stop animating on hidden edges
}
const applyCategoryFilters = applyVisibility; // category toggles route through the same writer
```

Note on `isHiddenDatum`: node selections (`s.node`, `s.label`, …) bind node **datums** (which carry `_clusterKey` on cluster super-nodes), so the cluster guard works there; link `source`/`target` are node datums after D3 resolves them, or bare id strings before — both shapes are accepted.

- [ ] **Step 4: Node context menu items**

In the non-cluster branch of the context menu (after the "← Trace backward from here" MenuItem, line ~1788), add:

```jsx
{/* NEW: VisibilityWorkspace — hide / prune (disabled on the primary seed) */}
<MenuItem
  disabled={(contextMenu.nodeId || "").toLowerCase() === (seedAddress || "").toLowerCase()}
  onClick={() => { onToggleNodeHidden?.(contextMenu.nodeId); closeMenu(); }}
>
  🚫 Hide node
</MenuItem>
<MenuItem
  disabled={(contextMenu.nodeId || "").toLowerCase() === (seedAddress || "").toLowerCase()}
  onClick={() => { onPruneBranch?.(contextMenu.nodeId); closeMenu(); }}
>
  ✂ Prune branch from here
</MenuItem>
```

(Check `MenuItem`'s existing `disabled` prop support — it is already used by the Watch item at line ~1824.)

- [ ] **Step 5: Edge right-click → hide transaction**

Where `linkHit` gets its event handlers in `buildGraph` (the same selection stored into `selRef`; it already has click handlers for the edge panel), add:

```js
.on("contextmenu", (event, d) => {
  event.preventDefault();
  if (d._visKey) {
    setEdgeMenu({ visible: true, x: event.clientX, y: event.clientY, visKey: d._visKey });
  }
})
```

Add the state + a minimal menu next to the node context menu code:

```js
// NEW: VisibilityWorkspace — tiny context menu for edges (hide transaction)
const [edgeMenu, setEdgeMenu] = useState({ visible: false, x: 0, y: 0, visKey: null });
useEffect(() => {
  if (!edgeMenu.visible) return;
  const close = () => setEdgeMenu((m) => ({ ...m, visible: false }));
  window.addEventListener("click", close);
  return () => window.removeEventListener("click", close);
}, [edgeMenu.visible]);
```

```jsx
const edgeMenuEl = edgeMenu.visible && (
  <div style={{
    position: "fixed", left: edgeMenu.x, top: edgeMenu.y, zIndex: 10000,
    background: "var(--bg-elevated, #131722)",
    border: "1px solid var(--border-normal, #2A3142)",
    borderRadius: "4px", boxShadow: "0 8px 24px rgba(0,0,0,0.55)",
  }}
  onContextMenu={(e) => e.preventDefault()}>
    <MenuItem onClick={() => {
      onToggleEdgeHidden?.(edgeMenu.visKey);
      setEdgeMenu((m) => ({ ...m, visible: false }));
    }}>
      🚫 Hide transaction
    </MenuItem>
  </div>
);
```

Render `{edgeMenuEl}` wherever `{contextMenuEl}` is rendered (both normal and expanded views).

- [ ] **Step 6: Restore pill overlay**

Next to the category-filter overlay (bottom-left, line ~1633 region), render when anything is manually hidden:

```jsx
{(hiddenNodes.size + hiddenEdges.size > 0) && (
  <button
    onClick={() => onRestoreHidden?.()}
    title="Restore all manually hidden nodes and transactions"
    style={{
      padding: "3px 10px", borderRadius: 3, cursor: "pointer", marginLeft: 6,
      fontFamily: "var(--font-mono)", fontSize: "0.55rem", letterSpacing: "0.08em",
      background: "rgba(239,68,68,0.12)", border: "1px solid #EF4444", color: "#FCA5A5",
    }}
  >
    {hiddenNodes.size} NODES · {hiddenEdges.size} TX HIDDEN — RESTORE ALL
  </button>
)}
```

- [ ] **Step 7: External hover-highlight prop (consumed by NodeListPanel in Task 5)**

Add prop `hoverHighlightAddr = null` (lowercase address or null) to the component signature, plus an effect that rings the hovered node without touching `display`/`opacity` channels:

```js
// NEW: VisibilityWorkspace — ring the node the analyst hovers in the node list.
useEffect(() => {
  const s = selRef.current;
  if (!s) return;
  s.node
    .attr("stroke-width", (d) => ((d.id || "").toLowerCase() === hoverHighlightAddr ? 4 : null))
    .attr("stroke", (d) => ((d.id || "").toLowerCase() === hoverHighlightAddr ? "#F59E0B" : null));
}, [hoverHighlightAddr]);
```

(`null` restores the attribute so the node's default/risk-border styling reasserts itself. If nodes already carry a base `stroke` from the risk-border feature at line ~1203, snapshot it: replace `null` with the same value that code sets — check that block and mirror it so un-hovering restores the risk border exactly.)

- [ ] **Step 8: Build, verify manually, commit**

Run: `cd dashboard/frontend && npx vite build` → succeeds.
Manual check (`bash dashboard/start.sh`, run a depth-2 trace): right-click a hop-1 node → Hide node (node + edges + downstream orphans vanish, flow dots stop); right-click another → Prune branch (whole subtree vanishes); pill shows counts; RESTORE ALL brings everything back; category filter and timeline still work.

```bash
git add dashboard/frontend/src/components/TraceGraph.jsx
git commit -m "feat: unified applyVisibility + hide/prune context menus + restore pill"
```

---

### Task 4: EdgeTable — eye toggles + bulk operations

**Files:**
- Modify: `dashboard/frontend/src/components/TraceTab.jsx` (the `EdgeTable` component, line ~1624)

**Interfaces:**
- Consumes: props added in Task 2 Step 5: `hiddenEdges: Set`, `onToggleEdge(key)`, `onHideEdges(keys[])`, `onRestoreAll()`. Rows are `keyedEdges` elements (each has `_visKey`).
- Produces: nothing.

- [ ] **Step 1: Extend signature and add the eye column**

```js
function EdgeTable({ edges, onInvestigate, traceSegments = [], activeSegmentFilter = null,
                     setActiveSegmentFilter = () => {},
                     hiddenEdges = new Set(), onToggleEdge = () => {},
                     onHideEdges = () => {}, onRestoreAll = () => {} }) {
```

In `<thead>`, add a narrow first header cell before FROM: `<th style={{ ...thStyle, cursor: "default", width: 34 }} title="Visibility" />`.

In each `<tr>`: derive `const hidden = hiddenEdges.has(edge._visKey);`, set the row style to `style={{ borderBottom: "1px solid var(--border-dim)", opacity: hidden ? 0.35 : 1 }}`, and add as the first cell:

```jsx
<td style={{ padding: "7px 6px 7px 10px", width: 34 }}>
  <button
    onClick={() => onToggleEdge(edge._visKey)}
    title={hidden ? "Show this transaction in the graph" : "Hide this transaction from the graph"}
    style={{ background: "none", border: "none", cursor: "pointer", fontSize: "0.7rem",
             color: hidden ? "var(--text-secondary)" : "var(--accent-cyan)", padding: 0 }}
  >
    {hidden ? "◌" : "◉"}
  </button>
</td>
```

Hidden rows stay in the table (dimmed) so they can be found and restored.

- [ ] **Step 2: Bulk controls in the header row**

Add local state `const [bulkEth, setBulkEth] = useState("");` and, in the header flex div (next to the segment filter buttons), a control group:

```jsx
{/* NEW: VisibilityWorkspace — bulk visibility ops (act on the current segment-filtered view) */}
<div style={{ display: "flex", alignItems: "center", gap: 4 }}>
  <input
    value={bulkEth}
    onChange={(e) => setBulkEth(e.target.value)}
    placeholder="ETH"
    style={{ width: 52, padding: "2px 6px", fontFamily: "var(--font-mono)", fontSize: "0.55rem",
             background: "transparent", border: "1px solid var(--border-normal)",
             borderRadius: 2, color: "var(--text-primary)" }}
  />
  <button onClick={() => {
    const t = parseFloat(bulkEth);
    if (!Number.isFinite(t)) return;
    onHideEdges(segmentFiltered.filter(e => (parseFloat(e.weight) || 0) < t).map(e => e._visKey));
  }} style={bulkBtnStyle}>HIDE &lt; ETH</button>
  <button onClick={() => {
    segmentFiltered.forEach(e => onToggleEdge(e._visKey));
  }} style={bulkBtnStyle}>INVERT</button>
  <button onClick={onRestoreAll} style={bulkBtnStyle}>RESTORE ALL</button>
</div>
```

with

```js
const bulkBtnStyle = {
  padding: "3px 8px", borderRadius: 2, cursor: "pointer",
  fontFamily: "var(--font-mono)", fontSize: "0.55rem", letterSpacing: "0.05em",
  background: "transparent", border: "1px solid var(--border-normal)",
  color: "var(--text-secondary)",
};
```

Caveat: INVERT calls `onToggleEdge` per row — Task 2's `toggleEdgeHidden` uses the functional updater, so batched toggles within one React render are safe. Update the header count line to show hidden count: `EDGE LIST — {sorted.length} HOPS · {[...hiddenEdges].length} HIDDEN` (only append the hidden part when > 0).

- [ ] **Step 3: Build, verify, commit**

Run: `cd dashboard/frontend && npx vite build` → succeeds.
Manual: toggle an eye → edge disappears from graph instantly and row dims; HIDE < 0.5 hides all small edges in the current segment view; INVERT flips; RESTORE ALL clears; hidden state survives a page reload (session restore from Task 2).

```bash
git add dashboard/frontend/src/components/TraceTab.jsx
git commit -m "feat: edge list eye toggles + bulk hide/invert/restore"
```

---

### Task 5: NodeListPanel — interactive node list

**Files:**
- Create: `dashboard/frontend/src/components/graph/NodeListPanel.jsx`
- Modify: `dashboard/frontend/src/components/TraceTab.jsx` (render it next to the EdgeTable)

**Interfaces:**
- Consumes: `keyedEdges`, `hiddenNodes`, `hiddenEdges`, `toggleNodeHidden`, `pruneBranch` from Task 2; `resolveVisibility` from Task 1; TraceGraph's `hoverHighlightAddr` prop from Task 3; existing `traceNodes` (elements `{ id, type, ... }`) and `onInvestigate` from TraceTab; `CopyAddress` component.
- Produces: nothing.

- [ ] **Step 1: Create the component**

```jsx
// dashboard/frontend/src/components/graph/NodeListPanel.jsx
// NEW: VisibilityWorkspace — interactive roster of every discovered address.
// Each row: short address, category, visible-tx count, eye toggle, prune.
// Hidden and auto-orphaned rows render dimmed. Pure view — mutations happen
// through the callbacks TraceTab owns.
import { useMemo, useState } from "react";
import CopyAddress from "../CopyAddress.jsx";
import { resolveVisibility } from "./visibility.js";

const MONO = { fontFamily: "var(--font-mono)", fontSize: "var(--text-xs)", letterSpacing: "0.02em" };

export default function NodeListPanel({
  edges = [], nodes = [], seed = "",
  hiddenNodes = new Set(), hiddenEdges = new Set(),
  onToggleNode = () => {}, onPruneBranch = () => {}, onInvestigate,
  onHover = () => {},   // called with lowercase address on row enter, null on leave
}) {
  const [sortKey, setSortKey] = useState("txCount"); // txCount | category
  const seedL = (seed || "").toLowerCase();

  const typeMap = useMemo(() => {
    const m = new Map();
    nodes.forEach((n) => m.set((n.id || "").toLowerCase(), n.type || "unknown"));
    return m;
  }, [nodes]);

  const rows = useMemo(() => {
    const resolved = resolveVisibility(edges, hiddenNodes, hiddenEdges, seedL);
    const counts = new Map(); // addr -> { total, visible }
    edges.forEach((e, i) => {
      const key = e._visKey;
      [((e.from || "").toLowerCase()), ((e.to || "").toLowerCase())].forEach((a) => {
        if (!a) return;
        if (!counts.has(a)) counts.set(a, { total: 0, visible: 0 });
        counts.get(a).total += 1;
        if (resolved.visibleEdgeKeys.has(key)) counts.get(a).visible += 1;
      });
    });
    const out = [...counts.entries()].map(([addr, c]) => ({
      addr,
      isSeed: addr === seedL,
      category: typeMap.get(addr) || "unknown",
      txCount: c.total,
      visibleTx: c.visible,
      hidden: hiddenNodes.has(addr),
      orphaned: resolved.orphanedNodeIds.has(addr),
    }));
    out.sort((a, b) => {
      if (a.isSeed !== b.isSeed) return a.isSeed ? -1 : 1; // seed pinned first
      if (sortKey === "category") return a.category.localeCompare(b.category) || b.txCount - a.txCount;
      return b.txCount - a.txCount;
    });
    return out;
  }, [edges, hiddenNodes, hiddenEdges, seedL, typeMap, sortKey]);

  const hiddenCount = rows.filter((r) => r.hidden || r.orphaned).length;

  return (
    <div style={{ background: "var(--bg-card)", border: "1px solid var(--border-normal)", borderRadius: 2, overflow: "hidden" }}>
      <div style={{ padding: "8px 12px", borderBottom: "1px solid var(--border-dim)",
                    display: "flex", alignItems: "center", justifyContent: "space-between" }}>
        <span style={{ ...MONO, fontSize: "0.60rem", letterSpacing: "0.12em", color: "var(--text-secondary)" }}>
          NODE LIST — {rows.length} ADDRESSES{hiddenCount ? ` · ${hiddenCount} HIDDEN` : ""}
        </span>
        <button
          onClick={() => setSortKey((k) => (k === "txCount" ? "category" : "txCount"))}
          style={{ ...MONO, fontSize: "0.55rem", background: "transparent", cursor: "pointer",
                   border: "1px solid var(--border-normal)", borderRadius: 2,
                   color: "var(--text-secondary)", padding: "3px 8px" }}
        >
          SORT: {sortKey === "txCount" ? "TX COUNT" : "CATEGORY"}
        </button>
      </div>
      <div style={{ overflowY: "auto", maxHeight: 420 }}>
        {rows.map((r) => (
          <div key={r.addr}
               onMouseEnter={() => onHover(r.addr)}
               onMouseLeave={() => onHover(null)}
               style={{ display: "flex", alignItems: "center", gap: 8, padding: "6px 10px",
                        borderBottom: "1px solid var(--border-dim)",
                        opacity: r.hidden || r.orphaned ? 0.35 : 1 }}>
            <button
              onClick={() => onToggleNode(r.addr)}
              disabled={r.isSeed}
              title={r.isSeed ? "The trace seed cannot be hidden"
                    : r.hidden ? "Show this address in the graph" : "Hide this address from the graph"}
              style={{ background: "none", border: "none", padding: 0, fontSize: "0.7rem",
                       cursor: r.isSeed ? "not-allowed" : "pointer",
                       color: r.hidden ? "var(--text-secondary)" : "var(--accent-cyan)" }}
            >
              {r.hidden ? "◌" : "◉"}
            </button>
            <CopyAddress address={r.addr}>
              <button onClick={() => onInvestigate?.(r.addr)} title={r.addr}
                      style={{ ...MONO, background: "none", border: "none", cursor: "pointer",
                               color: r.isSeed ? "var(--accent-amber)" : "var(--text-secondary)", padding: 0 }}>
                {r.addr.slice(0, 8)}·····{r.addr.slice(-6)}
              </button>
            </CopyAddress>
            <span style={{ ...MONO, fontSize: "0.55rem", color: "var(--text-secondary)", flex: 1 }}>
              {r.isSeed ? "SEED" : r.category}{r.orphaned && !r.hidden ? " · orphaned" : ""}
            </span>
            <span style={{ ...MONO, color: "var(--accent-cyan)" }}>{r.visibleTx}/{r.txCount} tx</span>
            {!r.isSeed && (
              <button onClick={() => onPruneBranch(r.addr)} title="Prune everything reachable only through this address"
                      style={{ ...MONO, fontSize: "0.55rem", background: "transparent", cursor: "pointer",
                               border: "1px solid var(--border-normal)", borderRadius: 2,
                               color: "var(--text-secondary)", padding: "2px 6px" }}>
                ✂
              </button>
            )}
          </div>
        ))}
      </div>
    </div>
  );
}
```

- [ ] **Step 2: Render it in TraceTab**

Import `NodeListPanel from "./graph/NodeListPanel.jsx"` and render it directly below the `<EdgeTable ...>` block (line ~1358), inside the same `edges.length > 0` guard, wrapped so edge and node lists sit side by side on wide screens:

```jsx
{edges.length > 0 && (
  <div style={{ display: "grid", gridTemplateColumns: "minmax(0, 2fr) minmax(0, 1fr)", gap: 12, alignItems: "start" }}>
    <EdgeTable ... existing props ... />
    <NodeListPanel
      edges={keyedEdges}
      nodes={traceNodes}
      seed={graphSeed || address.trim()}
      hiddenNodes={hiddenNodes}
      hiddenEdges={hiddenEdges}
      onToggleNode={toggleNodeHidden}
      onPruneBranch={pruneBranch}
      onInvestigate={onInvestigate}
      onHover={setNodeListHover}
    />
  </div>
)}
```

(Replace the existing bare `<EdgeTable>` block with this grid; keep every existing EdgeTable prop.)

Wire the hover channel in TraceTab: add `const [nodeListHover, setNodeListHover] = useState(null);` next to the hidden-set state from Task 2, and pass `hoverHighlightAddr={nodeListHover}` to `<TraceGraph>` (the prop was added in Task 3 Step 7).

- [ ] **Step 3: Build, verify, commit**

Run: `cd dashboard/frontend && npx vite build` → succeeds.
Manual: node list shows all addresses with categories and tx counts; seed pinned first and not hideable; eye toggle hides node + its edges in the graph; ✂ prunes the branch; orphaned rows dim automatically when their last edge is hidden from the edge list.

```bash
git add dashboard/frontend/src/components/graph/NodeListPanel.jsx dashboard/frontend/src/components/TraceTab.jsx
git commit -m "feat: interactive node list panel with hide + prune controls"
```

---

### Task 6: End-to-end verification pass

**Files:**
- No new files. Fix anything found; amend the relevant component.

**Interfaces:** n/a.

- [ ] **Step 1: Full test suite**

Run: `cd dashboard/frontend && npm test`
Expected: all `graph/*.test.js` pass, including `visibility.test.js`.

- [ ] **Step 2: Build**

Run: `cd dashboard/frontend && npx vite build`
Expected: success.

- [ ] **Step 3: Manual workflow (dashboard running via `bash dashboard/start.sh`)**

Walk the full spec scenario and check each box:

1. Run a forward trace, depth 2+, on a seed with several counterparties.
2. Graph: right-click hop-1 node → Hide node → node, its edges, and downstream orphans vanish; flow dots stop on hidden edges.
3. Graph: right-click another hop-1 node → Prune branch → whole subtree vanishes (multi-hop: expand a node first via "Trace forward from here", then prune the expansion seed — its C/D-level children must vanish too).
4. Edge list: eye toggle hides a single tx instantly; bulk HIDE < X ETH works on the segment-filtered view; INVERT flips; hidden rows dim but stay listed.
5. Node list: counts update live (`visible/total tx`); orphan rows dim automatically.
6. Pill: shows `N NODES · M TX HIDDEN — RESTORE ALL`; clicking restores everything; category filter state is unaffected.
7. Timeline + category filter still compose correctly with manual hides.
8. Reload the page → hidden state restored with the session.
9. Save to case → reopen the case → pruned view restored; old snapshots (without the new keys) still open with everything visible.
10. Start a brand-new trace (different seed) → hidden sets reset.

- [ ] **Step 4: Commit any fixes**

```bash
git add -A dashboard/frontend
git commit -m "fix: visibility workspace verification fixes"   # only if fixes were needed
```
