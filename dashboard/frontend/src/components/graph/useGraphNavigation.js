/**
 * useGraphNavigation.js
 * Graph viewport control functions extracted from TraceGraph.jsx.
 * All functions operate on graphApiRef.current — safe to call any time
 * the graph is mounted.
 */
import * as d3 from "d3";

export function useGraphNavigation(graphApiRef) {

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
    const tx = width  / 2 - k * (minX + maxX) / 2;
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

  const zoomBy = (factor) => {
    const api = graphApiRef.current; if (!api) return;
    api.svg.transition().duration(180).call(api.zoom.scaleBy, factor);
  };

  const handleMinimapViewportChange = ({ k, x, y, animate }) => {
    const api = graphApiRef.current; if (!api) return;
    const newTransform = d3.zoomIdentity.translate(x, y).scale(k);
    if (animate) {
      api.svg.transition().duration(250).call(api.zoom.transform, newTransform);
    } else {
      api.svg.call(api.zoom.transform, newTransform);
    }
  };

  const searchNode = (q) => {
    const api = graphApiRef.current; if (!api) return false;
    const t = (q || "").trim().toLowerCase(); if (!t) return false;
    const { svg, zoom, nodes, width, height } = api;
    const hit = nodes.find(n => (n.id || "").toLowerCase().includes(t));
    if (!hit || !Number.isFinite(hit.x)) return false;
    svg.transition().duration(450).call(zoom.transform,
      d3.zoomIdentity.translate(width / 2 - hit.x * 1.6, height / 2 - hit.y * 1.6).scale(1.6));
    return true;
  };

  return { fitToView, recenterOnSeed, zoomBy, handleMinimapViewportChange, searchNode };
}
