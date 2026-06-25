import { useEffect, useRef, useState } from "react";
import * as d3 from "d3";
import { Rnd } from "react-rnd";
import { EDGE_COLORS, edgeStroke, ensureArrowMarkers, markerUrlFor } from "./graph/edgeMarkers.js";
import { buildSimulation } from "./graph/forceLayout.js";
import Toolbar from "./graph/Toolbar.jsx";
import Minimap from "./graph/Minimap.jsx";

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

const LEGEND_ITEMS = [
  { color: "#00BCD4", label: "Seed address" },
  { color: "#EF4444", label: "Mixer" },
  { color: "#3B82F6", label: "Exchange/CEX" },
  { color: "#8B5CF6", label: "DeFi" },
  { color: "#F97316", label: "Bridge" },
  { color: "#DC2626", label: "High risk" },
  { color: "#F59E0B", label: "Sanctioned" },
  { color: "#6B7280", label: "Unknown" },
];

// Edge amounts are ETH (trace weights), not USD — format accordingly
function formatEdgeAmount(weight, symbol = "ETH") {
  const w = parseFloat(weight) || 0;
  if (w >= 1_000_000) return `${(w / 1_000_000).toFixed(1)}M ${symbol}`;
  if (w >= 1_000)     return `${(w / 1_000).toFixed(1)}K ${symbol}`;
  if (w >= 1)         return `${w.toFixed(2)} ${symbol}`;
  return `${w.toFixed(4)} ${symbol}`;
}

const MARK_COLORS = { suspicious: "#EF4444", verified: "#22C55E" };

const CATEGORY_FILTERS = [
  { id: "cex",     label: "CEX",     color: "#3B82F6" },
  { id: "defi",    label: "DeFi",    color: "#8B5CF6" },
  { id: "bridge",  label: "Bridge",  color: "#F97316" },
  { id: "mixer",   label: "Mixer",   color: "#EF4444" },
  { id: "unknown", label: "Unknown", color: "#6B7280" },
];

