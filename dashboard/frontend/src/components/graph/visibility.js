// dashboard/frontend/src/components/graph/visibility.js
// NEW: VisibilityWorkspace — pure visibility model for the trace graph.
// No React, no D3. Rules (see spec 2026-07-05):
//   1. The primary seed is never hidden, regardless of input sets.
//   2. An edge is visible iff its key is not hidden AND neither endpoint is hidden.
//   3. A non-seed node not connected to the seed through visible edges
//      (UNDIRECTED) is auto-hidden (orphan) — covers both zero-visible-edge
//      leaves and whole components cut off by hiding a bridge edge.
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

  // Rule 3: visible = undirected-reachable from the seed over visible edges.
  // Directed reachability would wrongly hide backward-trace nodes (X -> seed).
  const adj = new Map(); // id -> Set(id), undirected
  const link = (a, b) => {
    if (!adj.has(a)) adj.set(a, new Set());
    adj.get(a).add(b);
  };
  (edges || []).forEach((e, i) => {
    if (!visibleEdgeKeys.has(visEdgeKey(e, i))) return;
    const from = lc(e.from), to = lc(e.to);
    link(from, to); link(to, from);
  });
  const reachable = new Set([seedL]);
  const queue = [seedL];
  while (queue.length) {
    const cur = queue.shift();
    (adj.get(cur) || []).forEach((nxt) => {
      if (!reachable.has(nxt)) { reachable.add(nxt); queue.push(nxt); }
    });
  }

  const visibleNodeIds = new Set([seedL]);
  const orphanedNodeIds = new Set();
  allNodeIds.forEach((id) => {
    if (id === seedL) return;
    if (isNodeHidden(id)) return;               // explicitly hidden, not an orphan
    if (reachable.has(id)) visibleNodeIds.add(id);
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
  prunedNodes.add(rootL); // root itself is pruned
  visibleNodeIds.forEach((id) => {
    if (id !== seedL && id !== rootL && !reached.has(id)) prunedNodes.add(id);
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
