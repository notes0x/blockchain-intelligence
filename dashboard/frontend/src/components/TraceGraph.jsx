import { useEffect, useRef, useState } from "react";
import * as d3 from "d3";
import { Rnd } from "react-rnd";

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

function nodeColor(address, seedAddress, nodeType) {
  if ((address || "").toLowerCase() === (seedAddress || "").toLowerCase()) return "#00BCD4";
  switch (nodeType) {
    case "mixer":     return "#EF4444";
    case "cex":       return "#3B82F6";
    case "defi":      return "#8B5CF6";
    case "bridge":    return "#F97316";
    case "high_risk": return "#DC2626";
    default:          return "#6B7280";
  }
}

const LEGEND_ITEMS = [
  { color: "#00BCD4", label: "Seed address" },
  { color: "#EF4444", label: "Mixer" },
  { color: "#3B82F6", label: "Exchange/CEX" },
  { color: "#8B5CF6", label: "DeFi" },
  { color: "#F97316", label: "Bridge" },
  { color: "#DC2626", label: "High risk" },
  { color: "#6B7280", label: "Unknown" },
];

function Legend({ direction }) {
  const isForward = direction !== "backward";
  return (
    <div className="flex gap-4 px-4 py-2 bg-navy-900/60 border-b border-navy-700 text-xs flex-wrap items-center">
      {LEGEND_ITEMS.map(({ color, label }) => (
        <div key={label} className="flex items-center gap-1.5">
          <span className="w-3 h-3 rounded-full inline-block" style={{ background: color }} />
          <span className="text-slate-400">{label}</span>
        </div>
      ))}
      {direction && (
        <span className={`ml-auto text-xs font-mono px-2 py-0.5 rounded border ${isForward ? "border-slate-600 text-slate-400" : "border-slate-600 text-slate-400"}`}>
          {isForward ? "→ forward" : "← backward"}
        </span>
      )}
    </div>
  );
}

function ExpandIcon() {
  return (
    <svg width="13" height="13" viewBox="0 0 13 13" fill="none" stroke="currentColor" strokeWidth="1.5">
      <polyline points="8,1 12,1 12,5" />
      <line x1="7" y1="6" x2="12" y2="1" />
      <polyline points="5,12 1,12 1,8" />
      <line x1="6" y1="7" x2="1" y2="12" />
    </svg>
  );
}

function CollapseIcon() {
  return (
    <svg width="13" height="13" viewBox="0 0 13 13" fill="none" stroke="currentColor" strokeWidth="1.5">
      <polyline points="12,5 12,1 8,1" />
      <line x1="7" y1="6" x2="12" y2="1" />
      <polyline points="1,8 1,12 5,12" />
      <line x1="6" y1="7" x2="1" y2="12" />
    </svg>
  );
}

