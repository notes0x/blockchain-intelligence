# Breadcrumbs-style Trace Graph Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Reshape the Fund Flow Graph to a Breadcrumbs-style investigation UX — directional arrow edges with a flow-color theme, force-directed auto-layout with collision avoidance and stable post-expansion behavior, a left tool palette, a minimap/zoom-% control, and inline per-node expansion.

**Architecture:** Keep `TraceGraph.jsx` as the orchestrator that owns the D3 selections; extract the new, focused pieces into `graph/forceLayout.js`, `graph/edgeMarkers.js`, `graph/Toolbar.jsx`, `graph/Minimap.jsx`. A persistent `d3.forceSimulation` owns arrangement; settled/dragged positions persist as absolute `x/y` to `localStorage` and seed the sim pre-settled on reload.

**Tech Stack:** React 18 (no TypeScript), D3 v7.9, react-rnd 10.5 (existing label drag), Tailwind utility classes, Vite build.

## Global Constraints

- No TypeScript anywhere in the frontend — `.jsx` only.
- After any `.jsx`/`.css` change, rebuild: `cd dashboard/frontend && npx vite build`.
- **No frontend test runner exists.** Do not invent one. Each task's verification is `npx vite build` (must succeed) plus the explicit manual browser steps given in the task. Where a step extracts pure logic, a tiny `node` assertion snippet is used instead.
- Dashboard runs at `http://localhost:5000` (`bash dashboard/start.sh`); the dev server with hot reload is `cd dashboard/frontend && npx vite`.
- Edge colors are **locked**: outgoing = green (`#22C55E`), incoming (`traceDir:"backward"`) = teal/cyan (`#2DD4BF`).
- Persisted node positions are **absolute `x/y`**, never the old `rdx/rdy` offsets.
- Preserve all existing behavior: BOTH-mode merge, analyst marks, category filters, custom text labels, context menu, DB labelling modal, fullscreen/expand, incoming/outgoing filter.
- Spec: `docs/superpowers/specs/2026-06-23-breadcrumbs-style-trace-graph-design.md`.

---

## File Structure

- `dashboard/frontend/src/components/TraceTab.jsx` — **modify** (Phase 0 only: merge-path fixes + DIAG removal).
- `dashboard/frontend/src/components/TraceGraph.jsx` — **modify** (integration point for all visual phases).
- `dashboard/frontend/src/components/graph/edgeMarkers.js` — **create** (arrowhead defs + edge color/stroke helpers).
- `dashboard/frontend/src/components/graph/forceLayout.js` — **create** (sim builder, expansion freeze/release, persistence reconciliation).
- `dashboard/frontend/src/components/graph/Toolbar.jsx` — **create** (left palette).
- `dashboard/frontend/src/components/graph/Minimap.jsx` — **create** (static overview + zoom-%).

---

## Task 1: Phase 0 — merge-path bug fixes (isolated commit, no visual changes)

**Files:**
- Modify: `dashboard/frontend/src/components/TraceTab.jsx`

**Interfaces:**
- Consumes: existing `handleDone`, `runTrace`, `bothPhaseRef`, `mergeRef`, `fetchedRef`, the fallback graph-fetch `useEffect`.
- Produces: a corrected merge path the later inline-expander (Task 9) relies on. No signature changes.

- [ ] **Step 1: Remove the 6 `[DIAG …]` console.log statements**

Delete every block added during debugging: the `console.log("[DIAG handleDone] entry", …)`, `[DIAG handleDone] branch`, `[DIAG handleDone] forward stored…`, `[DIAG handleDone] BACKWARD-phase merge`, `[DIAG handleDone] ELSE branch (no phase)`, and `[DIAG fallback useEffect] check`. Leave all surrounding logic intact.

- [ ] **Step 2: Fix Bug #2 — preserve `bothPhaseRef` through the backward leg**

In `runTrace`, the early `if (dir !== "both")` block and the in-`try` `else` block both set `bothPhaseRef.current = null`, which destroys the `"backward"` marker before the backward job completes. Change both so they only reset the phase when **not** in a BOTH merge continuation. Replace the two `if (dir !== "both") { setBothPhase(null); bothPhaseRef.current = null; }` sites with:

```jsx
// Only clear phase for a brand-new single-direction trace, NOT the
// backward leg of an in-flight BOTH run (which must stay "backward"
// so handleDone routes through the tagged-merge branch).
if (dir !== "both" && bothPhaseRef.current !== "backward") {
  setBothPhase(null);
  bothPhaseRef.current = null;
}
```

Keep the existing `if (dir === "both") { setBothPhase("forward"); bothPhaseRef.current = "forward"; }` branch unchanged.

- [ ] **Step 3: Fix Bug #1 — stop the fallback `useEffect` racing `handleDone`**

`handleDone` only sets `fetchedRef.current = true` after its async fetch resolves, leaving a window where the fallback effect sees `edgesLen:0, fetchedRef:false` and double-fetches without BOTH logic. Set the guard synchronously at the top of `handleDone` (right after `const currentJobId = jobIdRef.current; if (!currentJobId) return;`):

