// Left tool palette for the trace graph — an "instrument tray" docked to the
// canvas. Quiet by default (slate icons, hairline squares); amber on hover/active.
// Signature: each tool slides a thin monospace label out to its right on hover.
import { useState, useRef, useEffect } from "react";
import { SearchIcon } from "../Icons.jsx";
import { HIGHLIGHT_MODES } from "./useHighlightMode.js";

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
const ImageIcon = () => (
  <svg width="15" height="15" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinejoin="round">
    <rect x="1.75" y="2.75" width="12.5" height="10.5" rx="1.5" />
    <circle cx="5.4" cy="6" r="1.1" />
    <path d="M2.4 12l3.6-3.5 2.4 2.4 2.6-2.6 2.6 2.6" strokeLinecap="round" />
  </svg>
);
const PlusTagIcon = () => (
  <svg width="15" height="15" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round">
    <path d="M8 4.5v7M4.5 8h7" />
    <rect x="2" y="2" width="12" height="12" rx="2" opacity="0.45" />
  </svg>
);

const UndoIcon = () => (
  <svg width="15" height="15" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
    <path d="M3 8h7.5a3 3 0 0 1 0 6H7" />
    <path d="M5.5 5L3 8l2.5 3" />
  </svg>
);
const RedoIcon = () => (
  <svg width="15" height="15" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
    <path d="M13 8H5.5a3 3 0 0 0 0 6H9" />
    <path d="M10.5 5L13 8l-2.5 3" />
  </svg>
);

const HighlightIcon = () => (
  <svg width="15" height="15" viewBox="0 0 16 16" fill="none"
    stroke="currentColor" strokeWidth="1.5" strokeLinecap="round">
    <circle cx="8" cy="8" r="5.5" />
    <circle cx="8" cy="8" r="2.5" fill="currentColor" stroke="none" opacity="0.5" />
    <path d="M8 2.5V1M8 15v-1.5M2.5 8H1M15 8h-1.5" strokeWidth="1.2" />
  </svg>
);

// NEW: Phase 7 — timeline tool
const TimelineIcon = () => (
  <svg width="15" height="15" viewBox="0 0 16 16" fill="none"
    stroke="currentColor" strokeWidth="1.5" strokeLinecap="round">
    <path d="M1.5 8h13" />
    <path d="M4 5.5V8M8 4V8M12 6V8" strokeWidth="1.3" />
    <circle cx="4"  cy="5.5" r="1.2" fill="currentColor" stroke="none" />
    <circle cx="8"  cy="4"   r="1.2" fill="currentColor" stroke="none" />
    <circle cx="12" cy="6"   r="1.2" fill="currentColor" stroke="none" />
  </svg>
);

// NEW: ReportGeneration — a sealed document icon (page + wax-seal dot).
const ReportIcon = () => (
  <svg width="15" height="15" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinejoin="round">
    <path d="M4 1.75h5.5L12.5 5v9.25a0.5 0.5 0 0 1-0.5 0.5H4a0.5 0.5 0 0 1-0.5-0.5V2.25a0.5 0.5 0 0 1 0.5-0.5z" />
    <path d="M9.5 1.75V5h3" strokeLinecap="round" />
    <circle cx="8" cy="10.4" r="1.7" fill="currentColor" stroke="none" opacity="0.5" />
  </svg>
);

// NEW: EntityClustering — "collapse known entities" tool. Three small dots
// pulled into one — visually reads as "group these".
const ClusterIcon = () => (
  <svg width="15" height="15" viewBox="0 0 16 16" fill="none"
    stroke="currentColor" strokeWidth="1.5" strokeLinecap="round">
    <circle cx="8" cy="8" r="2.6" fill="currentColor" stroke="none" opacity="0.85" />
    <circle cx="3.2" cy="4" r="1.4" />
    <circle cx="12.8" cy="4" r="1.4" />
    <circle cx="3.2" cy="12" r="1.4" />
    <circle cx="12.8" cy="12" r="1.4" />
    <path d="M4.3 4.9L6.6 6.7M11.7 4.9L9.4 6.7M4.3 11.1L6.6 9.3M11.7 11.1L9.4 9.3" strokeWidth="1.1" />
  </svg>
);

function Divider() {
  return <div style={{ height: 1, background: "var(--border-normal)", margin: "1px 3px" }} />;
}