export default function TraceGraph({ edges, nodes = [], seedAddress, onNodeClick, direction = "forward" }) {
  const svgRef = useRef(null);
  const svgExpandRef = useRef(null);
  const containerRef = useRef(null);
  const containerExpandRef = useRef(null);
  const [expanded, setExpanded] = useState(false);
  const [labels, setLabels] = useState({}); // {labelId: {x, y, text}, ...}
  const labelIdRef = useRef(0);

  // Load labels from localStorage on mount
  useEffect(() => {
    const key = `trace_labels_${(seedAddress || "").toLowerCase()}`;
    const stored = localStorage.getItem(key);
    if (stored) {
      try {
        setLabels(JSON.parse(stored));
      } catch (e) {
        console.error("Failed to load labels:", e);
      }
    }
  }, [seedAddress]);

  // Save labels to localStorage whenever they change
  useEffect(() => {
    const key = `trace_labels_${(seedAddress || "").toLowerCase()}`;
    localStorage.setItem(key, JSON.stringify(labels));
    console.log("[TraceGraph] Labels state:", labels);
  }, [labels, seedAddress]);

  function buildGraph(svgEl, width, height) {
    if (!svgEl || !edges || edges.length === 0) return () => {};

    console.log("[TraceGraph] buildGraph called with", { width, height, edgesCount: edges.length, nodesCount: nodes.length, seedAddress });

    // FIX 3: Normalize seed address to lowercase for consistent comparison
    // Addresses may be checksummed or mixed-case from different sources
    const seed = (seedAddress || "").toLowerCase();
    console.log(`[TraceGraph] Seed address normalized to: ${seed}`);

    // Fix 2: build address → node_type lookup from backend-supplied nodes array
    const nodeTypeMap = new Map(nodes.map((n) => [n.id, n.node_type]));
    // Build address → label lookup for wallet identification
    const labelMap = new Map(nodes.map((n) => [n.id, n.label || ""]));

    const nodeMap = new Map();
    const links = [];

    for (const e of edges) {
      // Backend now properly filters edges by direction, so only forward-relevant
      // edges (outflows) are included for forward traces, and backward-relevant
      // edges (inflows) for backward traces.
      const w = parseFloat(e.weight) || 0;
      if (!nodeMap.has(e.from)) nodeMap.set(e.from, { id: e.from, totalEth: 0 });
      if (!nodeMap.has(e.to))   nodeMap.set(e.to,   { id: e.to,   totalEth: 0 });
      nodeMap.get(e.from).totalEth += w;
      nodeMap.get(e.to).totalEth  += w;
      links.push({ source: e.from, target: e.to, weight: w });
    }

    const graphNodes = Array.from(nodeMap.values());
    const maxEth = Math.max(...graphNodes.map((n) => n.totalEth), 1);
    const rScale = d3.scaleSqrt().domain([0, maxEth]).range([6, 28]);

    // NEW: Restore node positions from localStorage if available
    const saved = localStorage.getItem('blockchain_last_trace');
    if (saved) {
      try {
        const state = JSON.parse(saved);
        if (state.nodes) {
          state.nodes.forEach(savedNode => {
            const node = graphNodes.find(n => n.id === savedNode.id);
            if (node && savedNode.x !== undefined && savedNode.y !== undefined) {
              node.x = savedNode.x;
              node.y = savedNode.y;
              node.fx = savedNode.x;
              node.fy = savedNode.y;
            }
          });
        }
      } catch (e) {
        console.error("[TraceGraph] Failed to restore node positions:", e);
      }
    }

    // FIX 3: Pin seed node to exact center before simulation starts
    // Verify seed node is found by comparing lowercased addresses
    const seedNode = graphNodes.find((n) => n.id.toLowerCase() === seed);
    if (seedNode) {
      seedNode.fx = width / 2;
      seedNode.fy = height / 2;
      console.log(`[TraceGraph] Seed node found and pinned to center (${width / 2}, ${height / 2}):`, seedNode.id);
    } else {
      console.warn(`[TraceGraph] WARNING: Seed node NOT found for ${seed}. Available nodes:`, graphNodes.map(n => n.id.toLowerCase()).slice(0, 5));
    }

    d3.select(svgEl).selectAll("*").remove();

    const svg = d3
      .select(svgEl)
      .attr("width", width)
      .attr("height", height)
      .attr("viewBox", [0, 0, width, height])
      .style("background", "#060a14");

    console.log("[TraceGraph] SVG setup complete", {
      width, height,
      computedStyle: {
        display: window.getComputedStyle(svgEl).display,
        width: window.getComputedStyle(svgEl).width,
        height: window.getComputedStyle(svgEl).height
      }
    });

    svg.append("defs").append("marker")
      .attr("id", "arrow")
      .attr("viewBox", "0 -5 10 10")
      .attr("refX", 10)   // tip at x=10 aligns with line endpoint at node boundary
      .attr("refY", 0)
      .attr("markerWidth", 8)
      .attr("markerHeight", 8)
      .attr("orient", "auto")
      .append("path")
      .attr("d", "M0,-5L10,0L0,5")
      .attr("fill", "#94a3b8");

    const g = svg.append("g");

    svg.call(
      d3.zoom()
        .scaleExtent([0.2, 5])
        .on("zoom", (event) => g.attr("transform", event.transform))
    );

    // Professional fund-flow layout: stable hierarchical arrangement
    // - Seed pinned to center
    // - Strong link forces keep related nodes together
    // - Reduced charge prevents excessive spreading
    // - No center force (seed pin is sufficient)
    const sim = d3
      .forceSimulation(graphNodes)
      .force("link", d3.forceLink(links).id((d) => d.id).distance(200).strength(0.8))
      .force("charge", d3.forceManyBody().strength(-300).distanceMax(500))
      .force("collision", d3.forceCollide().radius((d) => rScale(d.totalEth) + 15).iterations(2));
    // Note: no center force — seed node is pinned, other nodes arrange radially around it

    const maxW = Math.max(...links.map((l) => l.weight), 1);
    const wScale = d3.scaleLinear().domain([0, maxW]).range([1, 5]);

    const link = g.append("g").selectAll("line").data(links).join("line")
      .attr("stroke", "#334155")
      .attr("stroke-width", (d) => wScale(d.weight))
      .attr("marker-end", "url(#arrow)");

    const edgeLabel = g.append("g").selectAll("text").data(links).join("text")
      .attr("fill", "#64748b")
      .attr("font-size", 9)
      .attr("font-family", "monospace")
      .attr("text-anchor", "middle")
      .text((d) => d.weight.toFixed(3));

    let draggedNodeId = null;
    let lastAlpha = null;

    // Helper: update link positions and edge labels for a dragged node
    function updateConnectedEdges(draggedNode) {
      link.each(function(linkData) {
        const src = linkData.source;
        const tgt = linkData.target;
        const srcId = typeof src === "object" ? src.id : src;
        const tgtId = typeof tgt === "object" ? tgt.id : tgt;

        if (srcId === draggedNode.id || tgtId === draggedNode.id) {
          const sourceNode = typeof src === "object" ? src : graphNodes.find(n => n.id === srcId);
          const targetNode = typeof tgt === "object" ? tgt : graphNodes.find(n => n.id === tgtId);

          // Compute clipped endpoints (same logic as tick handler)
          const rSrc = rScale(sourceNode.totalEth) + 2;
          const rTgt = rScale(targetNode.totalEth) + 2;
          const dx = targetNode.x - sourceNode.x;
          const dy = targetNode.y - sourceNode.y;
          const len = Math.sqrt(dx * dx + dy * dy) || 1;

          const x1 = sourceNode.x + (dx / len) * rSrc;
          const y1 = sourceNode.y + (dy / len) * rSrc;
          const x2 = targetNode.x - (dx / len) * rTgt;
          const y2 = targetNode.y - (dy / len) * rTgt;

          d3.select(this)
            .attr("x1", x1)
            .attr("y1", y1)
            .attr("x2", x2)
            .attr("y2", y2);
        }
      });

      // Update edge weight labels
      edgeLabel.each(function(linkData) {
        const src = linkData.source;
        const tgt = linkData.target;
        const srcId = typeof src === "object" ? src.id : src;
        const tgtId = typeof tgt === "object" ? tgt.id : tgt;

        if (srcId === draggedNode.id || tgtId === draggedNode.id) {
          d3.select(this)
            .attr("x", (src.x + tgt.x) / 2)
            .attr("y", (src.y + tgt.y) / 2);
        }
      });
    }

    const node = g.append("g").selectAll("circle").data(graphNodes).join("circle")
      .attr("r", (d) => rScale(d.totalEth))
      .attr("fill", (d) => nodeColor(d.id, seedAddress, nodeTypeMap.get(d.id) || "unknown")) // Fix 2
      .attr("fill-opacity", 0.85)
      .attr("stroke", "#0f1524")
      .attr("stroke-width", 1.5)
      .style("cursor", "pointer")
      .on("click", (_, d) => onNodeClick?.(d.id))
      .call(
        d3.drag()
          .on("start", (event, d) => {
            draggedNodeId = d.id;
            // Store current alpha to restore it on drag end
            lastAlpha = sim.alpha();
            // On drag start: pause the simulation completely so we have full control
            if (!event.active) sim.alphaTarget(0).stop();
            d.fx = d.x;
            d.fy = d.y;
            console.log(`[D3 Drag] START node ${d.id.slice(0,6)}: pinned at (${d.x.toFixed(1)}, ${d.y.toFixed(1)})`);
          })
          .on("drag",  (event, d) => {
            // FIX: Use svg.node() NOT g.node() for coordinate space
            // svg.node() returns coords in SVG space (where simulation operates)
            // g.node() has zoom/pan transform applied, giving transformed coords (WRONG for setting fx/fy)
            const coords = d3.pointer(event.sourceEvent, svg.node());
            d.fx = coords[0];
            d.fy = coords[1];
            // Also update x/y directly so edge rendering picks up the position immediately
            d.x = coords[0];
            d.y = coords[1];

            // Update connected edges and their labels in real time (simulation is stopped)
            updateConnectedEdges(d);

            // Update node circle position immediately
            node.filter(n => n.id === d.id)
              .attr("cx", d.x)
              .attr("cy", d.y);

            // Update node label position immediately
            label.filter(n => n.id === d.id)
              .attr("x", d.x)
              .attr("y", d.y);

            // Update label rect position immediately
            labelRect.filter(n => n.id === d.id)
              .attr("x", d.x - 35)
              .attr("y", d.y + rScale(d.totalEth) - 5);

            // Log every 10th drag event to avoid spam
            if (!window.__dragCounter) window.__dragCounter = 0;
            if (window.__dragCounter++ % 10 === 0) {
              console.log(`[D3 Drag] DRAG node ${d.id.slice(0,6)}: moved to (${coords[0].toFixed(1)}, ${coords[1].toFixed(1)}), fx=${d.fx.toFixed(1)}, fy=${d.fy.toFixed(1)}`);
            }
          })
          // Professional behavior: keep node fixed after dragging (don't snap back)
          .on("end",   (event, d) => {
            console.log(`[D3 Drag] END node ${d.id.slice(0,6)}: final pos (${d.fx.toFixed(1)}, ${d.fy.toFixed(1)})`);
            if (!event.active) {
              // Restart simulation with low energy to settle surrounding nodes gently
              sim.alphaTarget(0.1).restart();
            }
            // NEW: Save updated node positions to localStorage
            const saved = localStorage.getItem('blockchain_last_trace');
            if (saved) {
              try {
                const state = JSON.parse(saved);
                if (!state.nodes) state.nodes = [];
                const existingNode = state.nodes.find(n => n.id === d.id);
                if (existingNode) {
                  existingNode.x = d.x;
                  existingNode.y = d.y;
                } else {
                  state.nodes.push({ id: d.id, x: d.x, y: d.y });
                }
                localStorage.setItem('blockchain_last_trace', JSON.stringify(state));
              } catch (e) {
                console.error("[TraceGraph] Failed to save node positions:", e);
              }
            }
            draggedNodeId = null;
          })
      );

    node.append("title").text((d) => `${d.id}\n${d.totalEth.toFixed(4)} ETH flow`);

    // Store custom labels in a map (can be edited by user)
    const customLabels = new Map();

    // Create label text elements first (before rect handlers reference them)
    const label = g.append("g").selectAll("text").data(graphNodes).join("text")
      .attr("fill", "#94a3b8")
      .attr("font-size", 9)
      .attr("font-family", "monospace")
      .attr("text-anchor", "middle")
      .attr("dy", (d) => rScale(d.totalEth) + 12)
      .style("cursor", "pointer")
      .style("user-select", "none")
      .text((d) => {
        // Show custom label if set, otherwise known label, otherwise truncated address
        const custom = customLabels.get(d.id);
        if (custom) return custom;
        const known = labelMap.get(d.id);
        if (known) return known;
        return `${d.id.slice(0, 6)}…${d.id.slice(-4)}`;
      });

    // Invisible rects for label event handling (created after label so handler can reference it)
    const labelRect = g.append("g").selectAll("rect").data(graphNodes).join("rect")
      .attr("x", (d) => d.x - 35)
      .attr("y", (d) => d.y + rScale(d.totalEth) - 5)
      .attr("width", 70)
      .attr("height", 14)
      .attr("fill", "transparent")
      .style("cursor", "pointer")
      .on("dblclick", (event, d) => {
        console.log("[TraceGraph] dblclick fired on label for", d.id);
        event.stopPropagation();
        const currentLabel = customLabels.get(d.id) || labelMap.get(d.id) || `${d.id.slice(0, 6)}…${d.id.slice(-4)}`;
        console.log("[TraceGraph] Showing prompt with current label:", currentLabel);
        const newLabel = prompt(`Edit label for ${d.id.slice(0, 10)}...:\n(Leave empty to use default)`, currentLabel);
        console.log("[TraceGraph] Prompt result:", newLabel);
        if (newLabel !== null) {
          if (newLabel.trim()) {
            customLabels.set(d.id, newLabel.trim());
            console.log("[TraceGraph] Set custom label:", d.id, newLabel.trim());
          } else {
            customLabels.delete(d.id);
            console.log("[TraceGraph] Deleted custom label for:", d.id);
          }
          label.text((node) => {
            const custom = customLabels.get(node.id);
            if (custom) return custom;
            const known = labelMap.get(node.id);
            if (known) return known;
            return `${node.id.slice(0, 6)}…${node.id.slice(-4)}`;
          });
          console.log("[TraceGraph] Updated label text");
        }
      });

    let tickCount = 0;
    sim.on("tick", () => {
      if (tickCount === 0) {
        console.log("[D3 Sim] Simulation started", { alpha: sim.alpha() });
      }
      if (tickCount % 20 === 0 && draggedNodeId) {
        const draggedNode = graphNodes.find(n => n.id === draggedNodeId);
        if (draggedNode) {
          console.log(`[D3 Sim] TICK ${tickCount}: dragged node ${draggedNodeId.slice(0,6)} at (${draggedNode.x.toFixed(1)}, ${draggedNode.y.toFixed(1)}), fx=${draggedNode.fx?.toFixed(1)}, fy=${draggedNode.fy?.toFixed(1)}`);
        }
      }
      tickCount++;
      // Clip line endpoints to node boundaries so arrowhead tip lands exactly at the node edge
      link
        .attr("x1", (d) => {
          const r = rScale(d.source.totalEth) + 2;
          const dx = d.target.x - d.source.x, dy = d.target.y - d.source.y;
          const len = Math.sqrt(dx * dx + dy * dy) || 1;
          return d.source.x + (dx / len) * r;
        })
        .attr("y1", (d) => {
          const r = rScale(d.source.totalEth) + 2;
          const dx = d.target.x - d.source.x, dy = d.target.y - d.source.y;
          const len = Math.sqrt(dx * dx + dy * dy) || 1;
          return d.source.y + (dy / len) * r;
        })
        .attr("x2", (d) => {
          const r = rScale(d.target.totalEth) + 2;
          const dx = d.target.x - d.source.x, dy = d.target.y - d.source.y;
          const len = Math.sqrt(dx * dx + dy * dy) || 1;
          return d.target.x - (dx / len) * r;
        })
        .attr("y2", (d) => {
          const r = rScale(d.target.totalEth) + 2;
          const dx = d.target.x - d.source.x, dy = d.target.y - d.source.y;
          const len = Math.sqrt(dx * dx + dy * dy) || 1;
          return d.target.y - (dy / len) * r;
        });
      edgeLabel
        .attr("x", (d) => (d.source.x + d.target.x) / 2)
        .attr("y", (d) => (d.source.y + d.target.y) / 2);
      node.attr("cx", (d) => d.x).attr("cy", (d) => d.y);
      labelRect
        .attr("x", (d) => d.x - 35)
        .attr("y", (d) => d.y + rScale(d.totalEth) - 5);
      label.attr("x", (d) => d.x).attr("y", (d) => d.y);
    });

    return () => sim.stop();
  }

  // Draw on the normal SVG
  useEffect(() => {
    console.log("[TraceGraph] Normal view useEffect triggered", { edgesCount: edges?.length, expanded, clientWidth: svgRef.current?.clientWidth });
    if (expanded) return; // expanded view has its own effect

    // FIX 1: Always destroy previous instance first — even when edges is empty
    // This ensures old graph clears immediately when a new trace starts
    if (svgRef.current) {
      while (svgRef.current.firstChild) {
        svgRef.current.removeChild(svgRef.current.firstChild);
      }
    }

    // Only build new graph if we have data
    if (!edges || edges.length === 0) return;

    const width = svgRef.current?.clientWidth || 800;
    console.log("[TraceGraph] Building normal graph with width", width);
    const cleanup = buildGraph(svgRef.current, width, 500);
    return () => {
      cleanup?.();
      // Clear SVG on cleanup
      if (svgRef.current) {
        while (svgRef.current.firstChild) {
          svgRef.current.removeChild(svgRef.current.firstChild);
        }
      }
    };
  }, [edges, seedAddress, expanded, direction]);

  // Draw on the expanded SVG (runs when overlay mounts)
  useEffect(() => {
    if (!expanded) return;

    // FIX 1: Always destroy previous instance first
    if (svgExpandRef.current) {
      while (svgExpandRef.current.firstChild) {
        svgExpandRef.current.removeChild(svgExpandRef.current.firstChild);
      }
    }

    // Only build new graph if we have data
    if (!edges || edges.length === 0) return;

    // svgExpandRef.current is populated after the overlay renders
    let cleanup = null;
    const frame = requestAnimationFrame(() => {
      const width = svgExpandRef.current?.clientWidth || window.innerWidth;
      const height = Math.max(window.innerHeight - 100, 600);
      cleanup = buildGraph(svgExpandRef.current, width, height);
    });
    return () => {
      cancelAnimationFrame(frame);
      cleanup?.();
      // Clear SVG on cleanup
      if (svgExpandRef.current) {
        while (svgExpandRef.current.firstChild) {
          svgExpandRef.current.removeChild(svgExpandRef.current.firstChild);
        }
      }
    };
  }, [edges, seedAddress, expanded, direction]);

  // Prevent body scroll while overlay is open
  useEffect(() => {
    if (expanded) {
      document.body.style.overflow = "hidden";
      return () => { document.body.style.overflow = ""; };
    }
  }, [expanded]);

  // Draggable label component using react-rnd — Chainalysis/TRM Labs style
  const CustomLabel = ({ id, label }) => {
    const [text, setText] = useState(label.text || "");
    const [prevText, setPrevText] = useState(label.text || "");
    const inputRef = useRef(null);

    // Sync text when label changes
    useEffect(() => {
      setText(label.text || "");
      setPrevText(label.text || "");
    }, [label.text]);

    // Focus and select input when entering edit mode
    useEffect(() => {
      console.log(`[CustomLabel ${id}] useEffect focus: isEditing=${label.isEditing}, inputRef.current=${!!inputRef.current}`);
      if (label.isEditing && inputRef.current) {
        setTimeout(() => {
          console.log(`[CustomLabel ${id}] Focusing input...`);
          inputRef.current?.focus();
          inputRef.current?.select();
          console.log(`[CustomLabel ${id}] Input focused. activeElement:`, document.activeElement === inputRef.current);
        }, 0);
      }
    }, [label.isEditing, id]);

    const save = () => {
      setPrevText(text);
      setLabels(prev => ({
        ...prev,
        [id]: { ...prev[id], text, isEditing: false }
      }));
    };

    const cancel = () => {
      setText(prevText);
      setLabels(prev => ({
        ...prev,
        [id]: { ...prev[id], isEditing: false }
      }));
    };

    const handleDragStop = (e, d) => {
      setLabels(prev => ({
        ...prev,
        [id]: { ...prev[id], x: d.x, y: d.y }
      }));
    };

    const handleDelete = (e) => {
      console.log(`[CustomLabel ${id}] DELETE button clicked`);
      e.stopPropagation();
      setLabels(prev => {
        const newLabels = { ...prev };
        delete newLabels[id];
        console.log(`[CustomLabel ${id}] Deleted label, remaining labels:`, Object.keys(newLabels));
        return newLabels;
      });
    };

    const handleEditClick = (e) => {
      console.log(`[CustomLabel ${id}] EDIT clicked, isEditing=${label.isEditing}`);
      e.stopPropagation();
      setPrevText(text);
      setLabels(prev => ({
        ...prev,
        [id]: { ...prev[id], isEditing: true }
      }));
    };

    const handleKeyDown = (e) => {
      if (e.key === "Enter") {
        e.preventDefault();
        save();
      } else if (e.key === "Escape") {
        e.preventDefault();
        cancel();
      }
    };

    const handleBlur = () => {
      save();
    };

    return (
      <Rnd
        default={{ x: label.x, y: label.y }}
        bounds="parent"
        onDragStop={handleDragStop}
        disableDragging={label.isEditing}
        enableResizing={false}
        style={{ zIndex: 1000 }}
      >
        <div
          className="graph-label-box"
          style={{
            position: "relative",
            background: label.isEditing ? "rgba(15,23,42,0.95)" : "rgba(15,23,42,0.80)",
            border: label.isEditing ? "1px solid #3B82F6" : "1px solid rgba(51,65,85,0.8)",
            boxShadow: label.isEditing ? "0 0 0 2px rgba(59,130,246,0.25)" : "none",
            borderRadius: "3px",
            borderLeft: "2px solid #3B82F6",
            padding: "4px 20px 4px 8px",
            cursor: label.isEditing ? "text" : "move",
            minWidth: "80px",
            userSelect: "none",
            display: "inline-block",
            whiteSpace: "nowrap",
            transition: "border-color 0.15s, box-shadow 0.15s, background 0.15s"
          }}
        >
          {label.isEditing ? (
            <div style={{ position: "relative", display: "inline-block", minWidth: "60px" }}>
              {/* Hidden mirror span that drives input width */}
              <span
                style={{
                  font: "11px monospace",
                  visibility: "hidden",
                  whiteSpace: "pre",
                  position: "absolute",
                  padding: "0 2px"
                }}
              >
                {text || " "}
              </span>
              {/* Input matches mirror width */}
              <input
                ref={inputRef}
                value={text}
                onChange={(e) => setText(e.target.value)}
                onBlur={handleBlur}
                onKeyDown={handleKeyDown}
                onMouseDown={(e) => e.stopPropagation()}
                style={{
                  background: "transparent",
                  border: "none",
                  outline: "none",
                  color: "#E2E8F0",
                  font: "11px monospace",
                  width: "100%",
                  cursor: "text",
                  userSelect: "text",
                  padding: "0 2px"
                }}
                placeholder="Label"
              />
            </div>
          ) : (
            <span
              onMouseDown={(e) => {
                console.log(`[CustomLabel ${id}] SPAN mouseDown - triggering edit mode`);
                e.preventDefault();
                e.stopPropagation();
                setPrevText(text);
                setLabels(prev => ({
                  ...prev,
                  [id]: { ...prev[id], isEditing: true }
                }));
              }}
              style={{
                color: "#94A3B8",
                fontSize: "11px",
                fontFamily: "monospace",
                display: "inline-block",
                cursor: "text",
                whiteSpace: "nowrap",
                userSelect: "none"
              }}
            >
              {text || "Label"}
            </span>
          )}

          {/* Delete button — hidden by default, visible on hover */}
          {!label.isEditing && (
            <button
              onMouseDown={(e) => {
                console.log(`[CustomLabel ${id}] DELETE button mouseDown`);
                e.preventDefault();
                e.stopPropagation();
                handleDelete(e);
              }}
              className="label-delete-btn"
              style={{
                position: "absolute",
                top: "2px",
                right: "4px",
                background: "none",
                border: "none",
                color: "#64748B",
                cursor: "pointer",
                fontSize: "12px",
                lineHeight: 1,
                padding: 0,
                opacity: 0,
                transition: "opacity 0.15s, color 0.15s"
              }}
            >
              ×
            </button>
          )}
        </div>
      </Rnd>
    );
  };

  return (
    <>
      {/* ── Full-screen overlay ──────────────────────────────────── */}
      {expanded && (
        <div className="fixed inset-0 z-50 flex flex-col" style={{ background: "#060a14" }}>
          <div className="flex items-center justify-between px-5 py-2.5 bg-navy-800 border-b border-navy-600 shrink-0">
            <div className="flex items-center gap-4">
              <span className="text-sm text-slate-200 font-mono">Fund Flow Graph</span>
              <span className="text-xs text-slate-500">Drag · Scroll to zoom · Click node to investigate</span>
            </div>
            <div className="flex items-center gap-2">
              <button
                onClick={() => {
                  const newId = `label_${labelIdRef.current++}`;
                  setLabels(prev => ({
                    ...prev,
                    [newId]: { x: 400, y: 250, text: "", isEditing: true }
                  }));
                }}
                className="flex items-center gap-1.5 text-xs font-mono text-slate-400 hover:text-white px-3 py-1.5 rounded border border-navy-600 hover:border-slate-400 transition-colors"
                title="Add custom label to graph"
              >
                + Label
              </button>
              <button
                onClick={() => setExpanded(false)}
                className="flex items-center gap-1.5 text-xs font-mono text-slate-400 hover:text-white px-3 py-1.5 rounded border border-navy-600 hover:border-slate-400 transition-colors"
              >
                <CollapseIcon />
                Close
              </button>
            </div>
          </div>
          <Legend direction={direction} />
          <div className="flex-1 overflow-hidden relative" ref={containerExpandRef}>
            <svg
              ref={svgExpandRef}
              style={{ width: "100%", height: "100%", display: "block", position: "absolute", top: 0, left: 0 }}
            />
            {Object.entries(labels).map(([labelId, label]) => (
              <CustomLabel
                key={labelId}
                id={labelId}
                label={label}
              />
            ))}
          </div>
        </div>
      )}

      {/* ── Normal view ─────────────────────────────────────────── */}
      <div className="bg-navy-950 border border-navy-600 rounded-lg overflow-hidden">
        <div className="flex items-center justify-between px-4 py-2 bg-navy-800 border-b border-navy-600 text-xs text-slate-400">
          <span>Fund Flow Graph</span>
          <div className="flex items-center gap-3">
            <span className="text-slate-600">Drag nodes · Scroll to zoom · Click to investigate</span>
            <button
              onClick={() => {
                const newId = `label_${labelIdRef.current++}`;
                setLabels(prev => ({
                  ...prev,
                  [newId]: { x: 400, y: 250, text: "", isEditing: true }
                }));
              }}
              className="text-xs font-mono text-slate-400 hover:text-slate-100 transition-colors"
              title="Add custom label to graph"
            >
              + Label
            </button>
            {edges && edges.length > 0 && (
              <button
                onClick={() => setExpanded(true)}
                className="flex items-center gap-1.5 text-slate-400 hover:text-slate-100 transition-colors"
                title="Open full-screen graph"
              >
                <ExpandIcon />
                <span>Expand</span>
              </button>
            )}
          </div>
        </div>

        <Legend />

        <div
          ref={containerRef}
          style={{ width: "100%", height: 500, position: "relative" }}
        >
          <svg ref={svgRef} style={{ width: "100%", height: "100%", display: "block" }} />
          {Object.entries(labels).map(([labelId, label]) => (
            <CustomLabel
              key={labelId}
              id={labelId}
              label={label}
            />
          ))}
        </div>

        {(!edges || edges.length === 0) && (
          <div className="text-center py-16 text-slate-600 text-sm">No graph data yet</div>
        )}
      </div>
    </>
  );
}
