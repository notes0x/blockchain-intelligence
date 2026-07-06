import { useEffect, useMemo, useRef, useState } from "react";
import * as d3 from "d3";
import { Rnd } from "react-rnd";
import { EDGE_COLORS, edgeStroke, ensureArrowMarkers, markerUrlFor, isIncomingEdge } from "./graph/edgeMarkers.js";
import { buildSimulation } from "./graph/forceLayout.js";
import Toolbar from "./graph/Toolbar.jsx";
import Minimap from "./graph/Minimap.jsx";
import GraphImage from "./graph/GraphImage.jsx";
import NodeExpander from "./graph/NodeExpander.jsx";
import useAnnotationHistory from "./graph/useAnnotationHistory.js";
import useEvidenceImages from "./graph/useEvidenceImages.js";
import exportGraphPng from "./graph/exportGraphPng.js";
import EdgeInvestigationPanel from "./graph/EdgeInvestigationPanel.jsx";
import NodeInvestigationPanel from "./graph/NodeInvestigationPanel.jsx";
import { useGraphNavigation } from "./graph/useGraphNavigation.js";
import { riskBorderColor, riskBorderWidth } from "./graph/useVisualSettings.js";
import { applyHighlight } from "./graph/useHighlightMode.js";
import TimelinePanel from "./graph/TimelinePanel.jsx";
import { buildTimelineData, applyTimeline, clearTimeline, annotationSchedule } from "./graph/useTimeline.js";
import { fetchServerState, pushServerState } from "./graph/stateSync.js";
// NEW: EntityClustering — frontend-only node grouping (entity label, fallback
// category); no L2 DB dependency, works under L2_AVAILABLE=false.
import { computeClusters, buildCollapsedGraph } from "./graph/entityClustering.js";
// NEW: ReportGeneration — same exposure algorithm the node panel already
// renders, reused so the report can never diverge from what's on screen.
import { computeNodeExposure } from "./graph/exposureEngine.js";
// NEW: PathHighlighting — shortest directed route between two chosen nodes;
// no L2 DB dependency, works under L2_AVAILABLE=false.
import { pathHighlight, applyPathHighlight } from "./graph/pathHighlight.js";
// NEW: VisibilityWorkspace — pure resolver for manual node/edge hides + orphan auto-hiding
import { resolveVisibility } from "./graph/visibility.js";

// Must stay in sync with LABEL_CATEGORIES in dashboard/app.py — the
// POST /api/addresses/label endpoint rejects any other value with HTTP 400.
const GRAPH_LABEL_CATEGORIES = [
  "whale", "institution", "fund", "market_maker", "exchange",
  "protocol", "deposit_wallet", "hot_wallet", "cold_storage",
  "mixer", "scam", "high_risk", "sanctioned", "retail", "unknown",
];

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
    case "mixer":      return "#EF4444";
    case "cex":        return "#3B82F6";
    case "defi":       return "#8B5CF6";
    case "bridge":     return "#F97316";
    case "high_risk":  return "#DC2626";
    case "sanctioned": return "#F59E0B";
    default:           return "#6B7280";
  }
}

// NEW: LegendFilterMerge — the legend IS the category filter now. Entries
// with a filterId are clickable toggles (they hide/show that node category);
// the rest are static color keys. This replaces the separate bottom-left
// chip row that duplicated the same category/colour information.
const LEGEND_ITEMS = [
  { color: "#00BCD4", label: "Seed address" },
  { color: "#EF4444", label: "Mixer",        filterId: "mixer" },
  { color: "#3B82F6", label: "Exchange/CEX", filterId: "cex" },
  { color: "#8B5CF6", label: "DeFi",         filterId: "defi" },
  { color: "#F97316", label: "Bridge",       filterId: "bridge" },
  { color: "#DC2626", label: "High risk" },
  { color: "#F59E0B", label: "Sanctioned" },
  { color: "#6B7280", label: "Unknown",      filterId: "unknown" },
];

// Edge amounts are ETH/token (trace weights) unless usd_value is present
function formatEdgeAmount(weight, symbol = "ETH") {
  const w = parseFloat(weight) || 0;
  if (w >= 1_000_000) return `${(w / 1_000_000).toFixed(1)}M ${symbol}`;
  if (w >= 1_000)     return `${(w / 1_000).toFixed(1)}K ${symbol}`;
  if (w >= 1)         return `${w.toFixed(2)} ${symbol}`;
  return `${w.toFixed(4)} ${symbol}`;
}

// NEW: Feature3(USD trace) — $ formatting for edges/pairs with a known usd_value
function formatUsdAmount(usd) {
  const v = parseFloat(usd) || 0;
  if (v >= 1_000_000) return `$${(v / 1_000_000).toFixed(1)}M`;
  if (v >= 1_000)     return `$${(v / 1_000).toFixed(1)}K`;
  return `$${v.toFixed(2)}`;
}

const MARK_COLORS = { suspicious: "#EF4444", verified: "#22C55E" };