```jsx
fetchedRef.current = true; // claim the fetch synchronously so the fallback effect can't race in
```

Then in the fallback `useEffect`, also bail while a BOTH phase is active:

```jsx
if (streamDone && jobId && edges.length === 0 && !fetchedRef.current && bothPhaseRef.current === null) {
```

- [ ] **Step 4: Build**

Run: `cd dashboard/frontend && npx vite build`
Expected: build succeeds, no errors.

- [ ] **Step 5: Manual verification**

Start dashboard (`bash dashboard/start.sh`), open `/#trace`, run **BOTH** on `0x7506DeA0c38ca0B55364B22424374c5A1ae1B76a`, depth 1, min 0.1. Wait for the button to return to `RUN BOTH`. Confirm: (a) both incoming (teal-side senders incl. Tornado Cash/WETH) and outgoing (`0xa980…`) edges appear; (b) browser console shows **no** `[DIAG …]` lines; (c) Network tab shows the forward result fetched **once**, not twice.

- [ ] **Step 6: Commit (isolated — no visual changes in this commit)**

```bash
git add dashboard/frontend/src/components/TraceTab.jsx
git commit -m "fix: BOTH-mode merge path — preserve backward phase, stop fallback fetch race, drop diag logs"
```

---

## Task 2: Phase B — arrow edges + flow-color theme

**Files:**
- Create: `dashboard/frontend/src/components/graph/edgeMarkers.js`
- Modify: `dashboard/frontend/src/components/TraceGraph.jsx` (link styling ~737-751; legend swatches ~39-46)

**Interfaces:**
- Produces: `EDGE_COLORS` (`{ outgoing, incoming }`), `edgeStroke(d, hasBothDirs)`, `ensureArrowMarkers(svgSel, graphId)`, `markerUrlFor(d, hasBothDirs, graphId)`.
- Consumes: the existing `link` selection and `svgEl.__graphId`.

- [ ] **Step 1: Create `graph/edgeMarkers.js`**

```js
// Arrowhead marker defs + edge color helpers for the trace graph.
export const EDGE_COLORS = {
  outgoing: "#22C55E", // green — funds leaving (forward)
  incoming: "#2DD4BF", // teal  — funds arriving (backward)
};

// Direction of an edge datum. Backward-tagged edges are "incoming".
export function edgeStroke(d, hasBothDirs) {
  if (hasBothDirs && d.traceDir === "backward") return EDGE_COLORS.incoming;
  return EDGE_COLORS.outgoing;
}

// Append one <marker> per color into the svg <defs>, id-scoped per graph
// so multiple graph instances (normal + fullscreen) don't collide.
export function ensureArrowMarkers(svgSel, graphId) {
  let defs = svgSel.select("defs");
  if (defs.empty()) defs = svgSel.append("defs");
  const specs = [
    ["arrow-out", EDGE_COLORS.outgoing],
    ["arrow-in", EDGE_COLORS.incoming],
  ];
  specs.forEach(([name, color]) => {
    const id = `${name}-${graphId}`;
    if (!defs.select(`#${id}`).empty()) return;
    defs.append("marker")
      .attr("id", id)
      .attr("viewBox", "0 -5 10 10")
      .attr("refX", 9)          // sit the tip at the clipped path end (node boundary)
      .attr("refY", 0)
      .attr("markerWidth", 6)
      .attr("markerHeight", 6)
      .attr("orient", "auto")
      .append("path")
      .attr("d", "M0,-5L10,0L0,5")
      .attr("fill", color);
  });
}

export function markerUrlFor(d, hasBothDirs, graphId) {
  const name = (hasBothDirs && d.traceDir === "backward") ? "arrow-in" : "arrow-out";
  return `url(#${name}-${graphId})`;
}
```

- [ ] **Step 2: Wire markers into the link rendering in `TraceGraph.jsx`**

At the top of the file add: `import { EDGE_COLORS, edgeStroke, ensureArrowMarkers, markerUrlFor } from "./graph/edgeMarkers.js";`

Immediately after `svgEl.__graphId` is assigned (in the SVG setup), call `ensureArrowMarkers(svg, svgEl.__graphId);`.

Replace the existing `.attr("stroke", (d) => { … "#2D4A6B" … })` block on the `link` selection (≈737-744) with:

```jsx
      .attr("stroke", (d) => edgeStroke(d, hasBothDirs))
      .attr("marker-end", (d) => markerUrlFor(d, hasBothDirs, svgEl.__graphId))
