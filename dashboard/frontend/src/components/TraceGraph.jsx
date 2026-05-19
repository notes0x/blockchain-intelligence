import { useEffect, useRef } from "react";
import * as d3 from "d3";

/**
 * TraceGraph — D3 force-directed graph of the hop trace.
 * edges: [{from, to, weight}, ...]
 * onNodeClick: called with address string
 *
 * Node color by type:
 *   - seed (origin address): cyan
 *   - flagged/mixer: red / orange  (detected from address label in edge data)
 *   - exchange/cex: blue
 *   - unknown: grey
 */

const KNOWN_PATTERNS = {
  mixer: /tornado|railgun|mixer|tumbler|wasabi|coinjoin/i,
  exchange: /binance|coinbase|kraken|bitfinex|huobi|okx|ftx|bybit|gemini|kucoin|cex/i,
  defi: /uniswap|aave|compound|curve|sushi|1inch|balancer|maker|dex/i,
  bridge: /bridge|arbitrum|optimism|polygon|stargate|hop\.exchange/i,
};

function nodeColor(address, seedAddress, label) {
  const lbl = (label || "").toLowerCase();
  const addr = (address || "").toLowerCase();
  if (addr === seedAddress?.toLowerCase()) return "#22d3ee"; // cyan — seed
  if (KNOWN_PATTERNS.mixer.test(lbl)) return "#ef4444"; // red — mixer
  if (KNOWN_PATTERNS.exchange.test(lbl)) return "#3b82f6"; // blue — CEX
  if (KNOWN_PATTERNS.defi.test(lbl)) return "#8b5cf6"; // purple — DeFi
  if (KNOWN_PATTERNS.bridge.test(lbl)) return "#f97316"; // orange — bridge
  return "#64748b"; // grey — unknown
}