// NEW: LegendFilterMerge — filterable entries toggle their category on click
// and render dimmed + struck-through while hidden.
function Legend({ direction, hiddenCategories, onToggleCategory }) {
  return (
    <div className="flex gap-4 px-4 py-2 bg-navy-900/60 border-b border-navy-700 text-xs flex-wrap items-center">
      {LEGEND_ITEMS.map(({ color, label, filterId }) => {
        const filterable = !!filterId && !!onToggleCategory;
        const hidden = filterable && hiddenCategories?.has(filterId);
        return (
          <button
            key={label}
            onClick={filterable ? () => onToggleCategory(filterId) : undefined}
            disabled={!filterable}
            title={filterable ? (hidden ? `Show ${label} nodes` : `Hide ${label} nodes`) : undefined}
            className="flex items-center gap-1.5"
            style={{
              background: "none",
              border:     "none",
              padding:    0,
              cursor:     filterable ? "pointer" : "default",
              opacity:    hidden ? 0.4 : 1,
              transition: "opacity 0.12s",
            }}
          >
            <span className="w-3 h-3 rounded-full inline-block" style={{ background: hidden ? "transparent" : color, border: `1.5px solid ${color}`, boxSizing: "border-box" }} />
            <span className="text-slate-400" style={{ textDecoration: hidden ? "line-through" : "none" }}>{label}</span>
          </button>
        );
      })}
      {direction === "both" ? (
        <div style={{ marginLeft: "auto", display: "flex", gap: "12px" }}>
          <span style={{
            fontSize: "10px", fontFamily: "monospace",
            padding: "2px 8px", borderRadius: "2px",
            background: "rgba(34,197,94,0.15)", color: EDGE_COLORS.incoming,
            border: `1px solid ${EDGE_COLORS.incoming}`
          }}>← incoming</span>
          <span style={{
            fontSize: "10px", fontFamily: "monospace",
            padding: "2px 8px", borderRadius: "2px",
            background: "rgba(255,255,255,0.15)", color: EDGE_COLORS.outgoing,
            border: `1px solid ${EDGE_COLORS.outgoing}`
          }}>→ outgoing</span>
        </div>
      ) : direction ? (
        <span className={`ml-auto text-xs font-mono px-2 py-0.5 rounded border border-slate-600 text-slate-400`}>
          {direction === "forward" ? "→ forward" : "← backward"}
        </span>
      ) : null}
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

// NEW: PathHighlighting — small, non-blocking status readout for the active
// path selection (which endpoint(s) are set, whether a route was found, and
// its summed value) plus a one-click clear. Rendered in both the normal and
// expanded views, same as Toolbar/Minimap.
function PathStatusBadge({ sourceId, targetId, result, onClear }) {
  if (!sourceId && !targetId) return null;

  const short = (id) => (id ? `${id.slice(0, 6)}…${id.slice(-4)}` : "?");
  let text, borderColor;
  if (!sourceId || !targetId) {
    text = `PATH: ${short(sourceId || targetId)} — pick ${sourceId ? "a target" : "a source"}`;
    borderColor = "var(--border-normal, #2A3142)";
  } else if (result?.found) {
    const hops = Math.max(0, result.pathNodeIds.size - 1);
    const value = result.totalValue > 0
      ? (result.valueMode === "usd"
          ? ` · $${result.totalValue.toLocaleString(undefined, { maximumFractionDigits: 0 })}`
          : ` · ${result.totalValue.toFixed(4)} ETH`)
      : "";
    text = `ROUTE FOUND: ${hops} hop${hops === 1 ? "" : "s"}${value}`;
    borderColor = "#22C55E";
  } else {
    text = `NO ROUTE: ${short(sourceId)} → ${short(targetId)}`;
    borderColor = "#EF4444";
  }

  return (
    <div style={{
      position: "absolute", top: 12, right: 12, zIndex: 40,
      display: "flex", alignItems: "center", gap: 8,
      background: "rgba(19,22,32,0.9)", backdropFilter: "blur(4px)",
      border: `1px solid ${borderColor}`, borderRadius: 4,
      padding: "5px 9px", fontFamily: "var(--font-mono)", fontSize: "0.55rem",
      letterSpacing: "0.04em", color: "#E2E8F0", whiteSpace: "nowrap",
    }}>
      <span>{text}</span>
      <button
        onClick={onClear}
        title="Clear path"
        style={{
          background: "none", border: "none", color: "#94A3B8", cursor: "pointer",
          fontSize: "0.62rem", padding: 0, lineHeight: 1,
        }}
      >
        ✕
      </button>
    </div>
  );
}

// NEW: Prompt16 — moved to module level so React treats it as a stable component
// type. When defined inside TraceGraph it was re-created on every render, causing
// unmount/remount and resetting the local `text` state.
function CustomLabel({ id, label, setLabels, zoomScale = 1 }) {
  const [text, setText] = useState(label.text || "");
  const [prevText, setPrevText] = useState(label.text || "");
  const inputRef = useRef(null);

  useEffect(() => {
    setText(label.text || "");
    setPrevText(label.text || "");
  }, [label.text]);

  const focusedRef = useRef(false);

  useEffect(() => {
    if (label.isEditing) {
      if (!focusedRef.current) {
        focusedRef.current = true;
        setTimeout(() => {
          inputRef.current?.focus();
          inputRef.current?.select();
        }, 50);
      }
    } else {
      focusedRef.current = false;
    }
  }, [label.isEditing]);

  const save = () => {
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
    e.stopPropagation();
    setLabels(prev => {
      const newLabels = { ...prev };
      delete newLabels[id];
      return newLabels;
    });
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

  return (
    <Rnd
      default={{ x: label.x, y: label.y }}
      bounds={false}
      onDragStop={handleDragStop}
      disableDragging={label.isEditing}
      enableResizing={false}
      scale={zoomScale}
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
            <input
              ref={inputRef}
              value={text}
              onChange={(e) => setText(e.target.value)}
              onKeyDown={handleKeyDown}
              onMouseDown={(e) => e.stopPropagation()}
              onClick={(e) => e.stopPropagation()}
              onPointerDown={(e) => e.stopPropagation()}
              placeholder="Type note — Enter to save"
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
            />
          </div>
        ) : (
          <span
            onMouseDown={(e) => {
              e.preventDefault();
              e.stopPropagation();
              setPrevText(text);
              setLabels(prev => ({
                ...prev,
                [id]: { ...prev[id], isEditing: true }
              }));
            }}
            style={{
              color: "#E2E8F0",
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
        {!label.isEditing && (
          <button
            onMouseDown={(e) => {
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
}

export default function TraceGraph({
  edges, nodes = [], seedAddress, onNodeClick, onTrace, direction = "forward", labels, setLabels,
  onInvestigate, imagesRestore = null, onImagesChange, chain, depth,
  // NEW: VisibilityWorkspace — manual hide/prune workspace (Task 2 state lives in TraceTab)
  hiddenNodes = new Set(), hiddenEdges = new Set(),
  onToggleNodeHidden, onPruneBranch, onToggleEdgeHidden, onRestoreHidden,
  // NEW: VisibilityWorkspace — external hover ring, driven by the node list row hover (Task 5)
  hoverHighlightAddr = null,
}) {
  // Safety aliases — guard against callers that don't pass these props yet
  const _labels    = labels    ?? {};
  const _setLabels = setLabels ?? (() => {});
  const svgRef = useRef(null);
  const svgExpandRef = useRef(null);
  const containerRef = useRef(null);
  const containerExpandRef = useRef(null);
  const [expanded, setExpanded] = useState(false);
  const labelIdRef = useRef(0);
  // D3 zoom transform — synced to HTML overlay so notes move with the graph
  const [zoomK, setZoomK]   = useState(1);
  const [zoomXY, setZoomXY] = useState({ x: 0, y: 0 });
  const overlayRef = useRef(null); // direct DOM ref for transform (no re-render on tick)
  // NEW: Phase C — live handle to the most-recently-built graph (zoom behaviour,
  // sim, node array, dims, rScale, seed) so the floating tool palette can drive
  // fit / recenter / search without rebuilding the graph.
  const graphApiRef = useRef(null);
  // NEW: NodeInvestigationPanel — viewport controls extracted into a hook to
  // keep TraceGraph.jsx lean (fit/recenter/zoom/minimap/search).
  const { fitToView, recenterOnSeed, zoomBy, handleMinimapViewportChange, searchNode }
    = useGraphNavigation(graphApiRef);
  // bumped after each build + on settle so the minimap re-reads node positions
  const [graphNonce, setGraphNonce] = useState(0);
  const renderPinsRef = useRef(null);       // re-render lock glyphs without a rebuild
  const persistPositionsRef = useRef(null); // persist positions/pins from outside buildGraph

  // NEW: Phase D — inline node expander hover state ({id,x,y,r} in graph-space)
  const [hovNode, setHovNode] = useState(null);
  const expHideTimer = useRef(null);
  const showExpander = (info) => { clearTimeout(expHideTimer.current); setHovNode(info); };
  const scheduleHideExpander = () => {
    clearTimeout(expHideTimer.current);
    expHideTimer.current = setTimeout(() => setHovNode(null), 220);
  };

  // Phase C — Add Image: server-side evidence images (durable + shared).
  // imagesRestore lets a reopened case snapshot supply its own image map so
  // snapshots stay point-in-time (see useEvidenceImages).
  const { images, setImages, imageInputRef, onAddImageClick, onImageFile } = useEvidenceImages(seedAddress, imagesRestore);

  // Surface the live image map to the parent so a saved snapshot can capture it.
  useEffect(() => { onImagesChange?.(images); }, [images]); // eslint-disable-line react-hooks/exhaustive-deps

  // Phase C — Undo/Redo for canvas annotations (labels, images, pins)
  const { undo, redo, canUndo, canRedo, recordPinChange } = useAnnotationHistory({
    labels: _labels, setLabels: _setLabels, images, setImages,
    graphApiRef, renderPinsRef, persistPositionsRef,
  });

  // ── Context menu + category filters + analyst marks ──────────────
  const [contextMenu, setContextMenu] = useState({ visible: false, x: 0, y: 0, nodeId: null, nodeLabel: null });
  const [copiedMenu, setCopiedMenu] = useState(false);
  // NEW: VisibilityWorkspace — tiny context menu for edges (hide transaction)
  const [edgeMenu, setEdgeMenu] = useState({ visible: false, x: 0, y: 0, visKeys: [] });
  useEffect(() => {
    if (!edgeMenu.visible) return;
    const close = () => setEdgeMenu((m) => ({ ...m, visible: false }));
    window.addEventListener("click", close);
    return () => window.removeEventListener("click", close);
  }, [edgeMenu.visible]);
  // Watch state — tracks whether the right-clicked node is currently watched
  const [menuWatched, setMenuWatched]   = useState(false);
  const [menuWatchLoad, setMenuWatchLoad] = useState(false);

  // Label modal state for DB labelling from context menu
  const [labelModalAddr, setLabelModalAddr] = useState(null);
  const [edgePanelData, setEdgePanelData] = useState(null); // NEW: clicked-edge {from,to} or null
  const [nodePanelAddress, setNodePanelAddress] = useState(null); // NEW: NodeInvestigationPanel — inspected address or null
  // NEW: Phase 5 — investigative highlight modes (dim non-matching nodes/edges)
  const [highlightMode,  setHighlightMode]  = useState(null);
  const [watchlistAddrs, setWatchlistAddrs] = useState(new Set());
  const highlightApplierRef = useRef(null);
  // NEW: Phase 7 — investigation timeline (temporal graph scrubbing)
  const [timelineActive, setTimelineActive] = useState(false);
  const timelineApplierRef = useRef(null);
  // NEW: TimelineReplay — the scrubber's current virtual ms, mirrored into
  // React state so the HTML annotation overlay (labels/images) can follow the
  // replay. null = timeline inactive → annotations fully visible.
  const [tlClock, setTlClock] = useState(null);
  // NEW: PathHighlighting — shortest directed route between two chosen nodes.
  const [pathSourceId, setPathSourceId] = useState(null);
  const [pathTargetId, setPathTargetId] = useState(null);
  const pathApplierRef = useRef(null);
  // NEW: VisibilityWorkspace — node-list hover ring applier (re-run after rebuilds)
  const hoverApplierRef = useRef(null);
  // Category filter toggles persist across sessions (analyst preference)
  const [hiddenCategories, setHiddenCategories] = useState(() => {
    try { return new Set(JSON.parse(localStorage.getItem("trace_hidden_categories") || "[]")); }
    catch { return new Set(); }
  });
  const hiddenCatsRef = useRef(hiddenCategories);
  const selRef = useRef(null); // D3 selections of the most recently built graph

  // NEW: VisibilityWorkspace — mirror props into refs for use inside D3 handlers
  const hiddenNodesRef = useRef(hiddenNodes);
  const hiddenEdgesRef = useRef(hiddenEdges);
  useEffect(() => {
    hiddenNodesRef.current = hiddenNodes;
    hiddenEdgesRef.current = hiddenEdges;
    applyVisibility();
  }, [hiddenNodes, hiddenEdges]); // eslint-disable-line react-hooks/exhaustive-deps

  // NEW: EntityClustering — group nodes sharing an entity label (fallback:
  // node_type) into collapsible super-nodes. Purely a frontend view over
  // `edges`/`nodes`; no L2 DB dependency (works under L2_AVAILABLE=false).
  const clusters = useMemo(() => computeClusters(nodes, seedAddress), [nodes, seedAddress]);
  const clustersKey = `trace_collapsed_clusters_${(seedAddress || "").toLowerCase()}`;
  const clustersStateKey = `collapsed_clusters_${(seedAddress || "").toLowerCase()}`; // NEW: ServerSideState — server key, per seed
  const [collapsedKeys, setCollapsedKeys] = useState(() => {
    try { return new Set(JSON.parse(localStorage.getItem(clustersKey) || "[]")); }
    catch { return new Set(); }
  });
  // Guards the write-through effect below so values we just received FROM
  // the server (or from local hydration on a seed switch) aren't pushed
  // straight back to the server as a redundant PUT.
  const skipNextClusterPushRef = useRef(true);
  // Re-load persisted collapse state whenever the seed (i.e. the trace) changes.
  useEffect(() => {
    try { setCollapsedKeys(new Set(JSON.parse(localStorage.getItem(clustersKey) || "[]"))); }
    catch { setCollapsedKeys(new Set()); }
    skipNextClusterPushRef.current = true;
    // NEW: ServerSideState — reconcile against the server's copy for this
    // seed; server wins when present so a cleared/new browser still sees
    // whichever clusters were collapsed last.
    let cancelled = false;
    fetchServerState(clustersStateKey).then((serverKeys) => {
      if (cancelled || !Array.isArray(serverKeys)) return;
      skipNextClusterPushRef.current = true;
      setCollapsedKeys(new Set(serverKeys));
    });
    return () => { cancelled = true; };
  }, [clustersKey]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    try { localStorage.setItem(clustersKey, JSON.stringify([...collapsedKeys])); } catch {}
    if (skipNextClusterPushRef.current) { skipNextClusterPushRef.current = false; return; }
    pushServerState(clustersStateKey, [...collapsedKeys]);
  }, [collapsedKeys, clustersKey]);

  const nodeToClusterKey = useMemo(() => {
    const m = new Map();
    clusters.forEach((c, key) => c.members.forEach((id) => m.set(id, key)));
    return m;
  }, [clusters]);

  // The effective (possibly collapsed) graph fed into buildGraph and every
  // other consumer of `edges`/`nodes` in this component (highlight mode,
  // timeline, minimap, PNG export all read off the live D3 selections that
  // buildGraph produces from THIS pair, so they stay in sync automatically).
  const { edges: cEdges, nodes: cNodes, superMeta } = useMemo(
    () => buildCollapsedGraph(edges, nodes, clusters, collapsedKeys),
    [edges, nodes, clusters, collapsedKeys]
  );

  function toggleCluster(key, collapse) {
    setCollapsedKeys((prev) => {
      const next = new Set(prev);
      if (collapse) next.add(key); else next.delete(key);
      return next;
    });
  }

  // NEW: PathHighlighting — computed over the effective (possibly collapsed)
  // graph so node ids match what's actually rendered via selRef. SEAM: this
  // does not reach inside a collapsed entity cluster — a path through one of
  // a cluster's real member wallets is represented (if at all) via the
  // synthetic super-node here. Expand the cluster first for full-resolution
  // path-finding through it (see pathHighlight.js header for the full note).
  const pathResult = useMemo(
    () => (pathSourceId && pathTargetId) ? pathHighlight(cNodes, cEdges, pathSourceId, pathTargetId) : null,
    [pathSourceId, pathTargetId, cNodes, cEdges]
  );

  const collapseAllActive = clusters.size > 0 && [...clusters.keys()].every((k) => collapsedKeys.has(k));
  function toggleCollapseAll() {
    setCollapsedKeys(collapseAllActive ? new Set() : new Set(clusters.keys()));
  }

  const marksKey = `trace_marks_${(seedAddress || "").toLowerCase()}`;

  function loadMarks() {
    try { return JSON.parse(localStorage.getItem(marksKey) || "{}"); }
    catch { return {}; }
  }

  // Recolor a node live and persist the analyst's verdict
  function markNode(addr, mark) {
    const marks = loadMarks();
    if (mark) marks[addr] = mark; else delete marks[addr];
    localStorage.setItem(marksKey, JSON.stringify(marks));
    const s = selRef.current;
    if (s) {
      s.node
        .filter((d) => d.id === addr)
        .attr("fill", mark ? MARK_COLORS[mark] : nodeColor(addr, seedAddress, s.nodeTypeMap.get(addr) || "unknown"));
    }
  }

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
    // linkHit/edgeLabel bind pair REPRESENTATIVES: keep them while ANY strand
    // of the pair is visible, else a partially-hidden pair loses its hover
    // label and its click/right-click target.
    const repDisplay = (d) => {
      if (isHiddenDatum(d.source) || isHiddenDatum(d.target)) return "none";
      const keys = s.pairVisKeys?.get(d._pairKey);
      if (keys?.length) return keys.some((k) => resolved.visibleEdgeKeys.has(k)) ? null : "none";
      return linkDisplay(d);
    };
    s.linkHit?.attr("display", repDisplay);
    s.edgeLabel?.attr("display", repDisplay);
    s.dot?.attr("display", linkDisplay);        // flow dots must stop animating on hidden edges
  }
  const applyCategoryFilters = applyVisibility; // category toggles route through the same writer

  function toggleCategory(cat) {
    setHiddenCategories((prev) => {
      const next = new Set(prev);
      if (next.has(cat)) next.delete(cat); else next.add(cat);
      hiddenCatsRef.current = next;
      try { localStorage.setItem("trace_hidden_categories", JSON.stringify([...next])); } catch {}
      applyVisibility();
      return next;
    });
  }

  function closeMenu() {
    setContextMenu((m) => (m.visible ? { ...m, visible: false } : m));
    setCopiedMenu(false);
  }

  // Toggle watchlist membership for the right-clicked node
  async function toggleWatchMenu() {
    const addr  = contextMenu.nodeId;
    const label = contextMenu.nodeLabel || addr?.slice(0, 10) + "…";
    if (!addr) return;
    setMenuWatchLoad(true);
    try {
      if (menuWatched) {
        await fetch(`/api/watchlist/${addr}`, { method: "DELETE" });
        setMenuWatched(false);
      } else {
        await fetch("/api/watchlist/add", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            address:  addr,
            label,
            notes:    `Flagged from graph — seed ${(seedAddress || "").slice(0, 10)}`,
            added_by: "graph",
          }),
        });
        setMenuWatched(true);
      }
    } catch {}
    setMenuWatchLoad(false);
    closeMenu();
  }

  // Open the inline label prompt for DB labelling
  // Uses the same pattern as LabelModal in other tabs
  function openLabelModal() {
    setLabelModalAddr(contextMenu.nodeId);
    closeMenu();
  }

  // Close menu on click-elsewhere / Escape
  useEffect(() => {
    if (!contextMenu.visible) return;
    const onClick = () => closeMenu();
    const onKey = (e) => { if (e.key === "Escape") closeMenu(); };
    document.addEventListener("click", onClick);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("click", onClick);
      document.removeEventListener("keydown", onKey);
    };
  }, [contextMenu.visible]);

  // Add an annotation label (existing react-rnd feature) at the menu position
  function addLabelAtMenu() {
    const container = (expanded ? containerExpandRef : containerRef).current;
    const rect = container?.getBoundingClientRect();
    // Screen coords of the right-click position relative to container
    const screenX = rect ? Math.max(0, contextMenu.x - rect.left) : 100;
    const screenY = rect ? Math.max(0, contextMenu.y - rect.top)  : 100;
    // Convert from screen space to graph space (inverse of D3 transform)
    const k = zoomK || 1;
    const x = (screenX - zoomXY.x) / k;
    const y = (screenY - zoomXY.y) / k;
    const newId = `label_${labelIdRef.current++}`;
    _setLabels((prev) => ({ ...prev, [newId]: { x, y, text: "", isEditing: true, createdAt: Date.now() } }));
  }

  // NEW: bezierPath — quadratic bezier SVG path between two nodes.
  // Clips endpoints to node boundaries so the arrowhead lands exactly
  // at the node edge. curveOffset fans out multi-tx edges between same pair.
  function bezierPath(source, target, rScale, curveOffset = 0) {
    const rSrc = rScale(source.totalEth) + 2;
    const rTgt = rScale(target.totalEth) + 2;
    const dx = target.x - source.x;
    const dy = target.y - source.y;
    const len = Math.sqrt(dx * dx + dy * dy) || 1;
    const x1 = source.x + (dx / len) * rSrc;
    const y1 = source.y + (dy / len) * rSrc;
    const x2 = target.x - (dx / len) * rTgt;
    const y2 = target.y - (dy / len) * rTgt;
    const midX = (x1 + x2) / 2, midY = (y1 + y2) / 2;
    const elen = Math.sqrt((x2 - x1) ** 2 + (y2 - y1) ** 2) || 1;
    // curveOffset is the perpendicular control-point offset (set by the fan loop:
    // symmetric about the chord). Canonical (sign-normalised) perpendicular so
    // every strand of a node pair fans on the SAME axis regardless of arrow
    // direction — incoming and outgoing interleave into one fan, no overlap.
    let ux = -(y2 - y1) / elen, uy = (x2 - x1) / elen;
    if (ux < 0 || (ux === 0 && uy < 0)) { ux = -ux; uy = -uy; }
    const nx = ux * curveOffset, ny = uy * curveOffset;
    return `M ${x1} ${y1} Q ${midX + nx} ${midY + ny} ${x2} ${y2}`;
  }

  // NEW: bezierMidpoint — midpoint of the quadratic bezier at t=0.5.
  // Used to position edge labels at the visual centre of the curve.
  function bezierMidpoint(source, target, rScale, curveOffset = 0) {
    const rSrc = rScale(source.totalEth) + 2;
    const rTgt = rScale(target.totalEth) + 2;
    const dx = target.x - source.x;
    const dy = target.y - source.y;
    const len = Math.sqrt(dx * dx + dy * dy) || 1;
    const x1 = source.x + (dx / len) * rSrc;
    const y1 = source.y + (dy / len) * rSrc;
    const x2 = target.x - (dx / len) * rTgt;
    const y2 = target.y - (dy / len) * rTgt;
    const midX = (x1 + x2) / 2, midY = (y1 + y2) / 2;
    const elen = Math.sqrt((x2 - x1) ** 2 + (y2 - y1) ** 2) || 1;
    let ux = -(y2 - y1) / elen, uy = (x2 - x1) / elen;
    if (ux < 0 || (ux === 0 && uy < 0)) { ux = -ux; uy = -uy; }
    const nx = ux * curveOffset, ny = uy * curveOffset;
    const cpX = midX + nx;
    const cpY = midY + ny;
    return {
      x: 0.25 * x1 + 0.5 * cpX + 0.25 * x2,
      y: 0.25 * y1 + 0.5 * cpY + 0.25 * y2,
    };
  }

  // NEW: edge labels run ALONG the edge (rotated to the line's angle, kept
  // upright) — like Breadcrumbs — instead of flat horizontal text at the midpoint.
  function edgeLabelTransform(source, target, rScale, curveOffset = 0) {
    const mid = bezierMidpoint(source, target, rScale, curveOffset || 0);
    let ang = Math.atan2(target.y - source.y, target.x - source.x) * 180 / Math.PI;
    if (ang > 90) ang -= 180;        // keep text upright, never upside-down
    else if (ang < -90) ang += 180;
    return `translate(${mid.x}, ${mid.y}) rotate(${ang})`;
  }

  function buildGraph(svgEl, width, height) {
    // NEW: EntityClustering — cEdges/cNodes are `edges`/`nodes` after
    // collapsing any currently-collapsed clusters into super-nodes; when
    // nothing is collapsed they are referentially the same arrays.
    if (!svgEl || !cEdges || cEdges.length === 0) return () => {};
    svgEl.__graphId = (svgEl.__graphId || 0) + 1;

    console.log("[TraceGraph] buildGraph called with", { width, height, edgesCount: cEdges.length, nodesCount: cNodes.length, seedAddress });

    // FIX 3: Normalize seed address to lowercase for consistent comparison
    // Addresses may be checksummed or mixed-case from different sources
    const seed = (seedAddress || "").toLowerCase();
    console.log(`[TraceGraph] Seed address normalized to: ${seed}`);

    // Fix 2: build address → node_type lookup from backend-supplied nodes array
    const nodeTypeMap = new Map(cNodes.map((n) => [n.id, n.node_type]));
    // Build address → label lookup for wallet identification
    const labelMap = new Map(cNodes.map((n) => [n.id, n.label || ""]));

    // Build direction map: which side of the seed each node belongs to.
    // forward = outgoing (RIGHT), backward = incoming (LEFT)
    // Nodes appearing in both directions get "both" (stay near center).
    const nodeDirMap = new Map();
    for (const e of cEdges) {
      const dir = e.traceDir || "forward";
      const src = e.from?.toLowerCase();
      const tgt = e.to?.toLowerCase();
      if (src && src !== seed) {
        const existing = nodeDirMap.get(src);
        nodeDirMap.set(src, existing && existing !== dir ? "both" : dir);
      }
      if (tgt && tgt !== seed) {
        const existing = nodeDirMap.get(tgt);
        nodeDirMap.set(tgt, existing && existing !== dir ? "both" : dir);
      }
    }

    const nodeMap = new Map();
    const links = [];

    for (const e of cEdges) {
      // Backend now properly filters edges by direction, so only forward-relevant
      // edges (outflows) are included for forward traces, and backward-relevant
      // edges (inflows) for backward traces.
      const w = parseFloat(e.weight) || 0;
      // NEW: Feature3(USD trace) — usd_value arrives as a CSV string; "" / undefined -> null
      const usd = e.usd_value !== undefined && e.usd_value !== null && e.usd_value !== ""
        ? parseFloat(e.usd_value) : null;
      if (!nodeMap.has(e.from)) nodeMap.set(e.from, { id: e.from, totalEth: 0 });
      if (!nodeMap.has(e.to))   nodeMap.set(e.to,   { id: e.to,   totalEth: 0 });
      nodeMap.get(e.from).totalEth += w;
      nodeMap.get(e.to).totalEth  += w;
      links.push({ source: e.from, target: e.to, weight: w,
                   tx_hash: e.tx_hash || "", block_time: e.block_time || "",
                   traceDir: e.traceDir || "forward",
                   token: e.token || "ETH", usd_value: usd,
                   // NEW: EntityClustering — surface aggregation info so hover
                   // tooltips can show it was rolled up from multiple wallets.
                   _aggregated: !!e._aggregated, tx_count: e.tx_count,  // NEW: Feature3(USD trace)
                   _visKey: e._visKey || "" });   // NEW: VisibilityWorkspace — "" on cluster-aggregated edges (not individually hideable from the graph)
    }

    // Fan ALL edges between the same node pair (regardless of direction) into
    // ONE symmetric fan. Keyed by the UNORDERED pair so incoming + outgoing
    // strands interleave into distinct slots (not two overlapping fans). Spacing
    // is FIXED (no cap) — the original spacious style: every strand a set distance
    // apart, so high-tx pairs fan out wide rather than bunching tight. curveOffset
    // is the perpendicular control-point offset; strands straddle the chord
    // symmetrically (1→a bow, 2→one up/one down, 3→up/middle/down, …).
    const STRAND_GAP = 44;   // px — fixed perpendicular spacing between strands
    const SINGLE_BOW = 25;   // px — a lone edge gets a gentle curve (not dead-straight)
    const upairKey = (l) => (l.source < l.target ? `${l.source}|${l.target}` : `${l.target}|${l.source}`);
    const pairCount = new Map();
    links.forEach(link => {
      const key = upairKey(link);
      pairCount.set(key, (pairCount.get(key) || 0) + 1);
    });
    const pairIndex = new Map();
    links.forEach(link => {
      const key = upairKey(link);
      const N   = pairCount.get(key);
      const idx = pairIndex.get(key) || 0;
      pairIndex.set(key, idx + 1);
      link.pairCount = N;
      link.curveOffset = N === 1 ? SINGLE_BOW : (idx - (N - 1) / 2) * STRAND_GAP;
    });

    const graphNodes = Array.from(nodeMap.values());
    // NEW: EntityClustering — tag collapsed super-nodes so click/dblclick/menu
    // handlers can special-case them (they aren't real on-chain addresses).
    graphNodes.forEach((n) => {
      const meta = superMeta.get(n.id);
      if (meta) { n._cluster = true; n._clusterKey = meta._clusterKey; n._memberCount = meta._memberCount; }
    });
    const maxEth = Math.max(...graphNodes.map((n) => n.totalEth), 1);
    const rScale = d3.scaleSqrt().domain([0, maxEth]).range([6, 28]);

    // NEW: Phase A.3 — persist every node's ABSOLUTE position into the shared
    // 'blockchain_last_trace' slot. Absolute (not seed-relative rdx/rdy) so the
    // sim can re-seed pre-settled on reload → no opening jump. Merges into the
    // existing entry written by TraceTab (which already stores x/y).
    const persistPositions = () => {
      try {
        const prev = JSON.parse(localStorage.getItem('blockchain_last_trace') || 'null');
        if (!prev) return;
        const byId = new Map((prev.nodes || []).map((n) => [n.id, n]));
        graphNodes.forEach((n) => {
          if (!Number.isFinite(n.x) || !Number.isFinite(n.y)) return;
          const e = byId.get(n.id) || { id: n.id };
          e.x = n.x; e.y = n.y;
          e.pinned = !!n._pinned; // NEW: Phase C — persist lock state
          delete e.rdx; delete e.rdy; // drop legacy seed-relative fields
          byId.set(n.id, e);
        });
        prev.nodes = [...byId.values()];
        localStorage.setItem('blockchain_last_trace', JSON.stringify(prev));
        // NEW: ServerSideState — debounced write-through; ticks/drags fire this
        // often, pushServerState coalesces them into one PUT per settle.
        pushServerState('last_trace', prev);
      } catch { /* silent */ }
    };

    // Restore node positions from seed-relative offsets.
    // Seed centre in THIS canvas = width/2, height/2 (it gets pinned below).
    // All other nodes offset from that centre — works in any canvas size.
    const savedTrace = localStorage.getItem('blockchain_last_trace');
    if (savedTrace) {
      try {
        const state = JSON.parse(savedTrace);
        if (state.nodes) {
          const centreX = width  / 2;
          const centreY = height / 2;
          state.nodes.forEach(savedNode => {
            const node = graphNodes.find(n => n.id === savedNode.id);
            if (!node) return;
            if (savedNode.x !== undefined && savedNode.y !== undefined) {
              // NEW: Phase A.3 — absolute coords (current format)
              node.x = savedNode.x;
              node.y = savedNode.y;
            } else if (savedNode.rdx !== undefined && savedNode.rdy !== undefined) {
              // Legacy format: seed-relative offsets
              node.x = centreX + savedNode.rdx;
              node.y = centreY + savedNode.rdy;
            } else {
              return;
            }
            // NEW: Phase A.2 — freeze existing nodes at their saved spot so an
            // expansion can't shove them around, and mark _saved so forceRadial
            // (forceLayout.js) never pulls a hand-placed node toward the rings.
            node.fx = node.x;
            node.fy = node.y;
            node._saved = true;
            node._pinned = !!savedNode.pinned; // NEW: Phase C — restore lock state
          });
        }
      } catch (e) { /* silent */ }
    }

    // FIX 3: Pin seed node to exact center before simulation starts —
    // but ONLY for the initial layout. If the analyst dragged the seed,
    // its position was restored from localStorage above (fx/fy set) and
    // must be honored; re-pinning to center on every rebuild made the
    // seed snap back and impossible to reposition.
    const seedNode = graphNodes.find((n) => n.id.toLowerCase() === seed);
    if (seedNode) {
      if (seedNode.fx == null || seedNode.fy == null) {
        seedNode.fx = width / 2;
        seedNode.fy = height / 2;
        console.log(`[TraceGraph] Seed node pinned to center (${width / 2}, ${height / 2}):`, seedNode.id);
      } else {
        console.log(`[TraceGraph] Seed node restored at saved position (${seedNode.fx.toFixed(1)}, ${seedNode.fy.toFixed(1)}):`, seedNode.id);
      }
    } else {
      console.warn(`[TraceGraph] WARNING: Seed node NOT found for ${seed}. Available nodes:`, graphNodes.map(n => n.id.toLowerCase()).slice(0, 5));
    }

    // NEW: Phase A.2 — pre-seed freshly-added nodes (no saved/seed position) at
    // a positioned neighbour (their "parent") so an expansion grows OUT of the
    // parent instead of every new node flying in from the origin. New nodes are
    // left unfrozen (no fx/fy) so only they settle while existing nodes hold.
    {
      // Placed = has a finite position on BOTH axes (x or fx, y or fy). The seed
      // carries fx/fy before D3 ticks; saved nodes carry x/y; new nodes neither.
      const isPlaced = (n) =>
        Number.isFinite(Number.isFinite(n.x) ? n.x : n.fx) &&
        Number.isFinite(Number.isFinite(n.y) ? n.y : n.fy);
      const adj = new Map(graphNodes.map((n) => [n.id, []]));
      links.forEach((l) => {
        const s = typeof l.source === "object" ? l.source.id : l.source;
        const t = typeof l.target === "object" ? l.target.id : l.target;
        adj.get(s)?.push(t);
        adj.get(t)?.push(s);
      });
      graphNodes.forEach((n) => {
        if (isPlaced(n)) return; // saved node or seed already has a position
        const parent = (adj.get(n.id) || [])
          .map((id) => graphNodes.find((g) => g.id === id))
          .find((p) => p && isPlaced(p));
        const px = parent ? (Number.isFinite(parent.x) ? parent.x : parent.fx) : width / 2;
        const py = parent ? (Number.isFinite(parent.y) ? parent.y : parent.fy) : height / 2;
        n.x = px + (Math.random() - 0.5) * 40;
        n.y = py + (Math.random() - 0.5) * 40;
      });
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

    ensureArrowMarkers(svg, svgEl.__graphId);

    const g = svg.append("g");

    const zoom = d3.zoom()
        .scaleExtent([0.2, 5])
        .on("zoom", (event) => {
          // Update SVG graph (D3 direct DOM — no React re-render)
          g.attr("transform", event.transform);
          // Sync HTML overlay via direct DOM ref (also no re-render on tick)
          const { k, x, y } = event.transform;
          if (overlayRef.current) {
            overlayRef.current.style.transform =
              `translate(${x}px, ${y}px) scale(${k})`;
          }
        })
        .on("end", (event) => {
          // Update React state on zoom end (once per gesture) so Rnd's
          // scale prop and new-note positioning stay accurate
          const { k, x, y } = event.transform;
          setZoomK(k);
          setZoomXY({ x, y });
        });
    svg.call(zoom);

    // Right-click on empty canvas: suppress browser menu, close ours.
    // Node-level contextmenu handlers stopPropagation, so this only
    // fires off-node.
    svg.on("contextmenu", (event) => {
      event.preventDefault();
      closeMenu();
      setEdgePanelData(null);  // NEW: EdgeInvestigationPanel
    });

    svg.on("click.closepanel", (event) => {  // NEW: empty-canvas click dismisses the panel
      if (event.target === svgEl) {
        setEdgePanelData(null);
        setNodePanelAddress(null);  // NEW: NodeInvestigationPanel — also dismiss node panel
      }
    });

    // Analyst verdict marks (suspicious/verified) persisted per seed
    const marks = loadMarks();

    // Force-directed layout: hop-radial rings with collision avoidance.
    // buildSimulation handles link distance, charge, collision, x/y centering,
    // and radial pull (exempts saved/pinned nodes so positions are preserved).
    const sim = buildSimulation({ nodes: graphNodes, links, width, height, seedId: seed, rScale });

    // NEW: Phase A.2/A.3 — deterministic release-and-persist when the layout
    // settles (fires once alpha < alphaMin; replaces the old fixed-timeout idea).
    // Newly-settled nodes get pinned where they landed and marked _saved, so the
    // next expansion treats them as fixed; every position is persisted as
    // absolute x/y so a reload re-seeds the sim pre-settled (no opening jump).
    sim.on("end", () => {
      graphNodes.forEach((n) => {
        if (n.fx == null && Number.isFinite(n.x)) n.fx = n.x;
        if (n.fy == null && Number.isFinite(n.y)) n.fy = n.y;
        n._saved = true;
      });
      persistPositions();
      setGraphNonce((v) => v + 1); // refresh minimap with settled positions
    });

    // NEW: Phase C — publish a live handle to this freshly-built graph so the
    // floating tool palette can drive zoom/fit/recenter/search.
    graphApiRef.current = { svg, zoom, sim, nodes: graphNodes, width, height, rScale, seed };
    setGraphNonce((v) => v + 1); // initial minimap paint once the graph exists

    const link = g.append("g").selectAll("path").data(links).join("path")
      .attr("fill",         "none")
      .attr("stroke",       (d) => edgeStroke(d, direction))
      .attr("marker-end",   (d) => markerUrlFor(d, direction, svgEl.__graphId))
      .attr("stroke-width", 1)  // uniform hairline — amount lives on the label, not the line
      .attr("stroke-opacity", (d) => ((d.pairCount || 1) > 1 ? 0.7 : 1.0));

    link.attr("id", (d, i) => `ep-${svgEl.__graphId}-${i}`);

    // ENHANCEMENT 2: hover tooltip — use per-link tx_hash stored on datum
    // (edges.find() would match the wrong row when multiple txs share the same pair)
    link.append("title").text((d) => {
      const tx = d.tx_hash ? `\n${d.tx_hash}` : "";
      // NEW: Feature3(USD trace) — show $ alongside the native amount when known
      const amount = d.usd_value != null
        ? `${d.weight} ${d.token || "ETH"} (${formatUsdAmount(d.usd_value)})`
        : `${d.weight} ${d.token || "ETH"}`;
      // NEW: EntityClustering — aggregated edges summarize N underlying tx instead
      const agg = d._aggregated ? `\n(aggregated — ${d.tx_count || 1} tx)` : "";
      return `${amount}${tx}${agg}`;
    });

    // NEW: EdgeInvestigationPanel — one hover-only summary label per unordered pair
    const pairKeyOf = (d) => {
      const src = typeof d.source === "object" ? d.source.id : d.source;
      const tgt = typeof d.target === "object" ? d.target.id : d.target;
      return src < tgt ? `${src}|${tgt}` : `${tgt}|${src}`;
    };
    const pairSummary = new Map();
    const pairRepLinks = [];
    // NEW: VisibilityWorkspace — the hit target is pair-level, so the edge
    // context menu hides ALL transactions of the pair (per-tx precision
    // lives in the edge list). Collect every strand's key per pair.
    const pairVisKeys = new Map();
    links.forEach((l) => {
      const key = pairKeyOf(l);
      if (l._visKey) {
        if (!pairVisKeys.has(key)) pairVisKeys.set(key, []);
        pairVisKeys.get(key).push(l._visKey);
      }
      const existing = pairSummary.get(key);
      const w = parseFloat(l.weight) || 0;
      if (existing) {
        existing.count++;
        existing.totalEth += w;
        // NEW: Feature3(USD trace) — only accumulate USD if every strand so far has it
        existing.totalUsd = (existing.totalUsd != null && l.usd_value != null)
          ? existing.totalUsd + l.usd_value : null;
      } else {
        pairSummary.set(key, { count: 1, totalEth: w, totalUsd: l.usd_value ?? null });  // NEW: Feature3(USD trace)
        pairRepLinks.push({ ...l, _pairKey: key });
      }
    });

    const edgeLabel = g.append("g")
      .attr("class", "edge-summary-labels")
      .selectAll("text")
      .data(pairRepLinks)
      .join("text")
      .attr("text-anchor", "middle")
      .attr("stroke", "#060A14").attr("stroke-width", 3).attr("paint-order", "stroke")
      .attr("fill", "#94A3B8").attr("font-size", 10)
      .attr("font-family", "monospace").attr("font-weight", 500)
      .attr("opacity", 0)               // hover-only
      .style("pointer-events", "none")
      .text((d) => {
        const s = pairSummary.get(d._pairKey) || { count: 1, totalEth: 0, totalUsd: null };
        // NEW: Feature3(USD trace) — prefer $ when every strand in the pair has usd_value
        const amt = s.totalUsd != null
          ? formatUsdAmount(s.totalUsd)
          : formatEdgeAmount(s.totalEth, d.token || "ETH");
        return s.count > 1 ? `${s.count} tx | ${amt}` : amt;
      });

    // EdgeInvestigationPanel — ONE wide transparent hit path per unordered pair
    // (bound to pairRepLinks, not per-strand links). In a dense fan the per-strand
    // hit paths overlapped so the wrong strand fired; one pair-level hit path along
    // the straight midline, widened to span the whole fan, guarantees the click
    // resolves to the correct pair regardless of which strand was visually hit.
    const linkHit = g.append("g")
      .attr("class", "edge-hit-targets")
      .selectAll("path")
      .data(pairRepLinks)
      .join("path")
      .attr("fill", "none")
      .attr("stroke", "transparent")
      // span = fan width ((N-1) strands × gap) + padding so outer strands are covered
      .attr("stroke-width", (d) => {
        const n = (pairSummary.get(d._pairKey) || { count: 1 }).count;
        return (n - 1) * STRAND_GAP + 16;
      })
      .style("cursor", "pointer");

    const showLabel = (d, op, dur) =>
      edgeLabel.filter((rep) => rep._pairKey === d._pairKey)
        .transition().duration(dur).attr("opacity", op);
    linkHit
      .on("mouseenter.label", (event, d) => showLabel(d, 1, 80))
      .on("mouseleave.label", (event, d) => showLabel(d, 0, 200))
      .on("click", (event, d) => {
        event.stopPropagation();
        const [a, b] = d._pairKey.split("|");
        // NEW: EntityClustering — a collapsed super-node isn't a real address;
        // the edge panel queries the backend by from/to address, so skip it
        // for any pair touching one (the hover summary label already shows
        // the aggregated amount/tx-count for this pair).
        if (a.startsWith("cluster:") || b.startsWith("cluster:")) return;
        setEdgePanelData({ from: a, to: b });
        setNodePanelAddress(null);   // close node panel when edge panel opens
      })
      // NEW: VisibilityWorkspace — right-click hides the pair's transactions
      .on("contextmenu", (event, d) => {
        event.preventDefault();
        event.stopPropagation();
        const keys = pairVisKeys.get(d._pairKey) || (d._visKey ? [d._visKey] : []);
        if (keys.length) {
          setEdgeMenu({ visible: true, x: event.clientX, y: event.clientY, visKeys: keys });
        }
      });

    const flowDots = g.append("g")
      .attr("class", "flow-dots")
      .selectAll("g")
      .data(links)
      .join("g")
      .style("pointer-events", "none");

    flowDots.each(function(d, i) {
      // Match the edge theme so dots read the same as their edge (green in / white out)
      const dotColor = isIncomingEdge(d, direction) ? EDGE_COLORS.incoming : EDGE_COLORS.outgoing;
      d3.select(this).append("circle")
        .attr("r", 3)
        .attr("fill", dotColor)
        .attr("opacity", 0.85);

      const mot = d3.select(this).append("animateMotion")
        .attr("dur",         "2.5s")
        .attr("repeatCount", "indefinite")
        .attr("calcMode",    "linear")
        .attr("keyTimes",    "0;1")
        .attr("keyPoints",   "0;1");

      mot.append("mpath")
        .attr("href", `#ep-${svgEl.__graphId}-${i}`);
    });

    let draggedNodeId = null;
    let lastAlpha = null;

    // Helper: update link positions and edge labels for a dragged node
    function updateConnectedEdges(draggedNode) {
      // Visible strands fan per their own curveOffset; the pair-level hit path
      // (EdgeInvestigationPanel) follows the straight midline (offset 0).
      link.each(function(linkData) {
        const src   = linkData.source;
        const tgt   = linkData.target;
        const srcId = typeof src === "object" ? src.id : src;
        const tgtId = typeof tgt === "object" ? tgt.id : tgt;
        if (srcId === draggedNode.id || tgtId === draggedNode.id) {
          const sourceNode = typeof src === "object" ? src : graphNodes.find(n => n.id === srcId);
          const targetNode = typeof tgt === "object" ? tgt : graphNodes.find(n => n.id === tgtId);
          d3.select(this).attr("d", bezierPath(sourceNode, targetNode, rScale, linkData.curveOffset || 0));
        }
      });
      linkHit.each(function(linkData) {
        const src   = linkData.source;
        const tgt   = linkData.target;
        const srcId = typeof src === "object" ? src.id : src;
        const tgtId = typeof tgt === "object" ? tgt.id : tgt;
        if (srcId === draggedNode.id || tgtId === draggedNode.id) {
          const sourceNode = typeof src === "object" ? src : graphNodes.find(n => n.id === srcId);
          const targetNode = typeof tgt === "object" ? tgt : graphNodes.find(n => n.id === tgtId);
          d3.select(this).attr("d", bezierPath(sourceNode, targetNode, rScale, 0));
        }
      });
      edgeLabel.each(function(linkData) {
        const src   = linkData.source;
        const tgt   = linkData.target;
        const srcId = typeof src === "object" ? src.id : src;
        const tgtId = typeof tgt === "object" ? tgt.id : tgt;
        if (srcId === draggedNode.id || tgtId === draggedNode.id) {
          const sourceNode = typeof src === "object" ? src : graphNodes.find(n => n.id === srcId);
          const targetNode = typeof tgt === "object" ? tgt : graphNodes.find(n => n.id === tgtId);
          d3.select(this).attr("transform", edgeLabelTransform(sourceNode, targetNode, rScale, linkData.curveOffset || 0));
        }
      });
    }

    const node = g.append("g").selectAll("circle").data(graphNodes).join("circle")
      .attr("r", (d) => rScale(d.totalEth))
      .attr("fill", (d) =>
        MARK_COLORS[marks[d.id]] ||
        nodeColor(d.id, seedAddress, nodeTypeMap.get(d.id) || "unknown")) // Fix 2 + analyst marks
      .attr("fill-opacity", 0.85)
      // NEW: NodeInvestigationPanel — visual-risk border by full category
      // taxonomy (sanctioned keeps its prominent orange width-3 emphasis)
      .attr("stroke", (d) => riskBorderColor(nodeTypeMap.get(d.id)))
      .attr("stroke-width", (d) => riskBorderWidth(nodeTypeMap.get(d.id)))
      // NEW: EntityClustering — dashed ring cues "this is a collapsed group"
      .attr("stroke-dasharray", (d) => (d._cluster ? "3 2" : null))
      .style("cursor", (d) => (d._cluster ? "zoom-in" : "pointer"))
      // NEW: EntityClustering — a super-node isn't a real address, so a plain
      // click shouldn't route to "investigate"; double-click expands it instead.
      .on("click", (_, d) => { if (d._cluster) return; onNodeClick?.(d.id); })
      .on("dblclick", (event, d) => {
        if (!d._cluster) return;
        event.stopPropagation();
        toggleCluster(d._clusterKey, false);
      })
      // NEW: Phase D — reveal the inline "+" expander on node hover (not
      // applicable to a synthetic super-node — it has no real address to trace)
      .on("mouseenter.exp", (_, d) => { if (!d._cluster) showExpander({ id: d.id, x: d.x, y: d.y, r: rScale(d.totalEth) }); })
      .on("mouseleave.exp", scheduleHideExpander)
      // ENHANCEMENT 1: right-click context menu
      .on("contextmenu", (event, d) => {
        event.preventDefault();
        event.stopPropagation();
        setCopiedMenu(false);
        setMenuWatched(false);
        setMenuWatchLoad(true);
        setContextMenu({
          visible: true,
          x: event.clientX,
          y: event.clientY,
          nodeId: d.id,
          nodeLabel: labelMap.get(d.id) || "",
        });
        // Async watch-status check — update button label once resolved
        fetch(`/api/watchlist/check/${d.id}`)
          .then(r => r.json())
          .then(data => { setMenuWatched(data.watched); })
          .catch(() => {})
          .finally(() => setMenuWatchLoad(false));
      })
      .call(
        d3.drag()
          .on("start", (event, d) => {
            if (d._pinned) return; // pinned node is locked — drag is a no-op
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
            if (d._pinned) return; // locked node ignores drag movement
            // Map the SVG-space pointer into the graph's g-space by inverting the
            // LIVE zoom transform. fx/fy live in g-space; without the invert a
            // panned/zoomed graph (e.g. fullscreen) makes the node jump by the
            // transform offset on the first drag tick.
            const [gx, gy] = d3.zoomTransform(svg.node()).invert(d3.pointer(event.sourceEvent, svg.node()));
            d.fx = gx;
            d.fy = gy;
            // Also update x/y directly so edge rendering picks up the position immediately
            d.x = gx;
            d.y = gy;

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

            // Keep risk decorations attached while dragging
            badge.filter(n => n.id === d.id)
              .attr("x", d.x + rScale(d.totalEth) * 0.85)
              .attr("y", d.y - rScale(d.totalEth) * 0.85 + 4);
            sanctText.filter(n => n.id === d.id)
              .attr("x", d.x)
              .attr("y", d.y + rScale(d.totalEth) + 22);
            entityBadge.filter(n => n.id === d.id)
              .attr("transform", `translate(${d.x + rScale(d.totalEth) * 0.7}, ${d.y - rScale(d.totalEth) * 0.7})`);

            // Log every 10th drag event to avoid spam
            if (!window.__dragCounter) window.__dragCounter = 0;
            if (window.__dragCounter++ % 10 === 0) {
              console.log(`[D3 Drag] DRAG node ${d.id.slice(0,6)}: moved to (${gx.toFixed(1)}, ${gy.toFixed(1)}), fx=${d.fx.toFixed(1)}, fy=${d.fy.toFixed(1)}`);
            }
          })
          // Professional behavior: keep node fixed after dragging (don't snap back)
          .on("end",   (event, d) => {
            if (d._pinned) return; // locked node — nothing to settle or persist
            console.log(`[D3 Drag] END node ${d.id.slice(0,6)}: final pos (${d.fx.toFixed(1)}, ${d.fy.toFixed(1)})`);
            if (!event.active) {
              // Minimal restart just to update edge paths for settled neighbours.
              // alphaTarget stays at 0 so sim cools immediately — nodes don't chase.
              sim.alpha(0.03).alphaTarget(0).restart();
            }
            // NEW: Phase A.3 — the drag already fixed this node via fx/fy above;
            // persist ALL node positions as absolute x/y so the layout restores
            // pixel-exact (replaces the old seed-relative rdx/rdy write).
            persistPositions();
            draggedNodeId = null;
          })
      );

    // ENHANCEMENT 3: full address, entity label, and category in the tooltip
    node.append("title").text((d) => {
      // NEW: EntityClustering — a collapsed super-node has no real address;
      // show the member count and a hint to expand instead.
      if (d._cluster) {
        const cat = (nodeTypeMap.get(d.id) || "unknown").toUpperCase();
        return `${labelMap.get(d.id)}\n${d._memberCount} wallets collapsed — ${cat}\n${d.totalEth.toFixed(4)} ETH flow\nDouble-click to expand`;
      }
      const known = labelMap.get(d.id);
      const cat = (nodeTypeMap.get(d.id) || "unknown").toUpperCase();
      const mark = marks[d.id] ? `\n[${marks[d.id].toUpperCase()}]` : "";
      return `${d.id}\n${known || "(unlabeled)"}\n${cat}${mark}\n${d.totalEth.toFixed(4)} ETH flow`;
    });

    // ENHANCEMENT 5: red exclamation badge on high_risk nodes
    const badge = g.append("g").selectAll("text")
      .data(graphNodes.filter((d) => nodeTypeMap.get(d.id) === "high_risk"))
      .join("text")
      .attr("fill", "#EF4444")
      .attr("font-size", 12)
      .attr("font-weight", 700)
      .attr("font-family", "monospace")
      .attr("text-anchor", "middle")
      .attr("stroke", "#0D0F17")
      .attr("stroke-width", 2)
      .attr("paint-order", "stroke")
      .style("pointer-events", "none")
      .text("!");

    // ENHANCEMENT 5: "SANCTIONED" tag under sanctioned node labels
    const sanctText = g.append("g").selectAll("text")
      .data(graphNodes.filter((d) => nodeTypeMap.get(d.id) === "sanctioned"))
      .join("text")
      .attr("fill", "#F97316")
      .attr("font-size", 7)
      .attr("font-weight", 700)
      .attr("font-family", "monospace")
      .attr("letter-spacing", "0.08em")
      .attr("text-anchor", "middle")
      .style("pointer-events", "none")
      .text("SANCTIONED");

    // NEW: entity abbreviation badges on labelled nodes
    const ENTITY_ABBREVS = {
      "binance":   "BN",
      "coinbase":  "CB",
      "bybit":     "BB",
      "kraken":    "KR",
      "okx":       "OK",
      "kucoin":    "KC",
      "huobi":     "HB",
      "bitfinex":  "BF",
      "gemini":    "GM",
      "circle":    "CC",
    };

    function getAbbrev(label) {
      if (!label) return null;
      const lower = label.toLowerCase();
      for (const [key, abbrev] of Object.entries(ENTITY_ABBREVS)) {
        if (lower.includes(key)) return abbrev;
      }
      const word = label.trim().split(/\s+/)[0];
      return word.length >= 2 ? word.slice(0, 2).toUpperCase() : null;
    }

    const entityBadge = g.append("g")
      .selectAll("g")
      .data(graphNodes.filter((d) => labelMap.get(d.id)))
      .join("g")
      .style("pointer-events", "none");

    entityBadge.each(function(d) {
      const abbrev = getAbbrev(labelMap.get(d.id) || "");
      if (!abbrev) return;
      const r    = rScale(d.totalEth);
      const cat  = nodeTypeMap.get(d.id) || "unknown";
      const col  = nodeColor(d.id, seedAddress, cat);
      const bg   = cat === "cex"       ? "#1a3a6b"
                 : cat === "defi"      ? "#2d1b5e"
                 : cat === "high_risk" ? "#5e1a1a"
                 : cat === "mixer"     ? "#5e1a1a"
                 : "#1a2d3a";

      d3.select(this).append("circle")
        .attr("r",    9)
        .attr("fill", bg)
        .attr("stroke", col)
        .attr("stroke-width", 1.5);

      d3.select(this).append("text")
        .attr("text-anchor", "middle")
        .attr("dy", "0.35em")
        .attr("fill",        col)
        .attr("font-size",   7)
        .attr("font-weight", 700)
        .attr("font-family", "monospace")
        .text(abbrev);
    });

    // ENHANCEMENT 5: pulsing border on mixer nodes — alternate stroke color
    // (CSS animation can't reach individual SVG sim nodes cleanly)
    const mixerSel = node.filter((d) => nodeTypeMap.get(d.id) === "mixer");
    let pulseOn = false;
    const pulseTimer = mixerSel.empty() ? null : setInterval(() => {
      pulseOn = !pulseOn;
      mixerSel
        .attr("stroke", pulseOn ? "#EF4444" : "#7F1D1D")
        .attr("stroke-width", 3);
    }, 1500);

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

    // All position updates in one place so both the tick handler and the
    // seed whole-graph drag can repaint everything identically
    // NEW: Phase C — lock-glyph layer for pinned nodes. Re-joined on toggle and
    // repositioned each tick; a small amber padlock at the node's upper-right.
    const pinLayer = g.append("g");
    const renderPins = () => {
      const sel = pinLayer.selectAll("g.pin-lock").data(graphNodes.filter((d) => d._pinned), (d) => d.id);
      sel.exit().remove();
      const ent = sel.enter().append("g").attr("class", "pin-lock").style("pointer-events", "none");
      // dashed amber ring around the locked node — the obvious "this is pinned" cue
      ent.append("circle").attr("class", "pin-ring").attr("fill", "none")
        .attr("stroke", "#e89820").attr("stroke-width", 1.6).attr("stroke-dasharray", "4 3");
      // padlock badge on a dark disc at the node's upper-right
      const badge = ent.append("g").attr("class", "pin-badge");
      badge.append("circle").attr("r", 8).attr("fill", "#0b0f1a").attr("stroke", "#e89820").attr("stroke-width", 1.2);
      badge.append("rect").attr("x", -3).attr("y", -0.5).attr("width", 6).attr("height", 4.6).attr("rx", 1).attr("fill", "#e89820");
      badge.append("path").attr("d", "M-1.8,-0.5 V-1.9 a1.8,1.8 0 0 1 3.6,0 V-0.5")
        .attr("fill", "none").attr("stroke", "#e89820").attr("stroke-width", 1.1);
      const merged = ent.merge(sel);
      merged.select(".pin-ring")
        .attr("cx", (d) => d.x).attr("cy", (d) => d.y).attr("r", (d) => rScale(d.totalEth) + 4);
      merged.select(".pin-badge").attr("transform", (d) => {
        const o = (rScale(d.totalEth) + 4) * 0.707;
        return `translate(${d.x + o}, ${d.y - o})`;
      });
    };
    renderPins();
    renderPinsRef.current = renderPins;
    persistPositionsRef.current = persistPositions;

    function redrawAll() {
      link.attr("d", (d) => bezierPath(d.source, d.target, rScale, d.curveOffset || 0));
      linkHit.attr("d", (d) => bezierPath(d.source, d.target, rScale, 0)); // pair-level hit path: straight midline
      edgeLabel.attr("transform", (d) => edgeLabelTransform(d.source, d.target, rScale, d.curveOffset || 0));
      node.attr("cx", (d) => d.x).attr("cy", (d) => d.y);
      labelRect
        .attr("x", (d) => d.x - 35)
        .attr("y", (d) => d.y + rScale(d.totalEth) - 5);
      label.attr("x", (d) => d.x).attr("y", (d) => d.y);
      // ENHANCEMENT 5: keep risk decorations attached to their nodes
      badge
        .attr("x", (d) => d.x + rScale(d.totalEth) * 0.85)
        .attr("y", (d) => d.y - rScale(d.totalEth) * 0.85 + 4);
      sanctText
        .attr("x", (d) => d.x)
        .attr("y", (d) => d.y + rScale(d.totalEth) + 22);
      entityBadge.attr("transform", (d) =>
        `translate(${d.x + rScale(d.totalEth) * 0.7}, ${d.y - rScale(d.totalEth) * 0.7})`
      );
      renderPins(); // keep lock glyphs attached to their nodes
    }

    sim.on("tick", redrawAll);

    // Register selections so context-menu marks and category filters can
    // update the live graph without a rebuild
    selRef.current = { node, link, linkHit, label, labelRect, edgeLabel, badge, sanctText, entityBadge, nodeTypeMap, seed, dot: flowDots, pairVisKeys };  // NEW: VisibilityWorkspace — pairVisKeys for rep-level display
    // NEW: Phase 5 — re-apply any active highlight after the rebuild reset D3 attrs
    if (highlightApplierRef.current) highlightApplierRef.current();
    // NEW: Phase 7 — re-apply timeline filter after rebuild (TimelinePanel will
    // push the exact scrub position on its next tick)
    if (timelineApplierRef.current) timelineApplierRef.current();
    // NEW: PathHighlighting — re-apply any active path highlight after rebuild
    if (pathApplierRef.current) pathApplierRef.current();
    // NEW: VisibilityWorkspace — restore the node-list hover ring after rebuild
    if (hoverApplierRef.current) hoverApplierRef.current();
    applyVisibility();

    return () => {
      sim.stop();
      if (pulseTimer) clearInterval(pulseTimer);
    };
  }

  // Draw on the normal SVG
  useEffect(() => {
    console.log("[TraceGraph] Normal view useEffect triggered", { edgesCount: cEdges?.length, expanded, clientWidth: svgRef.current?.clientWidth });
    if (expanded) return; // expanded view has its own effect

    // FIX 1: Always destroy previous instance first — even when edges is empty
    // This ensures old graph clears immediately when a new trace starts
    if (svgRef.current) {
      while (svgRef.current.firstChild) {
        svgRef.current.removeChild(svgRef.current.firstChild);
      }
    }

    // Only build new graph if we have data
    if (!cEdges || cEdges.length === 0) return;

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
    // NEW: EntityClustering — cEdges/cNodes change whenever a cluster is
    // collapsed/expanded, so the graph rebuilds to reflect it.
  }, [cEdges, cNodes, seedAddress, expanded, direction]);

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
    if (!cEdges || cEdges.length === 0) return;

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
  }, [cEdges, cNodes, seedAddress, expanded, direction]);

  // Prevent body scroll while overlay is open
  useEffect(() => {
    if (expanded) {
      document.body.style.overflow = "hidden";
      return () => { document.body.style.overflow = ""; };
    }
  }, [expanded]);

  // Draggable label component using react-rnd — Chainalysis/TRM Labs style

  // ── Bottom-left graph overlay ──────────────────────────────────────
  // NEW: LegendFilterMerge — the category chips moved into the Legend (top
  // row, now clickable); only the manual-hide restore pill lives down here.
  const FilterBar = () => (
    <div style={{ position: "absolute", bottom: "10px", left: "10px", zIndex: 20, display: "flex", gap: "4px" }}>
      {/* NEW: VisibilityWorkspace — restore pill, shown only when something is manually hidden */}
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
    </div>
  );

  // ── Right-click context menu ───────────────────────────────────────
  const MENU_W = 232, MENU_H = 298;
  const menuX = contextMenu.x + MENU_W > window.innerWidth  ? contextMenu.x - MENU_W : contextMenu.x;
  const menuY = contextMenu.y + MENU_H > window.innerHeight ? contextMenu.y - MENU_H : contextMenu.y;

  // NEW: EntityClustering — does the right-clicked node need the cluster-aware
  // menu? Either it IS a collapsed super-node, or it's a real address that
  // belongs to a clusterable (>=2 member) group which isn't collapsed yet.
  const menuIsClusterNode = (contextMenu.nodeId || "").startsWith("cluster:");
  const menuClusterMeta = menuIsClusterNode ? superMeta.get(contextMenu.nodeId) : null;
  const menuClusterKeyForNode = !menuIsClusterNode ? nodeToClusterKey.get(contextMenu.nodeId) : null;
  const menuClusterForNode = menuClusterKeyForNode ? clusters.get(menuClusterKeyForNode) : null;

  const menuItemStyle = {
    display:       "flex",
    alignItems:    "center",
    gap:           "8px",
    width:         "100%",
    textAlign:     "left",
    background:    "none",
    border:        "none",
    color:         "#CBD5E1",
    fontFamily:    "monospace",
    fontSize:      "11px",
    padding:       "6px 12px",
    cursor:        "pointer",
  };

  const MenuItem = ({ onClick, children, disabled }) => (
    <button
      onClick={(e) => { e.stopPropagation(); if (!disabled) onClick(); }}
      disabled={disabled}
      style={{ ...menuItemStyle, opacity: disabled ? 0.45 : 1, cursor: disabled ? "default" : "pointer" }}
      onMouseEnter={(e) => { if (!disabled) e.currentTarget.style.background = "rgba(59,130,246,0.12)"; }}
      onMouseLeave={(e) => { e.currentTarget.style.background = "none"; }}
    >
      {children}
    </button>
  );

  // NEW: PathHighlighting — shared between the cluster-node and normal-node
  // menu branches below. Works on super-nodes too: cNodes/cEdges already
  // substitute super-nodes as ordinary nodes in the effective graph, so
  // picking one as a path endpoint just works via the same BFS (see the
  // SEAM note on pathResult above for what it does NOT reach into).
  const pathMenuItems = contextMenu.nodeId && (
    <>
      <div style={{ height: "1px", background: "var(--border-dim, #1E2433)", margin: "3px 0" }} />
      <MenuItem onClick={() => { setPathSource(contextMenu.nodeId); closeMenu(); }}>
        🎯 Set as path source{pathSourceId === contextMenu.nodeId ? " ✓" : ""}
      </MenuItem>
      <MenuItem onClick={() => { setPathTarget(contextMenu.nodeId); closeMenu(); }}>
        🏁 Set as path target{pathTargetId === contextMenu.nodeId ? " ✓" : ""}
      </MenuItem>
      {(pathSourceId || pathTargetId) && (
        <MenuItem onClick={() => { clearPath(); closeMenu(); }}>
          ✕ Clear path
        </MenuItem>
      )}
    </>
  );

  const contextMenuEl = contextMenu.visible && (
    <div
      style={{
        position:     "fixed",
        left:         menuX,
        top:          menuY,
        zIndex:       10000,
        minWidth:     `${MENU_W}px`,
        background:   "var(--bg-elevated, #131722)",
        border:       "1px solid var(--border-normal, #2A3142)",
        borderRadius: "4px",
        boxShadow:    "0 8px 24px rgba(0,0,0,0.55)",
        paddingBottom: "4px",
        overflow:     "hidden",
      }}
      onContextMenu={(e) => e.preventDefault()}
    >
      <div style={{
        fontFamily:   "monospace",
        fontSize:     "11px",
        color:        "#E2E8F0",
        padding:      "8px 12px",
        borderBottom: "1px solid var(--border-dim, #1E2433)",
        background:   "rgba(255,255,255,0.03)",
      }}>
        {/* NEW: EntityClustering — a super-node has no address; show its label instead */}
        {menuIsClusterNode
          ? (menuClusterMeta?.label || "Collapsed group")
          : (contextMenu.nodeId ? `${contextMenu.nodeId.slice(0, 6)}...${contextMenu.nodeId.slice(-4)}` : "")}
        {contextMenu.nodeLabel && !menuIsClusterNode && (
          <span style={{ display: "block", color: "#F59E0B", fontSize: "10px", marginTop: "2px" }}>
            {contextMenu.nodeLabel}
          </span>
        )}
      </div>
      {/* NEW: EntityClustering — a collapsed super-node gets a short, dedicated
          menu (it isn't a real address, so the normal address-oriented actions
          don't apply). */}
      {menuIsClusterNode ? (
        <>
          <MenuItem onClick={() => { toggleCluster(menuClusterMeta._clusterKey, false); closeMenu(); }}>
            ⊞ Expand group ({menuClusterMeta?._memberCount} wallets)
          </MenuItem>
          {pathMenuItems}
        </>
      ) : (
        <>
          <MenuItem onClick={() => { onNodeClick?.(contextMenu.nodeId); closeMenu(); }}>
            🔍 Investigate address
          </MenuItem>
          {/* NEW: NodeInvestigationPanel — quick intelligence inspection */}
          <MenuItem onClick={() => {
            setNodePanelAddress(contextMenu.nodeId);
            setEdgePanelData(null);   // close edge panel when node panel opens
            closeMenu();
          }}>
            🧠 View intelligence
          </MenuItem>
          <MenuItem onClick={() => { onTrace?.(contextMenu.nodeId, "forward"); closeMenu(); }}>
            → Trace forward from here
          </MenuItem>
          <MenuItem onClick={() => { onTrace?.(contextMenu.nodeId, "backward"); closeMenu(); }}>
            ← Trace backward from here
          </MenuItem>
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
          {pathMenuItems}
          <MenuItem onClick={async () => {
            const text = contextMenu.nodeId || "";
            let success = false;
            // Primary: Clipboard API (requires HTTPS or localhost)
            try {
              await navigator.clipboard.writeText(text);
              success = true;
            } catch {}
            // Fallback: textarea execCommand (works on HTTP local network)
            if (!success) {
              try {
                const el = document.createElement("textarea");
                el.value = text;
                el.style.position = "fixed";
                el.style.opacity  = "0";
                document.body.appendChild(el);
                el.select();
                document.execCommand("copy");
                document.body.removeChild(el);
                success = true;
              } catch {}
            }
            if (success) {
              setCopiedMenu(true);
              setTimeout(closeMenu, 800);
            } else {
              // Last resort: prompt so the user can copy manually
              window.prompt("Copy address (Ctrl+C / Cmd+C):", text);
              closeMenu();
            }
          }}>
            {copiedMenu ? "✓ Copied" : "📋 Copy address"}
          </MenuItem>
          {/* NEW: Watch / Unwatch */}
          <MenuItem onClick={toggleWatchMenu} disabled={menuWatchLoad}>
            {menuWatchLoad
              ? "👁 …"
              : menuWatched
                ? "👁 Unwatch address"
                : "👁 Watch address"}
          </MenuItem>

          {/* NEW: DB Label (persists across the platform) */}
          <MenuItem onClick={openLabelModal}>
            🏷 Label address
          </MenuItem>

          {/* Divider */}
          <div style={{ height: "1px", background: "var(--border-dim, #1E2433)", margin: "3px 0" }} />

          <MenuItem onClick={() => { addLabelAtMenu(); closeMenu(); }}>
            🖊 Add canvas note
          </MenuItem>
          <MenuItem onClick={() => { markNode(contextMenu.nodeId, "suspicious"); closeMenu(); }}>
            ⚠️ Mark suspicious
          </MenuItem>
          <MenuItem onClick={() => { markNode(contextMenu.nodeId, "verified"); closeMenu(); }}>
            ✓ Mark verified
          </MenuItem>
          <MenuItem onClick={() => { togglePin(contextMenu.nodeId); closeMenu(); }}>
            {graphApiRef.current?.nodes?.find((n) => n.id === contextMenu.nodeId)?._pinned
              ? "🔓 Unpin node" : "🔒 Pin node"}
          </MenuItem>
          {/* NEW: EntityClustering — offered only when this node belongs to a
              clusterable (>=2 member), not-yet-collapsed group. */}
          {menuClusterForNode && (
            <MenuItem onClick={() => { toggleCluster(menuClusterForNode.key, true); closeMenu(); }}>
              ⊟ Collapse {menuClusterForNode.label} group ({menuClusterForNode.members.length})
            </MenuItem>
          )}
        </>
      )}
    </div>
  );

  // NEW: VisibilityWorkspace — tiny context menu for edges (hide transaction)
  const edgeMenuEl = edgeMenu.visible && (
    <div style={{
      position: "fixed", left: edgeMenu.x, top: edgeMenu.y, zIndex: 10000,
      background: "var(--bg-elevated, #131722)",
      border: "1px solid var(--border-normal, #2A3142)",
      borderRadius: "4px", boxShadow: "0 8px 24px rgba(0,0,0,0.55)",
    }}
    onContextMenu={(e) => e.preventDefault()}>
      <MenuItem onClick={() => {
        // Hide-only semantics: skip strands already hidden so a mixed pair
        // never un-hides anything.
        (edgeMenu.visKeys || [])
          .filter((k) => !hiddenEdges.has(k))
          .forEach((k) => onToggleEdgeHidden?.(k));
        setEdgeMenu((m) => ({ ...m, visible: false }));
      }}>
        🚫 Hide {edgeMenu.visKeys?.length > 1 ? `${edgeMenu.visKeys.length} transactions (pair)` : "transaction"}
      </MenuItem>
    </div>
  );

  // ── NEW: Phase C — tool-palette actions (drive the live graph via graphApiRef) ──
  const addNoteLabel = () => {
    const newId = `label_${labelIdRef.current++}`;
    _setLabels(prev => ({ ...prev, [newId]: { x: 400, y: 250, text: "", isEditing: true, createdAt: Date.now() } }));
  };

  const exportPng = () =>
    exportGraphPng({ graphApiRef, zoomK, zoomXY, labels: _labels, images, seedAddress });

  // NEW: ReportGeneration — opens the notes modal; the PNG capture and POST
  // happen inside ReportModal.generate() so the "Generating…" state can
  // cover the async round trip.
  const [reportModalOpen, setReportModalOpen] = useState(false);
  const openReportModal = () => setReportModalOpen(true);

  // NEW: Phase C — pin/unpin a node (lock it out of force rebalancing).
  const togglePin = (id) => {
    const api = graphApiRef.current; if (!api) return;
    const d = api.nodes.find((n) => n.id === id); if (!d) return;
    d._pinned = !d._pinned;
    if (d._pinned) {
      d.fx = d.x; d.fy = d.y;               // lock where it sits
    } else if ((d.id || "").toLowerCase() !== api.seed) {
      d.fx = null; d.fy = null;             // release (seed always stays pinned)
      api.sim.alpha(0.2).restart();
    }
    renderPinsRef.current?.();
    persistPositionsRef.current?.();
    recordPinChange(); // record pin change for undo history
  };

  // ── NEW: Phase 5 — investigative highlight modes ──────────────────
  // D3: applier dims non-matching nodes/edges via D3 attr mutation (no rebuild).
  // Re-created each render (captures latest mode/edges/watchlist) and stored in
  // a ref so buildGraph can re-apply after a rebuild without a dep cycle.
  const runHighlight = () => {
    // NEW: EntityClustering — use the effective (possibly collapsed) edges so
    // highlight matching lines up with the node ids actually rendered.
    applyHighlight(highlightMode, selRef.current, cEdges, watchlistAddrs);
  };
  highlightApplierRef.current = runHighlight;

  // D4: fetch the watchlist only when watchlist mode activates.
  useEffect(() => {
    if (highlightMode !== "watchlist") return;
    fetch("/api/watchlist")
      .then(r => r.json())
      .then(data => {
        // The existing GET /api/watchlist returns address objects
        // ({address, ...meta}); accept plain strings too for safety.
        const addrs = (data.addresses || [])
          .map(a => (typeof a === "string" ? a : a?.address) || "")
          .filter(Boolean)
          .map(a => a.toLowerCase());
        setWatchlistAddrs(new Set(addrs));
      })
      .catch(() => setWatchlistAddrs(new Set()));
  }, [highlightMode]);

  // D5: apply highlight whenever the mode, watchlist, or graph edges change.
  useEffect(() => {
    if (!selRef.current) return;
    applyHighlight(highlightMode, selRef.current, cEdges, watchlistAddrs);
  }, [highlightMode, watchlistAddrs, cEdges]);

  // NEW: VisibilityWorkspace — ring the node the analyst hovers in the node list.
  // Un-hover restores the exact risk-border stroke/stroke-width (see the
  // NodeInvestigationPanel risk-border block in buildGraph) rather than a
  // hardcoded null, so the border doesn't flash away on mouseleave.
  // Stored in a ref so buildGraph can re-apply it after a rebuild resets
  // D3 attrs mid-hover (same pattern as highlight/timeline/path appliers).
  hoverApplierRef.current = () => {
    const s = selRef.current;
    if (!s) return;
    s.node
      .attr("stroke-width", (d) => (
        (d.id || "").toLowerCase() === hoverHighlightAddr ? 4 : riskBorderWidth(s.nodeTypeMap.get(d.id))
      ))
      .attr("stroke", (d) => (
        (d.id || "").toLowerCase() === hoverHighlightAddr ? "#F59E0B" : riskBorderColor(s.nodeTypeMap.get(d.id))
      ));
  };
  useEffect(() => { hoverApplierRef.current(); }, [hoverHighlightAddr]);

  // D7: mode change handler — clears cached watchlist on reset.
  const handleHighlight = (mode) => {
    if (mode && timelineActive) {          // NEW: Phase 7 — clear timeline when highlight opens
      handleTimelineClose();
    }
    // NEW: PathHighlighting — clear an active path when highlight mode opens
    if (mode && (pathSourceId || pathTargetId)) {
      setPathSourceId(null);
      setPathTargetId(null);
    }
    setHighlightMode(mode);
    if (!mode) setWatchlistAddrs(new Set());
  };

  // ── NEW: Phase 7 — investigation timeline ─────────────────────────
  // timelineData is a pure derivation of the current edges — recomputed on
  // every render so a new trace adapts the panel automatically (cheap, sync).
  // NEW: EntityClustering — derived from cEdges so the timeline's node
  // visibility set matches whatever is actually rendered (collapsed or not).
  // NEW: TimelineReplay — annotations extend the scrubber with an Act-2 span
  // and appear in the order they were added.
  const timelineData = buildTimelineData(
    cEdges,
    Object.keys(_labels || {}).length + Object.keys(images || {}).length
  );
  const annSchedule = annotationSchedule(_labels, images, timelineData);
  const annVisible = (key) =>
    !timelineActive || tlClock === null || (annSchedule.get(key) ?? Infinity) <= tlClock;
  // Shared style for the HTML annotation wrappers (labels/images, both views)
  const annWrapStyle = (key) => {
    const vis = annVisible(key);
    return { pointerEvents: vis ? "auto" : "none", opacity: vis ? 1 : 0, transition: "opacity 0.35s" };
  };

  const handleTimeChange = (ms) => {
    // D3 mutation for graph elements + one light state write for the HTML
    // annotation overlay (a few elements — cheap re-render at scrub rate)
    applyTimeline(ms, selRef.current, cEdges, timelineData?.virtualMin);
    setTlClock(ms);
  };

  const handleTimelineClose = () => {
    setTimelineActive(false);
    setTlClock(null);
    clearTimeline(selRef.current);
  };

  const handleToggleTimeline = () => {
    if (timelineActive) {
      handleTimelineClose();
    } else {
      // Opening timeline: clear highlight mode and any active path to avoid
      // conflicting opacity (NEW: PathHighlighting)
      if (highlightMode) handleHighlight(null);
      if (pathSourceId || pathTargetId) { setPathSourceId(null); setPathTargetId(null); }
      // Seed the clock at "before everything" so annotations don't flash
      // visible between opening and the panel's first position push.
      setTlClock(timelineData ? timelineData.virtualMin - 1 : null);
      setTimelineActive(true);
    }
  };

  // Re-applier stored in a ref so buildGraph can re-run the timeline filter
  // after a rebuild resets D3 attrs. Approximate at maxTime (full graph) —
  // TimelinePanel pushes the exact position on its next tick.
  timelineApplierRef.current = () => {
    if (timelineActive) {
      applyTimeline(timelineData?.virtualMax || 0, selRef.current, cEdges, timelineData?.virtualMin);
    }
  };

  // ── NEW: PathHighlighting ──────────────────────────────────────────
  // Mutually exclusive with highlight mode and the timeline (same
  // "opening one clears the other" convention already used between those
  // two) so no two systems fight over the same D3 opacity attribute.
  const setPathSource = (id) => {
    if (pathTargetId) {
      if (highlightMode) handleHighlight(null);
      if (timelineActive) handleTimelineClose();
    }
    setPathSourceId(id);
  };
  const setPathTarget = (id) => {
    if (pathSourceId) {
      if (highlightMode) handleHighlight(null);
      if (timelineActive) handleTimelineClose();
    }
    setPathTargetId(id);
  };
  const clearPath = () => {
    setPathSourceId(null);
    setPathTargetId(null);
  };

  // Apply/clear path opacity whenever the computed path changes — same
  // no-rebuild live-selection mechanism as highlight mode (D5 above).
  useEffect(() => {
    if (!selRef.current) return;
    applyPathHighlight(pathResult, selRef.current);
  }, [pathResult]);

  // Re-applier stored in a ref so buildGraph can re-run path highlighting
  // after a rebuild resets D3 attrs (mirrors highlightApplierRef/timelineApplierRef).
  pathApplierRef.current = () => applyPathHighlight(pathResult, selRef.current);

  return (
    <>
      {contextMenuEl}
      {edgeMenuEl}
      {edgePanelData && (  /* NEW: EdgeInvestigationPanel — paginated edge tx list */
        <EdgeInvestigationPanel
          from={edgePanelData.from}
          to={edgePanelData.to}
          seed={seedAddress}
          direction={direction}
          onClose={() => setEdgePanelData(null)}
          onInvestigate={onInvestigate || onNodeClick}
        />
      )}
      {nodePanelAddress && (  /* NEW: NodeInvestigationPanel — quick node intelligence */
        <NodeInvestigationPanel
          address={nodePanelAddress}
          edges={edges}
          nodes={nodes}
          seedAddress={seedAddress}
          onClose={() => setNodePanelAddress(null)}
          onInvestigate={onInvestigate || onNodeClick}
          onTrace={onTrace}
        />
      )}
      <input
        ref={imageInputRef} type="file" accept="image/*"
        onChange={onImageFile} style={{ display: "none" }}
      />

      {/* Inline DB label form — appears when "Label address" is clicked from context menu */}
      {labelModalAddr && (
        <GraphLabelForm
          address={labelModalAddr}
          onClose={() => setLabelModalAddr(null)}
        />
      )}

      {/* NEW: ReportGeneration — sealed HTML exhibit for this trace */}
      {reportModalOpen && (
        <ReportModal
          seedAddress={seedAddress}
          chain={chain}
          direction={direction}
          depth={depth}
          edges={edges}
          nodes={nodes}
          graphApiRef={graphApiRef}
          zoomK={zoomK}
          zoomXY={zoomXY}
          labels={_labels}
          images={images}
          onClose={() => setReportModalOpen(false)}
        />
      )}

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
                onClick={() => setExpanded(false)}
                className="flex items-center gap-1.5 text-xs font-mono text-slate-400 hover:text-white px-3 py-1.5 rounded border border-navy-600 hover:border-slate-400 transition-colors"
              >
                <CollapseIcon />
                Close
              </button>
            </div>
          </div>
          <Legend direction={direction} hiddenCategories={hiddenCategories} onToggleCategory={toggleCategory} />
          <div className="flex-1 overflow-hidden relative" ref={containerExpandRef}>
            <Toolbar
              onFit={fitToView} onRecenter={recenterOnSeed} onSearch={searchNode}
              onScreenshot={exportPng} onAddImage={onAddImageClick}
            onUndo={undo} onRedo={redo} canUndo={canUndo} canRedo={canRedo}
              onAddLabel={addNoteLabel}
              highlightMode={highlightMode} onHighlight={handleHighlight}
              timelineActive={timelineActive} onToggleTimeline={handleToggleTimeline}
              collapseAllActive={collapseAllActive} onToggleCollapseAll={toggleCollapseAll} hasClusters={clusters.size > 0}
              onGenerateReport={openReportModal}
            />
            {/* NEW: PathHighlighting — active path status + clear */}
            <PathStatusBadge sourceId={pathSourceId} targetId={pathTargetId} result={pathResult} onClear={clearPath} />
            <Minimap
              key={`mini-x-${graphNonce}`}
              nodes={graphApiRef.current?.nodes} seed={(seedAddress || "").toLowerCase()}
              width={graphApiRef.current?.width} height={graphApiRef.current?.height}
              zoomK={zoomK} zoomX={zoomXY.x} zoomY={zoomXY.y}
              onZoomIn={() => zoomBy(1.25)} onZoomOut={() => zoomBy(1 / 1.25)}
              onViewportChange={handleMinimapViewportChange}
            />
            <svg
              ref={svgExpandRef}
              style={{ width: "100%", height: "100%", display: "block", position: "absolute", top: 0, left: 0 }}
            />
            {/* HTML overlay — same transform sync as normal view */}
            <div
              style={{
                position:        "absolute",
                top:             0,
                left:            0,
                width:           0,
                height:          0,
                transformOrigin: "0 0",
                transform:       `translate(${zoomXY.x}px, ${zoomXY.y}px) scale(${zoomK})`,
                pointerEvents:   "none",
              }}
            >
              {Object.entries(_labels).map(([labelId, label]) => (
                <div key={labelId} style={annWrapStyle(`label:${labelId}`)}>
                  <CustomLabel
                    id={labelId}
                    label={label}
                    setLabels={_setLabels}
                    zoomScale={zoomK}
                  />
                </div>
              ))}
              {Object.entries(images).map(([imgId, img]) => (
                <div key={imgId} style={annWrapStyle(`img:${imgId}`)}>
                  <GraphImage id={imgId} img={img} setImages={setImages} zoomScale={zoomK} />
                </div>
              ))}
            </div>
            {hovNode && (
              <NodeExpander
                screenX={zoomXY.x + hovNode.x * zoomK}
                screenY={zoomXY.y + hovNode.y * zoomK}
                rScreen={hovNode.r * zoomK}
                onExpand={(dir) => { clearTimeout(expHideTimer.current); setHovNode(null); onTrace?.(hovNode.id, dir); }}
                onEnter={() => clearTimeout(expHideTimer.current)}
                onLeave={scheduleHideExpander}
              />
            )}
            <FilterBar />
            {/* NEW: Phase 7 — investigation timeline */}
            {timelineActive && (
              <TimelinePanel
                timelineData={timelineData}
                onTimeChange={handleTimeChange}
                onClose={handleTimelineClose}
              />
            )}
          </div>
        </div>
      )}

      {/* ── Normal view ─────────────────────────────────────────── */}
      <div className="bg-navy-950 border border-navy-600 rounded-lg overflow-hidden">
        <div className="flex items-center justify-between px-4 py-2 bg-navy-800 border-b border-navy-600 text-xs text-slate-400">
          <span>Fund Flow Graph</span>
          <div className="flex items-center gap-3">
            <span className="text-slate-600">Drag nodes · Scroll to zoom · Click to investigate</span>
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

        <Legend hiddenCategories={hiddenCategories} onToggleCategory={toggleCategory} />

        <div
          ref={containerRef}
          style={{ width: "100%", height: 500, position: "relative" }}
        >
          <Toolbar
            onFit={fitToView} onRecenter={recenterOnSeed} onSearch={searchNode}
            onScreenshot={exportPng} onAddImage={onAddImageClick}
            onUndo={undo} onRedo={redo} canUndo={canUndo} canRedo={canRedo}
            onAddLabel={addNoteLabel}
            highlightMode={highlightMode} onHighlight={handleHighlight}
            timelineActive={timelineActive} onToggleTimeline={handleToggleTimeline}
            collapseAllActive={collapseAllActive} onToggleCollapseAll={toggleCollapseAll} hasClusters={clusters.size > 0}
            onGenerateReport={openReportModal}
          />
          {/* NEW: PathHighlighting — active path status + clear */}
          <PathStatusBadge sourceId={pathSourceId} targetId={pathTargetId} result={pathResult} onClear={clearPath} />
          <Minimap
            key={`mini-n-${graphNonce}`}
            nodes={graphApiRef.current?.nodes} seed={(seedAddress || "").toLowerCase()}
            width={graphApiRef.current?.width} height={graphApiRef.current?.height}
            zoomK={zoomK} zoomX={zoomXY.x} zoomY={zoomXY.y}
            onZoomIn={() => zoomBy(1.25)} onZoomOut={() => zoomBy(1 / 1.25)}
            onViewportChange={handleMinimapViewportChange}
          />
          <svg ref={svgRef} style={{ width: "100%", height: "100%", display: "block" }} />
          {/* HTML overlay — transform kept in sync with D3 zoom via overlayRef */}
          <div
            ref={overlayRef}
            style={{
              position:        "absolute",
              top:             0,
              left:            0,
              width:           0,
              height:          0,
              transformOrigin: "0 0",
              transform:       `translate(${zoomXY.x}px, ${zoomXY.y}px) scale(${zoomK})`,
              pointerEvents:   "none",
            }}
          >
            {Object.entries(_labels).map(([labelId, label]) => (
              <div key={labelId} style={annWrapStyle(`label:${labelId}`)}>
                <CustomLabel
                  id={labelId}
                  label={label}
                  setLabels={_setLabels}
                  zoomScale={zoomK}
                />
              </div>
            ))}
            {Object.entries(images).map(([imgId, img]) => (
              <div key={imgId} style={annWrapStyle(`img:${imgId}`)}>
                <GraphImage id={imgId} img={img} setImages={setImages} zoomScale={zoomK} />
              </div>
            ))}
          </div>
          {hovNode && (
            <NodeExpander
              screenX={zoomXY.x + hovNode.x * zoomK}
              screenY={zoomXY.y + hovNode.y * zoomK}
              rScreen={hovNode.r * zoomK}
              onExpand={(dir) => { clearTimeout(expHideTimer.current); setHovNode(null); onTrace?.(hovNode.id, dir); }}
              onEnter={() => clearTimeout(expHideTimer.current)}
              onLeave={scheduleHideExpander}
            />
          )}
          {edges && edges.length > 0 && <FilterBar />}
          {/* NEW: Phase 7 — investigation timeline */}
          {timelineActive && (
            <TimelinePanel
              timelineData={timelineData}
              onTimeChange={handleTimeChange}
              onClose={handleTimelineClose}
            />
          )}
        </div>

        {(!edges || edges.length === 0) && (
          <div className="text-center py-16 text-slate-600 text-sm">No graph data yet</div>
        )}
      </div>
    </>
  );
}

/**
 * GraphLabelForm — lightweight floating form that calls /api/addresses/label.
 * Same endpoint as LabelModal in other tabs; no dependency on LabelModal component.
 */
function GraphLabelForm({ address, onClose }) {
  const [label, setLabel]       = useState("");
  const [category, setCategory] = useState("unknown");
  const [source, setSource]     = useState("investigator");
  const [saving, setSaving]     = useState(false);
  const [saved, setSaved]       = useState(false);
  const inputRef = useRef(null);

  useEffect(() => {
    // Pre-fill if address already has a label
    fetch(`/api/addresses/${address}`)
      .then(r => r.json())
      .then(d => {
        if (d.label) setLabel(d.label);
        // The GET endpoint returns the DB address_type as `category`; only
        // adopt it when it is a valid label category, otherwise the prefilled
        // value would be rejected with 400 on save. Else keep the "unknown"
        // default.
        if (d.category && GRAPH_LABEL_CATEGORIES.includes(d.category)) {
          setCategory(d.category);
        }
        if (d.best_label_source) setSource(d.best_label_source);
      })
      .catch(() => {});
    setTimeout(() => inputRef.current?.focus(), 50);
  }, [address]);

  async function save() {
    if (!label.trim()) return;
    setSaving(true);
    try {
      await fetch("/api/addresses/label", {
        method:  "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          address,
          label:    label.trim(),
          category,
          source,
        }),
      });
      setSaved(true);
      setTimeout(onClose, 800);
    } catch {}
    setSaving(false);
  }

  const CATEGORIES = GRAPH_LABEL_CATEGORIES;

  const SOURCES = [
    { value: "investigator", label: "investigator  — personally verified (highest)" },
    { value: "etherscan",    label: "etherscan     — public tag" },
    { value: "lookonchain",  label: "lookonchain   — attribution report" },
    { value: "arkham",       label: "arkham        — entity mapping" },
    { value: "dune",         label: "dune          — community label" },
    { value: "inferred",     label: "inferred      — behavioural (lowest)" },
  ];

  return (
    <div
      style={{
        position:     "fixed",
        top:          "50%",
        left:         "50%",
        transform:    "translate(-50%, -50%)",
        zIndex:       20000,
        background:   "var(--bg-elevated, #131722)",
        border:       "1px solid var(--border-normal, #2A3142)",
        borderRadius: "4px",
        boxShadow:    "0 12px 40px rgba(0,0,0,0.7)",
        padding:      "20px",
        minWidth:     "340px",
        fontFamily:   "monospace",
      }}
    >
      <div style={{ fontSize: "11px", color: "#94A3B8", marginBottom: "12px" }}>
        LABEL ADDRESS
        <span style={{ display: "block", color: "#F59E0B", fontSize: "10px", marginTop: "2px" }}>
          {address}
        </span>
      </div>

      <input
        ref={inputRef}
        value={label}
        onChange={e => setLabel(e.target.value)}
        onKeyDown={e => { if (e.key === "Enter") save(); if (e.key === "Escape") onClose(); }}
        placeholder="e.g. Binance Hot Wallet"
        style={{
          width:        "100%",
          background:   "#0D1117",
          border:       "1px solid #2A3142",
          color:        "#E2E8F0",
          fontFamily:   "monospace",
          fontSize:     "12px",
          borderRadius: "3px",
          padding:      "7px 10px",
          outline:      "none",
          boxSizing:    "border-box",
          marginBottom: "8px",
        }}
        onFocus={e  => { e.target.style.borderColor = "#3B82F6"; }}
        onBlur={e   => { e.target.style.borderColor = "#2A3142"; }}
      />

      <select
        value={category}
        onChange={e => setCategory(e.target.value)}
        style={{
          width:        "100%",
          background:   "#0D1117",
          border:       "1px solid #2A3142",
          color:        "#E2E8F0",
          fontFamily:   "monospace",
          fontSize:     "11px",
          borderRadius: "3px",
          padding:      "6px 10px",
          outline:      "none",
          boxSizing:    "border-box",
          marginBottom: "14px",
          cursor:       "pointer",
        }}
      >
        {CATEGORIES.map(c => (
          <option key={c} value={c}>{c}</option>
        ))}
      </select>

      <select
        value={source}
        onChange={e => setSource(e.target.value)}
        style={{
          width:        "100%",
          background:   "#0D1117",
          border:       "1px solid #2A3142",
          color:        "#E2E8F0",
          fontFamily:   "monospace",
          fontSize:     "11px",
          borderRadius: "3px",
          padding:      "6px 10px",
          outline:      "none",
          boxSizing:    "border-box",
          marginBottom: "14px",
          cursor:       "pointer",
        }}
      >
        {SOURCES.map(s => (
          <option key={s.value} value={s.value}>{s.label}</option>
        ))}
      </select>

      <div style={{ display: "flex", gap: "8px", justifyContent: "flex-end" }}>
        <button
          onClick={onClose}
          style={{
            fontFamily: "monospace", fontSize: "11px",
            padding: "5px 14px", borderRadius: "3px",
            background: "transparent", border: "1px solid #334155",
            color: "#94A3B8", cursor: "pointer",
          }}
        >
          Cancel
        </button>
        <button
          onClick={save}
          disabled={saving || !label.trim()}
          style={{
            fontFamily:  "monospace", fontSize: "11px", fontWeight: 700,
            padding:     "5px 14px", borderRadius: "3px",
            background:  saved ? "#166534" : (saving || !label.trim() ? "#1E2433" : "#3B82F6"),
            border:      "none",
            color:       saved ? "#22C55E" : (saving || !label.trim() ? "#475569" : "#fff"),
            cursor:      saving || !label.trim() ? "not-allowed" : "pointer",
            transition:  "all 0.15s",
            minWidth:    "70px",
          }}
        >
          {saved ? "✓ Saved" : saving ? "Saving…" : "Save"}
        </button>
      </div>
    </div>
  );
}