```

Keep the existing `.attr("stroke-width", …)` and `.attr("stroke-opacity", …)` lines as-is.

- [ ] **Step 3: Update the legend edge swatches**

In the `LEGEND_ITEMS`/edge legend area (the incoming/outgoing labels ≈84-90), set the `← incoming` swatch/text color to `EDGE_COLORS.incoming` and `→ outgoing` to `EDGE_COLORS.outgoing` so the legend matches the edges.

- [ ] **Step 4: Build**

Run: `cd dashboard/frontend && npx vite build`
Expected: build succeeds.

- [ ] **Step 5: Manual verification**

Run a **forward** trace: edges are green with arrowheads pointing **away** from the seed, tips landing on the node boundary. Run a **BOTH** trace: backward edges are teal with arrowheads pointing **toward** the seed. Legend swatches match.

- [ ] **Step 6: Commit**

```bash
git add dashboard/frontend/src/components/graph/edgeMarkers.js dashboard/frontend/src/components/TraceGraph.jsx
git commit -m "feat(trace-graph): directional arrow edges + green/teal flow theme"
```

---

## Task 3: Phase A.1 — force layout core (`forceLayout.js`)

**Files:**
- Create: `dashboard/frontend/src/components/graph/forceLayout.js`
- Modify: `dashboard/frontend/src/components/TraceGraph.jsx` (replace the inline `forceSimulation` builder ≈712-715; remove the lock-everything `sim.on("end")` at ≈1172-1174)

**Interfaces:**
- Produces: `buildSimulation({ nodes, links, width, height, seedId, rScale })` → returns the `d3.forceSimulation` with forces configured. `hopDepth(nodes, links, seedId)` → mutates each node with `node._hop` (0 for seed, 1 for first ring, …).
- Consumes: `rScale` (existing radius scale), `seedAddress` normalized id.

- [ ] **Step 1: Create `graph/forceLayout.js`**

```js
import * as d3 from "d3";

// BFS hop-depth from the seed; tags node._hop (0 = seed). Used by forceRadial.
export function hopDepth(nodes, links, seedId) {
  const adj = new Map(nodes.map((n) => [n.id, []]));
  links.forEach((l) => {
    const s = typeof l.source === "string" ? l.source : l.source.id;
    const t = typeof l.target === "string" ? l.target : l.target.id;
    adj.get(s)?.push(t);
    adj.get(t)?.push(s);
  });
  nodes.forEach((n) => { n._hop = Infinity; });
  const seed = nodes.find((n) => n.id === seedId);
  if (seed) seed._hop = 0;
  const queue = seed ? [seed.id] : [];
  while (queue.length) {
    const id = queue.shift();
    const d = nodes.find((n) => n.id === id)._hop;
    (adj.get(id) || []).forEach((nb) => {
      const node = nodes.find((n) => n.id === nb);
      if (node && node._hop > d + 1) { node._hop = d + 1; queue.push(nb); }
    });
  }
  nodes.forEach((n) => { if (!isFinite(n._hop)) n._hop = 1; });
}

const RING = 190; // px between hop rings

