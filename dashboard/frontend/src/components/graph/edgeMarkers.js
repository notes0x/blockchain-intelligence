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
      .attr("refX", 10)         // tip (viewBox x=10) lands exactly on the path end (node boundary)
      .attr("refY", 0)
      // userSpaceOnUse → constant arrowhead size; without it markers default to
      // markerUnits="strokeWidth" and balloon on heavy multi-tx edges.
      .attr("markerUnits", "userSpaceOnUse")
      .attr("markerWidth", 9)
      .attr("markerHeight", 9)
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
