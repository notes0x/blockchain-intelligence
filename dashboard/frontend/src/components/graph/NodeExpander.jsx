import { useState } from "react";

// Phase D — inline node expander. On node hover a "+" appears; hovering it
// reveals ← in / ↔ both / → out, each firing a one-hop merge-trace from that node.
export default function NodeExpander({ screenX, screenY, rScreen, onExpand, onEnter, onLeave }) {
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