export default function TraceGraph({ edges, seedAddress, onNodeClick }) {
  const svgRef = useRef(null);

  useEffect(() => {
    if (!edges || edges.length === 0) return;

    const width = svgRef.current.clientWidth || 800;
    const height = 500;

    // Build node/link sets
    const nodeMap = new Map();
    const links = [];

    for (const e of edges) {
      const w = parseFloat(e.weight) || 0;
      if (!nodeMap.has(e.from)) nodeMap.set(e.from, { id: e.from, totalEth: 0 });
      if (!nodeMap.has(e.to))   nodeMap.set(e.to,   { id: e.to,   totalEth: 0 });
      nodeMap.get(e.from).totalEth += w;
      nodeMap.get(e.to).totalEth  += w;
      links.push({ source: e.from, target: e.to, weight: w });
    }

    const nodes = Array.from(nodeMap.values());
    const maxEth = Math.max(...nodes.map((n) => n.totalEth), 1);
    const rScale = d3.scaleSqrt().domain([0, maxEth]).range([6, 28]);

    // Clear previous
    d3.select(svgRef.current).selectAll("*").remove();

    const svg = d3
      .select(svgRef.current)
      .attr("width", width)
      .attr("height", height)
      .attr("viewBox", [0, 0, width, height])
      .style("background", "#060a14");

    // Arrow marker
    svg.append("defs").append("marker")
      .attr("id", "arrow")
      .attr("viewBox", "0 -5 10 10")
      .attr("refX", 18)
      .attr("refY", 0)
      .attr("markerWidth", 6)
      .attr("markerHeight", 6)
      .attr("orient", "auto")
      .append("path")
      .attr("d", "M0,-5L10,0L0,5")
      .attr("fill", "#475569");

    const g = svg.append("g");

    // Zoom
    svg.call(
      d3.zoom()
        .scaleExtent([0.2, 5])
        .on("zoom", (event) => g.attr("transform", event.transform))
    );

    // Force sim
    const sim = d3
      .forceSimulation(nodes)
      .force("link", d3.forceLink(links).id((d) => d.id).distance(120).strength(0.6))
      .force("charge", d3.forceManyBody().strength(-400))
      .force("center", d3.forceCenter(width / 2, height / 2))
      .force("collision", d3.forceCollide().radius((d) => rScale(d.totalEth) + 4));

    // Edge weight scale for stroke width
    const maxW = Math.max(...links.map((l) => l.weight), 1);
    const wScale = d3.scaleLinear().domain([0, maxW]).range([1, 5]);

    // Links
    const link = g
      .append("g")
      .selectAll("line")
      .data(links)
      .join("line")
      .attr("stroke", "#334155")
      .attr("stroke-width", (d) => wScale(d.weight))
      .attr("marker-end", "url(#arrow)");

    // Edge labels
    const edgeLabel = g
      .append("g")
      .selectAll("text")
      .data(links)
      .join("text")
      .attr("fill", "#64748b")
      .attr("font-size", 9)
      .attr("font-family", "monospace")
      .attr("text-anchor", "middle")
      .text((d) => d.weight.toFixed(3));

    // Nodes
    const node = g
      .append("g")
      .selectAll("circle")
      .data(nodes)
      .join("circle")
      .attr("r", (d) => rScale(d.totalEth))
      .attr("fill", (d) => nodeColor(d.id, seedAddress, d.label))
      .attr("fill-opacity", 0.85)
      .attr("stroke", "#0f1524")
      .attr("stroke-width", 1.5)
      .style("cursor", "pointer")
      .on("click", (_, d) => onNodeClick?.(d.id))
      .call(
        d3.drag()
          .on("start", (event, d) => { if (!event.active) sim.alphaTarget(0.3).restart(); d.fx = d.x; d.fy = d.y; })
          .on("drag",  (event, d) => { d.fx = event.x; d.fy = event.y; })
          .on("end",   (event, d) => { if (!event.active) sim.alphaTarget(0); d.fx = null; d.fy = null; })
      );

    // Tooltips via title
    node.append("title").text((d) => `${d.id}\n${d.totalEth.toFixed(4)} ETH flow`);

    // Node labels (truncated)
    const label = g
      .append("g")
      .selectAll("text")
      .data(nodes)
      .join("text")
      .attr("fill", "#94a3b8")
      .attr("font-size", 9)
      .attr("font-family", "monospace")
      .attr("text-anchor", "middle")
      .attr("dy", (d) => rScale(d.totalEth) + 12)
      .text((d) => `${d.id.slice(0, 6)}…${d.id.slice(-4)}`);

    sim.on("tick", () => {
      link
        .attr("x1", (d) => d.source.x)
        .attr("y1", (d) => d.source.y)
        .attr("x2", (d) => d.target.x)
        .attr("y2", (d) => d.target.y);

      edgeLabel
        .attr("x", (d) => (d.source.x + d.target.x) / 2)
        .attr("y", (d) => (d.source.y + d.target.y) / 2);

      node.attr("cx", (d) => d.x).attr("cy", (d) => d.y);
      label.attr("x", (d) => d.x).attr("y", (d) => d.y);
    });

    return () => sim.stop();
  }, [edges, seedAddress]);

  return (
    <div className="bg-navy-950 border border-navy-600 rounded-lg overflow-hidden">
      <div className="flex items-center justify-between px-4 py-2 bg-navy-800 border-b border-navy-600 text-xs text-slate-400">
        <span>Fund Flow Graph</span>
        <span className="text-slate-600">Drag nodes · Scroll to zoom · Click to investigate</span>
      </div>

      {/* Legend */}
      <div className="flex gap-4 px-4 py-2 bg-navy-900/60 border-b border-navy-700 text-xs flex-wrap">
        {[
          { color: "#22d3ee", label: "Seed address" },
          { color: "#ef4444", label: "Mixer" },
          { color: "#3b82f6", label: "Exchange/CEX" },
          { color: "#8b5cf6", label: "DeFi" },
          { color: "#f97316", label: "Bridge" },
          { color: "#64748b", label: "Unknown" },
        ].map(({ color, label }) => (
          <div key={label} className="flex items-center gap-1.5">
            <span className="w-3 h-3 rounded-full inline-block" style={{ background: color }} />
            <span className="text-slate-400">{label}</span>
          </div>
        ))}
      </div>

      <svg ref={svgRef} style={{ width: "100%", height: 500, display: "block" }} />

      {(!edges || edges.length === 0) && (
        <div className="text-center py-16 text-slate-600 text-sm">No graph data yet</div>
      )}
    </div>
  );
}
