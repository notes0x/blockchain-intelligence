/**
 * useHighlightMode.js
 * Highlight mode logic for the trace graph.
 * Pure functions — no React state, no D3 imports.
 */

export const HIGHLIGHT_MODES = [
  { id: "mixers",     label: "MIXERS",     color: "#EF4444" },
  { id: "exchanges",  label: "EXCHANGES",  color: "#22C55E" },
  { id: "bridges",    label: "BRIDGES",    color: "#F97316" },
  { id: "sanctioned", label: "SANCTIONED", color: "#F59E0B" },
  { id: "scam",       label: "SCAM",       color: "#EF4444" },
  { id: "high_value", label: "HIGH VALUE", color: "#00BCD4" },
  { id: "watchlist",  label: "WATCHLIST",  color: "#E89820" },
];

/**
 * Returns a Set of node IDs (lowercase) that should be HIGHLIGHTED
 * for the given mode. Non-members get dimmed.
 *
 * @param {string}      mode          — active highlight mode ID
 * @param {Map}         nodeTypeMap   — node id → address_type (from selRef)
 * @param {array}       edges         — full edges array from graph
 * @param {Set}         watchlistSet  — Set of lowercase watchlisted addresses
 * @returns {Set<string>|null}        — null means "highlight everything" (no filter)
 */
export function getHighlightSet(mode, nodeTypeMap, edges, watchlistSet) {
  if (!mode || !nodeTypeMap) return null;

  const all = [...nodeTypeMap.keys()];
  // applyHighlight looks up the returned set with d.id.toLowerCase(); node ids
  // can be checksummed (mixed case), so every set we return is lowercased.
  const lc = (ids) => new Set(ids.map(id => (id || "").toLowerCase()));

  switch (mode) {
    case "mixers":
      return lc(all.filter(id => nodeTypeMap.get(id) === "mixer"));

    case "exchanges":
      return lc(all.filter(id =>
        ["cex", "hot_wallet", "deposit_wallet", "cold_storage", "institution"]
          .includes(nodeTypeMap.get(id))
      ));

    case "bridges":
      return lc(all.filter(id => nodeTypeMap.get(id) === "bridge"));

    case "sanctioned":
      return lc(all.filter(id => nodeTypeMap.get(id) === "sanctioned"));

    case "scam":
      return lc(all.filter(id => nodeTypeMap.get(id) === "scam"));

    case "high_value": {
      // Highlight nodes on edges in the top 25% by ETH weight
      if (!edges?.length) return new Set();
      const weights = edges
        .map(e => parseFloat(e.weight) || 0)
        .filter(w => w > 0)
        .sort((a, b) => b - a);
      if (!weights.length) return new Set();
      // Top 25% threshold — at least the single highest if small graph
      const cutoffIdx  = Math.max(0, Math.floor(weights.length * 0.25) - 1);
      const threshold  = weights[cutoffIdx];
      const highlighted = new Set();
      edges.forEach(e => {
        if ((parseFloat(e.weight) || 0) >= threshold) {
          if (e.from) highlighted.add(e.from.toLowerCase());
          if (e.to)   highlighted.add(e.to.toLowerCase());
        }
      });
      return highlighted;
    }

    case "watchlist":
      if (!watchlistSet?.size) return new Set(); // empty = nothing highlighted
      return lc(all.filter(id => watchlistSet.has((id || "").toLowerCase())));

    default:
      return null;
  }
}

/**
 * Apply or clear highlight opacity on the live D3 selections in selRef.
 * Called both when mode changes AND after graph rebuild.
 *
 * Does NOT trigger a graph rebuild — mutates existing D3 selections directly.
 *
 * @param {string|null}  mode         — active mode, or null to clear
 * @param {object}       sel          — selRef.current (node, link, label, nodeTypeMap)
 * @param {array}        edges        — full edges array
 * @param {Set}          watchlistSet — Set of lowercase watchlisted addresses
 */
export function applyHighlight(mode, sel, edges, watchlistSet) {
  if (!sel?.node || !sel?.link) return;

  if (!mode) {
    // Clear — restore all to full opacity
    sel.node .transition().duration(200).attr("opacity", null);
    sel.link .transition().duration(200).attr("stroke-opacity", null);
    if (sel.label) sel.label.transition().duration(200).attr("opacity", null);
    return;
  }

  const highlighted = getHighlightSet(mode, sel.nodeTypeMap, edges, watchlistSet);
  if (!highlighted) return; // null = no filter, nothing to do

  const DIM_NODE = 0.06;
  const DIM_EDGE = 0.04;
  const FULL_NODE = 1;
  const FULL_EDGE = 0.75;

  sel.node.transition().duration(200)
    .attr("opacity", d =>
      highlighted.has((d.id || "").toLowerCase()) ? FULL_NODE : DIM_NODE
    );

  sel.link.transition().duration(200)
    .attr("stroke-opacity", d => {
      const src = typeof d.source === "object" ? d.source.id : d.source;
      const tgt = typeof d.target === "object" ? d.target.id : d.target;
      const srcHit = highlighted.has((src || "").toLowerCase());
      const tgtHit = highlighted.has((tgt || "").toLowerCase());
      return (srcHit || tgtHit) ? FULL_EDGE : DIM_EDGE;
    });

  if (sel.label) {
    sel.label.transition().duration(200)
      .attr("opacity", d =>
        highlighted.has((d.id || "").toLowerCase()) ? 1 : 0.06
      );
  }
}
