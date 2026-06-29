// Bottom-right overview + zoom control for the trace graph. Interactive v2: shows
// every node as a dot (seed cyan, others slate) with an amber rectangle marking the
// part of the graph currently in view, plus a monospace zoom-% readout with − / +
// steppers. Click the background to centre the viewport on that location; drag the
// amber rectangle to pan the main graph in real time. Reads node positions from the
// parent's live graph handle.
import { useRef } from "react";

const MW = 200;   // was 168 — slightly wider
const MH = 140;   // was 116 — slightly taller
const PAD = 10;   // was 8

export default function Minimap({
  nodes, seed, width, height, zoomK, zoomX, zoomY,
  onZoomIn, onZoomOut, onViewportChange,   // NEW: onViewportChange
}) {
  const dragRef = useRef(null);
  // dragRef.current = null | { pointerId, startMX, startMY, startVX0, startVY0, didDrag }

  const pts = (nodes || []).filter((n) => Number.isFinite(n.x) && Number.isFinite(n.y));
  if (!pts.length) return null;

  const xs = pts.map((n) => n.x), ys = pts.map((n) => n.y);
  let minX = Math.min(...xs), maxX = Math.max(...xs);
  let minY = Math.min(...ys), maxY = Math.max(...ys);
  // guard against a zero-size span (single node / colinear)
  if (maxX - minX < 1) { minX -= 50; maxX += 50; }
  if (maxY - minY < 1) { minY -= 50; maxY += 50; }
  const gw = maxX - minX, gh = maxY - minY;
  const k = Math.min((MW - PAD * 2) / gw, (MH - PAD * 2) / gh);
  // centre the scaled graph inside the minimap
  const ox = (MW - gw * k) / 2, oy = (MH - gh * k) / 2;
  const sx = (x) => ox + (x - minX) * k;
  const sy = (y) => oy + (y - minY) * k;
  // inverse converters: minimap-space → graph-space (for click-to-jump)
  const gx = (mx) => minX + (mx - ox) / k;
  const gy = (my) => minY + (my - oy) / k;

  // Current viewport in graph-space = inverse of the live d3 zoom transform.
  const t = { k: zoomK || 1, x: zoomX || 0, y: zoomY || 0 };
  const vx0 = (-t.x) / t.k, vy0 = (-t.y) / t.k;
  const vw = (width || 0) / t.k, vh = (height || 0) / t.k;

  // Clamped minimap rect (don't let rect extend outside minimap bounds)
  const rx = Math.max(0, Math.min(MW, sx(vx0)));
  const ry = Math.max(0, Math.min(MH, sy(vy0)));
  const rw = Math.max(4, Math.min(MW - rx, vw * k));
  const rh = Math.max(4, Math.min(MH - ry, vh * k));

  const handleSvgClick = (e) => {
    if (!onViewportChange) return;
    // Ignore if this was the end of a drag (moved more than 3px)
    if (dragRef.current?.didDrag) return;

    const svgEl = e.currentTarget;
    const rect = svgEl.getBoundingClientRect();
    const mx = e.clientX - rect.left;
    const my = e.clientY - rect.top;

    // Graph-space point the user clicked
    const clickGX = gx(mx);
    const clickGY = gy(my);

    // New transform: center viewport on that graph-space point
    const newK = t.k;
    const newX = (width || 0) / 2 - clickGX * newK;
    const newY = (height || 0) / 2 - clickGY * newK;

    onViewportChange({ k: newK, x: newX, y: newY, animate: true });
  };

  const handleRectPointerDown = (e) => {
    e.stopPropagation();   // don't fire SVG click
    e.currentTarget.setPointerCapture(e.pointerId);
    dragRef.current = {
      pointerId: e.pointerId,
      startMX: e.clientX,
      startMY: e.clientY,
      startVX0: vx0,   // graph-space viewport origin at drag start
      startVY0: vy0,
      didDrag: false,
    };
  };

  const handleRectPointerMove = (e) => {
    const d = dragRef.current;
    if (!d || !onViewportChange) return;

    const dmx = e.clientX - d.startMX;   // delta in minimap pixels
    const dmy = e.clientY - d.startMY;

    if (Math.abs(dmx) + Math.abs(dmy) > 3) d.didDrag = true;

    // Convert minimap-pixel delta to graph-space delta
    const dgx = dmx / k;   // k is the minimap scale factor
    const dgy = dmy / k;

    // New viewport origin in graph-space
    const newVX0 = d.startVX0 + dgx;
    const newVY0 = d.startVY0 + dgy;

    // Convert back to D3 transform values
    const newX = -newVX0 * t.k;
    const newY = -newVY0 * t.k;

    onViewportChange({ k: t.k, x: newX, y: newY, animate: false });
  };

  const handleRectPointerUp = () => {
    dragRef.current = null;
  };

  const pct = Math.round((zoomK || 1) * 100);
  const stepBtn = {
    width: 22, height: 20, display: "flex", alignItems: "center", justifyContent: "center",
    background: "transparent", border: "none", cursor: "pointer",
    color: "var(--text-secondary)", fontFamily: "var(--font-mono)", fontSize: "0.8rem", lineHeight: 1, padding: 0,
  };

  return (
    <div
      style={{
        position: "absolute", right: 12, bottom: 12, zIndex: 30,
        background: "rgba(19,22,32,0.85)", backdropFilter: "blur(4px)",
        border: "1px solid var(--border-normal)", borderRadius: 5, padding: 5,
        userSelect: "none",
      }}
    >
      <svg
        width={MW} height={MH}
        style={{
          display: "block", borderRadius: 3,
          background: "rgba(6,10,20,0.6)",
          cursor: "crosshair",   // indicate clickable background
        }}
        onClick={handleSvgClick}
      >
        {pts.map((n, i) => {
          const isSeed = (n.id || "").toLowerCase() === seed;
          return (
            <circle key={i}
              cx={sx(n.x)} cy={sy(n.y)}
              r={isSeed ? 2.8 : 1.8}
              fill={isSeed ? "var(--accent-cyan)" : "#64748b"}
              opacity={isSeed ? 1 : 0.75}
              style={{ pointerEvents: "none" }}
            />
          );
        })}
        <rect
          x={rx} y={ry} width={rw} height={rh}
          fill="rgba(232,152,32,0.08)"
          stroke="var(--accent-amber)"
          strokeWidth="1.5"
          style={{ cursor: "grab" }}
          onPointerDown={handleRectPointerDown}
          onPointerMove={handleRectPointerMove}
          onPointerUp={handleRectPointerUp}
          onPointerCancel={handleRectPointerUp}
        />
      </svg>
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginTop: 4, padding: "0 2px" }}>
        <button title="Zoom out" aria-label="Zoom out" style={stepBtn} onClick={onZoomOut}
          onMouseEnter={(e) => e.currentTarget.style.color = "var(--accent-amber)"}
          onMouseLeave={(e) => e.currentTarget.style.color = "var(--text-secondary)"}>−</button>
        <span style={{ fontFamily: "var(--font-mono)", fontSize: "0.58rem", letterSpacing: "0.08em", color: "var(--text-secondary)" }}>
          {pct}%
        </span>
        <button title="Zoom in" aria-label="Zoom in" style={stepBtn} onClick={onZoomIn}
          onMouseEnter={(e) => e.currentTarget.style.color = "var(--accent-amber)"}
          onMouseLeave={(e) => e.currentTarget.style.color = "var(--text-secondary)"}>+</button>
      </div>
    </div>
  );
}
