import { useEffect, useRef, useState } from "react";

// Phase C — Undo/Redo for canvas annotations (labels, images, pins).
// Captures one snapshot per discrete annotation change (drag/resize fire once on
// stop) and restores on undo/redo. Triggers: Ctrl/Cmd+Z = undo, Ctrl/Cmd+Y = redo.
// Returns { undo, redo, canUndo, canRedo, recordPinChange }; call recordPinChange()
// from the pin toggle so pin changes enter the history.
export default function useAnnotationHistory({
  labels, setLabels, images, setImages, graphApiRef, renderPinsRef, persistPositionsRef,
}) {
  const histRef = useRef({ stack: [], pos: -1, until: 0 });
  const [histVer, setHistVer] = useState(0); // forces re-render so canUndo/canRedo refresh
  const [pinsVer, setPinsVer] = useState(0); // bumped on pin toggle so history captures it

  const snapAnnotations = () => ({
    labels: JSON.parse(JSON.stringify(labels || {})),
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
    setLabels(snap.labels || {});
    setImages(snap.images || {});
    applyPins(snap.pins || []);
  };

  // capture one snapshot per discrete annotation change
  useEffect(() => {
    const h = histRef.current;
    if (Date.now() < h.until) return; // skip restore-induced changes
    h.stack = h.stack.slice(0, h.pos + 1);
    h.stack.push(snapAnnotations());
    if (h.stack.length > 60) h.stack.shift();
    h.pos = h.stack.length - 1;
    setHistVer((v) => v + 1);
  }, [labels, images, pinsVer]); // eslint-disable-line react-hooks/exhaustive-deps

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

  return {
    undo,
    redo,
    canUndo: histRef.current.pos > 0,
    canRedo: histRef.current.pos < histRef.current.stack.length - 1,
    recordPinChange: () => setPinsVer((v) => v + 1),
  };
}