// forceRadial pulls a node to its hop ring — but ONLY new, unsaved nodes.
// A node is exempt if it has a saved position (n._saved === true) or is pinned.
export function buildSimulation({ nodes, links, width, height, seedId, rScale }) {
  hopDepth(nodes, links, seedId);
  const cx = width / 2, cy = height / 2;

  return d3.forceSimulation(nodes)
    .force("link", d3.forceLink(links).id((d) => d.id)
      .distance((l) => 120 + 60 * Math.abs((l.source._hop ?? 1) - (l.target._hop ?? 1)))
      .strength(0.6))
    .force("charge", d3.forceManyBody().strength(-340))
    .force("collision", d3.forceCollide().radius((d) => rScale(d.totalEth) + 16).iterations(2))
    .force("x", d3.forceX(cx).strength(0.02))
    .force("y", d3.forceY(cy).strength(0.02))
    .force("radial", d3.forceRadial(
      (d) => d._hop * RING, cx, cy,
    ).strength((d) => (d._saved || d._pinned || d.id === seedId) ? 0 : 0.55));
}
```

- [ ] **Step 2: Replace the inline simulation in `TraceGraph.jsx`**

Add import: `import { buildSimulation } from "./graph/forceLayout.js";`

Replace the existing `const sim = d3.forceSimulation(graphNodes).force("link", …).force(…).force("collision", …);` block (≈712-715) with:

```jsx
const sim = buildSimulation({
  nodes: graphNodes, links, width, height,
  seedId: normalizedSeed, rScale,
});
```

(`normalizedSeed` is the already-computed lowercased seed id; reuse whatever local variable holds it.)

- [ ] **Step 3: Remove the permanent lock-everything handler**

Delete the `sim.on("end", () => { graphNodes.forEach(n => { n.fx = n.x; n.fy = n.y; }); … })` block at ≈1172-1174. Task 4 installs the correct freeze/release `on("end")` behavior; leaving this one would re-pin every node forever and defeat rebalancing. (Keep the seed-pinning at ≈642-644.)

- [ ] **Step 4: Build**

Run: `cd dashboard/frontend && npx vite build`
Expected: build succeeds.

- [ ] **Step 5: Manual verification**

Run a fresh forward trace (clear `localStorage` first via DevTools → Application → Local Storage → delete `blockchain_last_trace`). Confirm: seed sits centered; first-hop nodes form a ring around it; **no two nodes overlap**; the graph settles without spinning indefinitely.

- [ ] **Step 6: Commit**

```bash
git add dashboard/frontend/src/components/graph/forceLayout.js dashboard/frontend/src/components/TraceGraph.jsx
git commit -m "feat(trace-graph): force-directed layout with collision + hop-radial rings"
```

---

## Task 4: Phase A.2 — anti-jump expansion (freeze → reheat → release on end)

**Files:**
- Modify: `dashboard/frontend/src/components/TraceGraph.jsx` (the effect that runs when `edges`/`nodes` props change and rebuilds/updates the graph)

**Interfaces:**
- Consumes: `buildSimulation` (Task 3), the live `sim`, `graphNodes`.
- Produces: stable expansion — existing nodes hold position while new nodes settle, then release.

- [ ] **Step 1: Tag new vs existing nodes before the sim runs**

When merging incoming `nodes` into `graphNodes`, mark which already had coordinates. Where new node objects are created (no prior `x`), set `node._isNew = true`; for nodes carried over from the previous render set `node._isNew = false` and pre-seed brand-new nodes at their parent: if a new node has a single existing neighbor `p` with coords, set `node.x = p.x + (Math.random()-0.5)*40; node.y = p.y + (Math.random()-0.5)*40;`.

- [ ] **Step 2: Freeze existing nodes during the reheat**

Immediately before reheating the simulation on an expansion (i.e. when prior `graphNodes.length > 0` and new nodes were added), pin every existing node and let only new ones move:

```jsx
graphNodes.forEach((n) => {
  if (!n._isNew && n.id !== normalizedSeed && !n._pinned) {
    n._frozenByExpand = true;
    n.fx = n.x; n.fy = n.y;
  }
});
sim.nodes(graphNodes);
sim.force("link").links(links);
sim.alpha(0.6).restart();
```

- [ ] **Step 3: Release frozen nodes on settle — `sim.on("end")`, not a timer**

Install (replacing any prior `on("end")`):

```jsx
sim.on("end", () => {
  graphNodes.forEach((n) => {
    if (n._frozenByExpand) {       // release expansion freeze only
      n._frozenByExpand = false;
      if (!n._pinned && n.id !== normalizedSeed) { n.fx = null; n.fy = null; }
    }
    n._isNew = false;
    n._saved = true;               // settled → now treated as saved (exempt from radial)
  });
  // persist handled in Task 5
});
```

- [ ] **Step 4: Build**

Run: `cd dashboard/frontend && npx vite build`
Expected: build succeeds.

- [ ] **Step 5: Manual verification**

Run a forward trace, let it settle, then right-click a leaf node → trace forward (existing context-menu merge). Confirm: the **established graph stays put**; only the newly added nodes animate in around the clicked parent; nothing snaps after motion ends; no overlap.

- [ ] **Step 6: Commit**

```bash
git add dashboard/frontend/src/components/TraceGraph.jsx
git commit -m "feat(trace-graph): stable expansion — freeze existing nodes, release on sim end"
```

---

## Task 5: Phase A.3 — absolute x/y persistence + pre-settled seeding

**Files:**
- Modify: `dashboard/frontend/src/components/TraceGraph.jsx` (load reconciliation ≈607-648; drag-end save ≈959-979)

**Interfaces:**
- Consumes: `localStorage['blockchain_last_trace']`, the per-node `x/y`.
- Produces: nodes loaded with `_saved=true` and pre-set `x/y` (+ brief `fx/fy`); a debounced `savePositions()`.

- [ ] **Step 1: Load saved positions as absolute x/y seeds**

Replace the `rdx/rdy` restore block (≈617-628) with absolute-coordinate restore:

```jsx
if (savedNode.x !== undefined && savedNode.y !== undefined) {
  node.x = savedNode.x;
  node.y = savedNode.y;
  node.fx = savedNode.x;   // brief seed so the sim starts pre-settled
  node.fy = savedNode.y;
  node._saved = true;      // exempt from forceRadial (manual layout never drifts)
}
```

- [ ] **Step 2: Release the seed pins after the first tick (except seed/pinned)**

In the existing `sim.on("end")` from Task 4, the `n._saved = true` line already runs; additionally, after `sim.restart()` for a fresh (non-expansion) load, clear the temporary seed pins so dragging stays free:

```jsx
sim.once("tick", () => {
  graphNodes.forEach((n) => {
    if (n._saved && !n._pinned && n.id !== normalizedSeed) { n.fx = null; n.fy = null; }
  });
});
```

- [ ] **Step 3: Replace rdx/rdy save with absolute x/y (debounced)**

Add near the top of the build effect:

```jsx
let _saveTimer = null;
const savePositions = () => {
  clearTimeout(_saveTimer);
  _saveTimer = setTimeout(() => {
    try {
      const prev = JSON.parse(localStorage.getItem('blockchain_last_trace') || 'null');
      if (!prev) return;
      const pos = new Map(graphNodes.map((n) => [n.id, [n.x, n.y]]));
      prev.nodes = (prev.nodes || []).map((n) => {
        const p = pos.get(n.id);
        return p ? { ...n, x: p[0], y: p[1] } : n; // absolute coords only
      });
      localStorage.setItem('blockchain_last_trace', JSON.stringify(prev));
    } catch {}
  }, 500);
};
```

Replace the drag-end `rdx/rdy` write (≈959-979) with a call to `savePositions()`, and also call `savePositions()` inside the Task 4 `sim.on("end")` handler.

- [ ] **Step 4: Build**

Run: `cd dashboard/frontend && npx vite build`
Expected: build succeeds.

- [ ] **Step 5: Manual verification**

Run a trace, drag two nodes to custom spots, wait ~1s, reload the page. Confirm: the graph restores with those nodes **exactly where you left them and no opening jump**. Then expand a node — the hand-placed nodes **do not drift** toward the rings.

- [ ] **Step 6: Commit**

```bash
git add dashboard/frontend/src/components/TraceGraph.jsx
git commit -m "feat(trace-graph): persist absolute node positions, pre-settled sim seeding"
```

---

## Task 6: Phase C.1 — left tool palette (`Toolbar.jsx`)

**Files:**
- Create: `dashboard/frontend/src/components/graph/Toolbar.jsx`
- Modify: `dashboard/frontend/src/components/TraceGraph.jsx` (mount toolbar; expose action callbacks; **remove both top-right `+ Label` buttons at ≈1458 and ≈1521**)

**Interfaces:**
- Produces: `<Toolbar onFit onRecenter onSearch onScreenshot onToggleFreeze frozen onAddLabel />`.
- Consumes: graph action handlers defined in `TraceGraph.jsx` (`fitToView`, `recenterOnSeed`, `searchNode`, `exportPng`, `toggleFreeze`, the existing add-label handler).

- [ ] **Step 1: Create `graph/Toolbar.jsx`**

```jsx
import { useState } from "react";