function Legend({ direction }) {
  return (
    <div className="flex gap-4 px-4 py-2 bg-navy-900/60 border-b border-navy-700 text-xs flex-wrap items-center">
      {LEGEND_ITEMS.map(({ color, label }) => (
        <div key={label} className="flex items-center gap-1.5">
          <span className="w-3 h-3 rounded-full inline-block" style={{ background: color }} />
          <span className="text-slate-400">{label}</span>
        </div>
      ))}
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

// NEW: Phase C — Add Image. An evidence image annotation on the canvas: draggable
// + resizable (react-rnd), aspect-locked, hover-delete. Lives in the same
// zoom-synced overlay as the note labels, so it pans/scales with the graph.
function GraphImage({ id, img, setImages, zoomScale = 1 }) {
  const [hover, setHover] = useState(false);
  const onDragStop = (e, d) =>
    setImages(prev => ({ ...prev, [id]: { ...prev[id], x: d.x, y: d.y } }));
  const onResizeStop = (e, dir, ref, delta, pos) =>
    setImages(prev => ({
      ...prev,
      [id]: { ...prev[id], w: parseFloat(ref.style.width), h: parseFloat(ref.style.height), x: pos.x, y: pos.y },
    }));
  const del = (e) => {
    e.stopPropagation();
    setImages(prev => { const n = { ...prev }; delete n[id]; return n; });
  };
  return (
    <Rnd
      default={{ x: img.x, y: img.y, width: img.w, height: img.h }}
      bounds={false}
      onDragStop={onDragStop}
      onResizeStop={onResizeStop}
      lockAspectRatio
      scale={zoomScale}
      style={{ zIndex: 999 }}
    >
      <div
        onMouseEnter={() => setHover(true)}
        onMouseLeave={() => setHover(false)}
        style={{
          position: "relative", width: "100%", height: "100%",
          border: "1px solid rgba(232,152,32,0.55)", borderRadius: 3, overflow: "hidden",
          background: "#0b0f1a", cursor: "move", boxShadow: "0 2px 12px rgba(0,0,0,0.45)",
        }}
      >
        <img
          src={img.src} alt="evidence" draggable={false}
          style={{ width: "100%", height: "100%", objectFit: "contain", display: "block", pointerEvents: "none" }}
        />
        {hover && (
          <button
            onClick={del} title="Remove image"
            style={{
              position: "absolute", top: 3, right: 3, width: 18, height: 18, borderRadius: 3,
              border: "1px solid rgba(229,57,53,0.5)", background: "rgba(11,15,26,0.92)",
              color: "var(--accent-red)", cursor: "pointer", fontSize: 11, lineHeight: 1, padding: 0,
            }}
          >✕</button>
        )}
      </div>
    </Rnd>
  );
}

// NEW: Phase D — inline node expander. On node hover a "+" appears; hovering it
// reveals ← in / ↔ both / → out, each firing a one-hop merge-trace from that node.
function NodeExpander({ screenX, screenY, rScreen, onExpand, onEnter, onLeave }) {
  const [open, setOpen] = useState(false);
  const base = {
    width: 22, height: 20, display: "flex", alignItems: "center", justifyContent: "center",
    background: "rgba(11,15,26,0.95)", border: "1px solid var(--border-normal)", borderRadius: 3,
    color: "var(--text-secondary)", fontFamily: "var(--font-mono)", fontSize: "0.72rem", lineHeight: 1,
    cursor: "pointer", padding: 0,
  };
  const amber = (e) => { e.currentTarget.style.color = "var(--accent-amber)"; e.currentTarget.style.borderColor = "var(--accent-amber)"; };
  const reset = (e) => { e.currentTarget.style.color = "var(--text-secondary)"; e.currentTarget.style.borderColor = "var(--border-normal)"; };
  return (
    <div
      style={{ position: "absolute", left: screenX, top: screenY + rScreen + 8, transform: "translateX(-50%)", zIndex: 26, display: "flex", gap: 3 }}
      onMouseEnter={onEnter}
      onMouseLeave={() => { setOpen(false); onLeave(); }}
    >
      {!open ? (
        <button title="Expand node" style={base} onClick={() => setOpen(true)}
          onMouseEnter={(e) => { setOpen(true); amber(e); }}>+</button>
      ) : (
        <>
          <button title="Trace incoming" style={base} onClick={() => onExpand("backward")} onMouseEnter={amber} onMouseLeave={reset}>←</button>
          <button title="Trace both"     style={base} onClick={() => onExpand("both")}     onMouseEnter={amber} onMouseLeave={reset}>↔</button>
          <button title="Trace outgoing" style={base} onClick={() => onExpand("forward")}  onMouseEnter={amber} onMouseLeave={reset}>→</button>
        </>
      )}
    </div>
  );
}

export default function TraceGraph({ edges, nodes = [], seedAddress, onNodeClick, onTrace, direction = "forward", labels, setLabels }) {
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

  // NEW: Phase C — Add Image: evidence images stored SERVER-SIDE (durable + shared).
  // The original file uploads to dashboard/evidence/<seed>/; a per-trace manifest
  // holds each image's on-canvas layout. State carries the server URL, not base64.
  const imageInputRef = useRef(null);
  const imagesReadyRef = useRef(false);   // gate persistence until the load completes
  const imagesSaveTimer = useRef(null);
  const [images, setImages] = useState({});

  // load the server manifest whenever the trace (seed) changes
  useEffect(() => {
    const seed = (seedAddress || "").toLowerCase();
    imagesReadyRef.current = false;
    if (!seed) { setImages({}); imagesReadyRef.current = true; return; }
    fetch(`/api/trace/evidence/${seed}/manifest`)
      .then((r) => (r.ok ? r.json() : { images: {} }))
      .then((d) => { setImages(d.images || {}); imagesReadyRef.current = true; })
      .catch(() => { setImages({}); imagesReadyRef.current = true; });
  }, [seedAddress]);

  // persist layout (positions/sizes) to the server when images change (debounced)
  useEffect(() => {
    if (!imagesReadyRef.current) return;          // skip the load-induced change
    const seed = (seedAddress || "").toLowerCase();
    if (!seed) return;
    clearTimeout(imagesSaveTimer.current);
    imagesSaveTimer.current = setTimeout(() => {
      fetch(`/api/trace/evidence/${seed}/manifest`, {
        method: "PUT", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ images }),
      }).catch(() => {});
    }, 500);
  }, [images]); // eslint-disable-line react-hooks/exhaustive-deps

  const onAddImageClick = () => imageInputRef.current?.click();
  const onImageFile = async (e) => {
    const file = e.target.files?.[0];
    e.target.value = ""; // allow re-picking the same file
    if (!file || !file.type.startsWith("image/")) return;
    const seed = (seedAddress || "").toLowerCase();
    if (!seed) { console.warn("[TraceGraph] run a trace before adding evidence"); return; }
    const fd = new FormData();
    fd.append("file", file);
    try {
      const r = await fetch(`/api/trace/evidence/${seed}`, { method: "POST", body: fd });
      const data = await r.json();
      if (!r.ok || !data.url) { console.warn("[TraceGraph] evidence upload failed", data); return; }
      // initial on-canvas size from the image's natural dimensions
      const dim = await new Promise((res) => {
        const im = new Image();
        im.onload = () => res({ w: im.naturalWidth || 240, h: im.naturalHeight || 180 });
        im.onerror = () => res({ w: 240, h: 180 });
        im.src = data.url;
      });
      const ds = Math.min(1, 240 / Math.max(dim.w, dim.h));
      setImages((prev) => ({
        ...prev,
        [data.id]: { src: data.url, filename: data.filename, x: 360, y: 200, w: Math.round(dim.w * ds), h: Math.round(dim.h * ds) },
      }));
    } catch (err) {
      console.warn("[TraceGraph] evidence upload error", err);
    }
  };

  // ── NEW: Phase C — Undo/Redo for canvas annotations (labels, images, pins) ──
  const histRef = useRef({ stack: [], pos: -1, until: 0 });
  const [histVer, setHistVer] = useState(0);
  const [pinsVer, setPinsVer] = useState(0); // bumped on pin toggle so history captures it

  const snapAnnotations = () => ({
    labels: JSON.parse(JSON.stringify(_labels || {})),
    images: JSON.parse(JSON.stringify(images || {})),
    pins: (graphApiRef.current?.nodes || []).filter((n) => n._pinned).map((n) => n.id),
  });
  const applyPins = (ids) => {
    const nodes = graphApiRef.current?.nodes || [];
    const seed = graphApiRef.current?.seed;
    const want = new Set(ids);
    nodes.forEach((n) => {
      if (want.has(n.id) && !n._pinned) { n._pinned = true; n.fx = n.x; n.fy = n.y; }
      else if (!want.has(n.id) && n._pinned && (n.id || "").toLowerCase() !== seed) { n._pinned = false; n.fx = null; n.fy = null; }
    });
    renderPinsRef.current?.();
    persistPositionsRef.current?.();
  };
  const restoreSnap = (snap) => {
    histRef.current.until = Date.now() + 90; // ignore captures this restore triggers
    _setLabels(snap.labels || {});
    setImages(snap.images || {});
    applyPins(snap.pins || []);
  };

  // capture one snapshot per discrete annotation change (drag/resize fire once on stop)
  useEffect(() => {
    const h = histRef.current;
    if (Date.now() < h.until) return; // skip restore-induced changes
    h.stack = h.stack.slice(0, h.pos + 1);
    h.stack.push(snapAnnotations());
    if (h.stack.length > 60) h.stack.shift();
    h.pos = h.stack.length - 1;
    setHistVer((v) => v + 1);
  }, [_labels, images, pinsVer]); // eslint-disable-line react-hooks/exhaustive-deps

  const undo = () => {
    const h = histRef.current;
    if (h.pos > 0) { h.pos -= 1; restoreSnap(h.stack[h.pos]); setHistVer((v) => v + 1); }
  };
  const redo = () => {
    const h = histRef.current;
    if (h.pos < h.stack.length - 1) { h.pos += 1; restoreSnap(h.stack[h.pos]); setHistVer((v) => v + 1); }
  };

  // keyboard: Ctrl/Cmd+Z = undo, Ctrl/Cmd+Y = redo (not while typing)
  useEffect(() => {
    const onKey = (e) => {
      if (!(e.ctrlKey || e.metaKey)) return;
      const tag = (e.target?.tagName || "").toLowerCase();
      if (tag === "input" || tag === "textarea" || e.target?.isContentEditable) return;
      const k = e.key.toLowerCase();
      if (k === "z" && !e.shiftKey) { e.preventDefault(); undo(); }
      else if (k === "y") { e.preventDefault(); redo(); }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []); // undo/redo read from refs + stable setters, so no stale-closure issue

  const canUndo = histRef.current.pos > 0;
  const canRedo = histRef.current.pos < histRef.current.stack.length - 1;

  // ── Context menu + category filters + analyst marks ──────────────
  const [contextMenu, setContextMenu] = useState({ visible: false, x: 0, y: 0, nodeId: null, nodeLabel: null });
  const [copiedMenu, setCopiedMenu] = useState(false);
  // Watch state — tracks whether the right-clicked node is currently watched
  const [menuWatched, setMenuWatched]   = useState(false);
  const [menuWatchLoad, setMenuWatchLoad] = useState(false);

  // Label modal state for DB labelling from context menu
  const [labelModalAddr, setLabelModalAddr] = useState(null);
  // Category filter toggles persist across sessions (analyst preference)
  const [hiddenCategories, setHiddenCategories] = useState(() => {
    try { return new Set(JSON.parse(localStorage.getItem("trace_hidden_categories") || "[]")); }
    catch { return new Set(); }
  });
  const hiddenCatsRef = useRef(hiddenCategories);
  const selRef = useRef(null); // D3 selections of the most recently built graph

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

  // Hide/show by category without rebuilding the graph
  function applyCategoryFilters() {
    const s = selRef.current;
    if (!s) return;
    const hidden = hiddenCatsRef.current;
    const isHidden = (id) => {
      if ((id || "").toLowerCase() === s.seed) return false; // seed always visible
      const t = s.nodeTypeMap.get(id) || "unknown";
      return hidden.has(t);
    };
    const nodeDisplay = (d) => (isHidden(d.id) ? "none" : null);
    const linkDisplay = (d) => {
      const sid = typeof d.source === "object" ? d.source.id : d.source;
      const tid = typeof d.target === "object" ? d.target.id : d.target;
      return isHidden(sid) || isHidden(tid) ? "none" : null;
    };
    s.node.attr("display", nodeDisplay);
    s.label.attr("display", nodeDisplay);
    s.labelRect.attr("display", nodeDisplay);
    s.badge?.attr("display", nodeDisplay);
    s.sanctText?.attr("display", nodeDisplay);
    s.entityBadge?.attr("display", nodeDisplay);
    s.link.attr("display", linkDisplay);
    s.edgeLabel.attr("display", linkDisplay);
  }

  function toggleCategory(cat) {
    setHiddenCategories((prev) => {
      const next = new Set(prev);
      if (next.has(cat)) next.delete(cat); else next.add(cat);
      hiddenCatsRef.current = next;
      try { localStorage.setItem("trace_hidden_categories", JSON.stringify([...next])); } catch {}
      applyCategoryFilters();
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
    _setLabels((prev) => ({ ...prev, [newId]: { x, y, text: "", isEditing: true } }));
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
    const midX      = (x1 + x2) / 2;
    const midY      = (y1 + y2) / 2;
    const edgeLen   = Math.sqrt((x2 - x1) ** 2 + (y2 - y1) ** 2);
    // Base curvature + per-edge offset to fan out multi-tx edges
    const baseCurve   = Math.min(edgeLen * 0.18, 50);
    const totalOffset = baseCurve + curveOffset;
    const nx = -(y2 - y1) / (edgeLen || 1) * totalOffset;
    const ny =  (x2 - x1) / (edgeLen || 1) * totalOffset;
    if (curveOffset !== 0) {
      const baseAngle  = Math.atan2(dy, dx);
      const angleShift = (curveOffset / 200) * 0.4;
      const rx1 = source.x + (Math.cos(baseAngle + angleShift) * rSrc);
      const ry1 = source.y + (Math.sin(baseAngle + angleShift) * rSrc);
      const rx2 = target.x - (Math.cos(baseAngle + angleShift) * rTgt);
      const ry2 = target.y - (Math.sin(baseAngle + angleShift) * rTgt);
      // Recompute mid + perpendicular from the ROTATED endpoints so the control
      // point is consistent with the actual path ends. Using the un-rotated
      // midX/nx here left the endpoint tangent skewed, which made the arrowhead
      // land off the node boundary and rotate against the curve on fanned edges.
      const rMidX = (rx1 + rx2) / 2;
      const rMidY = (ry1 + ry2) / 2;
      const rLen  = Math.sqrt((rx2 - rx1) ** 2 + (ry2 - ry1) ** 2) || 1;
      const rnx   = -(ry2 - ry1) / rLen * totalOffset;
      const rny   =  (rx2 - rx1) / rLen * totalOffset;
      return `M ${rx1} ${ry1} Q ${rMidX + rnx} ${rMidY + rny} ${rx2} ${ry2}`;
    }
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
    const midX      = (x1 + x2) / 2;
    const midY      = (y1 + y2) / 2;
    const edgeLen   = Math.sqrt((x2 - x1) ** 2 + (y2 - y1) ** 2);
    const baseCurve = Math.min(edgeLen * 0.18, 50);
    const curvature = baseCurve + curveOffset;
    const nx = -(y2 - y1) / (edgeLen || 1) * curvature;
    const ny =  (x2 - x1) / (edgeLen || 1) * curvature;
    const cpX = midX + nx;
    const cpY = midY + ny;
    return {
      x: 0.25 * x1 + 0.5 * cpX + 0.25 * x2,
      y: 0.25 * y1 + 0.5 * cpY + 0.25 * y2,
    };
  }

  function buildGraph(svgEl, width, height) {
    if (!svgEl || !edges || edges.length === 0) return () => {};
    svgEl.__graphId = (svgEl.__graphId || 0) + 1;

    console.log("[TraceGraph] buildGraph called with", { width, height, edgesCount: edges.length, nodesCount: nodes.length, seedAddress });

    // FIX 3: Normalize seed address to lowercase for consistent comparison
    // Addresses may be checksummed or mixed-case from different sources
    const seed = (seedAddress || "").toLowerCase();
    console.log(`[TraceGraph] Seed address normalized to: ${seed}`);

    // Fix 2: build address → node_type lookup from backend-supplied nodes array
    const nodeTypeMap = new Map(nodes.map((n) => [n.id, n.node_type]));
    // Build address → label lookup for wallet identification
    const labelMap = new Map(nodes.map((n) => [n.id, n.label || ""]));

    // Build direction map: which side of the seed each node belongs to.
    // forward = outgoing (RIGHT), backward = incoming (LEFT)
    // Nodes appearing in both directions get "both" (stay near center).
    const nodeDirMap = new Map();
    for (const e of edges) {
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
    const hasBothDirs = [...new Set(edges.map(e => e.traceDir))].filter(Boolean).length > 1;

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
      links.push({ source: e.from, target: e.to, weight: w,
                   tx_hash: e.tx_hash || "", block_time: e.block_time || "",
                   traceDir: e.traceDir || "forward" });
    }

    // Assign curvature offsets to links that share the same (from, to) pair.
    // Multiple transactions between the same addresses fan out visually.
    const MULTI_TX_SPACING = 55;  // px between adjacent curves
    const pairCount = new Map();
    links.forEach(link => {
      const key = `${link.source}|${link.target}`;
      pairCount.set(key, (pairCount.get(key) || 0) + 1);
    });
    const pairIndex = new Map();
    links.forEach(link => {
      const key   = `${link.source}|${link.target}`;
      const total = pairCount.get(key);
      const idx   = pairIndex.get(key) || 0;
      pairIndex.set(key, idx + 1);
      // Distribute offsets symmetrically: single edge offset=0, pairs fan ±14px, etc.
      link.curveOffset = total > 1
        ? (idx - (total - 1) / 2) * MULTI_TX_SPACING
        : 0;
    });

    const graphNodes = Array.from(nodeMap.values());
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

    const maxW = Math.max(...links.map((l) => l.weight), 1);
    const wScale = d3.scaleLinear().domain([0, maxW]).range([1, 5]);

    const link = g.append("g").selectAll("path").data(links).join("path")
      .attr("fill",         "none")
      .attr("stroke",       (d) => edgeStroke(d, hasBothDirs))
      .attr("marker-end",   (d) => markerUrlFor(d, hasBothDirs, svgEl.__graphId))
      .attr("stroke-width", (d) => wScale(d.weight))
      .attr("stroke-opacity", (d) => {
        const srcId = typeof d.source === "string" ? d.source : d.source?.id;
        const tgtId = typeof d.target === "string" ? d.target : d.target?.id;
        const total = pairCount.get(`${srcId}|${tgtId}`) || 1;
        return total > 1 ? 0.7 : 1.0;
      });

    link.attr("id", (d, i) => `ep-${svgEl.__graphId}-${i}`);

    // ENHANCEMENT 2: hover tooltip — use per-link tx_hash stored on datum
    // (edges.find() would match the wrong row when multiple txs share the same pair)
    link.append("title").text((d) => {
      const tx = d.tx_hash ? `\n${d.tx_hash}` : "";
      return `${d.weight} ETH${tx}`;
    });

    // ENHANCEMENT 2: formatted edge amount labels with a dark halo so
    // they stay readable over edges (SVG text has no background fill)
    const edgeLabel = g.append("g").selectAll("text").data(links).join("text")
      .attr("text-anchor",  "middle")
      .attr("stroke",       "#060A14")
      .attr("stroke-width", 3)
      .attr("paint-order",  "stroke")
      .style("pointer-events", "none")
      .each(function(d) {
        const el = d3.select(this);

        // Line 1: ETH amount
        el.append("tspan")
          .attr("x", 0).attr("dy", 0)
          .attr("fill",        "#94A3B8")
          .attr("font-size",   10)
          .attr("font-family", "monospace")
          .attr("font-weight", 500)
          .text(formatEdgeAmount(d.weight, "ETH"));

        // Line 2: date from per-link block_time (avoids ambiguous edges.find())
        if (d.block_time) {
          const dt = new Date(
            typeof d.block_time === "number"
              ? d.block_time * 1000
              : d.block_time
          );
          const dateStr = dt.toLocaleDateString("en-GB", {
            day:   "2-digit",
            month: "short",
            year:  "2-digit",
          });
          el.append("tspan")
            .attr("x", 0).attr("dy", "1.3em")
            .attr("fill",        "#94A3B8")
            .attr("font-size",   8)
            .attr("font-family", "monospace")
            .text(dateStr);
        }
      });

    const flowDots = g.append("g")
      .attr("class", "flow-dots")
      .selectAll("g")
      .data(links)
      .join("g")
      .style("pointer-events", "none");

    flowDots.each(function(d, i) {
      const dotColor = hasBothDirs
        ? (d.traceDir === "backward" ? "#5DADE2" : "#85C1E9")
        : "#64A4C4";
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
      edgeLabel.each(function(linkData) {
        const src   = linkData.source;
        const tgt   = linkData.target;
        const srcId = typeof src === "object" ? src.id : src;
        const tgtId = typeof tgt === "object" ? tgt.id : tgt;
        if (srcId === draggedNode.id || tgtId === draggedNode.id) {
          const sourceNode = typeof src === "object" ? src : graphNodes.find(n => n.id === srcId);
          const targetNode = typeof tgt === "object" ? tgt : graphNodes.find(n => n.id === tgtId);
          const mid = bezierMidpoint(sourceNode, targetNode, rScale, linkData.curveOffset || 0);
          d3.select(this).attr("transform", `translate(${mid.x}, ${mid.y})`);
        }
      });
    }

    const node = g.append("g").selectAll("circle").data(graphNodes).join("circle")
      .attr("r", (d) => rScale(d.totalEth))
      .attr("fill", (d) =>
        MARK_COLORS[marks[d.id]] ||
        nodeColor(d.id, seedAddress, nodeTypeMap.get(d.id) || "unknown")) // Fix 2 + analyst marks
      .attr("fill-opacity", 0.85)
      // ENHANCEMENT 5: sanctioned nodes get a prominent orange border
      .attr("stroke", (d) => (nodeTypeMap.get(d.id) === "sanctioned" ? "#F97316" : "#0f1524"))
      .attr("stroke-width", (d) => (nodeTypeMap.get(d.id) === "sanctioned" ? 3 : 1.5))
      .style("cursor", "pointer")
      .on("click", (_, d) => onNodeClick?.(d.id))
      // NEW: Phase D — reveal the inline "+" expander on node hover
      .on("mouseenter.exp", (_, d) => showExpander({ id: d.id, x: d.x, y: d.y, r: rScale(d.totalEth) }))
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
              console.log(`[D3 Drag] DRAG node ${d.id.slice(0,6)}: moved to (${coords[0].toFixed(1)}, ${coords[1].toFixed(1)}), fx=${d.fx.toFixed(1)}, fy=${d.fy.toFixed(1)}`);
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
      edgeLabel.attr("transform", (d) => {
        const mid = bezierMidpoint(d.source, d.target, rScale, d.curveOffset || 0);
        return `translate(${mid.x}, ${mid.y})`;
      });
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
    selRef.current = { node, link, label, labelRect, edgeLabel, badge, sanctText, entityBadge, nodeTypeMap, seed };
    applyCategoryFilters();

    return () => {
      sim.stop();
      if (pulseTimer) clearInterval(pulseTimer);
    };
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

  // ── Category filter overlay (bottom-left of graph canvas) ─────────
  const FilterBar = () => (
    <div style={{ position: "absolute", bottom: "10px", left: "10px", zIndex: 20, display: "flex", gap: "4px" }}>
      {CATEGORY_FILTERS.map(({ id, label, color }) => {
        const hidden = hiddenCategories.has(id);
        return (
          <button
            key={id}
            onClick={() => toggleCategory(id)}
            title={hidden ? `Show ${label} nodes` : `Hide ${label} nodes`}
            style={{
              fontFamily:    "monospace",
              fontSize:      "10px",
              letterSpacing: "0.06em",
              fontWeight:    700,
              padding:       "3px 9px",
              borderRadius:  "2px",
              cursor:        "pointer",
              background:    hidden ? "transparent" : color,
              color:         hidden ? "#64748B" : "#fff",
              border:        `1px solid ${hidden ? "#334155" : color}`,
            }}
          >
            {label.toUpperCase()}
          </button>
        );
      })}
    </div>
  );

  // ── Right-click context menu ───────────────────────────────────────
  const MENU_W = 232, MENU_H = 268;
  const menuX = contextMenu.x + MENU_W > window.innerWidth  ? contextMenu.x - MENU_W : contextMenu.x;
  const menuY = contextMenu.y + MENU_H > window.innerHeight ? contextMenu.y - MENU_H : contextMenu.y;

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
        {contextMenu.nodeId ? `${contextMenu.nodeId.slice(0, 6)}...${contextMenu.nodeId.slice(-4)}` : ""}
        {contextMenu.nodeLabel && (
          <span style={{ display: "block", color: "#F59E0B", fontSize: "10px", marginTop: "2px" }}>
            {contextMenu.nodeLabel}
          </span>
        )}
      </div>
      <MenuItem onClick={() => { onNodeClick?.(contextMenu.nodeId); closeMenu(); }}>
        🔍 Investigate address
      </MenuItem>
      <MenuItem onClick={() => { onTrace?.(contextMenu.nodeId, "forward"); closeMenu(); }}>
        → Trace forward from here
      </MenuItem>
      <MenuItem onClick={() => { onTrace?.(contextMenu.nodeId, "backward"); closeMenu(); }}>
        ← Trace backward from here
      </MenuItem>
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
    </div>
  );

  // ── NEW: Phase C — tool-palette actions (drive the live graph via graphApiRef) ──
  const addNoteLabel = () => {
    const newId = `label_${labelIdRef.current++}`;
    _setLabels(prev => ({ ...prev, [newId]: { x: 400, y: 250, text: "", isEditing: true } }));
  };

  const fitToView = () => {
    const api = graphApiRef.current; if (!api) return;
    const { svg, zoom, nodes, width, height } = api;
    const xs = nodes.map(n => n.x).filter(Number.isFinite);
    const ys = nodes.map(n => n.y).filter(Number.isFinite);
    if (!xs.length) return;
    const minX = Math.min(...xs), maxX = Math.max(...xs);
    const minY = Math.min(...ys), maxY = Math.max(...ys);
    const pad = 80;
    const gw = (maxX - minX) + pad * 2, gh = (maxY - minY) + pad * 2;
    const k = Math.max(0.2, Math.min(2, 0.95 / Math.max(gw / width, gh / height)));
    const tx = width / 2 - k * (minX + maxX) / 2;
    const ty = height / 2 - k * (minY + maxY) / 2;
    svg.transition().duration(450).call(zoom.transform, d3.zoomIdentity.translate(tx, ty).scale(k));
  };

  const recenterOnSeed = () => {
    const api = graphApiRef.current; if (!api) return;
    const { svg, zoom, nodes, width, height, seed } = api;
    const s = nodes.find(n => (n.id || "").toLowerCase() === seed);
    if (!s || !Number.isFinite(s.x)) return;
    svg.transition().duration(450).call(zoom.transform,
      d3.zoomIdentity.translate(width / 2 - s.x, height / 2 - s.y).scale(1));
  };

  const searchNode = (q) => {
    const api = graphApiRef.current; if (!api) return false;
    const t = (q || "").trim().toLowerCase(); if (!t) return false;
    const { svg, zoom, nodes, width, height, rScale } = api;
    const hit = nodes.find(n => (n.id || "").toLowerCase().includes(t));
    if (!hit || !Number.isFinite(hit.x)) return false;
    svg.transition().duration(450).call(zoom.transform,
      d3.zoomIdentity.translate(width / 2 - hit.x * 1.6, height / 2 - hit.y * 1.6).scale(1.6));
    if (selRef.current?.node) {
      selRef.current.node.filter(d => d.id === hit.id)
        .transition().duration(180).attr("r", d => rScale(d.totalEth) + 9)
        .transition().duration(420).attr("r", d => rScale(d.totalEth));
    }
    return true;
  };

  const exportPng = () => {
    const api = graphApiRef.current; if (!api) return;
    const svgEl = api.svg.node();
    const W = svgEl.clientWidth || api.width;
    const H = svgEl.clientHeight || api.height;
    const c = document.createElement("canvas");
    c.width = W; c.height = H;
    const ctx = c.getContext("2d");
    ctx.fillStyle = "#060a14"; ctx.fillRect(0, 0, W, H);
    // overlay annotations live in screen space = translate(zoomXY) scale(zoomK),
    // the SAME transform baked into the rasterised SVG's <g>, so they line up.
    const k = zoomK, tx = zoomXY.x, ty = zoomXY.y;

    const finalize = () => {
      // note labels — a dark chip with a blue accent bar + the text
      Object.values(_labels || {}).forEach((lb) => {
        if (lb.isEditing || !lb.text) return;
        const x = tx + lb.x * k, y = ty + lb.y * k, fs = 12 * k, padX = 8 * k, h = 20 * k;
        ctx.font = `${fs}px monospace`;
        const tw = ctx.measureText(lb.text).width;
        ctx.fillStyle = "rgba(15,23,42,0.88)"; ctx.fillRect(x, y, tw + padX * 2, h);
        ctx.fillStyle = "#3B82F6"; ctx.fillRect(x, y, 2 * k, h);
        ctx.fillStyle = "#e2e8f0"; ctx.textBaseline = "middle";
        ctx.fillText(lb.text, x + padX, y + h / 2);
      });
      const a = document.createElement("a");
      a.href = c.toDataURL("image/png");
      a.download = `trace_${(seedAddress || "graph").slice(0, 10)}.png`;
      a.click();
    };

    const drawOverlayImages = () => {
      const entries = Object.values(images || {});
      if (!entries.length) { finalize(); return; }
      let pending = entries.length;
      const done = () => { if (--pending === 0) finalize(); };
      entries.forEach((im) => {
        const i = new Image();
        i.onload = () => { ctx.drawImage(i, tx + im.x * k, ty + im.y * k, im.w * k, im.h * k); done(); };
        i.onerror = done;
        i.src = im.src;
      });
    };

    const xml = new XMLSerializer().serializeToString(svgEl);
    const svgImg = new Image();
    svgImg.onload = () => { ctx.drawImage(svgImg, 0, 0, W, H); drawOverlayImages(); };
    svgImg.onerror = () => { console.warn("[TraceGraph] PNG export failed to rasterise SVG"); drawOverlayImages(); };
    svgImg.src = "data:image/svg+xml;base64," + btoa(unescape(encodeURIComponent(xml)));
  };

  const zoomBy = (factor) => {
    const api = graphApiRef.current; if (!api) return;
    api.svg.transition().duration(180).call(api.zoom.scaleBy, factor);
  };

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
    setPinsVer((v) => v + 1); // record pin change for undo history
  };

  return (
    <>
      {contextMenuEl}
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
          <Legend direction={direction} />
          <div className="flex-1 overflow-hidden relative" ref={containerExpandRef}>
            <Toolbar
              onFit={fitToView} onRecenter={recenterOnSeed} onSearch={searchNode}
              onScreenshot={exportPng} onAddImage={onAddImageClick}
            onUndo={undo} onRedo={redo} canUndo={canUndo} canRedo={canRedo}
              onAddLabel={addNoteLabel}
            />
            <Minimap
              key={`mini-x-${graphNonce}`}
              nodes={graphApiRef.current?.nodes} seed={(seedAddress || "").toLowerCase()}
              width={graphApiRef.current?.width} height={graphApiRef.current?.height}
              zoomK={zoomK} zoomX={zoomXY.x} zoomY={zoomXY.y}
              onZoomIn={() => zoomBy(1.25)} onZoomOut={() => zoomBy(1 / 1.25)}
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
                <div key={labelId} style={{ pointerEvents: "auto" }}>
                  <CustomLabel
                    id={labelId}
                    label={label}
                    setLabels={_setLabels}
                    zoomScale={zoomK}
                  />
                </div>
              ))}
              {Object.entries(images).map(([imgId, img]) => (
                <div key={imgId} style={{ pointerEvents: "auto" }}>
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

        <Legend />

        <div
          ref={containerRef}
          style={{ width: "100%", height: 500, position: "relative" }}
        >
          <Toolbar
            onFit={fitToView} onRecenter={recenterOnSeed} onSearch={searchNode}
            onScreenshot={exportPng} onAddImage={onAddImageClick}
            onUndo={undo} onRedo={redo} canUndo={canUndo} canRedo={canRedo}
            onAddLabel={addNoteLabel}
          />
          <Minimap
            key={`mini-n-${graphNonce}`}
            nodes={graphApiRef.current?.nodes} seed={(seedAddress || "").toLowerCase()}
            width={graphApiRef.current?.width} height={graphApiRef.current?.height}
            zoomK={zoomK} zoomX={zoomXY.x} zoomY={zoomXY.y}
            onZoomIn={() => zoomBy(1.25)} onZoomOut={() => zoomBy(1 / 1.25)}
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
              <div key={labelId} style={{ pointerEvents: "auto" }}>
                <CustomLabel
                  id={labelId}
                  label={label}
                  setLabels={_setLabels}
                  zoomScale={zoomK}
                />
              </div>
            ))}
            {Object.entries(images).map(([imgId, img]) => (
              <div key={imgId} style={{ pointerEvents: "auto" }}>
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