function Tool({ label, active, disabled, onClick, children }) {
  const [hov, setHov] = useState(false);
  return (
    <div
      style={{ position: "relative" }}
      onMouseEnter={() => setHov(true)}
      onMouseLeave={() => setHov(false)}
    >
      <button
        onClick={disabled ? undefined : onClick}
        aria-label={label}
        title={label}
        disabled={disabled}
        style={{
          width: 32, height: 32, display: "flex", alignItems: "center", justifyContent: "center",
          background: active ? "rgba(232,152,32,0.12)" : "transparent",
          border: `1px solid ${active ? "var(--accent-amber)" : "transparent"}`,
          borderRadius: 3, cursor: disabled ? "default" : "pointer", padding: 0, opacity: disabled ? 0.4 : 1,
          color: active ? "var(--accent-amber)" : "var(--text-secondary)",
        }}
        onMouseEnter={(e) => { if (!active && !disabled) e.currentTarget.style.color = "var(--accent-amber)"; }}
        onMouseLeave={(e) => { if (!active && !disabled) e.currentTarget.style.color = "var(--text-secondary)"; }}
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

export default function Toolbar({
  onFit, onRecenter, onSearch, onScreenshot, onAddImage, onAddLabel,
  onUndo, onRedo, canUndo, canRedo,
  highlightMode, onHighlight,          // NEW: Phase 5 — highlight modes
  timelineActive, onToggleTimeline,    // NEW: Phase 7 — timeline
  // NEW: EntityClustering — "collapse known entities" toggle
  collapseAllActive, onToggleCollapseAll, hasClusters,
  onGenerateReport,                    // NEW: ReportGeneration
}) {
  const [searchOpen, setSearchOpen] = useState(false);
  const [q, setQ] = useState("");
  const [miss, setMiss] = useState(false);
  const [hlOpen, setHlOpen] = useState(false); // NEW: highlight picker open state
  const inputRef = useRef(null);

  useEffect(() => { if (searchOpen) inputRef.current?.focus(); }, [searchOpen]);

  // NEW: close the picker whenever the mode is cleared from outside
  useEffect(() => {
    if (!highlightMode) setHlOpen(false);
  }, [highlightMode]);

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
      {/* NEW: ReportGeneration — sealed, timestamped HTML exhibit */}
      <Tool label="GENERATE REPORT" onClick={onGenerateReport}><ReportIcon /></Tool>
      <Divider />
      <Tool label="ADD IMAGE" onClick={onAddImage}><ImageIcon /></Tool>
      <Tool label="ADD NOTE LABEL" onClick={onAddLabel}><PlusTagIcon /></Tool>
      <Divider />
      <Tool label="UNDO" onClick={onUndo} disabled={!canUndo}><UndoIcon /></Tool>
      <Tool label="REDO" onClick={onRedo} disabled={!canRedo}><RedoIcon /></Tool>

      {/* NEW: Phase 7 — investigation timeline */}
      <Divider />
      <Tool
        label="TIMELINE"
        active={timelineActive}
        onClick={onToggleTimeline}
      >
        <TimelineIcon />
      </Tool>

      {/* NEW: EntityClustering — collapse every clusterable entity at once */}
      <Tool
        label={collapseAllActive ? "EXPAND ALL ENTITIES" : "COLLAPSE KNOWN ENTITIES"}
        active={collapseAllActive}
        disabled={!hasClusters}
        onClick={onToggleCollapseAll}
      >
        <ClusterIcon />
      </Tool>

      {/* NEW: Phase 5 — investigative highlight modes */}
      <Divider />
      <Tool
        label="HIGHLIGHT MODE"
        active={!!highlightMode || hlOpen}
        onClick={() => setHlOpen(s => !s)}
      >
        <HighlightIcon />
      </Tool>

      {/* Active mode indicator badge — shows which mode is on */}
      {highlightMode && (
        <div style={{
          fontSize: "0.47rem", fontFamily: "var(--font-mono)", fontWeight: 700,
          letterSpacing: "0.08em", color: "var(--accent-amber)",
          textAlign: "center", padding: "1px 0", lineHeight: 1.2,
        }}>
          {HIGHLIGHT_MODES.find(m => m.id === highlightMode)?.label || highlightMode}
        </div>
      )}

      {/* Expanded picker */}
      {hlOpen && (
        <div style={{
          display: "flex", flexDirection: "column", gap: 2, marginTop: 2,
        }}>
          {HIGHLIGHT_MODES.map(mode => (
            <button
              key={mode.id}
              onClick={() => {
                onHighlight?.(highlightMode === mode.id ? null : mode.id);
                if (highlightMode === mode.id) setHlOpen(false);
              }}
              style={{
                width: "100%", textAlign: "left", padding: "4px 6px",
                background: highlightMode === mode.id
                  ? `${mode.color}22`
                  : "transparent",
                border: `1px solid ${highlightMode === mode.id
                  ? mode.color
                  : "transparent"}`,
                borderRadius: 2, cursor: "pointer",
                color: highlightMode === mode.id ? mode.color : "var(--text-secondary)",
                fontFamily: "var(--font-mono)", fontSize: "0.5rem",
                fontWeight: 600, letterSpacing: "0.1em",
              }}
              onMouseEnter={e => {
                if (highlightMode !== mode.id)
                  e.currentTarget.style.color = mode.color;
              }}
              onMouseLeave={e => {
                if (highlightMode !== mode.id)
                  e.currentTarget.style.color = "var(--text-secondary)";
              }}
            >
              {mode.label}
            </button>
          ))}
          {highlightMode && (
            <button
              onClick={() => { onHighlight?.(null); setHlOpen(false); }}
              style={{
                width: "100%", textAlign: "center", padding: "4px 6px",
                background: "transparent",
                border: "1px solid var(--border-normal)",
                borderRadius: 2, cursor: "pointer", marginTop: 2,
                color: "var(--text-secondary)", fontFamily: "var(--font-mono)",
                fontSize: "0.5rem", letterSpacing: "0.1em",
              }}
            >
              ✕ CLEAR
            </button>
          )}
        </div>
      )}
    </div>
  );
}