const btn = {
  width: 34, height: 34, display: "flex", alignItems: "center", justifyContent: "center",
  background: "var(--bg-elevated)", border: "1px solid var(--border-normal)",
  borderRadius: 4, color: "var(--text-secondary)", cursor: "pointer", marginBottom: 6,
};

export default function Toolbar({ onFit, onRecenter, onSearch, onScreenshot, onToggleFreeze, frozen, onAddLabel }) {
  const [q, setQ] = useState("");
  const [showSearch, setShowSearch] = useState(false);
  return (
    <div style={{ position: "absolute", left: 10, top: 10, zIndex: 20, display: "flex", flexDirection: "column" }}>
      <button title="Fit to view" style={btn} onClick={onFit}>⤢</button>
      <button title="Recenter on seed" style={btn} onClick={onRecenter}>◎</button>
      <button title="Search" style={btn} onClick={() => setShowSearch((s) => !s)}>⌕</button>
      {showSearch && (
        <input
          autoFocus value={q}
          onChange={(e) => setQ(e.target.value)}
          onKeyDown={(e) => e.key === "Enter" && onSearch(q)}
          placeholder="0x… / label"
          style={{ width: 150, marginBottom: 6, padding: "5px 8px", background: "var(--bg-input)",
                   border: "1px solid var(--border-normal)", borderRadius: 4, color: "var(--text-primary)",
                   fontFamily: "var(--font-mono)", fontSize: "var(--text-xs)" }}
        />
      )}
      <button title="Screenshot (PNG)" style={btn} onClick={onScreenshot}>▣</button>
      <button title={frozen ? "Unfreeze layout" : "Freeze layout"}
              style={{ ...btn, color: frozen ? "var(--accent-amber)" : btn.color }}
              onClick={onToggleFreeze}>❄</button>
      <button title="Add note label" style={btn} onClick={onAddLabel}>＋</button>
    </div>
  );
}
```

- [ ] **Step 2: Implement the action handlers in `TraceGraph.jsx`**

Add these inside the component (use the existing `d3.zoom` behavior reference and `svg`/`g` selections via `selRef`):

```jsx
const fitToView = () => {
  const nodesSel = selRef.current?.node; if (!nodesSel) return;
  const xs = [], ys = [];
  graphNodesRef.current.forEach((n) => { xs.push(n.x); ys.push(n.y); });
  if (!xs.length) return;
  const minX = Math.min(...xs), maxX = Math.max(...xs), minY = Math.min(...ys), maxY = Math.max(...ys);
  const pad = 60, gw = maxX - minX + pad * 2, gh = maxY - minY + pad * 2;
  const k = Math.min(2, 0.92 / Math.max(gw / width, gh / height));
  const tx = width / 2 - k * (minX + maxX) / 2, ty = height / 2 - k * (minY + maxY) / 2;
  svgRef.current.transition().duration(400)
    .call(zoomBehaviorRef.current.transform, d3.zoomIdentity.translate(tx, ty).scale(k));
};
const recenterOnSeed = () => {
  const seed = graphNodesRef.current.find((n) => n.id === normalizedSeed); if (!seed) return;
  svgRef.current.transition().duration(400)
    .call(zoomBehaviorRef.current.transform, d3.zoomIdentity.translate(width/2 - seed.x, height/2 - seed.y).scale(1));
};
const searchNode = (q) => {
  const t = q.trim().toLowerCase(); if (!t) return;
  const hit = graphNodesRef.current.find((n) => n.id.includes(t));
  if (!hit) return;
  svgRef.current.transition().duration(400)
    .call(zoomBehaviorRef.current.transform, d3.zoomIdentity.translate(width/2 - hit.x*1.4, height/2 - hit.y*1.4).scale(1.4));
  // pulse
  selRef.current.node.filter((d) => d.id === hit.id)
    .transition().duration(200).attr("r", (d) => rScale(d.totalEth)+8)
    .transition().duration(400).attr("r", (d) => rScale(d.totalEth));
};
const toggleFreeze = () => {
  setFrozen((f) => {
    const next = !f;
    if (next) simRef.current?.stop();
    else simRef.current?.alpha(0.3).restart();
    return next;
  });
};
```

Add the supporting refs/state where the other refs live: `const zoomBehaviorRef = useRef(null); const svgRef = useRef(null); const simRef = useRef(null); const graphNodesRef = useRef([]); const [frozen, setFrozen] = useState(false);` and assign them during build (`zoomBehaviorRef.current = <the d3.zoom() instance>; svgRef.current = svg; simRef.current = sim; graphNodesRef.current = graphNodes;`). Reuse `exportPng` from Task 7 if ordering requires — otherwise stub `onScreenshot` to call a function added in this task:

```jsx
const exportPng = () => {
  const svgEl = svgRef.current.node();
  const xml = new XMLSerializer().serializeToString(svgEl);
  const img = new Image();
  const svg64 = btoa(unescape(encodeURIComponent(xml)));
  img.onload = () => {
    const canvas = document.createElement("canvas");
    canvas.width = svgEl.clientWidth; canvas.height = svgEl.clientHeight;
    const ctx = canvas.getContext("2d");
    ctx.fillStyle = "#060A14"; ctx.fillRect(0, 0, canvas.width, canvas.height);
    ctx.drawImage(img, 0, 0);
    const a = document.createElement("a");
    a.href = canvas.toDataURL("image/png"); a.download = "trace_graph.png"; a.click();
  };
  img.src = "data:image/svg+xml;base64," + svg64;
};
```

- [ ] **Step 3: Mount the toolbar and remove the old `+ Label` buttons**

Import: `import Toolbar from "./graph/Toolbar.js";` (file is `.jsx`; import path `./graph/Toolbar.jsx`). Inside the graph container (both normal and fullscreen wrappers), render:

```jsx
<Toolbar
  onFit={fitToView} onRecenter={recenterOnSeed} onSearch={searchNode}
  onScreenshot={exportPng} onToggleFreeze={toggleFreeze} frozen={frozen}
  onAddLabel={addLabelHandler}  // the existing handler the old "+ Label" button called
