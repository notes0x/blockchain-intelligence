import { useState, useEffect, useMemo } from "react";
import NodeIntelPanel from "./graph/NodeIntelPanel.jsx";
import { normalizeSummaryIntel } from "./graph/nodeIntelNormalize.js";
import {
  fetchInvestigationSummary,
  getResultMetadata,
  reviewWebMention,
  runWebIntelligence,
} from "./graph/investigateResult.js";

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
export default function InvestigateIntelPanel({ jobId, streamDone, address, chain = "ethereum", onTraceLaunch }) {
  const [summary, setSummary] = useState(null);
  const [tried, setTried]     = useState(false);
  const [webState, setWebState] = useState(null);
  const [webLoading, setWebLoading] = useState(false);
  const [webReviews, setWebReviews] = useState({});
  const [reviewError, setReviewError] = useState(null);

  useEffect(() => {
    setSummary(null);
    setTried(false);
    setWebState(null);
    setWebReviews({});
    setReviewError(null);
  }, [jobId]);

  useEffect(() => {
    if (!streamDone || !jobId) return;
    let cancelled = false;
    fetchInvestigationSummary({ jobId, address })
      .then((json) => { if (!cancelled) setSummary(json); })
      .finally(() => { if (!cancelled) setTried(true); });
    return () => { cancelled = true; };
  }, [jobId, streamDone, address]);

  const intel = useMemo(() => (summary ? normalizeSummaryIntel(summary) : null), [summary]);
  const metadata = useMemo(() => getResultMetadata(summary), [summary]);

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

  const metadataMessages = [...(metadata?.warnings || []), ...(metadata?.errors || [])];
  async function handleWebResearch() {
    setWebLoading(true);
    try {
      const result = await runWebIntelligence({
        address: addr,
        chain,
        resultId: metadata?.resultId || undefined,
      });
      setWebState(result);
      setWebReviews(Object.fromEntries(
        (result.mentions || [])
          .filter((mention) => mention.evidence_id && mention.analyst_review?.disposition)
          .map((mention) => [mention.evidence_id, mention.analyst_review.disposition]),
      ));
    } catch (error) {
      setWebState({
        status: "failed",
        warnings: [{ message: error.message }],
        mentions: [],
      });
    } finally {
      setWebLoading(false);
    }
  }
  async function handleMentionReview(evidenceId, disposition) {
    setReviewError(null);
    try {
      const review = await reviewWebMention({
        evidenceId,
        address: addr,
        chain,
        disposition,
      });
      setWebReviews((current) => ({ ...current, [evidenceId]: review.disposition }));
    } catch (error) {
      setReviewError(error.message);
    }
  }

  return (
    <div style={{ marginTop: 16 }}>
      {metadataMessages.length > 0 && (
        <div style={{
          marginBottom: 8,
          border: "1px solid var(--border-normal)",
          background: "var(--bg-card)",
          padding: "8px 10px",
          color: "var(--text-secondary)",
          fontFamily: "var(--font-mono)",
          fontSize: "0.65rem",
        }}>
          {metadataMessages.map((message, index) => (
            <div key={`${message.code || "message"}-${index}`}>
              {message.message || message.code || "Result warning"}
            </div>
          ))}
        </div>
      )}
      <div style={{
        marginBottom: 8,
        display: "flex",
        alignItems: "center",
        gap: 10,
        fontFamily: "var(--font-mono)",
        fontSize: "0.65rem",
      }}>
        <button
          type="button"
          onClick={handleWebResearch}
          disabled={webLoading}
          style={{ padding: "6px 9px", cursor: webLoading ? "wait" : "pointer" }}
        >
          {webLoading ? "SEARCHING…" : "RESEARCH PUBLIC MENTIONS"}
        </button>
        {webState && (
          <span style={{ color: "var(--text-secondary)" }}>
            {webState.status}
            {webState.cache_status ? ` · cache ${webState.cache_status}` : ""}
            {Array.isArray(webState.mentions) ? ` · ${webState.mentions.length} mentions` : ""}
          </span>
        )}
      </div>
      {webState?.warnings?.length > 0 && (
        <div style={{
          marginBottom: 8,
          color: "var(--text-secondary)",
          fontFamily: "var(--font-mono)",
          fontSize: "0.65rem",
        }}>
          {webState.warnings.map((warning, index) => (
            <div key={`${warning.code || "web-warning"}-${index}`}>
              {warning.message || warning.code}
            </div>
          ))}
        </div>
      )}
      {reviewError && (
        <div style={{ marginBottom: 8, color: "var(--accent-red)", fontSize: "0.65rem" }}>
          Evidence review not saved: {reviewError}
        </div>
      )}
      {webState?.mentions?.length > 0 && (
        <div style={{
          marginBottom: 8,
          border: "1px solid var(--border-normal)",
          padding: "8px 10px",
          fontFamily: "var(--font-mono)",
          fontSize: "0.65rem",
        }}>
          {webState.mentions.map((mention) => (
            <div key={mention.url} style={{ marginBottom: 6 }}>
              <a href={mention.url} target="_blank" rel="noreferrer">
                {mention.title}
              </a>
              {mention.snippet ? <div style={{ color: "var(--text-secondary)" }}>{mention.snippet}</div> : null}
              {mention.address_match_status === "query_match_unverified" && (
                <div style={{ color: "var(--text-secondary)" }}>
                  Exact address match in source text not verified
                </div>
              )}
              {mention.evidence_id && (
                <div style={{ display: "flex", gap: 5, marginTop: 4 }}>
                  {[
                    ["relevant", "RELEVANT"],
                    ["not_relevant", "NOT RELEVANT"],
                    ["needs_follow_up", "FOLLOW UP"],
                  ].map(([disposition, label]) => (
                    <button
                      key={disposition}
                      type="button"
                      onClick={() => handleMentionReview(mention.evidence_id, disposition)}
                      style={{ padding: "3px 5px", fontSize: "0.58rem" }}
                    >
                      {webReviews[mention.evidence_id] === disposition ? `✓ ${label}` : label}
                    </button>
                  ))}
                </div>
              )}
            </div>
          ))}
        </div>
      )}
      {webState?.llm_synthesis?.status && (
        <div style={{
          marginBottom: 6,
          color: "var(--text-secondary)",
          fontFamily: "var(--font-mono)",
          fontSize: "0.60rem",
        }}>
          Excerpt selection: {webState.llm_synthesis.status}
        </div>
      )}
      {webState?.summary?.text && (
        <div style={{
          marginBottom: 8,
          border: "1px solid var(--border-normal)",
          padding: "8px 10px",
          color: "var(--text-secondary)",
          fontFamily: "var(--font-mono)",
          fontSize: "0.65rem",
        }}>
          <div>{webState.summary.text}</div>
          <div style={{ marginTop: 4 }}>
            Claim status: {webState.summary.claim_status || "reported"}
          </div>
        </div>
      )}
      {webState?.llm_synthesis?.warnings?.length > 0 && (
        <div style={{
          marginBottom: 8,
          color: "var(--text-secondary)",
          fontFamily: "var(--font-mono)",
          fontSize: "0.65rem",
        }}>
          {webState.llm_synthesis.warnings.map((warning, index) => (
            <div key={`${warning.code || "synthesis-warning"}-${index}`}>
              {warning.message || warning.code}
            </div>
          ))}
        </div>
      )}
      {webState?.llm_synthesis?.excerpts?.length > 0 && (
        <div style={{
          marginBottom: 8,
          border: "1px solid var(--border-normal)",
          padding: "8px 10px",
          fontFamily: "var(--font-mono)",
          fontSize: "0.65rem",
        }}>
          <div style={{ color: "var(--text-secondary)", marginBottom: 6 }}>
            Extracted quotations · reported · analyst review required
          </div>
          {webState.llm_synthesis.excerpts.map((excerpt) => (
            <blockquote key={`${excerpt.evidence_id}:${excerpt.text}`} style={{ margin: "6px 0" }}>
              “{excerpt.text}”
              {" — "}
              <a href={excerpt.url} target="_blank" rel="noreferrer">{excerpt.title}</a>
              <div style={{ color: "var(--text-secondary)" }}>Evidence: {excerpt.evidence_id}</div>
            </blockquote>
          ))}
        </div>
      )}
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
