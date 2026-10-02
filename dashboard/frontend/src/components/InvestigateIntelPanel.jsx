import { useState, useEffect, useMemo, useRef } from "react";
import NodeIntelPanel from "./graph/NodeIntelPanel.jsx";
import { useActiveCase } from "../ActiveCaseContext.jsx";
import { normalizeSummaryIntel } from "./graph/nodeIntelNormalize.js";
import {
  addWebEvidenceToCase,
  compareWebIntelligence,
  fetchInvestigationSummary,
  getResultMetadata,
  reviewWebContradiction,
  reviewWebMention,
  runWebIntelligence,
} from "./graph/investigateResult.js";
import {
  INITIAL_WEB_MENTION_COUNT,
  MAX_WEB_MENTION_COUNT,
  getNextWebMentionCount,
} from "./graph/webIntelligencePagination.js";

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
  const [comparisonLoading, setComparisonLoading] = useState(false);
  const [visibleMentionCount, setVisibleMentionCount] = useState(INITIAL_WEB_MENTION_COUNT);
  const [webReviews, setWebReviews] = useState({});
  const [contradictionReviews, setContradictionReviews] = useState({});
  const [contradictionReviewError, setContradictionReviewError] = useState(null);
  const [reviewError, setReviewError] = useState(null);
  const [caseAttachments, setCaseAttachments] = useState({});
  const [selectedMention, setSelectedMention] = useState(null);
  const dialogCloseRef = useRef(null);

  useEffect(() => {
    setSummary(null);
    setTried(false);
    setWebState(null);
    setComparisonLoading(false);
    setVisibleMentionCount(INITIAL_WEB_MENTION_COUNT);
    setWebReviews({});
    setContradictionReviews({});
    setContradictionReviewError(null);
    setReviewError(null);
    setCaseAttachments({});
    setSelectedMention(null);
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

  useEffect(() => {
    if (!selectedMention) return undefined;
    const previousFocus = document.activeElement;
    dialogCloseRef.current?.focus();
    const onKeyDown = (event) => {
      if (event.key === "Escape") setSelectedMention(null);
    };
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("keydown", onKeyDown);
      previousFocus?.focus?.();
    };
  }, [selectedMention]);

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
    setComparisonLoading(false);
    setVisibleMentionCount(INITIAL_WEB_MENTION_COUNT);
    try {
      const result = await runWebIntelligence({
        address: addr,
        chain,
        resultId: metadata?.resultId || undefined,
        relatedAddresses,
      });
      setWebState(result);
      setComparisonLoading(false);
      setWebReviews(Object.fromEntries(
        (result.mentions || [])
          .filter((mention) => mention.evidence_id && mention.analyst_review?.disposition)
          .map((mention) => [mention.evidence_id, mention.analyst_review.disposition]),
      ));
      setContradictionReviews(Object.fromEntries(
        (result.contradictions || [])
          .filter((candidate) => candidate.analyst_review?.disposition)
          .map((candidate) => [
            getContradictionPairKey(candidate),
            candidate.analyst_review,
          ]),
      ));
      setContradictionReviewError(null);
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
  async function handleCompareSources() {
    setComparisonLoading(true);
    setContradictionReviewError(null);
    try {
      const analysis = await compareWebIntelligence({
        evidenceIds: (webState?.mentions || [])
          .map((mention) => mention.evidence_id)
          .filter(Boolean),
        address: addr,
        chain,
      });
      setWebState((current) => current ? {
        ...current,
        contradictions: analysis.candidates || [],
        contradiction_analysis: analysis,
      } : current);
      setContradictionReviews(Object.fromEntries(
        (analysis.candidates || [])
          .filter((candidate) => candidate.analyst_review?.disposition)
          .map((candidate) => [
            getContradictionPairKey(candidate),
            candidate.analyst_review,
          ]),
      ));
    } catch (error) {
      setWebState((current) => current ? {
        ...current,
        contradiction_analysis: {
          status: "failed",
          candidates: [],
          warnings: [{ message: error.message }],
        },
      } : current);
    } finally {
      setComparisonLoading(false);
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
  async function handleContradictionReview(candidate, disposition) {
    const pairKey = getContradictionPairKey(candidate);
    setContradictionReviewError(null);
    setContradictionReviews((current) => ({
      ...current,
      [pairKey]: { ...(current[pairKey] || {}), status: "saving" },
    }));
    try {
      const review = await reviewWebContradiction({
        evidenceAId: candidate.evidence_a.evidence_id,
        evidenceBId: candidate.evidence_b.evidence_id,
        address: addr,
        chain,
        disposition,
        resultId: metadata?.resultId || undefined,
        caseId: activeCaseId || undefined,
      });
      setContradictionReviews((current) => ({
        ...current,
        [pairKey]: review,
      }));
    } catch (error) {
      setContradictionReviewError(error.message);
      setContradictionReviews((current) => ({
        ...current,
        [pairKey]: {
          ...(current[pairKey] || {}),
          status: "error",
        },
      }));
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
          style={{
            padding: "8px 12px",
            border: "none",
            borderRadius: "2px",
            background: webLoading ? "var(--bg-elevated)" : "var(--accent-amber)",
            color: webLoading ? "var(--text-dim)" : "#000",
            fontFamily: "var(--font-mono)",
            fontSize: "var(--text-xs)",
            fontWeight: 700,
            letterSpacing: "0.08em",
            cursor: webLoading ? "wait" : "pointer",
            transition: "background 0.15s, transform 0.15s",
          }}
          onMouseEnter={(event) => {
            if (!webLoading) event.currentTarget.style.background = "#d4870e";
          }}
          onMouseLeave={(event) => {
            if (!webLoading) event.currentTarget.style.background = "var(--accent-amber)";
          }}
        >
          {webLoading ? "SEARCHING…" : "PUBLIC INTELLIGENCE"}
        </button>
        {webState && (
          <span style={{ color: "var(--text-secondary)" }}>
            {webState.status}
            {webState.cache_status ? ` · cache ${webState.cache_status}` : ""}
            {Array.isArray(webState.mentions) && (
              webState.mentions.length > INITIAL_WEB_MENTION_COUNT
                ? ` · ${Math.min(visibleMentionCount, webState.mentions.length, MAX_WEB_MENTION_COUNT)} of ${Math.min(webState.mentions.length, MAX_WEB_MENTION_COUNT)} mentions`
                : ` · ${webState.mentions.length} mentions`
            )}
          </span>
        )}
        {webState?.status === "rate_limited" && (
          <div role="status" style={{
            marginBottom: 8,
            color: "var(--text-secondary)",
            fontFamily: "var(--font-mono)",
            fontSize: "0.65rem",
          }}>
            Public intelligence search is temporarily paused by the provider.
            Try again in about {Math.max(1, webState.retry_after_seconds || 60)} seconds.
            Cached results remain available.
          </div>
        )}
        {webState?.verification?.status === "no_exact_matches" && (
          <div role="status" style={{
            marginBottom: 8,
            padding: "8px 10px",
            border: "1px solid var(--border-normal)",
            color: "var(--text-secondary)",
            fontFamily: "var(--font-mono)",
            fontSize: "0.65rem",
          }}>
            No exact-address mentions were verified in the source text returned for{" "}
            {webState.verification.candidate_count} search results. No unverified results are shown.
            This search is limited to the provider results and sources checked; it cannot prove that
            no public reporting exists elsewhere.
          </div>
        )}
        {webState?.verification?.status === "incomplete" && (
          <div role="status" style={{
            marginBottom: 8,
            padding: "8px 10px",
            border: "1px solid var(--border-normal)",
            color: "var(--text-secondary)",
            fontFamily: "var(--font-mono)",
            fontSize: "0.65rem",
          }}>
            No unverified results are shown. The search provider did not return source text for{" "}
            {webState.verification.unverifiable_candidate_count} candidate result(s), so their
            contents could not be checked. This is not a finding that no sources exist.
          </div>
        )}
        {webState?.verification?.status === "matches_found"
          && webState.verification.unverifiable_candidate_count > 0 && (
            <div role="status" style={{
              marginBottom: 8,
              color: "var(--text-secondary)",
              fontFamily: "var(--font-mono)",
              fontSize: "0.62rem",
            }}>
              {webState.verification.unverifiable_candidate_count} additional candidate(s) had no
              retrievable source text and were excluded.
            </div>
          )}
      </div>
      {webState?.mentions?.length > 0 && (
        <div style={{
          color: "var(--text-dim)",
          fontFamily: "var(--font-mono)",
          fontSize: "0.58rem",
          marginBottom: 6,
        }}>
          Recognized publisher tiers are prioritized ahead of unclassified sources. Source type is not proof of truthfulness; relevance is a text-match heuristic, not claim verification.
          <div style={{ marginTop: 3 }}>
            If AI is enabled, search also runs exact-quote selection; source comparison is separate and manual.
          </div>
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
          {webState.mentions.slice(0, visibleMentionCount).map((mention) => {
            const sourceType = mention.source_type || {
              label: "Unclassified",
              reason: "Publisher type was not classified.",
            };
            const relevance = mention.relevance || {
              label: "Contextual / unverified",
              reason: "This result predates transparent relevance classification.",
            };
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
                    {sourceType.tier_label ? `${sourceType.tier_label} · ` : ""}SOURCE · {sourceType.label}
                  </span>
                  <span title={relevance.reason} style={intelTagStyle("#FBBF24")}>
                    {relevance.label}
                  </span>
                  <span style={intelTagStyle("#A78BFA")}>REPORTED</span>
                </div>
                <div title={relevance.reason} style={{ color: "var(--text-secondary)", marginBottom: 5 }}>
                  {relevance.reason}
                </div>
                <button type="button" onClick={() => setSelectedMention(mention)}
                  style={{ marginTop: 5, padding: "3px 6px", fontSize: "0.58rem" }}>
                  READ REPORT
                </button>
              </article>
            );
          })}
        </div>
      )}
      {webState?.mentions?.length > visibleMentionCount
        && visibleMentionCount < MAX_WEB_MENTION_COUNT && (
        <button
          type="button"
          onClick={() => setVisibleMentionCount((current) => (
            getNextWebMentionCount(current, webState.mentions.length)
          ))}
          style={{ marginBottom: 8, padding: "6px 9px" }}
        >
          SHOW {Math.min(5, webState.mentions.length - visibleMentionCount)} MORE
        </button>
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
      {webState?.mentions?.length > 0 && (
        <section
          aria-label="Cross-source AI comparison controls and analyst review"
          style={{
            marginBottom: 8,
            border: "1px solid var(--border-normal)",
            padding: "8px 10px",
            color: "var(--text-secondary)",
            fontFamily: "var(--font-mono)",
            fontSize: "0.65rem",
          }}
        >
          <div style={{ fontWeight: 700, marginBottom: 5 }}>
            CROSS-SOURCE SCREEN · CANDIDATES ONLY · ANALYST REVIEW REQUIRED
          </div>
          <div style={{ marginBottom: 7 }}>
            Run this comparison only when you choose; it sends the current persisted source snippets
            to the configured AI model and may use AI credits.
          </div>
          <button
            type="button"
            className="intel-compare-button"
            onClick={handleCompareSources}
            disabled={comparisonLoading
              || webState.mentions.filter((mention) => mention.evidence_id).length < 2
              || ["disabled", "not_configured"].includes(webState.llm_synthesis?.status)}
          >
            {comparisonLoading ? "COMPARING SOURCES..." : "RUN AI COMPARISON"}
          </button>
          {webState.mentions.filter((mention) => mention.evidence_id).length < 2 && (
            <div style={{ marginBottom: 8 }}>
              At least two persisted source mentions are required for comparison.
            </div>
          )}
          {webState.contradiction_analysis?.status === "not_run" && (
            <div>Not run. Select RUN AI COMPARISON to spend AI credits and screen these sources.</div>
          )}
          {webState.contradiction_analysis?.status === "disabled" && (
            <div>AI comparison is disabled. Enable WEB_INTELLIGENCE_LLM_ENABLED and configure an Anthropic API key.</div>
          )}
          {webState.contradiction_analysis?.status === "candidates_found" && (
            <>
              <div style={{ marginBottom: 7 }}>
                AI flagged possible conflicts for review. This does not establish which source is
                correct or confirm any claim.
              </div>
              {webState.contradiction_analysis.candidates.map((candidate, index) => (
                <ContradictionReviewCard
                  key={`${candidate.evidence_a.evidence_id}:${candidate.evidence_b.evidence_id}:${index}`}
                  candidate={candidate}
                  review={contradictionReviews[getContradictionPairKey(candidate)]}
                  onReview={handleContradictionReview}
                />
              ))}
            </>
          )}
          {webState.contradiction_analysis?.status === "none_found" && (
            <div>
              No potential contradiction was flagged. This does not mean the sources agree or that
              their claims are verified.
            </div>
          )}
          {webState.contradiction_analysis?.status === "insufficient_evidence" && (
            <div>
              Comparison did not run: at least two persisted source snippets with citations are
              required.
            </div>
          )}
          {webState.contradiction_analysis?.status === "not_configured" && (
            <div>
              AI screening is not configured. It requires WEB_INTELLIGENCE_LLM_ENABLED=true and an
              Anthropic API key.
            </div>
          )}
          {webState.contradiction_analysis?.status === "failed" && (
            <div role="alert">
              AI comparison failed before it could return a validated result. This is not a
              no-conflicts finding. Check the server log for the underlying model/API error.
            </div>
          )}
          {webState.contradiction_analysis?.status === "rejected" && (
            <div role="alert">
              The model response was rejected because its source IDs or quotations did not pass
              exact-evidence validation. This is not a no-conflicts finding.
            </div>
          )}
          {webState.contradiction_analysis?.status === "evidence_unavailable" && (
            <div role="alert">
              One or more selected source records could not be loaded for this address. Run Public
              Intelligence again to persist current evidence before comparing.
            </div>
          )}
          {webState.contradiction_analysis?.warnings?.length > 0 && (
            <div
              role="status"
              style={{
                marginTop: 5,
                color: "var(--text-dim)",
                overflowWrap: "anywhere",
              }}
            >
              {webState.contradiction_analysis.warnings.map((warning, index) => (
                <div key={`${warning.code || "comparison-warning"}-${index}`}>
                  {warning.code ? `${warning.code}: ` : ""}
                  {warning.message || "No additional diagnostic details were returned."}
                </div>
              ))}
            </div>
          )}
        </section>
      )}
      {contradictionReviewError && (
        <div role="alert" style={{ marginBottom: 8, color: "var(--accent-red)", fontSize: "0.65rem" }}>
          Contradiction review not saved: {contradictionReviewError}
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
      {selectedMention && (
        <div
          role="presentation"
          onMouseDown={(event) => {
            if (event.target === event.currentTarget) setSelectedMention(null);
          }}
          style={{
            position: "fixed",
            inset: 0,
            zIndex: 1000,
            display: "flex",
            justifyContent: "center",
            alignItems: "center",
            padding: 20,
            background: "rgba(0, 0, 0, 0.78)",
          }}
        >
          <section
            role="dialog"
            aria-modal="true"
            aria-labelledby="public-intelligence-dialog-title"
            style={{
              width: "min(820px, 100%)",
              maxHeight: "min(82vh, 760px)",
              overflowY: "auto",
              background: "var(--bg-card)",
              border: "1px solid var(--border-normal)",
              boxShadow: "0 18px 60px rgba(0,0,0,.65)",
              padding: 16,
              fontFamily: "var(--font-mono)",
              fontSize: "0.7rem",
              color: "var(--text-primary)",
            }}
          >
            <div style={{ display: "flex", justifyContent: "space-between", gap: 12 }}>
              <h2 id="public-intelligence-dialog-title"
                style={{ margin: 0, fontSize: "0.9rem", lineHeight: 1.4 }}>
                {selectedMention.title}
              </h2>
              <button ref={dialogCloseRef} type="button" aria-label="Close report details"
                onClick={() => setSelectedMention(null)} style={{ alignSelf: "flex-start" }}>
                CLOSE
              </button>
            </div>
            <div style={{ display: "flex", flexWrap: "wrap", gap: 6, margin: "12px 0" }}>
              <span style={intelTagStyle("#60A5FA")}>
                {selectedMention.source_type?.tier_label
                  ? `${selectedMention.source_type.tier_label} · ` : ""}
                SOURCE · {selectedMention.source_type?.label || "Unclassified"}
              </span>
              <span style={intelTagStyle("#FBBF24")}>
                {selectedMention.relevance?.label || "Contextual / unverified"}
              </span>
              <span style={intelTagStyle("#A78BFA")}>REPORTED</span>
              {selectedMention.published_at && (
                <span style={intelTagStyle("#94A3B8")}>PUBLISHED · {selectedMention.published_at}</span>
              )}
            </div>
            <div style={{ display: "grid", gap: 10, lineHeight: 1.5 }}>
              <div>
                <div style={dialogSectionLabel}>SOURCE</div>
                <a href={selectedMention.url} target="_blank" rel="noreferrer">
                  {selectedMention.source_domain || selectedMention.url}
                </a>
                <div style={{ color: "var(--text-dim)", overflowWrap: "anywhere", marginTop: 3 }}>
                  {selectedMention.url}
                </div>
              </div>
              <div>
                <div style={dialogSectionLabel}>WHY THIS RESULT IS CLASSIFIED THIS WAY</div>
                <div>{selectedMention.source_type?.reason || "Publisher type is unclassified."}</div>
                <div style={{ color: "var(--text-secondary)", marginTop: 3 }}>
                  {selectedMention.relevance?.reason || "No relevance explanation is available."}
                </div>
              </div>
              <div>
                <div style={dialogSectionLabel}>CAPTURED SEARCH EXCERPT</div>
                <div style={{
                  whiteSpace: "pre-wrap",
                  overflowWrap: "anywhere",
                  maxHeight: 320,
                  overflowY: "auto",
                  border: "1px solid var(--border-dim)",
                  background: "var(--bg-elevated)",
                  padding: 10,
                }}>
                  {selectedMention.snippet || "The search provider returned no excerpt."}
                </div>
                <div style={{ color: "var(--text-dim)", marginTop: 4 }}>
                  This is the search provider’s captured excerpt, not necessarily the full article.
                  Open the source link above to read the original report.
                </div>
              </div>
              {selectedMention.evidence_id && (
                <div>
                  <div style={dialogSectionLabel}>EVIDENCE</div>
                  <div>Evidence ID: {selectedMention.evidence_id}</div>
                  <div style={{ color: "var(--text-secondary)", marginTop: 3 }}>
                    Exact address match verified in {selectedMention.address_match_basis?.replace(/_/g, " ") || "returned source text"}.
                  </div>
                  {selectedMention.address_match_excerpt && (
                    <blockquote style={{
                      margin: "6px 0 0",
                      padding: "6px 8px",
                      borderLeft: "2px solid var(--accent-cyan)",
                      color: "var(--text-secondary)",
                      lineHeight: 1.45,
                    }}>
                      {selectedMention.address_match_excerpt}
                    </blockquote>
                  )}
                </div>
              )}
            </div>
            {selectedMention.evidence_id && (
              <div style={{ display: "flex", flexWrap: "wrap", gap: 6, marginTop: 14 }}>
                {[
                  ["relevant", "RELEVANT"],
                  ["not_relevant", "NOT RELEVANT"],
                  ["needs_follow_up", "FOLLOW UP"],
                ].map(([disposition, label]) => (
                  <button key={disposition} type="button"
                    onClick={() => handleMentionReview(selectedMention.evidence_id, disposition)}
                    style={{ padding: "5px 7px", fontSize: "0.6rem" }}>
                    {webReviews[selectedMention.evidence_id] === disposition ? `✓ ${label}` : label}
                  </button>
                ))}
                <button
                  type="button"
                  onClick={() => handleAddToCase(selectedMention)}
                  disabled={!activeCaseId
                    || caseAttachments[selectedMention.evidence_id]?.status === "saving"
                    || caseAttachments[selectedMention.evidence_id]?.status === "saved"}
                  title={activeCaseId
                    ? `Attach to ${activeCaseName || `case #${activeCaseId}`}`
                    : "Set an active case in the header first"}
                  style={{ padding: "5px 7px", fontSize: "0.6rem" }}
                >
                  {caseAttachments[selectedMention.evidence_id]?.status === "saving" ? "ADDING…" :
                    caseAttachments[selectedMention.evidence_id]?.status === "saved" ? "✓ ADDED TO CASE" : "＋ ADD TO ACTIVE CASE"}
                </button>
              </div>
            )}
            {reviewError && (
              <div role="alert" style={{ color: "var(--accent-red)", marginTop: 8 }}>
                Evidence review not saved: {reviewError}
              </div>
            )}
            {!activeCaseId && selectedMention.evidence_id && (
              <div style={{ color: "var(--text-dim)", marginTop: 6 }}>
                Set an active case in the header to attach this source.
              </div>
            )}
            {caseAttachments[selectedMention.evidence_id]?.error && (
              <div role="alert" style={{ color: "var(--accent-red)", marginTop: 8 }}>
                Case attachment failed: {caseAttachments[selectedMention.evidence_id].error}
              </div>
            )}
          </section>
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

function getContradictionPairKey(candidate) {
  return [
    candidate.evidence_a.evidence_id,
    candidate.evidence_b.evidence_id,
  ].sort().join(":");
}

function ContradictionReviewCard({ candidate, review, onReview }) {
  const saving = review?.status === "saving";
  const decisions = [
    ["possible_contradiction_confirmed", "CONFIRM CONFLICT"],
    ["not_a_contradiction", "NOT A CONTRADICTION"],
    ["needs_follow_up", "FOLLOW UP"],
  ];

  return (
    <article style={{
      borderTop: "1px solid var(--border-normal)",
      paddingTop: 7,
      marginTop: 7,
    }}>
      {[candidate.evidence_a, candidate.evidence_b].map((source) => (
        <blockquote
          key={source.evidence_id}
          style={{
            margin: "6px 0",
            paddingLeft: 8,
            borderLeft: "2px solid var(--accent-amber)",
          }}
        >
          “{source.quote}”
          {" — "}
          <a href={source.url} target="_blank" rel="noreferrer">{source.title}</a>
          <div style={{ color: "var(--text-dim)", marginTop: 3 }}>
            Evidence: {source.evidence_id}
          </div>
        </blockquote>
      ))}
      <div style={{ display: "flex", flexWrap: "wrap", gap: 6, marginTop: 8 }}>
        {decisions.map(([disposition, label]) => (
          <button
            key={disposition}
            type="button"
            aria-pressed={review?.disposition === disposition}
            disabled={saving || review?.disposition === disposition}
            onClick={() => onReview(candidate, disposition)}
            style={{ padding: "5px 7px", fontSize: "0.6rem" }}
          >
            {saving ? "SAVING…" : review?.disposition === disposition ? `✓ ${label}` : label}
          </button>
        ))}
      </div>
      {review?.disposition && (
        <div style={{ color: "var(--text-dim)", marginTop: 6 }}>
          Saved decision
          {review.case_id ? ` · case #${review.case_id}` : ""}
          {review.reviewed_at ? ` · ${review.reviewed_at}` : ""}.
        </div>
      )}
      {review?.status === "error" && (
        <div role="alert" style={{ color: "var(--accent-red)", marginTop: 6 }}>
          Review could not be saved. Try again.
        </div>
      )}
    </article>
  );
}

const dialogSectionLabel = {
  color: "var(--text-dim)",
  fontSize: "0.58rem",
  letterSpacing: "0.08em",
  marginBottom: 4,
};
