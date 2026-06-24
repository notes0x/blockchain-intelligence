// Left tool palette for the trace graph — an "instrument tray" docked to the
// canvas. Quiet by default (slate icons, hairline squares); amber on hover/active.
// Signature: each tool slides a thin monospace label out to its right on hover.
import { useState, useRef, useEffect } from "react";
import { SearchIcon } from "../Icons.jsx";

// ── Icons (16px, 1.5 stroke, currentColor — matches Icons.jsx house style) ──
const FitIcon = () => (
  <svg width="15" height="15" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
    <path d="M2 5.5V2.5h3M14 5.5V2.5h-3M2 10.5v3h3M14 10.5v3h-3" />
  </svg>
);
const RecenterIcon = () => (
  <svg width="15" height="15" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5">
    <circle cx="8" cy="8" r="2.25" />
    <path d="M8 1.5v2.2M8 12.3v2.2M1.5 8h2.2M12.3 8h2.2" strokeLinecap="round" />
  </svg>
);
const CameraIcon = () => (
  <svg width="15" height="15" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinejoin="round">
    <rect x="1.75" y="4.25" width="12.5" height="9" rx="1.5" />
    <circle cx="8" cy="8.75" r="2.4" />
    <path d="M5.5 4.25l1-1.75h3l1 1.75" strokeLinecap="round" />
  </svg>
);
const PlusTagIcon = () => (
  <svg width="15" height="15" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round">
    <path d="M8 4.5v7M4.5 8h7" />
    <rect x="2" y="2" width="12" height="12" rx="2" opacity="0.45" />
  </svg>
);

function Divider() {
  return <div style={{ height: 1, background: "var(--border-normal)", margin: "1px 3px" }} />;
}

function Tool({ label, active, onClick, children }) {
  const [hov, setHov] = useState(false);
  return (
    <div
      style={{ position: "relative" }}
      onMouseEnter={() => setHov(true)}
      onMouseLeave={() => setHov(false)}
    >
      <button
        onClick={onClick}
        aria-label={label}
        title={label}
        style={{
          width: 32, height: 32, display: "flex", alignItems: "center", justifyContent: "center",
          background: active ? "rgba(232,152,32,0.12)" : "transparent",
          border: `1px solid ${active ? "var(--accent-amber)" : "transparent"}`,
          borderRadius: 3, cursor: "pointer", padding: 0,
          color: active ? "var(--accent-amber)" : "var(--text-secondary)",
        }}
        onMouseEnter={(e) => { if (!active) e.currentTarget.style.color = "var(--accent-amber)"; }}
        onMouseLeave={(e) => { if (!active) e.currentTarget.style.color = "var(--text-secondary)"; }}
        onFocus={(e) => { e.currentTarget.style.outline = "1px solid var(--accent-amber)"; e.currentTarget.style.outlineOffset = "1px"; }}
        onBlur={(e)  => { e.currentTarget.style.outline = "none"; }}
      >
        {children}
      </button>
      {/* slide-out mono label — the palette's signature */}
      <span
        aria-hidden="true"
        className="graph-tool-label"
        style={{
          position: "absolute", left: 40, top: "50%",
          transform: `translateY(-50%) translateX(${hov ? "0" : "-5px"})`,
          opacity: hov ? 1 : 0, pointerEvents: "none", whiteSpace: "nowrap",
          fontFamily: "var(--font-mono)", fontSize: "0.55rem", fontWeight: 600, letterSpacing: "0.14em",
          color: "var(--accent-amber)", background: "rgba(6,10,20,0.94)",
          border: "1px solid var(--border-normal)", borderRadius: 2, padding: "3px 7px",
        }}
      >
        {label}
      </span>
    </div>
  );
}

export default function Toolbar({ onFit, onRecenter, onSearch, onScreenshot, onAddLabel }) {
  const [searchOpen, setSearchOpen] = useState(false);
  const [q, setQ] = useState("");
  const [miss, setMiss] = useState(false);
  const inputRef = useRef(null);

  useEffect(() => { if (searchOpen) inputRef.current?.focus(); }, [searchOpen]);

  const submit = () => {
    const ok = onSearch?.(q);
    setMiss(ok === false);
  };

  return (
    <div
      style={{
        position: "absolute", left: 12, top: 12, zIndex: 30,
        display: "flex", flexDirection: "column", gap: 4,
        background: "rgba(19,22,32,0.82)", backdropFilter: "blur(4px)",
        border: "1px solid var(--border-normal)", borderRadius: 5, padding: 5,
      }}
    >
      <Tool label="FIT TO VIEW" onClick={onFit}><FitIcon /></Tool>
      <Tool label="RECENTER ON SEED" onClick={onRecenter}><RecenterIcon /></Tool>
      <Divider />
      <Tool label="SEARCH" active={searchOpen} onClick={() => { setSearchOpen((s) => !s); setMiss(false); }}>
        <SearchIcon size={14} />
      </Tool>
      {searchOpen && (
        <input
          ref={inputRef}
          value={q}
          onChange={(e) => { setQ(e.target.value); setMiss(false); }}
          onKeyDown={(e) => { if (e.key === "Enter") submit(); if (e.key === "Escape") setSearchOpen(false); }}
          placeholder="address / label…"
          spellCheck={false}
          style={{
            width: 150, marginTop: 1, padding: "5px 8px",
            background: "var(--bg-input, #0c1018)",
            border: `1px solid ${miss ? "var(--accent-red, #e05260)" : "var(--border-normal)"}`,
            borderRadius: 2, color: "var(--text-primary, #e2e8f0)",
            fontFamily: "var(--font-mono)", fontSize: "0.62rem", outline: "none",
          }}
        />
      )}
      <Divider />
      <Tool label="SCREENSHOT (PNG)" onClick={onScreenshot}><CameraIcon /></Tool>
      <Divider />
      <Tool label="ADD NOTE LABEL" onClick={onAddLabel}><PlusTagIcon /></Tool>
    </div>
  );
}
