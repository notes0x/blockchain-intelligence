import { useState, useEffect, useMemo } from "react";
import NodeIntelPanel from "./graph/NodeIntelPanel.jsx";
import { normalizeSummaryIntel } from "./graph/nodeIntelNormalize.js";

/**
 * InvestigateIntelPanel
 *
 * NEW: InvestigateIntelPanel — embeds the shared node-intelligence panel
 * directly in the Investigate view, fed by the Phase-6
 * investigation_summary.json (GET /api/investigate/result/<job_id>) instead
 * of a loaded trace graph. This is the "embed the node intelligence panel
 * directly in the Investigate view" route from the audit — chosen over a
 * full Investigate+Trace surface merge because it eliminates the
 * terminal-tab/graph-tab round-trip at far lower risk than rebuilding the
 * whole surface (deferred). Graph-only fields (exposure %, in/out-degree,
 * tx count, DB signals) degrade to "—" via normalizeSummaryIntel(); nothing
 * here talks to a trace graph.
 *
 * Fetches its own copy of the summary JSON (same idempotent GET ScoreCard.jsx
 * already makes) rather than threading it down from ScoreCard, so this stays
 * fully additive and ScoreCard.jsx is untouched.
 *
 * Props:
 *   jobId        string | null
 *   streamDone   bool — only fetch once the investigation stream has finished
 *   address      string — the investigated address (for the trace-launch actions)
 *   onTraceLaunch fn(address, "forward"|"backward"|"both") — actually starts
 *                 the trace job and navigates to the graph (not just prefill)
 */
export default function InvestigateIntelPanel({ jobId, streamDone, address, onTraceLaunch }) {
  const [summary, setSummary] = useState(null);
  const [tried, setTried]     = useState(false);

  useEffect(() => {
    setSummary(null);
    setTried(false);
  }, [jobId]);

  useEffect(() => {
    if (!streamDone || !jobId) return;
    let cancelled = false;
    fetch(`/api/investigate/result/${jobId}`)
      .then((r) => (r.ok ? r.json() : null))
      .then((json) => { if (!cancelled) setSummary(json); })
      .catch(() => { if (!cancelled) setSummary(null); })
      .finally(() => { if (!cancelled) setTried(true); });
    return () => { cancelled = true; };
  }, [jobId, streamDone]);

  const intel = useMemo(() => (summary ? normalizeSummaryIntel(summary) : null), [summary]);

  if (!streamDone) return null;

  if (!intel) {
    if (!tried) return null; // still fetching
    return (
      <div style={{ marginTop: 16, borderRadius: "2px", border: "1px solid var(--border-normal)",
        background: "var(--bg-card)", padding: "14px", fontFamily: "var(--font-mono)",
        fontSize: "0.7rem", color: "var(--text-secondary)" }}>
        Node intelligence unavailable for this investigation (older run, or the summary export failed).
      </div>
    );
  }

  const addr = (address || intel.address || "").trim();
  const actions = [
    { key: "trace-fwd",  label: "→ Trace forward",  onClick: () => onTraceLaunch?.(addr, "forward") },
    { key: "trace-back", label: "← Trace backward", onClick: () => onTraceLaunch?.(addr, "backward") },
    { key: "trace-both", label: "↔ Trace both",     onClick: () => onTraceLaunch?.(addr, "both") },
  ];

  return (
    <div style={{ marginTop: 16 }}>
      <NodeIntelPanel
        variant="inline"
        intel={intel}
        loading={false}
        error={null}
        address={addr}
        actions={actions}
      />
    </div>
  );
}
