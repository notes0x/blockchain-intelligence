// Bottom-right overview + zoom control for the trace graph. Static v1: shows
// every node as a dot (seed cyan, others slate) with an amber rectangle marking
// the part of the graph currently in view, plus a monospace zoom-% readout with
// − / + steppers. Reads node positions from the parent's live graph handle.
const MW = 168, MH = 116, PAD = 8;

export default function Minimap({ nodes, seed, width, height, zoomK, zoomX, zoomY, onZoomIn, onZoomOut }) {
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

  // Current viewport in graph-space = inverse of the live d3 zoom transform.
  const t = { k: zoomK || 1, x: zoomX || 0, y: zoomY || 0 };
  const vx0 = (-t.x) / t.k, vy0 = (-t.y) / t.k;
  const vw = (width || 0) / t.k, vh = (height || 0) / t.k;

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
      <svg width={MW} height={MH} style={{ display: "block", borderRadius: 3, background: "rgba(6,10,20,0.6)" }}>
        {pts.map((n, i) => {
          const isSeed = (n.id || "").toLowerCase() === seed;
          return <circle key={i} cx={sx(n.x)} cy={sy(n.y)} r={isSeed ? 2.4 : 1.6}
            fill={isSeed ? "var(--accent-cyan)" : "#64748b"} opacity={isSeed ? 1 : 0.75} />;
        })}
        <rect
          x={sx(vx0)} y={sy(vy0)} width={Math.max(2, vw * k)} height={Math.max(2, vh * k)}
          fill="rgba(232,152,32,0.08)" stroke="var(--accent-amber)" strokeWidth="1"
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
