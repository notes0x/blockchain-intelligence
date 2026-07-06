// NEW: PhasePanes — the shared collapse primitive. A pure wrapper: pane
// contents move inside unchanged, and stay MOUNTED when collapsed (hidden
// with display:none) so live children — an SSE terminal mid-stream, a form
// holding state — survive a collapse. Collapsed = a slim strip carrying the
// title plus a one-line live summary, so collapsing never costs situational
// awareness. Controlled component: the owning tab holds open/onToggle
// (usually via usePhasePanes).

const M = { fontFamily: "var(--font-mono)" };

const stripLabel = {
  ...M,
  fontSize:      "0.60rem",
  letterSpacing: "0.12em",
  color:         "var(--text-secondary)",
  flexShrink:    0,
};

const stripSummary = {
  ...M,
  fontSize:     "0.62rem",
  color:        "var(--text-dim)",
  overflow:     "hidden",
  textOverflow: "ellipsis",
  whiteSpace:   "nowrap",
  flex:         1,
  textAlign:    "right",
  minWidth:     0,
};

export default function CollapsiblePane({
  title,
  summary = null,       // one-line live hint shown on the collapsed strip
  open,
  onToggle,
  orientation = "horizontal",  // "vertical" = a sidebar that collapses to a narrow rail
  children,
  style = {},
}) {
  if (orientation === "vertical") {
    return (
      <>
        {/* Collapsed: narrow rail — click anywhere to expand */}
        <div
          onClick={() => { if (!open) onToggle?.(); }}
          title={open ? undefined : `Expand ${title}`}
          style={{
            display:       open ? "none" : "flex",
            width:         "30px",
            flexShrink:    0,
            background:    "var(--bg-card)",
            borderRight:   "1px solid var(--border-normal)",
            flexDirection: "column",
            alignItems:    "center",
            paddingTop:    "10px",
            gap:           "10px",
            cursor:        "pointer",
            overflow:      "hidden",
          }}
        >
          <span style={{ ...M, fontSize: "0.65rem", color: "var(--text-dim)" }}>▸</span>
          <span style={{
            ...stripLabel,
            writingMode: "vertical-rl",
            textAlign:   "left",
          }}>
            {title}{summary ? `  ·  ${summary}` : ""}
          </span>
        </div>
        {/* Expanded: children as-is + a small collapse affordance overlaid */}
        <div style={{ display: open ? "flex" : "none", position: "relative", flexShrink: 0, minHeight: 0, ...style }}>
          {children}
          <button
            onClick={onToggle}
            title={`Collapse ${title}`}
            style={{
              position:   "absolute",
              top:        "10px",
              right:      "8px",
              background: "none",
              border:     "none",
              color:      "var(--text-dim)",
              cursor:     "pointer",
              fontSize:   "0.7rem",
              padding:    "2px 4px",
              lineHeight: 1,
              zIndex:     2,
            }}
            onMouseEnter={(e) => { e.currentTarget.style.color = "var(--text-primary)"; }}
            onMouseLeave={(e) => { e.currentTarget.style.color = "var(--text-dim)"; }}
          >
            ◂
          </button>
        </div>
      </>
    );
  }

  return (
    <div style={{ minWidth: 0, ...style }}>
      <button
        onClick={onToggle}
        title={open ? `Collapse ${title}` : `Expand ${title}`}
        style={{
          display:      "flex",
          alignItems:   "center",
          gap:          "8px",
          width:        "100%",
          textAlign:    "left",
          padding:      "5px 10px",
          background:   "var(--bg-elevated)",
          border:       "1px solid var(--border-dim)",
          borderRadius: "2px",
          cursor:       "pointer",
          boxSizing:    "border-box",
        }}
        onMouseEnter={(e) => { e.currentTarget.style.borderColor = "var(--border-normal)"; }}
        onMouseLeave={(e) => { e.currentTarget.style.borderColor = "var(--border-dim)"; }}
      >
        <span style={{ ...M, fontSize: "0.6rem", color: "var(--text-dim)", flexShrink: 0 }}>
          {open ? "▾" : "▸"}
        </span>
        <span style={stripLabel}>{title}</span>
        {!open && summary != null && <span style={stripSummary}>{summary}</span>}
      </button>
      <div style={{ display: open ? "block" : "none", marginTop: "6px" }}>
        {children}
      </div>
    </div>
  );
}
