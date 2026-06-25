import { useEffect, useRef, useState } from "react";

// Phase C — Add Image: evidence images stored SERVER-SIDE (durable + shared).
// Uploads to dashboard/evidence/<seed>/; a per-trace manifest holds each image's
// on-canvas layout. State carries the server URL, not base64. Returns the image
// map + setter (for rendering/history), the hidden-input ref, and the two
// handlers the toolbar/file-input wire to.
export default function useEvidenceImages(seedAddress) {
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

  return { images, setImages, imageInputRef, onAddImageClick, onImageFile };
}
