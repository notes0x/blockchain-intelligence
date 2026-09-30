import { useState, useEffect, useMemo } from "react";
import NodeIntelPanel from "./graph/NodeIntelPanel.jsx";
import { useActiveCase } from "../ActiveCaseContext.jsx";
import { normalizeSummaryIntel } from "./graph/nodeIntelNormalize.js";
import {
  addWebEvidenceToCase,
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
  const { activeCaseId, activeCaseName } = useActiveCase();
  const [summary, setSummary] = useState(null);
  const [tried, setTried]     = useState(false);
  const [webState, setWebState] = useState(null);
  const [webLoading, setWebLoading] = useState(false);
  const [webReviews, setWebReviews] = useState({});
  const [reviewError, setReviewError] = useState(null);
  const [caseAttachments, setCaseAttachments] = useState({});
  const [expandedMentions, setExpandedMentions] = useState({});

  useEffect(() => {
    setSummary(null);
    setTried(false);
    setWebState(null);
    setWebReviews({});
    setReviewError(null);
    setCaseAttachments({});
    setExpandedMentions({});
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
  const relatedAddresses = [
    ...(intel.counterparties?.funders || []),
    ...(intel.counterparties?.recipients || []),
  ].map((item) => (typeof item === "string" ? item : item?.address))
    .filter((item) => typeof item === "string" && /^0x[0-9a-f]{40}$/i.test(item))
    .slice(0, 50);
  async function handleWebResearch() {
    setWebLoading(true);
    try {
      const result = await runWebIntelligence({
        address: addr,
        chain,
        resultId: metadata?.resultId || undefined,
        relatedAddresses,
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
  async function handleAddToCase(mention) {
    const evidenceId = mention.evidence_id;
    setCaseAttachments((current) => ({
      ...current,
      [evidenceId]: { status: "saving", error: null },
    }));
    try {
      await addWebEvidenceToCase({
        caseId: activeCaseId,
        address: addr,
        chain,
        mention,
      });
      setCaseAttachments((current) => ({
        ...current,
        [evidenceId]: { status: "saved", error: null },
      }));
    } catch (error) {
      setCaseAttachments((current) => ({
        ...current,
        [evidenceId]: { status: "error", error: error.message },
      }));
    }
  }
  function toggleMentionExpanded(url) {
    setExpandedMentions((current) => ({ ...current, [url]: !current[url] }));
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
      {webState?.mentions?.length > 0 && (
        <div style={{
          color: "var(--text-dim)",
          fontFamily: "var(--font-mono)",
          fontSize: "0.58rem",
          marginBottom: 6,
        }}>
          Source type describes the publisher, not its truthfulness. Relevance is a transparent text-match heuristic, not claim verification.
        </div>
      )}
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
        <div style={{ display: "grid", gap: 7, marginBottom: 8 }}>
          {webState.mentions.map((mention) => {
            const sourceType = mention.source_type || {
              label: "Unclassified",
              reason: "Publisher type was not classified.",
            };
            const relevance = mention.relevance || {
              label: "Contextual / unverified",
              reason: "This result predates transparent relevance classification.",
            };
            const expanded = !!expandedMentions[mention.url];
            const snippet = mention.snippet || "";
            const attachment = caseAttachments[mention.evidence_id] || {};
            return (
              <article key={mention.url} style={{
                border: "1px solid var(--border-normal)",
                background: "var(--bg-card)",
                padding: "8px 10px",
                fontFamily: "var(--font-mono)",
                fontSize: "0.65rem",
              }}>
                <div style={{ display: "flex", justifyContent: "space-between", gap: 10 }}>
                  <a href={mention.url} target="_blank" rel="noreferrer"
                    style={{ fontWeight: 700, lineHeight: 1.4 }}>
                    {mention.title}
                  </a>
                  <span style={{ color: "var(--text-dim)", whiteSpace: "nowrap" }}>
                    {mention.published_at || ""}
                  </span>
                </div>
                <div style={{ display: "flex", flexWrap: "wrap", gap: 6, margin: "5px 0" }}>
                  <span title={sourceType.reason} style={intelTagStyle("#60A5FA")}>
                    SOURCE · {sourceType.label}
                  </span>
                  <span title={relevance.reason} style={intelTagStyle("#FBBF24")}>
                    {relevance.label}
                  </span>
                  <span style={intelTagStyle("#A78BFA")}>REPORTED</span>
                </div>
                <div title={relevance.reason} style={{ color: "var(--text-secondary)", marginBottom: 5 }}>
                  {relevance.reason}
                </div>
                {snippet && (
                  <div style={{
                    color: "var(--text-primary)",
                    lineHeight: 1.45,
                    overflowWrap: "anywhere",
                    display: expanded ? "block" : "-webkit-box",
                    WebkitBoxOrient: "vertical",
                    WebkitLineClamp: expanded ? "unset" : 3,
                    overflow: "hidden",
                  }}>
                    {expanded || snippet.length <= 320 ? snippet : `${snippet.slice(0, 320).trimEnd()}…`}
                  </div>
                )}
                {snippet.length > 320 && (
                  <button type="button" onClick={() => toggleMentionExpanded(mention.url)}
                    style={{ padding: 0, marginTop: 4, border: 0, color: "var(--accent-cyan)", background: "none" }}>
                    {expanded ? "SHOW LESS" : "SHOW FULL EXCERPT"}
                  </button>
                )}
                {mention.address_match_status === "query_match_unverified" && (
                  <div style={{ color: "var(--text-dim)", marginTop: 4 }}>
                    Target address is not visible in the captured result text.
                  </div>
                )}
                <div style={{ display: "flex", flexWrap: "wrap", gap: 5, marginTop: 6 }}>
                  {mention.evidence_id && [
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
                  {mention.evidence_id && (
                    <button
                      type="button"
                      onClick={() => handleAddToCase(mention)}
                      disabled={!activeCaseId || attachment.status === "saving" || attachment.status === "saved"}
                      title={activeCaseId ? `Attach source to ${activeCaseName || `case #${activeCaseId}`}` : "Set an active case in the header first"}
                      style={{ padding: "3px 5px", fontSize: "0.58rem" }}
                    >
                      {attachment.status === "saving" ? "ADDING…" :
                        attachment.status === "saved" ? "✓ ADDED TO CASE" : "＋ ADD TO ACTIVE CASE"}
                    </button>
                  )}
                </div>
                {!activeCaseId && mention.evidence_id && (
                  <div style={{ color: "var(--text-dim)", marginTop: 4 }}>
                    Set an active case in the header to attach this source.
                  </div>
                )}
                {attachment.error && (
                  <div role="alert" style={{ color: "var(--accent-red)", marginTop: 4 }}>
                    Case attachment failed: {attachment.error}
                  </div>
                )}
              </article>
            );
          })}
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

function intelTagStyle(color) {
  return {
    border: `1px solid ${color}`,
    color,
    padding: "2px 4px",
    fontSize: "0.56rem",
    lineHeight: 1.2,
    letterSpacing: "0.04em",
  };
}
