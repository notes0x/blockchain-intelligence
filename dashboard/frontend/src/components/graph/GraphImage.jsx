import { useState } from "react";
import { Rnd } from "react-rnd";

// Phase C — Add Image. An evidence image annotation on the canvas: draggable +
// resizable (react-rnd), aspect-locked, hover-delete. Lives in the same
// zoom-synced overlay as the note labels, so it pans/scales with the graph.
export default function GraphImage({ id, img, setImages, zoomScale = 1 }) {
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