/>
```

Delete the existing top-right `+ Label` button at **≈1458** (normal header) and **≈1521** (fullscreen header). The palette `＋` replaces both. Keep the underlying add-label handler function intact.

- [ ] **Step 4: Build**

Run: `cd dashboard/frontend && npx vite build`
Expected: build succeeds.

- [ ] **Step 5: Manual verification**

Confirm: left palette appears in both normal and fullscreen graph views; the top-right `+ Label` buttons are **gone**; Fit frames all nodes; Recenter centers the seed; Search jumps to + pulses a matching node; Screenshot downloads a PNG with the dark background; Freeze stops motion (icon turns amber) and unfreeze resumes; the palette `＋` still adds a note label.

- [ ] **Step 6: Commit**

```bash
git add dashboard/frontend/src/components/graph/Toolbar.jsx dashboard/frontend/src/components/TraceGraph.jsx
git commit -m "feat(trace-graph): left tool palette (fit/recenter/search/screenshot/freeze), retire top-right Label button"
```

---

## Task 7: Phase C.2 — minimap (static v1) + zoom-%

**Files:**
- Create: `dashboard/frontend/src/components/graph/Minimap.jsx`
- Modify: `dashboard/frontend/src/components/TraceGraph.jsx` (feed nodes + live zoom transform; mount bottom-right; zoom-% controls)

**Interfaces:**
- Produces: `<Minimap nodes width height transform onZoomIn onZoomOut zoomPct />`.
- Consumes: `graphNodesRef`, the live `zoomK`/`zoomXY` already tracked in state.

- [ ] **Step 1: Create `graph/Minimap.jsx`**

```jsx
// Static overview (non-draggable v1) + zoom-% readout.
export default function Minimap({ nodes, width, height, transform, zoomPct, onZoomIn, onZoomOut }) {
  const MW = 170, MH = 120, pad = 8;
  if (!nodes.length) return null;
  const xs = nodes.map((n) => n.x), ys = nodes.map((n) => n.y);
  const minX = Math.min(...xs), maxX = Math.max(...xs), minY = Math.min(...ys), maxY = Math.max(...ys);
  const gw = (maxX - minX) || 1, gh = (maxY - minY) || 1;
  const k = Math.min((MW - pad * 2) / gw, (MH - pad * 2) / gh);
  const sx = (x) => pad + (x - minX) * k, sy = (y) => pad + (y - minY) * k;
  // viewport rect: invert the current zoom transform to graph space
  const t = transform || { k: 1, x: 0, y: 0 };
  const vx0 = (-t.x) / t.k, vy0 = (-t.y) / t.k, vx1 = (width - t.x) / t.k, vy1 = (height - t.y) / t.k;
  return (
    <div style={{ position: "absolute", right: 10, bottom: 10, zIndex: 20,
                  background: "rgba(6,10,20,0.85)", border: "1px solid var(--border-normal)", borderRadius: 6, padding: 6 }}>
      <svg width={MW} height={MH} style={{ display: "block" }}>
        {nodes.map((n, i) => <circle key={i} cx={sx(n.x)} cy={sy(n.y)} r={2} fill="#22C55E" opacity={0.7} />)}
        <rect x={sx(vx0)} y={sy(vy0)} width={(vx1 - vx0) * k} height={(vy1 - vy0) * k}
              fill="none" stroke="var(--accent-amber)" strokeWidth={1} />
      </svg>
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginTop: 4,
                    fontFamily: "var(--font-mono)", fontSize: "0.6rem", color: "var(--text-secondary)" }}>
        <button onClick={onZoomOut} style={{ cursor: "pointer", background: "none", border: "none", color: "inherit" }}>−</button>
        <span>{zoomPct}%</span>
        <button onClick={onZoomIn} style={{ cursor: "pointer", background: "none", border: "none", color: "inherit" }}>＋</button>
      </div>
    </div>
  );
}
```

- [ ] **Step 2: Mount + wire zoom controls in `TraceGraph.jsx`**

Import and render (both normal + fullscreen):

```jsx
<Minimap
  nodes={graphNodesRef.current} width={width} height={height}
  transform={{ k: zoomK, x: zoomXY.x, y: zoomXY.y }}
  zoomPct={Math.round(zoomK * 100)}
  onZoomIn={() => svgRef.current.transition().duration(200).call(zoomBehaviorRef.current.scaleBy, 1.2)}
  onZoomOut={() => svgRef.current.transition().duration(200).call(zoomBehaviorRef.current.scaleBy, 1/1.2)}
