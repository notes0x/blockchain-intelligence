/**
 * pathHighlight.js
 * "Show the route from A to B" — highlight the wire carrying funds between
 * two chosen nodes on the trace graph. Pure functions — no D3/DOM deps, no
 * L2 DB dependency (works under L2_AVAILABLE=false), unit-testable against
 * real /api/trace/result JSON exactly like entityClustering.js / exposureEngine.js.
 *
 * MODEL (decided here, first commit of this branch): MVP is the SINGLE
 * SHORTEST directed path (fewest hops) from `sourceId` to `targetId`, found
 * via BFS following each edge's real on-chain direction (`from` -> `to` —
 * confirmed against dashboard/app.py's /api/trace/result direction filter,
 * this is genuine money-flow direction, not reversed for a backward trace).
 * Highlighting every simple path within a hop cap is a reasonable future
 * enhancement (e.g. to show multiple laundering routes at once) but adds
 * combinatorial-explosion and multi-path-display UI concerns that are out of
 * scope for the MVP — shortest path is what "show me the route" means for a
 * single stolen-funds trace.
 *
 * SEAM (flagging, not solving): this operates on whatever `nodes`/`edges`
 * pair the caller passes in. When entity clustering (see entityClustering.js)
 * has collapsed a group into a synthetic "cluster:<key>" super-node, a path
 * that needs to pass between two of that cluster's REAL member wallets — or
 * whose true route runs through a member the cluster is currently hiding —
 * can only be represented via the super-node, not the individual member.
 * TraceGraph.jsx passes the currently EFFECTIVE (possibly collapsed) graph,
 * so path-finding "sees" super-nodes as ordinary nodes; it does not reach
 * inside a collapsed cluster. Expand the cluster first for full-resolution
 * path-finding through it.
 */

function usdValueOf(e) {
  const v = e?.usd_value;
  if (v === undefined || v === null || v === "") return null;
  const n = parseFloat(v);
  return Number.isFinite(n) ? n : null;
}

function ethWeightOf(e) {
  const n = parseFloat(e?.weight);
  return Number.isFinite(n) ? n : 0;
}

/**
 * USD only when EVERY edge in the given list carries a usd_value — otherwise
 * ETH throughout. Mirrors exposureEngine.js's pickValueMode / the Phase-1
 * fail-safe display rule (never silently blend dollars and ETH). Kept as a
 * small local copy rather than importing exposureEngine.js so this module
 * has no cross-module coupling — it only ever needs to reason about the
 * edges actually on the path, not the whole graph.
 */
function pickPathValueMode(pathEdges) {
  if (pathEdges.length > 0 && pathEdges.every((e) => usdValueOf(e) != null)) return "usd";
  return "eth";
}

/**
 * A stable per-edge identity string, usable both on raw trace-CSV edge
 * objects ({from, to, tx_hash, ...}) and on D3 link datums after
 * TraceGraph.jsx's buildGraph resolves `source`/`target` to plain address
 * strings (see applyPathHighlight below) — same shape either way, so a
 * caller can compute this once and match it in both worlds.
 */
export function edgeKey(e) {
  const hash = e?.tx_hash || e?.id || "";
  return `${e?.from}→${e?.to}${hash ? `#${hash}` : ""}`;
}

function buildDirectedAdjacency(edges) {
  const neighborsOf = new Map();  // from -> Set(to)
  const edgesForPair = new Map(); // "from|to" -> edge[]  (all parallel edges for that directed hop)
  (edges || []).forEach((e) => {
    const from = e?.from, to = e?.to;
    if (!from || !to) return;
    if (!neighborsOf.has(from)) neighborsOf.set(from, new Set());
    neighborsOf.get(from).add(to);
    const key = `${from}|${to}`;
    if (!edgesForPair.has(key)) edgesForPair.set(key, []);
    edgesForPair.get(key).push(e);
  });
  return { neighborsOf, edgesForPair };
}

const EMPTY_RESULT = Object.freeze({
  pathNodeIds: new Set(), pathEdgeIds: new Set(), found: false,
  valueMode: null, totalValue: 0,
});

/**
 * Shortest directed path (BFS, fewest hops) from `sourceId` to `targetId`
 * over `nodes`/`edges` exactly as shaped by /api/trace/result (nodes:
 * {id, ...}, edges: {from, to, weight, usd_value?, tx_hash?, ...}).
 *
 * Returns { pathNodeIds: Set<string>, pathEdgeIds: Set<string>, found: bool,
 *           valueMode: "usd"|"eth"|null, totalValue: number }.
 * `pathEdgeIds` includes EVERY edge (every individual transaction) between
 * each pair of consecutive path nodes, not just one arbitrarily-chosen
 * representative — the analyst wants to see all the wires that carried
 * funds along that hop. `totalValue` sums those same edges (USD when every
 * one of them has a usd_value, else ETH — see pickPathValueMode above).
 *
 * Direction matters: only `from -> to` edges are followed, so a target that
 * is only reachable via the reverse direction correctly reports
 * found: false. sourceId === targetId is a trivial found:true path (single
 * node, no edges). An unknown source/target (not present in `nodes` or as
 * an edge endpoint) also reports found: false.
 */
