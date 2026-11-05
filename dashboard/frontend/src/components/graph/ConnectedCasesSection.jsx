import { useState, useEffect } from "react";

/**
 * ConnectedCasesSection — "this address also appears in case #12." Fetches
 * GET /api/address/<address>/cases whenever `address` is present, INDEPENDENT
 * of whichever intel source fed the rest of the panel — this is why the
 * backend is a dedicated route rather than folded into
 * /api/node/intelligence: it also works for the Investigate context, which
 * is fed entirely by the Phase-6 summary JSON and has no DB access of its
 * own to piggyback on.
 *
 * Self-contained (owns its own Section-shaped wrapper, including hiding
 * itself entirely when there's nothing to show) so NodeIntelPanel.jsx just
 * renders <ConnectedCasesSection address={address} /> with no extra state,
 * mirroring how AnnotationEditor.jsx is composed in.
 *
 * NEW: ConnectedCases — navigation reuses the app's existing hash-based tab
 * routing directly (App.jsx already treats any `hashchange` as "switch
 * tabs," regardless of what triggered it) rather than threading an
 * onNavigateToCase callback through every context that can host this panel
 * (TraceGraph -> NodeInvestigationPanel, InvestigateTab -> InvestigateIntelPanel,
 * CompareTab x2) — same underlying mechanism as navigateTo(), far fewer
 * files touched for one navigation link. App.jsx parses a `#cases/<id>`
 * hash into a one-shot preselectCaseId prop for CasesTab, mirroring the
 * existing prefilledAddress/consumePrefill pattern.
 */

const C = {
  borderD: "var(--border-dim, #1E2433)",
  textP:   "var(--text-primary, #E2E8F0)",
  textS:   "var(--text-secondary, #64748B)",
  cyan:    "var(--accent-cyan, #00BCD4)",
  mono:    "var(--font-mono, monospace)",
};

const STATUS_COLOR = {
  open: "#22C55E",
  awaiting_action: "#F59E0B",
  closed: "#64748B",
};

function goToCase(caseId) {
  window.location.hash = `cases/${caseId}`;
}

export default function ConnectedCasesSection({ address }) {
  const [cases, setCases] = useState([]);
  const [loaded, setLoaded] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!address) { setCases([]); setError(""); setLoaded(true); return; }
    let cancelled = false;
    setLoaded(false);
    setError("");
    fetch(`/api/address/${encodeURIComponent(address)}/cases`)
      .then(async (r) => {
        const data = await r.json();
        if (!r.ok) throw new Error(data.error || "Could not load connected cases");
        return data;
      })
      .then((d) => { if (!cancelled) setCases(d.cases || []); })
      .catch((e) => {
        if (!cancelled) {
          setCases([]);
          setError(e.message || "Could not load connected cases");
        }
      })
      .finally(() => { if (!cancelled) setLoaded(true); });
    return () => { cancelled = true; };
  }, [address]);

  // Hidden entirely when empty — matches how aliases / Top Counterparties
  // degrade elsewhere in NodeIntelPanel.jsx, never a bare "—" placeholder
  // for a whole section.
  if (!loaded || (!error && cases.length === 0)) return null;

  return (
    <div style={{ padding: "12px 16px", borderBottom: `1px solid ${C.borderD}` }}>
      <div style={{ fontSize: 9, fontFamily: C.mono, letterSpacing: "0.1em",
        color: C.textS, marginBottom: 8, textTransform: "uppercase" }}>
        Connected Investigations
      </div>
      {error ? (
        <div role="alert" style={{ fontSize: 11, fontFamily: C.mono, color: "var(--accent-red, #ef4444)" }}>
          {error}
        </div>
      ) : <div style={{ display: "flex", flexDirection: "column", gap: 5 }}>
        {cases.map((c) => (
          <button
            key={c.case_id}
            onClick={() => goToCase(c.case_id)}
            title={`Open case #${c.case_id}`}
            style={{
              display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8,
              width: "100%", textAlign: "left", fontFamily: C.mono, fontSize: 11,
              padding: "6px 8px", borderRadius: 3, cursor: "pointer",
              background: "transparent", border: `1px solid var(--border-normal, #2A3142)`, color: C.textP,
            }}
            onMouseEnter={(e) => { e.currentTarget.style.borderColor = C.cyan; }}
            onMouseLeave={(e) => { e.currentTarget.style.borderColor = "var(--border-normal, #2A3142)"; }}
          >
            <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
              #{c.case_id} {c.title}
            </span>
            <span style={{ flexShrink: 0, fontSize: 9, fontWeight: 700, letterSpacing: "0.05em",
              color: STATUS_COLOR[c.status] || C.textS }}>
              {(c.status || "").replace("_", " ").toUpperCase()}
            </span>
          </button>
        ))}
      </div>}
    </div>
  );
}