/>
```

(`zoomK`/`zoomXY` are already updated by the existing `d3.zoom().on("zoom")` handler — confirm that handler also stores `zoomXY`; if it only stores `zoomK`, extend it to set `setZoomXY({ x: event.transform.x, y: event.transform.y })`.)

- [ ] **Step 3: Build**

Run: `cd dashboard/frontend && npx vite build`
Expected: build succeeds.

- [ ] **Step 4: Manual verification**

Confirm: minimap shows all nodes bottom-right; the amber viewport rectangle tracks pan/zoom; zoom-% reads correctly and the `＋`/`−` buttons zoom the main canvas; in fullscreen the minimap still appears.

- [ ] **Step 5: Commit**

```bash
git add dashboard/frontend/src/components/graph/Minimap.jsx dashboard/frontend/src/components/TraceGraph.jsx
git commit -m "feat(trace-graph): static minimap overview + zoom-% control"
```

---

## Task 8: Phase C.3 — per-node pin / lock

**Files:**
- Modify: `dashboard/frontend/src/components/TraceGraph.jsx` (node group render + context menu)

**Interfaces:**
- Consumes: node datum, the sim.
- Produces: `togglePin(d)` setting `d._pinned` + `d.fx/d.fy`; a lock glyph on pinned nodes.

- [ ] **Step 1: Add a pin toggle**

```jsx
const togglePin = (d) => {
  d._pinned = !d._pinned;
  if (d._pinned) { d.fx = d.x; d.fy = d.y; }
  else if (d.id !== normalizedSeed) { d.fx = null; d.fy = null; simRef.current?.alpha(0.2).restart(); }
  renderPinGlyphs();
};
```

- [ ] **Step 2: Render lock glyphs for pinned nodes**

Add a `renderPinGlyphs()` that joins a small 🔒 `<text>` (or an SVG lock path) onto the node group for nodes where `d._pinned`, positioned at the node's upper-right. Call it after build and after `togglePin`.

- [ ] **Step 3: Add "Pin / Unpin node" to the context menu**

In the context menu (near the existing forward/backward `onTrace` items ≈1358-1361), add:

```jsx
<MenuItem onClick={() => { togglePin(nodeDatumFor(contextMenu.nodeId)); closeMenu(); }}>
  {isPinned(contextMenu.nodeId) ? "Unpin node" : "Pin node"}
