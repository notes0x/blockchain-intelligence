/**
 * entityClustering.js
 * Frontend-only node clustering for the trace graph — no dependency on the
 * L2 DB, so it works whether or not L2_AVAILABLE is true on the backend.
 * Pure functions — no React state, no D3 imports.
 *
 * Clustering definition (see branch's first commit message for the full
 * rationale): group nodes that share the same ENTITY NAME derived from the
 * node's `label` (e.g. "Binance Hot Wallet 14" and "Binance Hot Wallet 6"
 * both become entity "Binance"). Nodes with a category (node_type) but no
 * usable label fall back to a coarser category-level cluster (all "cex",
 * all "bridge", etc). The seed node is never clustered. A cluster needs
 * >= 2 members to be collapsible.
 */

// Human-readable fallback labels for category-level (no-entity-name) clusters.
const CATEGORY_DISPLAY = {
  cex:        "Exchange",
  defi:       "DeFi",
  bridge:     "Bridge",
  mixer:      "Mixer",
  high_risk:  "High Risk",
  sanctioned: "Sanctioned",
};

/**
 * Derive a brand/entity name from a wallet label by stripping a trailing
 * "(Hot|Cold) Wallet <n>" / "Wallet <n>" phrase or a bare trailing number —
 * e.g. "Binance Hot Wallet 14" -> "Binance", "Kraken 4" -> "Kraken",
 * "Coinbase Hot Wallet" -> "Coinbase". Returns null for an empty label.
 * Labels that don't match either pattern (e.g. "Uniswap V3 Router") are
 * returned unchanged — those are typically single well-known contract
 * addresses, not wallet swarms, so leaving them un-clustered is correct.
 */
export function extractEntityName(label) {
  if (!label) return null;
  const trimmed = String(label).trim();
  if (!trimmed) return null;
  let name = trimmed.replace(/\s+(hot|cold)?\s*wallet\s*#?\d*\s*$/i, "");
  name = name.replace(/\s+#?\d+\s*$/, "");
  name = name.trim();
  return name || trimmed;
}

/**
 * Compute clusterable groups from the trace's nodes array.
 * Returns a Map<clusterKey, { key, label, nodeType, members: string[] }>
 * containing only clusters with >= 2 members. The seed address is excluded.
 */
export function computeClusters(nodes, seedAddress) {
  const seed = (seedAddress || "").toLowerCase();
  const byKey = new Map();      // clusterKey -> { key, label, members: [] }
  const typeCounts = new Map(); // clusterKey -> Map(nodeType -> count)

  (nodes || []).forEach((n) => {
    if (!n || !n.id) return;
    if (n.id.toLowerCase() === seed) return; // never cluster the seed

    const nodeType = n.node_type || "unknown";
    const entityName = extractEntityName(n.label);

    let key, displayLabel;
    if (entityName) {
      key = `label:${entityName.toLowerCase()}`;
      displayLabel = entityName;
    } else if (nodeType && nodeType !== "unknown") {
      key = `type:${nodeType}`;
      displayLabel = CATEGORY_DISPLAY[nodeType] || nodeType;
    } else {
      return; // no label, no known category — nothing to group on
    }

    if (!byKey.has(key)) byKey.set(key, { key, label: displayLabel, members: [] });
    byKey.get(key).members.push(n.id);

    const tc = typeCounts.get(key) || new Map();
    tc.set(nodeType, (tc.get(nodeType) || 0) + 1);
    typeCounts.set(key, tc);
  });

  const clusters = new Map();
  byKey.forEach((c, key) => {
    if (c.members.length < 2) return; // only >=2 members are collapsible
    const tc = typeCounts.get(key);
    let bestType = "unknown", bestCount = -1;
    tc.forEach((count, t) => { if (count > bestCount) { bestCount = count; bestType = t; } });
    clusters.set(key, { ...c, nodeType: bestType });
  });
  return clusters;
}

/**
 * Given the full clusters map and the set of currently-collapsed cluster
 * keys, transform `edges`/`nodes` into the effective (possibly collapsed)
 * graph: member nodes of a collapsed cluster are replaced by one synthetic
 * super-node ("cluster:<key>"), intra-cluster edges are dropped, and any
 * edge touching a collapsed cluster is aggregated onto the super-node
 * (summed weight/tx_count, usd_value summed only when every strand has it).
 * Edges/nodes untouched by any collapsed cluster pass through unchanged.
 *
 * Returns { edges, nodes, memberToSuper, superMeta }.
 */
export function buildCollapsedGraph(edges, nodes, clusters, collapsedKeys) {
  const safeEdges = edges || [];
  const safeNodes = nodes || [];
  if (!collapsedKeys || collapsedKeys.size === 0 || !clusters || clusters.size === 0) {
    return { edges: safeEdges, nodes: safeNodes, memberToSuper: new Map(), superMeta: new Map() };
  }

  const memberToSuper = new Map(); // member node id -> super node id
  const superMeta = new Map();     // super node id -> synthetic node object

  clusters.forEach((c, key) => {
    if (!collapsedKeys.has(key)) return;
    const superId = `cluster:${key}`;
    c.members.forEach((m) => memberToSuper.set(m, superId));
    superMeta.set(superId, {
      id: superId,
      label: `${c.label} ×${c.members.length}`,
      node_type: c.nodeType,
      _cluster: true,
      _clusterKey: key,
      _memberCount: c.members.length,
    });
  });

  if (memberToSuper.size === 0) {
    return { edges: safeEdges, nodes: safeNodes, memberToSuper, superMeta };
  }

  const remap = (id) => memberToSuper.get(id) || id;
  const aggMap = new Map();
  const passthrough = [];

  safeEdges.forEach((e) => {
    const mf = remap(e.from);
    const mt = remap(e.to);
    if (mf === mt) return; // drop intra-cluster (and any accidental self) edges
    const touchesCluster = mf !== e.from || mt !== e.to;
    if (!touchesCluster) { passthrough.push(e); return; }

    const dir = e.traceDir || "forward";
    const key = `${mf}|${mt}|${dir}`;
    const w = parseFloat(e.weight) || 0;
    const usd = e.usd_value !== undefined && e.usd_value !== null && e.usd_value !== ""
      ? parseFloat(e.usd_value) : null;
    const txCount = e.tx_count ? (parseInt(e.tx_count, 10) || 1) : 1;

    const existing = aggMap.get(key);
    if (existing) {
      existing.weight    += w;
      existing.tx_count  += txCount;
      existing.usd_value  = (existing.usd_value != null && usd != null) ? existing.usd_value + usd : null;
    } else {
      aggMap.set(key, {
        from: mf, to: mt, weight: w, usd_value: usd, tx_count: txCount,
        traceDir: dir, token: e.token || "ETH",
        tx_hash: e.tx_hash || "", block_time: e.block_time || "",
        segmentSeed: e.segmentSeed,
        _aggregated: true,
      });
    }
  });

  const outEdges = [...passthrough, ...aggMap.values()];
  const outNodes = safeNodes
    .filter((n) => !memberToSuper.has(n.id))
    .concat([...superMeta.values()]);

  return { edges: outEdges, nodes: outNodes, memberToSuper, superMeta };
}
