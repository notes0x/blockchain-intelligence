import { useEffect, useRef, useState } from "react";

// Phase C — Add Image: evidence images stored SERVER-SIDE (durable + shared).
// Uploads to dashboard/evidence/<seed>/; a per-trace manifest holds each image's
// on-canvas layout. State carries the server URL, not base64. Returns the image
// map + setter (for rendering/history), the hidden-input ref, and the two
// handlers the toolbar/file-input wire to.
//
// `restore` (optional) — { images, key } | null. When a case snapshot is
// reopened, the snapshot's own image map is authoritative: we show exactly
// those images and do NOT touch the shared per-wallet manifest (neither load
// it, which would leak newer images backward, nor persist to it, which would
// overwrite the live bucket with old snapshot data). `key` must be unique per
// reopen so the same snapshot can be restored more than once.
export default function useEvidenceImages(seedAddress, restore = null) {
  const imageInputRef = useRef(null);
  const imagesReadyRef = useRef(false);   // gate persistence until the load completes
  const imagesSaveTimer = useRef(null);
  const restoreActiveRef = useRef(false); // true while showing a reopened snapshot
  const lastRestoreKeyRef = useRef(null);
  const [images, setImages] = useState({});

  // Source the image map on seed change OR snapshot reopen. A reopen is detected
  // by a new restore.key; it wins over the shared manifest and marks the view as
  // "restored" so we stop syncing with the shared bucket.
  useEffect(() => {
    if (restore && restore.key && restore.key !== lastRestoreKeyRef.current) {
      lastRestoreKeyRef.current = restore.key;
      restoreActiveRef.current = true;
      imagesReadyRef.current = false;
      setImages(restore.images || {});
      imagesReadyRef.current = true;
      return;
    }

    // Normal / fresh trace: load the shared per-wallet manifest.
    restoreActiveRef.current = false;
    const seed = (seedAddress || "").toLowerCase();
    imagesReadyRef.current = false;
    if (!seed) { setImages({}); imagesReadyRef.current = true; return; }
    fetch(`/api/trace/evidence/${seed}/manifest`)
      .then((r) => (r.ok ? r.json() : { images: {} }))
      .then((d) => { setImages(d.images || {}); imagesReadyRef.current = true; })
      .catch(() => { setImages({}); imagesReadyRef.current = true; });
  }, [seedAddress, restore?.key]);

  // persist layout (positions/sizes) to the server when images change (debounced)
  useEffect(() => {
    if (!imagesReadyRef.current) return;          // skip the load-induced change
    if (restoreActiveRef.current) return;         // a reopened snapshot never writes the shared manifest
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
        [data.id]: { src: data.url, filename: data.filename, x: 360, y: 200, w: Math.round(dim.w * ds), h: Math.round(dim.h * ds), createdAt: Date.now() },
      }));
    } catch (err) {
      console.warn("[TraceGraph] evidence upload error", err);
    }
  };

  return { images, setImages, imageInputRef, onAddImageClick, onImageFile };
}