</MenuItem>
```

where `nodeDatumFor(id)` looks the datum up in `graphNodesRef.current` and `isPinned(id)` returns its `_pinned`.

- [ ] **Step 4: Ensure pinned nodes survive expansion + persistence**

Confirm `_pinned` nodes are excluded from the Task 4 freeze-release (`if (!n._pinned …)`) and the Task 3 `forceRadial` strength returns 0 for `_pinned` (already coded). Persist `_pinned` in `savePositions()` by adding `pinned: n._pinned` to each saved node, and restore it in Task 5's load block (`node._pinned = !!savedNode.pinned;`).

- [ ] **Step 5: Build**

Run: `cd dashboard/frontend && npx vite build`
Expected: build succeeds.

- [ ] **Step 6: Manual verification**

Right-click a node → Pin; confirm a lock glyph appears and the node stays fixed across an expansion and across reload. Unpin releases it.

- [ ] **Step 7: Commit**

```bash
git add dashboard/frontend/src/components/TraceGraph.jsx
git commit -m "feat(trace-graph): per-node pin/lock with persistence"
```

---

## Task 9: Phase D — inline "+" expander (hover → in/out/both)

**Files:**
- Modify: `dashboard/frontend/src/components/TraceGraph.jsx` (node group: add "+" badge + hover chooser; call `onTrace`)

**Interfaces:**
- Consumes: existing `onTrace(addr, dir)` prop (the same merge path used by the context menu and fixed in Task 1).
- Produces: per-node hover affordance that triggers a one-hop expand in the chosen direction.

- [ ] **Step 1: Add a "+" badge per node, hidden until node hover**

Append a `<g class="expand-badge">` to each node group containing a small circle + "+" text, positioned below the node, `display: none` by default. On node-group `mouseenter` set the badge `display: block`; on `mouseleave` (of the whole node+badge area) hide it.

- [ ] **Step 2: Hover the badge → reveal the in/out/both chooser**

On the badge `mouseenter`, render three small buttons next to it (`←` in, `→` out, `↔` both) as sibling SVG groups (or a `foreignObject` with three buttons). Keep them visible while the pointer is over the badge-or-chooser; hide on leave.

```jsx
// pseudo-wiring for each chooser option:
inBtn.on("click",   () => onTrace?.(d.id, "backward"));
outBtn.on("click",  () => onTrace?.(d.id, "forward"));
bothBtn.on("click", () => onTrace?.(d.id, "both"));
```

- [ ] **Step 3: Confirm new nodes grow from this parent**

Because `onTrace` → `handleTraceFrom` → `runTrace(addr, dir, merge=true)` merges into the existing graph, the Task 4 pre-seeding (new node placed at its parent's coords) makes the expansion grow from the clicked node. No extra wiring needed — verify it visually.

- [ ] **Step 4: Build**

Run: `cd dashboard/frontend && npx vite build`
Expected: build succeeds.

- [ ] **Step 5: Manual verification**

Hover a node → "+" appears; hover the "+" → ← / → / ↔ chooser appears; click `→` → that node expands one hop forward and merges, new nodes growing from the parent while the rest of the graph stays stable; `↔` runs the forward-then-backward sequence. Verify on a `both` original trace too.

- [ ] **Step 6: Commit**

```bash
git add dashboard/frontend/src/components/TraceGraph.jsx
git commit -m "feat(trace-graph): inline node + expander with in/out/both hover chooser"
```

---

## Self-Review

**Spec coverage:** Phase 0 → Task 1 (bug #1, bug #2, DIAG removal). Phase B → Task 2 (arrows + green/teal). Phase A → Tasks 3 (core sim + collision + radial-new-only), 4 (freeze/release on `end`), 5 (absolute-x/y persistence + pre-settled seed). Phase C → Tasks 6 (palette: fit/recenter/search/screenshot/freeze + remove both top-right Label buttons), 7 (static minimap + zoom-%), 8 (pin). Phase D → Task 9 (hover-reveal expander). All spec sections map to a task.

**Placeholder scan:** No TBD/TODO. Step 2 of Task 8 describes a glyph render without full code — acceptable as it is a thin D3 join, but the executor should mirror the existing node-group join pattern; all logic-bearing steps include code.

**Type/name consistency:** `buildSimulation`, `hopDepth`, `EDGE_COLORS`, `edgeStroke`, `ensureArrowMarkers`, `markerUrlFor`, `savePositions`, `togglePin`, `fitToView`, `recenterOnSeed`, `searchNode`, `exportPng`, `toggleFreeze` are used consistently across tasks. Refs introduced in Task 6 (`svgRef`, `zoomBehaviorRef`, `simRef`, `graphNodesRef`) are reused by Tasks 7–8.

**Known integration caveat for the executor:** the exact variable holding the normalized seed id and the existing `d3.zoom` instance must be confirmed by reading `TraceGraph.jsx` around the cited line numbers before wiring refs; the plan names them `normalizedSeed` and assigns `zoomBehaviorRef` at build time.
