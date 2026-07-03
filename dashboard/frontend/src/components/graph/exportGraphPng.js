// Phase C — Screenshot. Rasterises the graph SVG to a PNG, then composites the
// HTML-overlay annotations (evidence images + note labels) on top at their
// on-screen positions — overlay space = translate(zoomXY) scale(zoomK), the same
// transform baked into the SVG's <g>, so they line up.
//
// NEW: ReportGeneration — resolves with the PNG data URL so callers (e.g. the
// "Generate report" action) can capture the same rasterised graph without
// triggering a file download. `download` defaults to true, so the existing
// screenshot-button call site is unaffected; pass `download: false` to only
// get the data URL back.
export default function exportGraphPng({ graphApiRef, zoomK, zoomXY, labels, images, seedAddress, download = true }) {
  return new Promise((resolve) => {
    const api = graphApiRef.current; if (!api) { resolve(null); return; }
    const svgEl = api.svg.node();
    const W = svgEl.clientWidth || api.width;
    const H = svgEl.clientHeight || api.height;
    const c = document.createElement("canvas");
    c.width = W; c.height = H;
    const ctx = c.getContext("2d");
    ctx.fillStyle = "#060a14"; ctx.fillRect(0, 0, W, H);
    const k = zoomK, tx = zoomXY.x, ty = zoomXY.y;

    const finalize = () => {
      // note labels — a dark chip with a blue accent bar + the text
      Object.values(labels || {}).forEach((lb) => {
        if (lb.isEditing || !lb.text) return;
        const x = tx + lb.x * k, y = ty + lb.y * k, fs = 12 * k, padX = 8 * k, h = 20 * k;
        ctx.font = `${fs}px monospace`;
        const tw = ctx.measureText(lb.text).width;
        ctx.fillStyle = "rgba(15,23,42,0.88)"; ctx.fillRect(x, y, tw + padX * 2, h);
        ctx.fillStyle = "#3B82F6"; ctx.fillRect(x, y, 2 * k, h);
        ctx.fillStyle = "#e2e8f0"; ctx.textBaseline = "middle";
        ctx.fillText(lb.text, x + padX, y + h / 2);
      });
      const dataUrl = c.toDataURL("image/png");
      if (download) {
        const a = document.createElement("a");
        a.href = dataUrl;
        a.download = `trace_${(seedAddress || "graph").slice(0, 10)}.png`;
        a.click();
      }
      resolve(dataUrl);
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
  });
}