export function pathHighlight(nodes, edges, sourceId, targetId) {
  if (!sourceId || !targetId) return EMPTY_RESULT;

  const knownIds = new Set((nodes || []).map((n) => n?.id).filter(Boolean));
  (edges || []).forEach((e) => {
    if (e?.from) knownIds.add(e.from);
    if (e?.to) knownIds.add(e.to);
  });
  if (!knownIds.has(sourceId) || !knownIds.has(targetId)) return EMPTY_RESULT;

  if (sourceId === targetId) {
    return { pathNodeIds: new Set([sourceId]), pathEdgeIds: new Set(), found: true, valueMode: null, totalValue: 0 };
  }

  const { neighborsOf, edgesForPair } = buildDirectedAdjacency(edges);

  const visited = new Set([sourceId]);
  const parent = new Map();
  const queue = [sourceId];
  let qi = 0;
  let reached = false;

  while (qi < queue.length && !reached) {
    const cur = queue[qi++];
    const neighbors = neighborsOf.get(cur);
    if (!neighbors) continue;
    for (const nb of neighbors) {
      if (visited.has(nb)) continue;
      visited.add(nb);
      parent.set(nb, cur);
      if (nb === targetId) { reached = true; break; }
      queue.push(nb);
    }
  }

  if (!reached) return EMPTY_RESULT;

  // Reconstruct source -> ... -> target from the parent pointers.
  const seq = [targetId];
  let cur = targetId;
  while (cur !== sourceId) {
    cur = parent.get(cur);
    seq.push(cur);
  }
  seq.reverse();

  const pathNodeIds = new Set(seq);
  const pathEdgeIds = new Set();
  const pathEdges = [];
  for (let i = 0; i < seq.length - 1; i++) {
    const pairEdges = edgesForPair.get(`${seq[i]}|${seq[i + 1]}`) || [];
    pairEdges.forEach((e) => { pathEdgeIds.add(edgeKey(e)); pathEdges.push(e); });
  }

  const valueMode = pathEdges.length ? pickPathValueMode(pathEdges) : null;
  const totalValue = pathEdges.reduce(
    (sum, e) => sum + (valueMode === "usd" ? usdValueOf(e) ?? 0 : ethWeightOf(e)),
    0
  );

  return { pathNodeIds, pathEdgeIds, found: true, valueMode, totalValue };
}

/**
 * Apply or clear path-highlight opacity on the live D3 selections in
 * selRef.current — the exact same no-rebuild mechanism useHighlightMode.js's
 * applyHighlight uses. `pathResult` is whatever pathHighlight() returned (or
 * null/not-found, in which case this clears back to full opacity — the "no
 * route found" case is surfaced to the analyst as a small status badge in
 * TraceGraph.jsx, not by leaving the graph dimmed with no explanation).
 */
export function applyPathHighlight(pathResult, sel) {
  if (!sel?.node || !sel?.link) return;

  if (!pathResult || !pathResult.found) {
    sel.node.transition().duration(200).attr("opacity", null);
    sel.link.transition().duration(200).attr("stroke-opacity", null);
    if (sel.label) sel.label.transition().duration(200).attr("opacity", null);
    return;
  }

  const { pathNodeIds, pathEdgeIds } = pathResult;
  const DIM_NODE = 0.06, DIM_EDGE = 0.04, FULL_NODE = 1, FULL_EDGE = 0.9;

  sel.node.transition().duration(200)
    .attr("opacity", (d) => (pathNodeIds.has(d.id) ? FULL_NODE : DIM_NODE));

  sel.link.transition().duration(200)
    .attr("stroke-opacity", (d) => {
      const src = typeof d.source === "object" ? d.source.id : d.source;
      const tgt = typeof d.target === "object" ? d.target.id : d.target;
      return pathEdgeIds.has(edgeKey({ from: src, to: tgt, tx_hash: d.tx_hash })) ? FULL_EDGE : DIM_EDGE;
    });

  if (sel.label) {
    sel.label.transition().duration(200)
      .attr("opacity", (d) => (pathNodeIds.has(d.id) ? 1 : 0.06));
  }
}