/**
 * NEW: ReportGeneration — "Generate report" modal. Rasterises the current
 * graph to a PNG (reusing exportGraphPng in capture-only mode, no download),
 * computes the same exposure summary the node panel shows, and posts both
 * plus the edge list and free-text notes to /api/report. The response body
 * IS the sealed HTML exhibit — it's downloaded client-side via a Blob so no
 * second round trip is needed; the server has already persisted its own copy
 * under reports/ for retention.
 */
function ReportModal({ seedAddress, chain, direction, depth, edges, nodes, graphApiRef, zoomK, zoomXY, labels, images, onClose }) {
  const [notes, setNotes]         = useState("");
  const [generating, setGenerating] = useState(false);
  const [error, setError]         = useState(null);
  const [done, setDone]           = useState(false);
  const textareaRef = useRef(null);

  useEffect(() => { setTimeout(() => textareaRef.current?.focus(), 50); }, []);

  async function generate() {
    setGenerating(true);
    setError(null);
    try {
      const graphPng = await exportGraphPng({
        graphApiRef, zoomK, zoomXY, labels, images, seedAddress, download: false,
      });
      const exposure = computeNodeExposure(edges, nodes, seedAddress);

      const resp = await fetch("/api/report", {
        method:  "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          seed: seedAddress, chain, direction, depth,
          graph_png: graphPng, edges, exposure, notes,
        }),
      });
      if (!resp.ok) {
        const body = await resp.json().catch(() => ({}));
        throw new Error(body.error || `report generation failed (${resp.status})`);
      }
      const htmlDoc = await resp.text();
      const disposition = resp.headers.get("Content-Disposition") || "";
      const match = disposition.match(/filename="?([^"]+)"?/);
      const filename = match ? match[1] : `report_${(seedAddress || "trace").slice(0, 10)}.html`;

      const blob = new Blob([htmlDoc], { type: "text/html" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url; a.download = filename; a.click();
      URL.revokeObjectURL(url);

      setDone(true);
      setTimeout(onClose, 900);
    } catch (e) {
      setError(e.message || "Failed to generate report");
    }
    setGenerating(false);
  }

  return (
    <div
      style={{
        position:     "fixed",
        top:          "50%",
        left:         "50%",
        transform:    "translate(-50%, -50%)",
        zIndex:       20000,
        background:   "var(--bg-elevated, #131722)",
        border:       "1px solid var(--border-normal, #2A3142)",
        borderRadius: "4px",
        boxShadow:    "0 12px 40px rgba(0,0,0,0.7)",
        padding:      "20px",
        minWidth:     "380px",
        fontFamily:   "monospace",
      }}
    >
      <div style={{ fontSize: "11px", color: "#94A3B8", marginBottom: "12px" }}>
        GENERATE REPORT
        <span style={{ display: "block", color: "#F59E0B", fontSize: "10px", marginTop: "2px" }}>
          {seedAddress} · {direction}{depth != null ? ` · depth ${depth}` : ""}
        </span>
      </div>

      <textarea
        ref={textareaRef}
        value={notes}
        onChange={e => setNotes(e.target.value)}
        onKeyDown={e => { if (e.key === "Escape") onClose(); }}
        placeholder="Case / analyst notes (optional)"
        rows={6}
        style={{
          width:        "100%",
          background:   "#0D1117",
          border:       "1px solid #2A3142",
          color:        "#E2E8F0",
          fontFamily:   "monospace",
          fontSize:     "12px",
          borderRadius: "3px",
          padding:      "7px 10px",
          outline:      "none",
          boxSizing:    "border-box",
          marginBottom: "10px",
          resize:       "vertical",
        }}
        onFocus={e => { e.target.style.borderColor = "#3B82F6"; }}
        onBlur={e  => { e.target.style.borderColor = "#2A3142"; }}
      />

      {error && (
        <div style={{ fontSize: "11px", color: "#F87171", marginBottom: "10px" }}>
          {error}
        </div>
      )}

      <div style={{ display: "flex", gap: "8px", justifyContent: "flex-end" }}>
        <button
          onClick={onClose}
          disabled={generating}
          style={{
            fontFamily: "monospace", fontSize: "11px",
            padding: "5px 14px", borderRadius: "3px",
            background: "transparent", border: "1px solid #334155",
            color: "#94A3B8", cursor: generating ? "not-allowed" : "pointer",
          }}
        >
          Cancel
        </button>
        <button
          onClick={generate}
          disabled={generating}
          style={{
            fontFamily:  "monospace", fontSize: "11px", fontWeight: 700,
            padding:     "5px 14px", borderRadius: "3px",
            background:  done ? "#166534" : (generating ? "#1E2433" : "#3B82F6"),
            border:      "none",
            color:       done ? "#22C55E" : (generating ? "#475569" : "#fff"),
            cursor:      generating ? "not-allowed" : "pointer",
            transition:  "all 0.15s",
            minWidth:    "150px",
          }}
        >
          {done ? "✓ Downloaded" : generating ? "Generating…" : "Generate & download"}
        </button>
      </div>
    </div>
  );
}
