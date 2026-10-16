import { useState, useEffect, useRef } from "react";
import { useActiveCase } from "../ActiveCaseContext.jsx";
import { FolderIcon } from "./Icons.jsx";

/**
 * ActiveCaseIndicator — header control for ActiveCaseContext. Shows "No
 * active case" when unset; otherwise the case name (+ id). Click opens a
 * picker over existing cases (from /api/cases, fetched lazily on first
 * open) with a "Clear active case" action when one is set.
 *
 * NEW: ActiveCase — cases need the DB; under L2_AVAILABLE=false or an empty
 * cases table, the picker just shows "no cases available" rather than
 * erroring, and the button itself always renders (worst case: an always-
 * empty picker, never a crash).
 */
const M = { fontFamily: "var(--font-mono)" };

export default function ActiveCaseIndicator() {
  const { activeCaseId, activeCaseName, setActiveCase, clearActiveCase } = useActiveCase();
  const [open, setOpen]     = useState(false);
  const [cases, setCases]   = useState([]);
  const [loaded, setLoaded] = useState(false);
  const [loadError, setLoadError] = useState("");
  const rootRef = useRef(null);

  useEffect(() => {
    if (!open || loaded) return;
    fetch("/api/cases")
      .then(async (r) => {
        const data = await r.json();
        if (!r.ok) throw new Error(data.error || "Could not load cases");
        return data;
      })
      .then((d) => setCases(d.cases || []))
      .catch((e) => {
        setCases([]);
        setLoadError(e.message || "Could not load cases");
      })
      .finally(() => setLoaded(true));
  }, [open, loaded]);

  useEffect(() => {
    if (!open) return;
    const onDocClick = (e) => { if (rootRef.current && !rootRef.current.contains(e.target)) setOpen(false); };
    const onKey = (e) => { if (e.key === "Escape") setOpen(false); };
    document.addEventListener("mousedown", onDocClick);
    window.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDocClick);
      window.removeEventListener("keydown", onKey);
    };
  }, [open]);

  function pick(c) {
    setActiveCase(c.id, c.title);
    setOpen(false);
  }

  const isActive = activeCaseId != null;
  const label = isActive ? (activeCaseName || `Case #${activeCaseId}`) : "No active case";

  return (
    <div ref={rootRef} style={{ position: "relative" }}>
      <button
        onClick={() => setOpen((o) => !o)}
        title={isActive ? "Change or clear the active case" : "Set an active case"}
        style={{
          display: "flex", alignItems: "center", gap: "6px",
          ...M, fontSize: "0.65rem", letterSpacing: "0.06em", fontWeight: 700,
          color: isActive ? "var(--accent-amber)" : "var(--text-dim)",
          background: isActive ? "rgba(232,152,32,0.08)" : "transparent",
          border: `1px solid ${isActive ? "rgba(232,152,32,0.4)" : "var(--border-normal)"}`,
          borderRadius: "2px", padding: "4px 10px", cursor: "pointer",
          maxWidth: "180px", transition: "all 0.12s",
        }}
      >
        <FolderIcon size={11} />
        <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{label}</span>
      </button>

      {open && (
        <div style={{
          position: "absolute", top: "calc(100% + 6px)", right: 0, zIndex: 100,
          minWidth: "220px", maxHeight: "320px", overflowY: "auto",
          background: "var(--bg-elevated, #131722)", border: "1px solid var(--border-normal)",
          borderRadius: "3px", boxShadow: "0 8px 24px rgba(0,0,0,0.5)",
        }}>
          <div style={{ ...M, fontSize: "0.56rem", color: "var(--text-dim)", letterSpacing: "0.08em",
            padding: "8px 10px 4px", textTransform: "uppercase" }}>
            Set active case
          </div>
          {!loaded ? (
            <div style={{ ...M, fontSize: "0.63rem", color: "var(--text-dim)", padding: "6px 10px" }}>loading…</div>
          ) : loadError ? (
            <div style={{ ...M, fontSize: "0.60rem", color: "var(--accent-red, #e53935)", padding: "6px 10px" }}>
              {loadError}
              <button onClick={() => { setLoaded(false); setLoadError(""); }}
                style={{ ...M, display: "block", marginTop: "5px", padding: 0,
                  color: "var(--accent-amber)", background: "none", border: "none", cursor: "pointer" }}>
                RETRY
              </button>
            </div>
          ) : cases.length === 0 ? (
            <div style={{ ...M, fontSize: "0.63rem", color: "var(--text-dim)", padding: "6px 10px" }}>no cases available</div>
          ) : (
            cases.map((c) => (
              <button
                key={c.id}
                onClick={() => pick(c)}
                style={{
                  display: "block", width: "100%", textAlign: "left",
                  ...M, fontSize: "0.65rem", padding: "6px 10px", cursor: "pointer",
                  background: c.id === activeCaseId ? "rgba(232,152,32,0.1)" : "transparent",
                  border: "none", color: c.id === activeCaseId ? "var(--accent-amber)" : "var(--text-primary)",
                  overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap",
                }}
                onMouseEnter={(e) => { if (c.id !== activeCaseId) e.currentTarget.style.background = "var(--bg-card)"; }}
                onMouseLeave={(e) => { if (c.id !== activeCaseId) e.currentTarget.style.background = "transparent"; }}
              >
                {c.id === activeCaseId ? "✓ " : ""}{c.title}
              </button>
            ))
          )}
          {isActive && (
            <button
              onClick={() => { clearActiveCase(); setOpen(false); }}
              style={{
                display: "block", width: "100%", textAlign: "left",
                ...M, fontSize: "0.63rem", padding: "6px 10px", cursor: "pointer",
                background: "transparent", border: "none", borderTop: "1px solid var(--border-dim)",
                color: "var(--text-secondary)",
              }}
            >
              ✕ Clear active case
            </button>
          )}
        </div>
      )}
    </div>
  );
}
