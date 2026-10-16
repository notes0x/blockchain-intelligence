import { useState, useEffect, useCallback, useMemo, useRef, Fragment } from "react";
import { LinkIcon, XIcon, SearchIcon, RefreshIcon } from "./Icons.jsx";
import ScoreBadge from "./ScoreBadge.jsx";
import TokenBadge from "./TokenBadge.jsx";
import CopyAddress from "./CopyAddress.jsx";
import LabelButton from "./LabelButton.jsx";
import { WatchButton } from "./WatchButton";
import { claimSelectionsForDraft } from "./signalWorkflow.js";
import AddToActiveCaseButton from "./AddToActiveCaseButton.jsx";

// ── Helpers ──────────────────────────────────────────────────────────

const PATTERN_LABELS = {
  cex_withdrawal_hold:  "CEX Withdrawal",
  cex_to_cex:           "CEX → CEX",
  cex_dex_hold:         "CEX → DEX Hold",
  cex_dex_cex:          "CEX → DEX → CEX",
  cex_defi:             "CEX → DeFi",
  accumulation_series:  "Accumulation",
  dormant_activation:   "Dormant Act.",
  cex_deposit:          "CEX Deposit",
};

// The wallet of interest: receivers for withdrawals, senders for deposits.
function walletOf(signal) {
  return signal.pattern_type === "cex_deposit" ? signal.from_address : signal.to_address;
}

function walletCacheKey(signal) {
  return `${(signal.chain || "ethereum").toLowerCase()}:${(walletOf(signal) || "").toLowerCase()}`;
}

function lifecycleCacheKey(signal) {
  return `${walletCacheKey(signal)}:${signal.id}`;
}

function humanPattern(p) {
  return PATTERN_LABELS[p] || (p || "").replace(/_/g, " ");
}

function formatUSD(amount) {
  if (!amount && amount !== 0) return "—";
  const n = parseFloat(amount);
  if (isNaN(n)) return "—";
  if (n >= 1e9) return `$${(n / 1e9).toFixed(1)}B`;
  if (n >= 1e6) return `$${(n / 1e6).toFixed(1)}M`;
  if (n >= 1e3) return `$${(n / 1e3).toFixed(0)}K`;
  return `$${n.toFixed(0)}`;
}

function relativeTime(ts) {
  if (!ts) return "—";
  const diff = Date.now() - new Date(ts).getTime();
  const mins = Math.floor(diff / 60000);
  if (mins < 1) return "now";
  if (mins < 60) return `${mins}m`;
  const hrs = Math.floor(mins / 60);
  if (hrs < 24) return `${hrs}h`;
  return `${Math.floor(hrs / 24)}d`;
}

function twitterLength(text) {
  const urls = text.match(/https?:\/\/\S+/g) || [];
  let len = text.length;
  for (const u of urls) len = len - u.length + 23;
  return len;
}

async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text);
  } catch {
    const el = document.createElement("textarea");
    el.value = text;
    el.style.cssText = "position:fixed;opacity:0";
    document.body.appendChild(el);
    el.select();
    document.execCommand("copy");
    document.body.removeChild(el);
  }
}

// ── Exchange identity badges ──────────────────────────────────────────

const EXCHANGE_BADGES = {
  "Coinbase Prime": { bg: "#0052FF", text: "#fff", label: "CP" },
  "Coinbase":       { bg: "#0052FF", text: "#fff", label: "CB" },
  "Binance":        { bg: "#F0B90B", text: "#000", label: "BN" },
  "Bitfinex":       { bg: "#16B157", text: "#fff", label: "BF" },
  "OKX":            { bg: "#FFFFFF", text: "#000", label: "OK" },
  "Bybit":          { bg: "#F7A600", text: "#000", label: "BB" },
  "Kraken":         { bg: "#5741D9", text: "#fff", label: "KR" },
  "KuCoin":         { bg: "#24AE8F", text: "#fff", label: "KC" },
  "Gemini":         { bg: "#00DCFA", text: "#000", label: "GM" },
};
const BADGE_DEFAULT = { bg: "#334155", text: "#94A3B8", label: "?" };

function getExchangeBadge(name) {
  const n = (name || "").toLowerCase();
  if (n.includes("coinbase prime") || n.includes("coinbase pri")) return EXCHANGE_BADGES["Coinbase Prime"];
  if (n.includes("coinbase"))  return EXCHANGE_BADGES["Coinbase"];
  if (n.includes("binance"))   return EXCHANGE_BADGES["Binance"];
  if (n.includes("bitfinex"))  return EXCHANGE_BADGES["Bitfinex"];
  if (n.startsWith("okx"))     return EXCHANGE_BADGES["OKX"];
  if (n.includes("bybit"))     return EXCHANGE_BADGES["Bybit"];
  if (n.includes("kraken"))    return EXCHANGE_BADGES["Kraken"];
  if (n.includes("kucoin"))    return EXCHANGE_BADGES["KuCoin"];
  if (n.includes("gemini"))    return EXCHANGE_BADGES["Gemini"];
  return BADGE_DEFAULT;
}

function ExchangeBadge({ name }) {
  const b = getExchangeBadge(name);
  return (
    <span style={{
      display:        "inline-flex",
      alignItems:     "center",
      justifyContent: "center",
      width:          "20px",
      height:         "20px",
      borderRadius:   "3px",
      background:     b.bg,
      color:          b.text,
      fontFamily:     "var(--font-mono)",
      fontSize:       "0.6rem",
      fontWeight:     700,
      flexShrink:     0,
      marginRight:    "6px",
    }}>
      {b.label}
    </span>
  );
}

// ── Flow direction badge ──────────────────────────────────────────────

function DirectionBadge({ direction }) {
  const isDeposit = direction === "deposit";
  return (
    <span
      title={isDeposit ? "Deposit — into exchange" : "Withdrawal — out of exchange"}
      style={{
        display:        "inline-flex",
        alignItems:     "center",
        justifyContent: "center",
        width:          "16px",
        height:         "16px",
        borderRadius:   "2px",
        fontFamily:     "var(--font-mono)",
        fontSize:       "0.7rem",
        fontWeight:     700,
        flexShrink:     0,
        color:          isDeposit ? "var(--accent-amber)" : "var(--accent-green)",
        background:     isDeposit ? "rgba(232,152,32,0.1)"  : "rgba(52,199,89,0.1)",
        border:         `1px solid ${isDeposit ? "rgba(232,152,32,0.3)" : "rgba(52,199,89,0.3)"}`,
      }}
    >
      {isDeposit ? "→" : "←"}
    </span>
  );
}

// ── Scanline loading ──────────────────────────────────────────────────

function ScanlineLoading() {
  return (
    <div style={{ position: "relative", overflow: "hidden", padding: "48px 0" }}>
      {[...Array(8)].map((_, i) => (
        <div key={i} className="scanline-loading" style={{
          height: "40px",
          margin: "2px 0",
          borderBottom: "1px solid var(--border-dim)",
          opacity: 1 - i * 0.1,
        }} />
      ))}
      <div style={{
        position:   "absolute",
        inset:      0,
        display:    "flex",
        alignItems: "center",
        justifyContent: "center",
        fontFamily: "var(--font-mono)",
        fontSize:   "var(--text-xs)",
        letterSpacing: "0.12em",
        color:      "var(--text-dim)",
      }}>
        SCANNING SIGNALS…
      </div>
    </div>
  );
}

// ── Empty state ───────────────────────────────────────────────────────

function EmptyState() {
  return (
    <div style={{ display: "flex", flexDirection: "column", alignItems: "center", justifyContent: "center", padding: "64px 0" }}>
      <div style={{
        fontFamily:    "var(--font-mono)",
        fontSize:      "var(--text-sm)",
        letterSpacing: "0.12em",
        color:         "var(--text-dim)",
        textAlign:     "center",
        lineHeight:    1.9,
      }}>
        NO SIGNALS ABOVE THRESHOLD<br />
        <span style={{ fontSize: "var(--text-xs)", letterSpacing: "0.06em" }}>
          Run the pipeline to surface new flows.
        </span>
      </div>
    </div>
  );
}

// ── Filter bar ────────────────────────────────────────────────────────

function FilterBar({ filters, setFilter, signals, onRefresh, loading, totalCount }) {
  const exchanges = useMemo(() => {
    const counts = {};
    signals.forEach((s) => {
      const name = s.from_entity_name || s.from_entity_name_full;
      if (name) counts[name] = (counts[name] || 0) + 1;
    });
    return Object.entries(counts).sort((a, b) => b[1] - a[1]).slice(0, 5).map(([n]) => n);
  }, [signals]);

  const now = new Date().toLocaleTimeString();

  return (
    <div style={{
      display:       "flex",
      alignItems:    "center",
      flexWrap:      "wrap",
      gap:           "8px",
      padding:       "8px 16px",
      background:    "var(--bg-elevated)",
      borderBottom:  "1px solid var(--border-dim)",
      flexShrink:    0,
    }}>
      {/* Score chips */}
      <div style={{ display: "flex", gap: "2px" }}>
        {[
          { label: "ALL",  val: 0  },
          { label: "65+",  val: 65 },
          { label: "80+",  val: 80 },
          { label: "90+",  val: 90 },
        ].map(({ label, val }) => (
          <button
            key={val}
            className={`filter-chip ${filters.minScore === val ? "filter-chip-active" : ""}`}
            onClick={() => setFilter("minScore", val)}
          >
            {label}
          </button>
        ))}
      </div>

      <div style={{ width: "1px", height: "16px", background: "var(--border-dim)" }} />

      {/* Status chips */}
      <div style={{ display: "flex", gap: "2px" }}>
        {[
          { label: "PENDING", val: "pending" },
          { label: "DRAFTED", val: "drafted" },
          { label: "ALL",     val: "all"     },
        ].map(({ label, val }) => (
          <button
            key={val}
            className={`filter-chip ${filters.status === val ? "filter-chip-active" : ""}`}
            onClick={() => setFilter("status", val)}
          >
            {label}
          </button>
        ))}
      </div>

      <div style={{ width: "1px", height: "16px", background: "var(--border-dim)" }} />

      {/* Direction chips */}
      <div style={{ display: "flex", gap: "2px" }}>
        {[
          { label: "ALL",         val: "all"        },
          { label: "WITHDRAWALS", val: "withdrawal" },
          { label: "DEPOSITS",    val: "deposit"    },
        ].map(({ label, val }) => (
          <button
            key={val}
            className={`filter-chip ${filters.direction === val ? "filter-chip-active" : ""}`}
            onClick={() => setFilter("direction", val)}
          >
            {label}
          </button>
        ))}
      </div>

      {/* Exchange chips — dynamic */}
      {exchanges.length > 0 && (
        <>
          <div style={{ width: "1px", height: "16px", background: "var(--border-dim)" }} />
          <div style={{ display: "flex", gap: "2px", flexWrap: "wrap" }}>
            <button
              className={`filter-chip ${filters.exchange === "" ? "filter-chip-active" : ""}`}
              onClick={() => setFilter("exchange", "")}
            >
              ALL
            </button>
            {exchanges.map((ex) => (
              <button
                key={ex}
                className={`filter-chip ${filters.exchange === ex ? "filter-chip-active" : ""}`}
                onClick={() => setFilter("exchange", ex)}
                style={{ maxWidth: "90px", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}
                title={ex}
              >
                {ex.replace(/\.(com|io|exchange)$/i, "").slice(0, 10)}
              </button>
            ))}
          </div>
        </>
      )}

      {/* Right: count + refresh */}
      <div style={{ marginLeft: "auto", display: "flex", alignItems: "center", gap: "12px" }}>
        {!loading && (
          <span style={{ fontFamily: "var(--font-mono)", fontSize: "var(--text-xs)", color: "var(--text-dim)" }}>
            {/* NEW: SignalsPagination — show "Showing X of Y" when total differs */}
            {totalCount !== null && totalCount > signals.length
              ? `Showing ${signals.length} of ${totalCount} signals`
              : `${signals.length} signal${signals.length !== 1 ? "s" : ""}`
            } · {now}
          </span>
        )}
        <button
          onClick={onRefresh}
          style={{
            display:       "flex",
            alignItems:    "center",
            gap:           "5px",
            fontFamily:    "var(--font-mono)",
            fontSize:      "var(--text-xs)",
            color:         "var(--text-secondary)",
            background:    "none",
            border:        "1px solid var(--border-normal)",
            borderRadius:  "2px",
            padding:       "2px 8px",
            cursor:        "pointer",
            letterSpacing: "0.06em",
            transition:    "all 0.12s",
          }}
          onMouseEnter={(e) => { e.currentTarget.style.borderColor = "var(--border-bright)"; e.currentTarget.style.color = "var(--text-primary)"; }}
          onMouseLeave={(e) => { e.currentTarget.style.borderColor = "var(--border-normal)"; e.currentTarget.style.color = "var(--text-secondary)"; }}
        >
          <RefreshIcon size={10} />
          REFRESH
        </button>
      </div>
    </div>
  );
}

// ── Aggregate stats (right panel, no selection) ───────────────────────

function AggregateStats({ signals }) {
  const total = signals.length;

  const byExchange = useMemo(() => {
    const m = {};
    signals.forEach((s) => {
      const n = s.from_entity_name || s.from_entity_name_full || "Unknown";
      m[n] = (m[n] || 0) + 1;
    });
    return Object.entries(m).sort((a, b) => b[1] - a[1]).slice(0, 7);
  }, [signals]);

  const byBand = useMemo(() => {
    let critical = 0, high = 0, medium = 0, low = 0;
    signals.forEach((s) => {
      if (s.score >= 90)      critical++;
      else if (s.score >= 75) high++;
      else if (s.score >= 65) medium++;
      else                    low++;
    });
    return [
      { label: "CRITICAL", count: critical, color: "var(--score-critical)" },
      { label: "HIGH",     count: high,     color: "var(--score-high)" },
      { label: "MEDIUM",   count: medium,   color: "var(--score-medium)" },
      { label: "LOW",      count: low,      color: "var(--score-low)" },
    ];
  }, [signals]);

  const topReceivers = useMemo(() => {
    const m = {};
    signals.forEach((s) => { m[s.to_address] = (m[s.to_address] || 0) + 1; });
    return Object.entries(m).sort((a, b) => b[1] - a[1]).slice(0, 6);
  }, [signals]);

  const maxEx = byExchange[0]?.[1] || 1;

  const SectionLabel = ({ text }) => (
    <div style={{
      fontFamily:    "var(--font-mono)",
      fontSize:      "0.65rem",
      letterSpacing: "0.1em",
      color:         "var(--text-secondary)",
      textTransform: "uppercase",
      marginBottom:  "10px",
      paddingBottom: "4px",
      borderBottom:  "1px solid var(--border-dim)",
    }}>
      {text}
    </div>
  );

  return (
    <div style={{ padding: "16px", display: "flex", flexDirection: "column", gap: "20px" }}>

      {/* Total */}
      <div>
        <SectionLabel text="Total signals" />
        <div style={{
          fontFamily: "var(--font-mono)",
          fontSize:   "2rem",
          fontWeight: 700,
          color:      "var(--accent-amber)",
          lineHeight: 1,
        }}>
          {total}
        </div>
        <div style={{ fontFamily: "var(--font-mono)", fontSize: "var(--text-xs)", color: "var(--text-dim)", marginTop: "2px" }}>
          above threshold
        </div>
      </div>

      {/* By exchange */}
      {byExchange.length > 0 && (
        <div>
          <SectionLabel text="By exchange" />
          <div style={{ display: "flex", flexDirection: "column", gap: "6px" }}>
            {byExchange.map(([name, count]) => (
              <div key={name} style={{ display: "flex", alignItems: "center", gap: "8px" }}>
                <div style={{
                  fontFamily:  "var(--font-mono)",
                  fontSize:    "0.67rem",
                  color:       "var(--text-secondary)",
                  width:       "70px",
                  flexShrink:  0,
                  overflow:    "hidden",
                  textOverflow: "ellipsis",
                  whiteSpace:  "nowrap",
                }}>
                  {name.replace(/\.(com|io|exchange)$/i, "").slice(0, 10)}
                </div>
                <div style={{ flex: 1, height: "4px", background: "var(--border-dim)", position: "relative" }}>
                  <div style={{
                    position:  "absolute",
                    left:      0,
                    top:       0,
                    height:    "100%",
                    width:     `${(count / maxEx) * 100}%`,
                    background: "var(--accent-amber)",
                    opacity:   0.7,
                  }} />
                </div>
                <div style={{
                  fontFamily: "var(--font-mono)",
                  fontSize:   "0.65rem",
                  color:      "var(--text-dim)",
                  width:      "20px",
                  textAlign:  "right",
                  flexShrink: 0,
                }}>
                  {count}
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* By score band */}
      <div>
        <SectionLabel text="By risk band" />
        <div style={{ display: "flex", flexDirection: "column", gap: "5px" }}>
          {byBand.map(({ label, count, color }) => (
            <div key={label} style={{ display: "flex", alignItems: "center", gap: "8px" }}>
              <div style={{
                fontFamily:  "var(--font-mono)",
                fontSize:    "0.60rem",
                letterSpacing: "0.08em",
                color,
                width:       "56px",
                flexShrink:  0,
              }}>
                {label}
              </div>
              <div style={{ flex: 1, height: "3px", background: "var(--border-dim)", position: "relative" }}>
                <div style={{
                  position:  "absolute", left: 0, top: 0,
                  height:    "100%",
                  width:     total > 0 ? `${(count / total) * 100}%` : "0%",
                  background: color,
                  opacity:   0.8,
                }} />
              </div>
              <div style={{
                fontFamily: "var(--font-mono)", fontSize: "0.65rem",
                color:      "var(--text-dim)", width: "20px", textAlign: "right", flexShrink: 0,
              }}>
                {count}
              </div>
            </div>
          ))}
        </div>
      </div>

      {/* Top receivers */}
      {topReceivers.length > 0 && (
        <div>
          <SectionLabel text="Top receivers" />
          <div style={{ display: "flex", flexDirection: "column", gap: "6px" }}>
            {topReceivers.map(([addr, count]) => (
              <div key={addr} style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: "8px" }}>
                <CopyAddress address={addr} />
                {count > 1 && (
                  <span style={{
                    fontFamily:  "var(--font-mono)",
                    fontSize:    "0.60rem",
                    color:       "var(--accent-amber)",
                    background:  "rgba(232,152,32,0.1)",
                    border:      "1px solid rgba(232,152,32,0.3)",
                    borderRadius: "2px",
                    padding:     "1px 5px",
                    flexShrink:  0,
                  }}>
                    ×{count}
                  </span>
                )}
              </div>
            ))}
          </div>
        </div>
      )}

      {total === 0 && (
        <EmptyState />
      )}
    </div>
  );
}

// ── Signal detail (right panel, row selected) ─────────────────────────

function DraftValidationNotice({ validation }) {
  const status = validation?.status || "unverified";
  const failed = status === "failed";
  const passed = status === "passed";
  const color = failed ? "var(--accent-red)" : passed ? "var(--accent-amber)" : "var(--text-secondary)";
  const sourceReview = validation?.scope?.startsWith("Evidence links");
  const label = failed
    ? `${sourceReview ? "SOURCE REVIEW" : "NUMERIC CHECK"} FAILED — ${validation.reason}`
    : passed
      ? sourceReview
        ? `SOURCE REVIEW PASSED — ${validation.reason} ${validation.scope}`
        : "NUMERIC CHECK PASSED — numeric claims match stored context; semantic claims still need analyst review."
      : `DRAFT NOT VALIDATED — ${validation?.reason || "Source context or validation result is unavailable."}`;

  return (
    <div role="status" style={{
      marginBottom: "8px",
      padding: "6px 8px",
      border: `1px solid ${failed ? "rgba(229,57,53,0.35)" : "var(--border-dim)"}`,
      borderRadius: "2px",
      color,
      fontFamily: "var(--font-mono)",
      fontSize: "0.60rem",
      lineHeight: 1.5,
    }}>
      {label}
    </div>
  );
}

function SignalDetail({ signal, onInvestigate, onLabelAddress, onGenerate, generating, showNotes, notes, onNotesChange, onGenerateWithNotes, onSkipNotes, lifecycle, onReview, reviewing, onSignalUpdated }) {
  const [copiedTweet, setCopiedTweet] = useState(false);
  const [revealText, setRevealText]   = useState("");
  const [revealing, setRevealing]     = useState(false);
  const [workflowData, setWorkflowData] = useState(null);
  const [draftText, setDraftText] = useState(signal.tweet_draft || "");
  const [claimSelections, setClaimSelections] = useState([]);
  const [analystReviewed, setAnalystReviewed] = useState(false);
  const [editingDraft, setEditingDraft] = useState(false);
  const [workflowBusy, setWorkflowBusy] = useState(false);
  const [workflowError, setWorkflowError] = useState(null);
  const revealRef = useRef(null);

  const showDraft = Boolean(signal.tweet_draft) && !["published", "ignored"].includes(signal.tweet_status);
  const tweetLen  = signal.tweet_draft ? twitterLength(signal.tweet_draft) : 0;

  useEffect(() => {
    setDraftText(signal.tweet_draft || "");
    setEditingDraft(false);
  }, [signal.id, signal.tweet_draft]);

  useEffect(() => {
    let active = true;
    fetch(`/api/signals/${signal.id}/report`)
      .then((response) => {
        if (!response.ok) throw new Error(`Report request failed (HTTP ${response.status})`);
        return response.json();
      })
      .then((data) => {
        if (!active) return;
        setWorkflowData(data);
        const saved = data.draft_review?.claim_validation?.claims || [];
        setClaimSelections(claimSelectionsForDraft(signal.tweet_draft || "", saved));
        setAnalystReviewed(data.draft_review?.analyst_reviewed === true);
      })
      .catch((error) => {
        if (active) setWorkflowError(error.message);
      });
    return () => { active = false; };
  }, [signal.id, signal.tweet_draft]);

  // Animate tweet reveal when draft arrives
  useEffect(() => {
    if (!signal.tweet_draft) { setRevealText(""); return; }
    if (revealText === signal.tweet_draft) return;
    if (revealing) return;

    setRevealing(true);
    setRevealText("");
    let i = 0;
    const fullText = signal.tweet_draft;
    if (revealRef.current) clearInterval(revealRef.current);
    revealRef.current = setInterval(() => {
      i += 3;
      setRevealText(fullText.slice(0, i));
      if (i >= fullText.length) {
        setRevealText(fullText);
        setRevealing(false);
        clearInterval(revealRef.current);
      }
    }, 18);
    return () => clearInterval(revealRef.current);
  }, [signal.tweet_draft]);

  async function handleCopyTweet() {
    await copyText(signal.tweet_draft || "");
    setCopiedTweet(true);
    setTimeout(() => setCopiedTweet(false), 1500);
  }

  function updateDraftText(value) {
    setDraftText(value);
    setClaimSelections((current) => claimSelectionsForDraft(value, current));
  }

  function toggleEvidence(claimIndex, evidenceId) {
    setClaimSelections((current) => current.map((claim, index) => {
      if (index !== claimIndex) return claim;
      const evidenceIds = new Set(claim.evidence_ids);
      if (evidenceIds.has(evidenceId)) evidenceIds.delete(evidenceId);
      else evidenceIds.add(evidenceId);
      return { ...claim, evidence_ids: [...evidenceIds] };
    }));
  }

  async function runWorkflowAction(path, body, method = "POST") {
    setWorkflowBusy(true);
    setWorkflowError(null);
    try {
      const response = await fetch(`/api/signals/${signal.id}/${path}`, {
        method,
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || `Action failed (HTTP ${response.status})`);
      onSignalUpdated(signal.id, data);
      if (data.claim_validation) {
        setWorkflowData((current) => ({
          ...(current || {}),
          draft_review: {
            analyst_reviewed: analystReviewed,
            claim_validation: data.claim_validation,
          },
        }));
      }
      if (path === "draft") setEditingDraft(false);
      const reportResponse = await fetch(`/api/signals/${signal.id}/report`);
      if (!reportResponse.ok) throw new Error(`Workflow history refresh failed (HTTP ${reportResponse.status})`);
      setWorkflowData(await reportResponse.json());
      return data;
    } catch (error) {
      setWorkflowError(error.message);
      return null;
    } finally {
      setWorkflowBusy(false);
    }
  }

  function saveDraft() {
    runWorkflowAction("draft", {
      tweet_draft: draftText,
      claim_evidence: claimSelections,
      analyst_reviewed: analystReviewed,
    }, "PUT");
  }

  function rejectDraft() {
    const reason = window.prompt("Why is this draft being rejected?");
    if (reason?.trim()) runWorkflowAction("reject", { reason: reason.trim() });
  }

  function recordPublication() {
    if (!window.confirm("Only record a post that has already been published externally. This will not publish anything.")) return;
    const publishedUrl = window.prompt("URL of the already-published post:");
    if (publishedUrl?.trim()) runWorkflowAction("publication", { published_url: publishedUrl.trim() });
  }

  const SectionLabel = ({ text }) => (
    <div style={{
      fontFamily:    "var(--font-mono)",
      fontSize:      "0.65rem",
      letterSpacing: "0.1em",
      color:         "var(--text-secondary)",
      textTransform: "uppercase",
      marginBottom:  "8px",
      paddingBottom: "4px",
      borderBottom:  "1px solid var(--border-dim)",
    }}>
      {text}
    </div>
  );

  const isDeposit = signal.pattern_type === "cex_deposit" || signal.flow_direction === "deposit";
  const ctxJson = typeof signal.context_json === "object" && signal.context_json ? signal.context_json : {};
  const scoreFactors = Array.isArray(ctxJson.score_factors)
    ? ctxJson.score_factors.filter((factor) => typeof factor === "string" && factor.trim())
    : [];
  // For deposits the exchange is on the TO side; withdrawal path unchanged
  const exchangeName = isDeposit
    ? (signal.to_entity_name || signal.receiver_label || "Unknown Exchange")
    : (signal.from_entity_name_full || signal.from_entity_name || "Unknown Exchange");
  const receiverLabel = signal.receiver_label;
  const isKnown = receiverLabel && !/^0x[0-9a-fA-F]{40}$/i.test(receiverLabel);

  return (
    <div style={{ padding: "16px", display: "flex", flexDirection: "column", gap: "16px", fontFamily: "var(--font-ui)" }}>

      {/* Score + pattern header */}
      <div style={{ display: "flex", alignItems: "flex-start", gap: "12px" }}>
        <ScoreBadge score={signal.score} size="lg" />
        <div>
          <div style={{ fontFamily: "var(--font-mono)", fontSize: "var(--text-xs)", color: "var(--text-secondary)", letterSpacing: "0.06em" }}>
            {humanPattern(signal.pattern_type).toUpperCase()}
          </div>
          <div style={{ fontFamily: "var(--font-mono)", fontSize: "var(--text-xs)", color: "var(--text-dim)", marginTop: "2px" }}>
            {exchangeName}
          </div>
        </div>
        {signal.token_symbol && (
          <div style={{ marginLeft: "auto" }}>
            <TokenBadge symbol={signal.token_symbol} />
          </div>
        )}
      </div>

      {/* Amount */}
      <div>
        <div style={{ fontFamily: "var(--font-mono)", fontSize: "1.75rem", fontWeight: 700, color: "#FFFFFF", lineHeight: 1, letterSpacing: "-0.02em" }}>
          {formatUSD(signal.amount_usd)}
        </div>
        {signal.amount && signal.token_symbol && (
          <div style={{ fontFamily: "var(--font-mono)", fontSize: "var(--text-xs)", color: "var(--text-secondary)", marginTop: "4px" }}>
            {Number(signal.amount).toLocaleString(undefined, { maximumFractionDigits: 2 })} {signal.token_symbol}
          </div>
        )}
      </div>

      <div>
        <SectionLabel text="Why this score" />
        {scoreFactors.length > 0 ? (
          <ul style={{ margin: "0", padding: "0 0 0 16px", display: "flex", flexDirection: "column", gap: "5px" }}>
            {scoreFactors.map((factor, index) => {
              const isPositive = /^\+\d+:/.test(factor);
              const isNegative = /^-\d+:/.test(factor);
              return (
                <li key={`${index}-${factor}`} style={{
                  fontFamily: "var(--font-mono)",
                  fontSize: "0.65rem",
                  color: isPositive ? "var(--accent-green, #22c55e)" : isNegative ? "var(--accent-red, #ef4444)" : "var(--text-secondary)",
                  lineHeight: 1.5,
                  overflowWrap: "anywhere",
                }}>
                  {factor}
                </li>
              );
            })}
          </ul>
        ) : (
          <div style={{ fontFamily: "var(--font-mono)", fontSize: "0.62rem", color: "var(--text-dim)" }}>
            Score rationale was not saved for this signal.
          </div>
        )}
        <div style={{ fontFamily: "var(--font-mono)", fontSize: "0.58rem", color: "var(--text-dim)", marginTop: "7px" }}>
          Rule-based score factors, not a probability or confidence estimate.
        </div>
      </div>

      <div>
        <SectionLabel text="Analyst feedback" />
        <div style={{ fontFamily: "var(--font-mono)", fontSize: "0.62rem", color: "var(--text-dim)", marginBottom: "8px" }}>
          Record signal quality for calibration. This does not change the score.
        </div>
        <div style={{ display: "flex", gap: "6px" }}>
          {[
            { value: "useful", label: "✓ USEFUL", color: "var(--accent-green, #22c55e)", background: "rgba(34,197,94,0.10)" },
            { value: "noisy", label: "⚠ NOISY", color: "var(--accent-red, #ef4444)", background: "rgba(239,68,68,0.10)" },
          ].map(({ value, label, color, background }) => {
            const selected = signal.analyst_feedback === value;
            return (
              <button key={value} type="button" disabled={reviewing}
                aria-pressed={selected}
                onClick={() => onReview(value)}
                style={{ fontFamily: "var(--font-mono)", fontSize: "0.60rem", letterSpacing: "0.06em",
                  color: selected ? color : "var(--text-secondary)",
                  background: selected ? background : "transparent",
                  border: `1px solid ${selected ? color : "var(--border-normal)"}`,
                  borderRadius: "2px", padding: "5px 9px", cursor: reviewing ? "wait" : "pointer",
                  opacity: reviewing ? 0.6 : 1 }}>
                {reviewing ? "SAVING…" : label}
              </button>
            );
          })}
        </div>
        {signal._feedbackError && (
          <div role="alert" style={{ fontFamily: "var(--font-mono)", fontSize: "0.60rem",
            color: "var(--accent-red, #ef4444)", marginTop: "6px" }}>
            {signal._feedbackError}
          </div>
        )}
      </div>

      {/* Cycle detected banner — deposit completing a withdrawal→deposit cycle */}
      {isDeposit && ctxJson.cycle_detected && (
        <div style={{
          fontFamily:   "var(--font-mono)",
          fontSize:     "var(--text-xs)",
          color:        "var(--accent-amber)",
          background:   "rgba(232,152,32,0.08)",
          border:       "1px solid rgba(232,152,32,0.3)",
          borderRadius: "2px",
          padding:      "8px 10px",
          lineHeight:   1.6,
        }}>
          ⟳ Lifecycle cycle detected — this wallet previously withdrew from{" "}
          {ctxJson.prior_exchange || "an exchange"}
          {ctxJson.days_between != null ? ` ${ctxJson.days_between} days ago` : ""}
        </div>
      )}

      {/* Addresses */}
      <div>
        <SectionLabel text="Addresses" />
        <div style={{ display: "flex", flexDirection: "column", gap: "6px" }}>
          {isDeposit ? (
            <>
              <div style={{ display: "flex", gap: "8px", alignItems: "center" }}>
                <span style={{ fontFamily: "var(--font-mono)", fontSize: "0.6rem", letterSpacing: "0.05em", color: "var(--text-dim)", width: "110px", flexShrink: 0 }}>DEPOSITING WALLET</span>
                <div style={{ "--accent-cyan": "#60A5FA" }}>
                  <CopyAddress address={signal.from_address} showFull />
                </div>
              </div>
              <div style={{ display: "flex", gap: "8px", alignItems: "center" }}>
                <span style={{ fontFamily: "var(--font-mono)", fontSize: "0.6rem", letterSpacing: "0.05em", color: "var(--text-dim)", width: "110px", flexShrink: 0 }}>DESTINATION EXCHANGE</span>
                <span style={{ fontFamily: "var(--font-mono)", fontSize: "0.85rem", color: "var(--text-primary)", letterSpacing: "0.01em" }}>
                  {exchangeName}
                </span>
              </div>
            </>
          ) : (
            <>
              <div style={{ display: "flex", gap: "8px", alignItems: "center" }}>
                <span style={{ fontFamily: "var(--font-mono)", fontSize: "0.7rem", letterSpacing: "0.05em", color: "var(--text-dim)", width: "40px" }}>FROM</span>
                <span style={{ fontFamily: "var(--font-mono)", fontSize: "0.85rem", color: "var(--text-primary)", letterSpacing: "0.01em" }}>
                  {exchangeName}
                </span>
              </div>
              <div style={{ display: "flex", gap: "8px", alignItems: "center" }}>
                <span style={{ fontFamily: "var(--font-mono)", fontSize: "0.7rem", letterSpacing: "0.05em", color: "var(--text-dim)", width: "40px" }}>TO</span>
                <div style={{ "--accent-cyan": "#60A5FA" }}>
                  <CopyAddress address={signal.to_address} showFull />
                </div>
              </div>
              {isKnown && (
                <div style={{ display: "flex", gap: "8px", alignItems: "center" }}>
                  <span style={{ fontFamily: "var(--font-mono)", fontSize: "0.7rem", letterSpacing: "0.05em", color: "var(--text-dim)", width: "40px" }}>LABEL</span>
                  <span style={{
                    fontFamily:  "var(--font-mono)",
                    fontSize:    "var(--text-xs)",
                    color:       "var(--accent-amber)",
                    background:  "rgba(232,152,32,0.08)",
                    border:      "1px solid rgba(232,152,32,0.25)",
                    borderRadius: "2px",
                    padding:     "1px 6px",
                  }}>
                    {receiverLabel}
                  </span>
                </div>
              )}
            </>
          )}
        </div>
        {/* Label / Watch this wallet — utility actions under the addresses block */}
        <div style={{ marginTop: "8px", display: "flex", gap: "6px", flexWrap: "wrap" }}>
          <LabelButton address={walletOf(signal)} chain={signal.chain} onLabelAddress={onLabelAddress} />
          <span style={{ marginLeft: 6 }}>
            <WatchButton
              address={walletOf(signal)}
              chain={signal.chain}
              label={signal.from_entity_name || signal.to_entity_name || ""}
              notes={`Flagged from Signals tab — score ${signal.score}`}
            />
          </span>
        </div>
      </div>

      {/* TX hash */}
      {signal.tx_hash && (
        <div>
          <SectionLabel text="Transaction" />
          <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
            <span style={{
              fontFamily:    "var(--font-mono)",
              fontSize:      "var(--text-xs)",
              color:         "var(--text-secondary)",
              letterSpacing: "0.01em",
              overflow:      "hidden",
              textOverflow:  "ellipsis",
              whiteSpace:    "nowrap",
              flex:          1,
            }}>
              {signal.tx_hash.slice(0, 18)}…{signal.tx_hash.slice(-8)}
            </span>
            <a
              href={`https://etherscan.io/tx/${signal.tx_hash}`}
              target="_blank"
              rel="noopener noreferrer"
              style={{
                display:      "flex",
                alignItems:   "center",
                gap:          "4px",
                fontFamily:   "var(--font-mono)",
                fontSize:     "0.60rem",
                letterSpacing: "0.08em",
                color:        "var(--accent-blue)",
                background:   "none",
                border:       "1px solid rgba(74,143,212,0.3)",
                borderRadius: "2px",
                padding:      "2px 7px",
                cursor:       "pointer",
                textDecoration: "none",
                flexShrink:   0,
              }}
            >
              <LinkIcon size={9} /> ETHERSCAN
            </a>
          </div>
        </div>
      )}

      {/* Actions */}
      <div style={{ display: "flex", gap: "8px" }}>
        {/* Generate Tweet — primary action */}
        <button
          onClick={() => onGenerate(signal)}
          disabled={generating}
          style={{
            flex:          1,
            display:       "flex",
            alignItems:    "center",
            justifyContent: "center",
            gap:           "7px",
            fontFamily:    "var(--font-mono)",
            fontSize:      "var(--text-xs)",
            letterSpacing: "0.08em",
            fontWeight:    700,
            background:    generating ? "rgba(232,152,32,0.08)" : "var(--accent-amber)",
            color:         generating ? "var(--accent-amber)" : "#000",
            border:        generating ? "1px solid var(--accent-amber)" : "none",
            borderRadius:  "2px",
            padding:       "9px 0",
            cursor:        generating ? "not-allowed" : "pointer",
            transition:    "all 0.15s",
          }}
          onMouseEnter={(e) => { if (!generating) e.currentTarget.style.background = "#d4870e"; }}
          onMouseLeave={(e) => { if (!generating) e.currentTarget.style.background = "var(--accent-amber)"; }}
        >
          {generating ? (
            <>
              <span className="gen-dot" style={{ width: "7px", height: "7px", borderRadius: "50%", background: "var(--accent-amber)", flexShrink: 0 }} />
              GENERATING…
            </>
          ) : (
            showDraft ? "↺ REGENERATE" : "GENERATE TWEET"
          )}
        </button>

        {/* Investigate */}
        <button
          onClick={() => onInvestigate?.(walletOf(signal), signal.chain)}
          style={{
            display:      "flex",
            alignItems:   "center",
            gap:          "5px",
            fontFamily:   "var(--font-mono)",
            fontSize:     "var(--text-xs)",
            letterSpacing: "0.06em",
            color:        "var(--text-secondary)",
            background:   "none",
            border:       "1px solid var(--border-normal)",
            borderRadius: "2px",
            padding:      "9px 12px",
            cursor:       "pointer",
            transition:   "all 0.12s",
          }}
          onMouseEnter={(e) => { e.currentTarget.style.borderColor = "var(--border-bright)"; e.currentTarget.style.color = "var(--text-primary)"; }}
          onMouseLeave={(e) => { e.currentTarget.style.borderColor = "var(--border-normal)"; e.currentTarget.style.color = "var(--text-secondary)"; }}
        >
          <SearchIcon size={10} />
          INVEST.
        </button>
        <AddToActiveCaseButton
          artifactType="signal"
          refId={String(signal.id ?? signal.tx_hash ?? "")}
          payload={{ ...signal, address: walletOf(signal), chain: signal.chain }}
        />
      </div>

      {/* Analyst notes input — shown after first Generate click */}
      {showNotes && (
        <div>
          <div style={{
            fontFamily:    "var(--font-mono)",
            fontSize:      "0.65rem",
            letterSpacing: "0.1em",
            color:         "var(--text-secondary)",
            textTransform: "uppercase",
            marginBottom:  "4px",
          }}>
            ANALYST NOTES (OPTIONAL)
          </div>
          <div style={{
            fontFamily:   "var(--font-ui)",
            fontSize:     "var(--text-xs)",
            color:        "var(--text-dim)",
            marginBottom: "8px",
            lineHeight:   1.5,
          }}>
            Add anything you know about this wallet or transaction that the
            system cannot detect automatically.
          </div>
          <textarea
            value={notes}
            onChange={(e) => onNotesChange(e.target.value)}
            placeholder={isDeposit
              ? "e.g. This wallet previously withdrew from Binance. Likely profit-taking after DeFi position. Connected to Jump Trading cluster."
              : "e.g. This is a Kraken deposit address. The wallet previously received $50M from Coinbase last week. Receiver linked to Jump Trading cluster."}
            rows={3}
            style={{
              width:        "100%",
              boxSizing:    "border-box",
              background:   "var(--bg-card)",
              color:        "var(--text-primary)",
              fontFamily:   "var(--font-mono)",
              fontSize:     "var(--text-xs)",
              lineHeight:   1.6,
              border:       "1px solid var(--border-normal)",
              borderRadius: "2px",
              padding:      "8px 10px",
              resize:       "vertical",
              outline:      "none",
              transition:   "border-color 0.12s",
            }}
            onFocus={(e) => { e.currentTarget.style.borderColor = "var(--accent-blue)"; }}
            onBlur={(e) => { e.currentTarget.style.borderColor = "var(--border-normal)"; }}
          />
          <div style={{ display: "flex", gap: "8px", marginTop: "8px" }}>
            <button
              onClick={onGenerateWithNotes}
              disabled={generating}
              style={{
                flex:          1,
                fontFamily:    "var(--font-mono)",
                fontSize:      "var(--text-xs)",
                letterSpacing: "0.08em",
                fontWeight:    700,
                background:    "var(--accent-blue)",
                color:         "#fff",
                border:        "none",
                borderRadius:  "2px",
                padding:       "8px 0",
                cursor:        generating ? "not-allowed" : "pointer",
                opacity:       generating ? 0.6 : 1,
              }}
            >
              GENERATE TWEET
            </button>
            <button
              onClick={onSkipNotes}
              disabled={generating}
              style={{
                fontFamily:    "var(--font-mono)",
                fontSize:      "var(--text-xs)",
                letterSpacing: "0.06em",
                color:         "var(--text-secondary)",
                background:    "none",
                border:        "1px solid var(--border-normal)",
                borderRadius:  "2px",
                padding:       "8px 14px",
                cursor:        generating ? "not-allowed" : "pointer",
                opacity:       generating ? 0.6 : 1,
              }}
            >
              SKIP NOTES
            </button>
          </div>
        </div>
      )}

      {/* Generation error */}
      {signal._generateError && (
        <div style={{
          fontFamily:   "var(--font-mono)",
          fontSize:     "var(--text-xs)",
          color:        "var(--accent-red)",
          background:   "rgba(229,57,53,0.07)",
          border:       "1px solid rgba(229,57,53,0.3)",
          borderRadius: "2px",
          padding:      "6px 10px",
        }}>
          Error: {signal._generateError}
        </div>
      )}

      {/* Tweet draft */}
      {showDraft && (
        <div>
          <SectionLabel text="Tweet draft" />
          <DraftValidationNotice validation={workflowData?.draft_validation || signal.draft_validation} />
          <div style={{ fontSize: "var(--text-xs)", color: "var(--text-secondary)", marginBottom: "8px" }}>
            Status: <strong>{String(signal.tweet_status || "drafted").toUpperCase()}</strong>
          </div>
          {typeof signal.context_json === "object" && signal.context_json?.analyst_notes && (
            <div
              title={signal.context_json.analyst_notes}
              style={{
                fontFamily:   "var(--font-mono)",
                fontSize:     "var(--text-xs)",
                color:        "var(--accent-amber)",
                marginBottom: "6px",
                cursor:       "help",
              }}
            >
              ✓ Analyst notes included in generation
            </div>
          )}
          <div style={{
            background:    "var(--bg-card)",
            border:        "1px solid var(--border-normal)",
            borderRadius:  "2px",
            padding:       "10px 12px",
          }}>
            <div style={{
              fontFamily:  "var(--font-mono)",
              fontSize:    "var(--text-xs)",
              color:       "var(--text-primary)",
              lineHeight:  1.7,
              whiteSpace:  "pre-wrap",
              wordBreak:   "break-words",
              minHeight:   "60px",
            }}>
              {editingDraft ? (
                <textarea
                  aria-label="Edit tweet draft"
                  value={draftText}
                  onChange={(event) => updateDraftText(event.target.value)}
                  rows={5}
                  style={{ width: "100%", boxSizing: "border-box", resize: "vertical" }}
                />
              ) : (revealText || signal.tweet_draft)}
              {!editingDraft && revealing && (
                <span style={{ borderRight: "2px solid var(--accent-amber)", marginLeft: "1px", animation: "dot-blink 0.5s steps(1) infinite" }} />
              )}
            </div>
            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginTop: "10px", paddingTop: "8px", borderTop: "1px solid var(--border-dim)" }}>
              <span style={{
                fontFamily:   "var(--font-mono)",
                fontSize:     "var(--text-xs)",
                color:        tweetLen <= 280 ? "var(--accent-green)" : "var(--accent-red)",
              }}>
                {tweetLen}/280
              </span>
              <button
                onClick={handleCopyTweet}
                style={{
                  fontFamily:   "var(--font-mono)",
                  fontSize:     "0.60rem",
                  letterSpacing: "0.1em",
                  color:        copiedTweet ? "var(--accent-green)" : "var(--text-secondary)",
                  background:   "none",
                  border:       `1px solid ${copiedTweet ? "var(--accent-green)" : "var(--border-normal)"}`,
                  borderRadius: "2px",
                  padding:      "2px 9px",
                  cursor:       "pointer",
                  transition:   "all 0.12s",
                }}
              >
                {copiedTweet ? "✓ COPIED" : "COPY"}
              </button>
            </div>
          </div>

          {editingDraft && (
            <div style={{ marginTop: "10px", padding: "9px", border: "1px solid var(--border-dim)" }}>
              <div style={{ fontSize: "var(--text-xs)", color: "var(--text-secondary)", marginBottom: "8px" }}>
                Cite evidence for every sentence. Number checks are mechanical; review attribution and meaning yourself.
              </div>
              {claimSelections.map((claim, claimIndex) => (
                <div key={`${claimIndex}-${claim.text}`} style={{ marginBottom: "10px" }}>
                  <div style={{ fontSize: "var(--text-xs)", marginBottom: "4px" }}>{claim.text}</div>
                  {(workflowData?.report?.evidence || []).map((item) => (
                    <label key={item.id} style={{ display: "block", fontSize: "0.62rem", color: "var(--text-secondary)" }}>
                      <input
                        type="checkbox"
                        checked={claim.evidence_ids.includes(item.id)}
                        onChange={() => toggleEvidence(claimIndex, item.id)}
                      />
                      {" "}{item.id} — {item.label}: {String(item.value)}
                    </label>
                  ))}
                </div>
              ))}
              <label style={{ display: "block", fontSize: "var(--text-xs)", margin: "8px 0" }}>
                <input
                  type="checkbox"
                  checked={analystReviewed}
                  onChange={(event) => setAnalystReviewed(event.target.checked)}
                />
                {" "}I reviewed the wording, attribution, and interpretation against these sources.
              </label>
              <button disabled={workflowBusy} onClick={saveDraft}>
                {workflowBusy ? "SAVING…" : "SAVE & VALIDATE"}
              </button>
            </div>
          )}

          {!editingDraft && (
            <div style={{ display: "flex", flexWrap: "wrap", gap: "6px", marginTop: "8px" }}>
              <button disabled={workflowBusy} onClick={() => {
                setClaimSelections(claimSelectionsForDraft(draftText, workflowData?.draft_review?.claim_validation?.claims || []));
                setEditingDraft(true);
              }}>EDIT & CITE</button>
              {signal.tweet_status === "drafted" && (
                <button disabled={workflowBusy} onClick={() => runWorkflowAction("approve", {})}>APPROVE</button>
              )}
              {["drafted", "approved"].includes(signal.tweet_status) && (
                <button disabled={workflowBusy} onClick={rejectDraft}>REJECT</button>
              )}
              {signal.tweet_status === "approved" && (
                <button disabled={workflowBusy} onClick={recordPublication}>RECORD EXTERNAL PUBLICATION</button>
              )}
            </div>
          )}
        </div>
      )}

      <div style={{ marginTop: "14px" }}>
        <SectionLabel text="Structured source report" />
        {workflowData?.report ? (
          <>
            <div style={{ fontSize: "var(--text-xs)", lineHeight: 1.7, marginBottom: "8px" }}>
              {Object.entries(workflowData.report.summary || {})
                .filter(([, value]) => value !== null && value !== undefined && value !== "")
                .map(([key, value]) => (
                  <div key={key}><strong>{key.replaceAll("_", " ")}:</strong> {String(value)}</div>
                ))}
            </div>
            <div style={{ maxHeight: "220px", overflowY: "auto" }}>
              {(workflowData.report.evidence || []).map((item) => (
                <div key={item.id} style={{ fontSize: "0.62rem", borderTop: "1px solid var(--border-dim)", padding: "4px 0" }}>
                  <strong>{item.id} · {item.label}</strong>: {String(item.value)}
                  <div style={{ color: "var(--text-secondary)" }}>
                    Source: {item.source} · {item.source_status}
                    {item.source_ref && (
                      <a href={item.source_ref} target="_blank" rel="noreferrer"> · transaction source</a>
                    )}
                  </div>
                </div>
              ))}
            </div>
            {(workflowData.report.limitations || []).map((limitation) => (
              <div key={limitation} style={{ fontSize: "0.60rem", color: "var(--text-secondary)", marginTop: "4px" }}>
                • {limitation}
              </div>
            ))}
          </>
        ) : (
          <div role="status" style={{ fontSize: "var(--text-xs)", color: "var(--text-secondary)" }}>
            {workflowError || "Loading report evidence…"}
          </div>
        )}
        {workflowError && <div role="alert" style={{ color: "var(--accent-red)", fontSize: "var(--text-xs)", marginTop: "6px" }}>{workflowError}</div>}
        {(workflowData?.workflow_events || []).length > 0 && (
          <div style={{ marginTop: "8px", fontSize: "0.60rem", color: "var(--text-secondary)" }}>
            <strong>Workflow history</strong>
            {workflowData.workflow_events.map((event) => (
              <div key={event.id}>{event.created_at} · {event.actor} · {event.event_type.replaceAll("_", " ")}</div>
            ))}
          </div>
        )}
      </div>

      {/* Wallet lifecycle — bottom of the detail panel */}
      <WalletLifecycle lifecycle={lifecycle} />
    </div>
  );
}

// ── Related activity (inside expanded drawer) ─────────────────────────

function RelatedActivity({ wallet, related, loading, onSelectSignal }) {
  const [showAll, setShowAll] = useState(false);

  const walletLower = (wallet || "").toLowerCase();
  const items = related || [];
  const visible = showAll ? items : items.slice(0, 10);
  const hiddenCount = items.length - visible.length;

  function directionFor(rel) {
    if ((rel.to_address || "").toLowerCase() === walletLower) {
      // this wallet received funds = withdrawal from exchange
      return { arrow: "← IN", color: "var(--accent-green)" };
    }
    // this wallet sent funds = deposit to exchange
    return { arrow: "→ OUT", color: "var(--accent-amber)" };
  }

  function exchangeFor(rel) {
    if (rel.pattern_type === "cex_deposit") {
      const lbl = rel.receiver_label;
      if (lbl && !/^0x[0-9a-fA-F]{40}$/i.test(lbl)) return lbl;
      return "Exchange";
    }
    return rel.from_entity_name || "Unknown";
  }

  return (
    <div style={{ marginTop: "12px" }}>
      <div style={{
        display:       "flex",
        alignItems:    "center",
        gap:           "8px",
        fontFamily:    "var(--font-mono)",
        fontSize:      "0.65rem",
        letterSpacing: "0.1em",
        color:         "var(--text-secondary)",
        textTransform: "uppercase",
        marginBottom:  "6px",
        paddingBottom: "4px",
        borderBottom:  "1px solid var(--border-dim)",
      }}>
        RELATED ACTIVITY
        {!loading && (
          <span style={{
            fontFamily:   "var(--font-mono)",
            fontSize:     "0.58rem",
            color:        "var(--accent-amber)",
            background:   "rgba(232,152,32,0.1)",
            border:       "1px solid rgba(232,152,32,0.3)",
            borderRadius: "2px",
            padding:      "0 5px",
          }}>
            {items.length}
          </span>
        )}
      </div>

      {loading && (
        <div style={{ fontFamily: "var(--font-mono)", fontSize: "var(--text-xs)", color: "var(--text-dim)" }}>
          Fetching related activity...
        </div>
      )}

      {!loading && items.length === 0 && (
        <div style={{ fontFamily: "var(--font-mono)", fontSize: "var(--text-xs)", color: "var(--text-dim)" }}>
          No other activity found for this wallet in the last 30 days
        </div>
      )}

      {!loading && items.length > 0 && (
        <div style={{ display: "flex", flexDirection: "column", gap: "3px" }}>
          {visible.map((rel) => {
            const dir = directionFor(rel);
            const exName = (exchangeFor(rel) || "").replace(/\.(com|io|exchange)$/i, "").slice(0, 14);
            return (
              <div
                key={rel.id}
                onClick={(e) => { e.stopPropagation(); onSelectSignal?.(rel); }}
                className="intel-row"
                style={{
                  display:    "flex",
                  alignItems: "center",
                  gap:        "10px",
                  fontFamily: "var(--font-mono)",
                  fontSize:   "var(--text-xs)",
                  padding:    "3px 6px",
                  cursor:     "pointer",
                  borderRadius: "2px",
                }}
              >
                <span style={{
                  fontSize:      "0.58rem",
                  letterSpacing: "0.06em",
                  color:         "var(--text-secondary)",
                  border:        "1px solid var(--border-normal)",
                  borderRadius:  "2px",
                  padding:       "0 5px",
                  textTransform: "uppercase",
                  flexShrink:    0,
                  width:         "108px",
                  overflow:      "hidden",
                  textOverflow:  "ellipsis",
                  whiteSpace:    "nowrap",
                  textAlign:     "center",
                }}>
                  {humanPattern(rel.pattern_type)}
                </span>
                <span style={{ color: "var(--text-primary)", width: "100px", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap", flexShrink: 0 }}>
                  {exName}
                </span>
                <span style={{ color: dir.color, width: "52px", flexShrink: 0, letterSpacing: "0.04em" }}>
                  {dir.arrow}
                </span>
                <span style={{ color: "#FFFFFF", fontWeight: 600 }}>
                  {formatUSD(rel.amount_usd)}
                </span>
                <span style={{ color: "var(--text-secondary)" }}>
                  {rel.token_symbol}
                </span>
                <span style={{ color: "var(--text-dim)", marginLeft: "auto" }}>
                  {relativeTime(rel.block_time || rel.created_at)}
                </span>
              </div>
            );
          })}
          {hiddenCount > 0 && (
            <button
              onClick={(e) => { e.stopPropagation(); setShowAll(true); }}
              style={{
                fontFamily:   "var(--font-mono)",
                fontSize:     "var(--text-xs)",
                color:        "var(--accent-blue)",
                background:   "none",
                border:       "none",
                cursor:       "pointer",
                textAlign:    "left",
                padding:      "3px 6px",
              }}
            >
              + {hiddenCount} more — View all
            </button>
          )}
        </div>
      )}
    </div>
  );
}

// ── Wallet lifecycle summary (right detail panel) ─────────────────────

function WalletLifecycle({ lifecycle }) {
  if (!lifecycle) return null;

  const eventCount = lifecycle.event_count
    ?? (lifecycle.withdrawals || []).length + (lifecycle.deposits || []).length;
  if (eventCount === 0) {
    return (
      <div>
        <div style={{
          fontFamily: "var(--font-mono)",
          fontSize: "0.65rem",
          letterSpacing: "0.1em",
          color: "var(--text-secondary)",
          textTransform: "uppercase",
          marginBottom: "8px",
          paddingBottom: "4px",
          borderBottom: "1px solid var(--border-dim)",
        }}>
          Wallet lifecycle (30 days before signal)
        </div>
        <div style={{ fontFamily: "var(--font-mono)", fontSize: "var(--text-xs)", color: "var(--text-dim)" }}>
          No detected exchange signals for this wallet in the 30 days before this signal.
        </div>
        <div style={{ fontFamily: "var(--font-mono)", fontSize: "0.58rem", color: "var(--text-dim)", marginTop: "6px" }}>
          This summary covers detected signals, not all on-chain activity.
        </div>
      </div>
    );
  }

  const withdrawn  = lifecycle.total_withdrawn_usd || 0;
  const deposited  = lifecycle.total_deposited_usd || 0;
  const netFlow    = lifecycle.net_flow_usd ?? (withdrawn - deposited);

  const wdExchanges = new Set(
    (lifecycle.withdrawals || []).map((w) => w.from_entity_name).filter(Boolean)
  ).size;
  const depExchanges = new Set(
    (lifecycle.deposits || []).map((d) => d.to_entity_name).filter(Boolean)
  ).size;

  let verdict, verdictColor;
  if (withdrawn > deposited * 1.2)      { verdict = "Accumulating";  verdictColor = "var(--accent-green)"; }
  else if (deposited > withdrawn * 1.2) { verdict = "Distributing";  verdictColor = "var(--accent-amber)"; }
  else                                  { verdict = "Neutral";       verdictColor = "var(--text-secondary)"; }

  const rowStyle = {
    display:    "flex",
    alignItems: "baseline",
    gap:        "8px",
    fontFamily: "var(--font-mono)",
    fontSize:   "var(--text-xs)",
  };
  const labelStyle = { color: "var(--text-dim)", width: "92px", flexShrink: 0 };

  return (
    <div>
      <div style={{
        fontFamily:    "var(--font-mono)",
        fontSize:      "0.65rem",
        letterSpacing: "0.1em",
        color:         "var(--text-secondary)",
        textTransform: "uppercase",
        marginBottom:  "8px",
        paddingBottom: "4px",
        borderBottom:  "1px solid var(--border-dim)",
      }}>
        Wallet lifecycle (30 days before signal)
      </div>
      <div style={{ display: "flex", flexDirection: "column", gap: "5px" }}>
        <div style={rowStyle}>
          <span style={labelStyle}>← Withdrawn</span>
          <span style={{ color: "var(--text-primary)" }}>
            {formatUSD(withdrawn)} total from {wdExchanges} exchange{wdExchanges !== 1 ? "s" : ""}
          </span>
        </div>
        <div style={rowStyle}>
          <span style={labelStyle}>→ Deposited</span>
          <span style={{ color: "var(--text-primary)" }}>
            {formatUSD(deposited)} total to {depExchanges} exchange{depExchanges !== 1 ? "s" : ""}
          </span>
        </div>
        <div style={rowStyle}>
          <span style={labelStyle}>Net flow</span>
          <span style={{ color: "#FFFFFF", fontWeight: 600 }}>{formatUSD(netFlow)}</span>
          <span style={{ color: verdictColor, letterSpacing: "0.04em" }}>{verdict}</span>
        </div>
      </div>
      <div style={{ fontFamily: "var(--font-mono)", fontSize: "0.58rem", color: "var(--text-dim)", marginTop: "6px" }}>
        Based on detected exchange signals before this event; not a complete on-chain history.
      </div>
    </div>
  );
}

// ── Inline expanded drawer ────────────────────────────────────────────

function InlineDrawer({ signal, onInvestigate, onLabelAddress, onGenerate, generating, colCount, related, loadingRelated, onSelectSignal, navHistory, onBack }) {
  const showDraft = (signal.tweet_status === "drafted" || signal.tweet_status === "approved") && signal.tweet_draft;

  return (
    <tr style={{ background: "var(--bg-elevated)" }}>
      <td colSpan={colCount} style={{ padding: 0, borderBottom: "1px solid var(--border-normal)" }}>
        <div style={{ padding: "12px 16px", display: "flex", flexDirection: "column" }}>

        {/* Back navigation — only shown when there is history to go back to */}
        {navHistory.length > 0 && (
          <div
            onClick={onBack}
            style={{
              fontSize:      "0.7rem",
              color:         "var(--text-dim)",
              marginBottom:  "8px",
              paddingBottom: "8px",
              borderBottom:  "1px solid var(--border-dim)",
              cursor:        "pointer",
              display:       "flex",
              alignItems:    "center",
              gap:           "4px",
              fontFamily:    "var(--font-mono)",
              letterSpacing: "0.04em",
              userSelect:    "none",
            }}
          >
            ↩ Back {navHistory.length > 1 ? `(${navHistory.length} steps)` : ""}
          </div>
        )}

        <div style={{
          display:  "flex",
          gap:      "24px",
          flexWrap: "wrap",
        }}>
          {/* From address */}
          <div style={{ display: "flex", flexDirection: "column", gap: "4px", minWidth: "160px" }}>
            <span style={{ fontFamily: "var(--font-mono)", fontSize: "0.60rem", letterSpacing: "0.1em", color: "var(--text-secondary)" }}>FROM</span>
            <span style={{ fontFamily: "var(--font-mono)", fontSize: "var(--text-xs)", color: "var(--text-secondary)" }}>
              {signal.from_entity_name_full || signal.from_entity_name || "Unknown"}
            </span>
          </div>

          {/* To address */}
          <div style={{ display: "flex", flexDirection: "column", gap: "4px", minWidth: "180px" }}>
            <span style={{ fontFamily: "var(--font-mono)", fontSize: "0.60rem", letterSpacing: "0.1em", color: "var(--text-secondary)" }}>TO</span>
            <CopyAddress address={signal.to_address} showFull />
            <LabelButton address={walletOf(signal)} chain={signal.chain} onLabelAddress={onLabelAddress} />
            <span style={{ marginLeft: 6 }}>
              <WatchButton
                address={walletOf(signal)}
                chain={signal.chain}
                label={signal.from_entity_name || signal.to_entity_name || ""}
                notes={`Flagged from Signals tab — score ${signal.score}`}
              />
            </span>
          </div>

          {/* TX hash + Etherscan */}
          {signal.tx_hash && (
            <div style={{ display: "flex", flexDirection: "column", gap: "4px" }}>
              <span style={{ fontFamily: "var(--font-mono)", fontSize: "0.60rem", letterSpacing: "0.1em", color: "var(--text-secondary)" }}>TX</span>
              <a
                href={`https://etherscan.io/tx/${signal.tx_hash}`}
                target="_blank"
                rel="noopener noreferrer"
                style={{
                  fontFamily:    "var(--font-mono)",
                  fontSize:      "var(--text-xs)",
                  color:         "var(--accent-blue)",
                  textDecoration: "none",
                  display:       "flex",
                  alignItems:    "center",
                  gap:           "4px",
                }}
                onClick={(e) => e.stopPropagation()}
              >
                <LinkIcon size={10} />
                {signal.tx_hash.slice(0, 12)}…{signal.tx_hash.slice(-6)}
              </a>
            </div>
          )}

          {/* Tweet draft preview */}
          {showDraft && (
            <div style={{ display: "flex", flexDirection: "column", gap: "4px", maxWidth: "320px" }}>
              <span style={{ fontFamily: "var(--font-mono)", fontSize: "0.60rem", letterSpacing: "0.1em", color: "var(--text-secondary)" }}>DRAFT</span>
              <DraftValidationNotice validation={signal.draft_validation} />
              <span style={{
                fontFamily:  "var(--font-mono)",
                fontSize:    "var(--text-xs)",
                color:       "var(--text-secondary)",
                lineHeight:  1.5,
                overflow:    "hidden",
                display:     "-webkit-box",
                WebkitLineClamp: 2,
                WebkitBoxOrient: "vertical",
              }}>
                {signal.tweet_draft}
              </span>
            </div>
          )}

        </div>

        {/* Related activity — below tx details, above action buttons */}
        <RelatedActivity
          wallet={walletOf(signal)}
          related={related}
          loading={loadingRelated}
          onSelectSignal={onSelectSignal}
        />

        {/* Actions */}
        <div style={{ display: "flex", alignItems: "center", justifyContent: "flex-end", gap: "8px", marginTop: "12px" }}>
            <button
              onClick={(e) => { e.stopPropagation(); onGenerate(signal); }}
              disabled={generating}
              style={{
                fontFamily:   "var(--font-mono)",
                fontSize:     "0.60rem",
                letterSpacing: "0.08em",
                fontWeight:   600,
                color:        generating ? "var(--accent-amber)" : "#000",
                background:   generating ? "rgba(232,152,32,0.08)" : "var(--accent-amber)",
                border:       generating ? "1px solid var(--accent-amber)" : "none",
                borderRadius: "2px",
                padding:      "4px 10px",
                cursor:       generating ? "not-allowed" : "pointer",
              }}
            >
              {generating ? (
                <span style={{ display: "flex", alignItems: "center", gap: "5px" }}>
                  <span className="gen-dot" style={{ width: "5px", height: "5px", borderRadius: "50%", background: "var(--accent-amber)" }} />
                  GENERATING…
                </span>
              ) : (
                showDraft ? "↺ REGENERATE" : "GENERATE TWEET"
              )}
            </button>
            <button
              onClick={(e) => { e.stopPropagation(); onInvestigate?.(walletOf(signal), signal.chain); }}
              style={{
                fontFamily:   "var(--font-mono)",
                fontSize:     "0.60rem",
                letterSpacing: "0.08em",
                color:        "var(--text-secondary)",
                background:   "none",
                border:       "1px solid var(--border-normal)",
                borderRadius: "2px",
                padding:      "4px 10px",
                cursor:       "pointer",
              }}
            >
              INVESTIGATE →
            </button>
        </div>
        </div>
      </td>
    </tr>
  );
}

// ── Main component ────────────────────────────────────────────────────

export default function SignalsTab({ onInvestigate, onLabelAddress, signalAddressFilter, signalChainFilter, onClearAddressFilter }) {
  const [signals, setSignals]           = useState([]);
  const [totalCount, setTotalCount]     = useState(null); // NEW: SignalsPagination
  const [loading, setLoading]           = useState(true);
  const [error, setError]               = useState(null);
  const [generatingId, setGeneratingId] = useState(null);
  const [reviewingId, setReviewingId] = useState(null);
  const [selectedSignalIds, setSelectedSignalIds] = useState(new Set());
  const [deletingSignals, setDeletingSignals] = useState(false);
  const [deleteError, setDeleteError] = useState(null);
  const [selectedId, setSelectedId]     = useState(null);
  const [expandedId, setExpandedId]     = useState(null);
  const [fadingIds, setFadingIds]       = useState(new Set());
  const [filters, setFilters]           = useState({ minScore: 65, status: "pending", exchange: "", direction: "all" });
  const [notesById, setNotesById]       = useState({});   // analyst notes text, keyed by signal id
  const [showNotesId, setShowNotesId]   = useState(null); // which signal's notes box is expanded
  const [relatedById, setRelatedById]         = useState({});   // related signals array, keyed by signal id
  const [loadingRelatedId, setLoadingRelatedId] = useState(null); // which signal is loading related activity
  const [lifecycleByWallet, setLifecycleByWallet] = useState({}); // lifecycle payloads, keyed by wallet address
  const [navHistory, setNavHistory]           = useState([]);   // back-stack of signal IDs for navigation
  const [highlightedId, setHighlightedId]     = useState(null); // briefly set after navigation for row flash
  const [injectedById, setInjectedById]       = useState({});   // related-activity signals the active filters would hide, kept so navigation targets always render
  const rowRefs = useRef({});                                    // refs to main <tr> elements for scroll

  const buildURL = useCallback((f) => {
    const p = new URLSearchParams();
    if (f.status && f.status !== "all") p.set("status", f.status);
    if (f.minScore > 0) p.set("min_score", String(f.minScore));
    if (f.exchange) p.set("exchange", f.exchange);
    return `/api/signals?${p}`;
  }, []);

  const fetchSignals = useCallback(
    (silent = false) => {
      if (!silent) setLoading(true);
      fetch(buildURL(filters))
        .then((r) => { if (!r.ok) throw new Error(`HTTP ${r.status}`); return r.json(); })
        .then((data) => {
          // NEW: SignalsPagination — API now returns envelope {results, total_count}
          const rows = Array.isArray(data) ? data : (data.results ?? []);
          setSignals(rows);
          if (data.total_count !== undefined) setTotalCount(data.total_count);
          setError(null);
        })
        .catch((e) => setError(e.message))
        .finally(() => { if (!silent) setLoading(false); });
    },
    [filters, buildURL]
  );

  useEffect(() => { fetchSignals(false); }, [fetchSignals]);

  // Auto-refresh every 60 s
  useEffect(() => {
    const id = setInterval(() => fetchSignals(true), 60000);
    return () => clearInterval(id);
  }, [fetchSignals]);

  // Fetch related activity + wallet lifecycle when a row is selected
  useEffect(() => {
    if (!selectedId) return;
    const sig = signals.find((s) => s.id === selectedId);
    if (!sig) return;
    const wallet = walletOf(sig);
    if (!wallet) return;
    const walletKey = walletCacheKey(sig);
    const chainQuery = `?chain=${encodeURIComponent(sig.chain || "ethereum")}`;

    if (!relatedById[walletKey]) {
      setLoadingRelatedId(sig.id);
      fetch(`/api/signals/wallet/${wallet}${chainQuery}`)
        .then((r) => (r.ok ? r.json() : []))
        .then((data) => {
          const list = Array.isArray(data) ? data.filter((d) => d.id !== sig.id) : [];
          setRelatedById((prev) => ({ ...prev, [walletKey]: list }));
        })
        .catch(() => setRelatedById((prev) => ({ ...prev, [walletKey]: [] })))
        .finally(() => setLoadingRelatedId((cur) => (cur === sig.id ? null : cur)));
    }

    const lifecycleKey = lifecycleCacheKey(sig);
    if (!lifecycleByWallet[lifecycleKey]) {
      const params = new URLSearchParams({ chain: sig.chain || "ethereum" });
      const referenceAt = sig.block_time || sig.created_at;
      if (referenceAt) params.set("at", referenceAt);
      fetch(`/api/signals/wallet/${wallet}/lifecycle?${params}`)
        .then((r) => (r.ok ? r.json() : null))
        .then((data) => {
          if (data && !data.error) {
            setLifecycleByWallet((prev) => ({ ...prev, [lifecycleKey]: data }));
          }
        })
        .catch(() => {});
    }
  }, [selectedId, signals, relatedById, lifecycleByWallet]);

  // Inject rowHighlight keyframe once on mount (avoids touching external CSS files)
  useEffect(() => {
    const styleId = "signals-row-highlight-kf";
    if (!document.getElementById(styleId)) {
      const s = document.createElement("style");
      s.id = styleId;
      s.textContent = "@keyframes rowHighlight { 0% { background-color: rgba(251,191,36,0.25); } 100% { background-color: transparent; } }";
      document.head.appendChild(s);
    }
  }, []);

  // Scroll the expanded row into view and flash highlight after every navigation
  useEffect(() => {
    if (expandedId == null) return;
    // Double rAF: first frame = React commit, second = layout/paint — then scroll
    requestAnimationFrame(() => {
      requestAnimationFrame(() => {
        const el = rowRefs.current[expandedId];
        if (el && el.isConnected) {
          el.scrollIntoView({ behavior: "smooth", block: "center" });
          setHighlightedId(expandedId);
          setTimeout(() => setHighlightedId(null), 800);
        }
      });
    });
  }, [expandedId]);

  // Clicking a related-activity item: push current expanded row onto back-stack, then navigate.
  // Related activity is fetched unfiltered (all wallet activity), so the target may not be in the
  // currently filtered table. Keep its payload in injectedById so a row always renders to expand,
  // otherwise the drawer would silently vanish with no navigation.
  const handleSelectRelated = useCallback((rel) => {
    const id = (rel && typeof rel === "object") ? rel.id : rel;
    if (rel && typeof rel === "object") {
      setInjectedById((prev) => (prev[id] ? prev : { ...prev, [id]: rel }));
    }
    setNavHistory(prev => (expandedId != null && expandedId !== id) ? [...prev, expandedId] : prev);
    setSelectedId(id);
    setExpandedId(id);
  }, [expandedId]);

  // Drop injected related-activity rows whenever the user deliberately changes filters,
  // so leftover off-filter rows do not linger in a freshly filtered view.
  useEffect(() => { setInjectedById({}); }, [filters]);
  useEffect(() => { setSelectedSignalIds(new Set()); }, [filters, signalAddressFilter, signalChainFilter]);

  function setFilter(key, val) {
    setFilters((prev) => ({ ...prev, [key]: val }));
  }

  async function doGenerate(signal, notes) {
    setGeneratingId(signal.id);
    setSignals((prev) => prev.map((s) => s.id === signal.id ? { ...s, _generateError: null } : s));
    try {
      const res = await fetch(`/api/signals/${signal.id}/generate`, {
        method:  "POST",
        headers: { "Content-Type": "application/json" },
        body:    JSON.stringify({ analyst_notes: notes || "" }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || "Generation failed");
      setSignals((prev) => prev.map((s) =>
        s.id === signal.id
          ? {
              ...s,
              tweet_draft:  data.tweet_draft,
              tweet_status: "drafted",
              draft_validation: data.draft_validation,
              _generateError: null,
              // Mirror the server-side context_json merge so the
              // "notes included" indicator shows without a refetch.
              ...(notes
                ? { context_json: { ...(typeof s.context_json === "object" && s.context_json ? s.context_json : {}), analyst_notes: notes } }
                : {}),
            }
          : s
      ));
      setSelectedId(signal.id);
      setExpandedId(signal.id);
      setShowNotesId(null); // collapse notes box on success (text stays in notesById)
    } catch (e) {
      setSignals((prev) => prev.map((s) => s.id === signal.id ? { ...s, _generateError: e.message } : s));
    } finally {
      setGeneratingId(null);
    }
  }

  function handleGenerate(signal) {
    if (showNotesId !== signal.id) {
      // First click: expand the notes box (select the row so the
      // right-panel detail showing the box is visible), don't generate yet.
      setShowNotesId(signal.id);
      setSelectedId(signal.id);
      setExpandedId(signal.id);
      return;
    }
    doGenerate(signal, notesById[signal.id] || "");
  }

  function handleSkipNotes(signal) {
    setShowNotesId(null);
    doGenerate(signal, "");
  }

  function handleWorkflowSignalUpdated(signalId, data) {
    setSignals((prev) => prev.map((signal) => signal.id === signalId
      ? {
          ...signal,
          tweet_draft: data.tweet_draft ?? signal.tweet_draft,
          tweet_status: data.status ?? signal.tweet_status,
          draft_validation: data.draft_validation ?? signal.draft_validation,
          rejection_reason: data.reason ?? signal.rejection_reason,
          published_url: data.published_url ?? signal.published_url,
        }
      : signal));
  }

  async function handleIgnore(signal) {
    setFadingIds((prev) => new Set([...prev, signal.id]));
    try {
      await fetch(`/api/signals/${signal.id}/ignore`, { method: "POST" });
      setTimeout(() => {
        setSignals((prev) => prev.filter((s) => s.id !== signal.id));
        if (selectedId === signal.id) setSelectedId(null);
        if (expandedId === signal.id) setExpandedId(null);
        setFadingIds((prev) => { const n = new Set(prev); n.delete(signal.id); return n; });
      }, 250);
    } catch {
      setFadingIds((prev) => { const n = new Set(prev); n.delete(signal.id); return n; });
    }
  }

  async function handleReview(signal, disposition) {
    setReviewingId(signal.id);
    setSignals((prev) => prev.map((s) =>
      s.id === signal.id ? { ...s, _feedbackError: null } : s
    ));
    try {
      const response = await fetch(`/api/signals/${signal.id}/review`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ disposition }),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || "Could not save feedback");
      setSignals((prev) => prev.map((s) =>
        s.id === signal.id
          ? { ...s, analyst_feedback: data.disposition, _feedbackError: null }
          : s
      ));
    } catch (error) {
      setSignals((prev) => prev.map((s) =>
        s.id === signal.id
          ? { ...s, _feedbackError: error.message || "Could not save feedback" }
          : s
      ));
    } finally {
      setReviewingId(null);
    }
  }

  function handleRowClick(signal) {
    const id = signal.id;
    setNavHistory([]);
    if (selectedId === id) {
      setSelectedId(null);
      setExpandedId(null);
    } else {
      setSelectedId(id);
      setExpandedId(id);
    }
  }

  function handleBack() {
    const prevId = navHistory[navHistory.length - 1];
    if (prevId == null) return;
    setNavHistory(prev => prev.slice(0, -1));
    setSelectedId(prevId);
    setExpandedId(prevId);
  }

  // Direction filter + optional address filter applied client-side
  const visibleSignals = useMemo(() => {
    let result = filters.direction === "all"
      ? signals
      : signals.filter((s) => (s.flow_direction || "withdrawal") === filters.direction);
    if (signalAddressFilter) {
      result = result.filter((s) => walletOf(s).toLowerCase() === signalAddressFilter.toLowerCase());
    }
    if (signalChainFilter) {
      result = result.filter((s) => (s.chain || "").toLowerCase() === signalChainFilter.toLowerCase());
    }
    // Always include related-activity navigation targets the filters would otherwise hide,
    // so clicking a related item reliably lands on a renderable row. Re-sort to match the
    // server's (score desc, created_at desc) order so injected rows land in their natural place.
    const present = new Set(result.map((s) => s.id));
    const extra = Object.values(injectedById).filter((s) => !present.has(s.id));
    if (extra.length === 0) return result;
    return [...result, ...extra].sort(
      (a, b) => (b.score - a.score) || (new Date(b.created_at) - new Date(a.created_at))
    );
  }, [signals, filters.direction, signalAddressFilter, signalChainFilter, injectedById]);

  useEffect(() => {
    const visibleIds = new Set(visibleSignals.map((signal) => signal.id));
    setSelectedSignalIds((previous) => {
      const next = new Set([...previous].filter((id) => visibleIds.has(id)));
      return next.size === previous.size ? previous : next;
    });
  }, [visibleSignals]);

  function toggleSignalSelection(signalId) {
    setSelectedSignalIds((previous) => {
      const next = new Set(previous);
      if (next.has(signalId)) next.delete(signalId);
      else next.add(signalId);
      return next;
    });
  }

  function toggleVisibleSelection() {
    setSelectedSignalIds((previous) => {
      const allSelected = visibleSignals.length > 0
        && visibleSignals.every((signal) => previous.has(signal.id));
      const next = new Set(previous);
      visibleSignals.forEach((signal) => {
        if (allSelected) next.delete(signal.id);
        else next.add(signal.id);
      });
      return next;
    });
  }

  async function deleteSignals(payload, confirmMessage) {
    if (deletingSignals || !window.confirm(confirmMessage)) return;
    setDeletingSignals(true);
    setDeleteError(null);
    try {
      const response = await fetch("/api/signals/delete", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || "Could not delete signals");
      const removedIds = payload.all ? null : new Set(payload.ids);
      if (removedIds === null) {
        setSignals([]);
        setInjectedById({});
        setTotalCount(0);
      } else {
        setSignals((previous) => previous.filter((signal) => !removedIds.has(signal.id)));
        setInjectedById((previous) => Object.fromEntries(
          Object.entries(previous).filter(([id]) => !removedIds.has(Number(id)))
        ));
        setTotalCount((previous) => previous == null
          ? previous
          : Math.max(0, previous - data.deleted_count));
      }
      if (selectedId != null && (removedIds === null || removedIds.has(selectedId))) {
        setSelectedId(null);
        setExpandedId(null);
      }
      setSelectedSignalIds(new Set());
    } catch (error) {
      setDeleteError(error.message || "Could not delete signals");
    } finally {
      setDeletingSignals(false);
    }
  }

  function handleDeleteSelected() {
    const ids = [...selectedSignalIds].filter((id) => Number.isInteger(id) && id > 0);
    if (!ids.length) return;
    deleteSignals(
      { ids },
      `Permanently delete ${ids.length} selected signal${ids.length === 1 ? "" : "s"} and their analyst reviews? Related activity history and saved case snapshots will remain.`
    );
  }

  function handleDeleteAll() {
    const confirmation = window.prompt(
      "This permanently deletes every signal and its analyst reviews, including ignored, published, and filtered-out signals. Related activity history and saved case snapshots remain.\n\nType DELETE ALL SIGNALS to continue."
    );
    if (confirmation !== "DELETE ALL SIGNALS") return;
    deleteSignals(
      { all: true, confirm: confirmation },
      "Final confirmation: permanently delete the entire signal history?"
    );
  }

  const receiverCounts = useMemo(() => {
    return visibleSignals.reduce((acc, s) => {
      const wallet = walletOf(s);
      acc[wallet] = (acc[wallet] || 0) + 1;
      return acc;
    }, {});
  }, [visibleSignals]);

  const selectedSignal = visibleSignals.find((s) => s.id === selectedId) ?? null;

  const COL_COUNT = 11;

  const thStyle = {
    fontFamily:    "var(--font-mono)",
    fontSize:      "0.65rem",
    letterSpacing: "0.1em",
    color:         "var(--text-secondary)",
    textTransform: "uppercase",
    padding:       "7px 10px",
    textAlign:     "left",
    fontWeight:    500,
    userSelect:    "none",
    whiteSpace:    "nowrap",
    background:    "var(--bg-elevated)",
    borderBottom:  "1px solid var(--border-dim)",
    position:      "sticky",
    top:           0,
    zIndex:        5,
  };

  return (
    <div style={{ height: "100%", display: "flex", flexDirection: "column", overflow: "hidden" }}>

      {/* Filter bar */}
      <FilterBar
        filters={filters}
        setFilter={setFilter}
        signals={visibleSignals}
        onRefresh={() => fetchSignals(false)}
        loading={loading}
        totalCount={totalCount}
      />

      <div style={{
        display: "flex",
        alignItems: "center",
        gap: "8px",
        flexWrap: "wrap",
        padding: "7px 16px",
        borderBottom: "1px solid var(--border-dim)",
        flexShrink: 0,
      }}>
        <button
          type="button"
          onClick={handleDeleteSelected}
          disabled={deletingSignals || selectedSignalIds.size === 0}
          style={{
            fontFamily: "var(--font-mono)",
            fontSize: "0.62rem",
            letterSpacing: "0.05em",
            color: selectedSignalIds.size ? "#fecaca" : "var(--text-dim)",
            background: "none",
            border: "1px solid var(--border-normal)",
            borderRadius: "2px",
            padding: "5px 8px",
            cursor: deletingSignals || selectedSignalIds.size === 0 ? "not-allowed" : "pointer",
            opacity: selectedSignalIds.size ? 1 : 0.55,
          }}
        >
          {deletingSignals ? "DELETING…" : `DELETE SELECTED (${selectedSignalIds.size})`}
        </button>
        <button
          type="button"
          onClick={handleDeleteAll}
          disabled={deletingSignals}
          style={{
            fontFamily: "var(--font-mono)",
            fontSize: "0.62rem",
            letterSpacing: "0.05em",
            color: "#fecaca",
            background: "rgba(220,38,38,0.08)",
            border: "1px solid rgba(220,38,38,0.45)",
            borderRadius: "2px",
            padding: "5px 8px",
            cursor: deletingSignals ? "not-allowed" : "pointer",
          }}
        >
          CLEAR ALL SIGNALS
        </button>
        {deleteError && (
          <span role="alert" style={{ color: "var(--accent-red)", fontSize: "var(--text-xs)" }}>
            {deleteError}
          </span>
        )}
      </div>

      {/* Address filter chip */}
      {signalAddressFilter && (
        <div style={{
          display:      "flex",
          alignItems:   "center",
          gap:          "8px",
          padding:      "5px 16px",
          background:   "rgba(232,152,32,0.06)",
          borderBottom: "1px solid rgba(232,152,32,0.25)",
          flexShrink:   0,
        }}>
          <span style={{ fontFamily: "var(--font-mono)", fontSize: "0.65rem", color: "var(--accent-amber)", letterSpacing: "0.06em" }}>
            FILTERED TO: {signalChainFilter ? `${signalChainFilter} · ` : ""}{signalAddressFilter.slice(0, 10)}…{signalAddressFilter.slice(-6)}
          </span>
          <button
            onClick={() => onClearAddressFilter?.()}
            style={{
              fontFamily:   "var(--font-mono)",
              fontSize:     "0.65rem",
              color:        "var(--accent-amber)",
              background:   "none",
              border:       "none",
              cursor:       "pointer",
              padding:      "0 2px",
              lineHeight:   1,
            }}
            title="Clear address filter"
          >
            ✕
          </button>
        </div>
      )}

      {/* Two-pane body */}
      <div style={{ flex: 1, display: "flex", overflow: "hidden" }}>

        {/* LEFT: signal table (65%) */}
        <div style={{
          width:       "65%",
          borderRight: "1px solid var(--border-normal)",
          display:     "flex",
          flexDirection: "column",
          overflow:    "hidden",
        }}>
          {/* Loading */}
          {loading && <ScanlineLoading />}

          {/* Error */}
          {!loading && error && (
            <div style={{ padding: "32px 20px", textAlign: "center" }}>
              <div style={{ fontFamily: "var(--font-mono)", fontSize: "var(--text-xs)", color: "var(--accent-red)" }}>
                Could not load signals — is the pipeline running?
              </div>
              <div style={{ fontFamily: "var(--font-mono)", fontSize: "var(--text-xs)", color: "var(--text-dim)", marginTop: "4px" }}>{error}</div>
              <button
                onClick={() => fetchSignals(false)}
                style={{ marginTop: "12px", fontFamily: "var(--font-mono)", fontSize: "var(--text-xs)", color: "var(--text-secondary)", background: "none", border: "1px solid var(--border-normal)", borderRadius: "2px", padding: "4px 12px", cursor: "pointer" }}
              >
                RETRY
              </button>
            </div>
          )}

          {/* Empty */}
          {!loading && !error && visibleSignals.length === 0 && <EmptyState />}

          {/* Table */}
          {!loading && !error && visibleSignals.length > 0 && (
            <div style={{ flex: 1, overflowY: "auto", overflowX: "auto" }}>
              <table style={{ width: "100%", borderCollapse: "collapse", tableLayout: "fixed" }}>
                <colgroup>
                  <col style={{ width: "28px" }} />
                  <col style={{ width: "60px" }} />
                  <col style={{ width: "26px" }} />
                  <col style={{ width: "130px" }} />
                  <col style={{ width: "16px" }} />
                  <col style={{ width: "126px" }} />
                  <col style={{ width: "56px" }} />
                  <col style={{ width: "80px" }} />
                  <col style={{ width: "120px" }} />
                  <col style={{ width: "48px" }} />
                  <col style={{ width: "32px" }} />
                </colgroup>
                <thead>
                  <tr>
                    <th style={{ ...thStyle, padding: "7px 4px", textAlign: "center" }}>
                      <input
                        type="checkbox"
                        aria-label="Select all visible signals"
                        checked={visibleSignals.length > 0 && visibleSignals.every((signal) => selectedSignalIds.has(signal.id))}
                        onChange={toggleVisibleSelection}
                        onClick={(event) => event.stopPropagation()}
                      />
                    </th>
                    <th style={thStyle}>SCORE</th>
                    <th style={{ ...thStyle, padding: "7px 4px" }}></th>
                    <th style={thStyle}>FROM</th>
                    <th style={{ ...thStyle, padding: "7px 4px" }}></th>
                    <th style={thStyle}>RECEIVER</th>
                    <th style={thStyle}>TKN</th>
                    <th style={thStyle}>AMOUNT</th>
                    <th style={thStyle}>PATTERN</th>
                    <th style={thStyle}>TIME</th>
                    <th style={thStyle}></th>
                  </tr>
                </thead>
                <tbody>
                  {visibleSignals.map((signal) => {
                    const isSelected  = selectedId === signal.id;
                    const isExpanded  = expandedId === signal.id;
                    const isFading    = fadingIds.has(signal.id);
                    const receiverCount = receiverCounts[walletOf(signal)] || 1;
                    const isGenerating  = generatingId === signal.id;
                    const rcvLabel = signal.receiver_label;
                    const rcvIsKnown = rcvLabel && !/^0x[0-9a-fA-F]{40}$/i.test(rcvLabel);
                    const exName = (signal.from_entity_name || signal.from_entity_name_full || "Unknown").replace(/\.(com|io|exchange)$/i, "");

                    return (
                      <Fragment key={signal.id}>
                        <tr
                          ref={(el) => { if (el) rowRefs.current[signal.id] = el; }}
                          className={isSelected ? "" : "intel-row"}
                          onClick={() => handleRowClick(signal)}
                          style={{
                            height:        "44px",
                            opacity:       isFading ? 0 : 1,
                            transition:    "opacity 0.25s",
                            background:    highlightedId === signal.id
                              ? undefined
                              : (isSelected ? "var(--bg-elevated)" : undefined),
                            borderLeft:    isSelected ? "3px solid #F59E0B" : "2px solid transparent",
                            borderBottom:  "1px solid var(--border-dim)",
                            cursor:        "pointer",
                            ...(highlightedId === signal.id ? { animation: "rowHighlight 0.8s ease-out" } : {}),
                          }}
                        >
                          <td style={{ padding: "6px 4px", textAlign: "center", verticalAlign: "middle" }}>
                            <input
                              type="checkbox"
                              aria-label={`Select signal ${signal.id}`}
                              checked={selectedSignalIds.has(signal.id)}
                              onChange={() => toggleSignalSelection(signal.id)}
                              onClick={(event) => event.stopPropagation()}
                            />
                          </td>
                          {/* Score */}
                          <td style={{ padding: "6px 10px", verticalAlign: "middle" }}>
                            <ScoreBadge score={signal.score} size="sm" />
                          </td>

                          {/* Direction */}
                          <td style={{ padding: "6px 4px", verticalAlign: "middle" }}>
                            <DirectionBadge direction={signal.flow_direction || "withdrawal"} />
                          </td>

                          {/* From */}
                          <td style={{ padding: "6px 10px", verticalAlign: "middle" }}>
                            <div style={{ display: "flex", alignItems: "center" }}>
                              <ExchangeBadge name={exName} />
                              <div style={{
                                fontFamily:  "var(--font-mono)",
                                fontSize:    "var(--text-xs)",
                                color:       "var(--text-primary)",
                                overflow:    "hidden",
                                textOverflow: "ellipsis",
                                whiteSpace:  "nowrap",
                              }}>
                                {exName.slice(0, 9)}
                              </div>
                            </div>
                          </td>

                          {/* Arrow */}
                          <td style={{ padding: "6px 4px", verticalAlign: "middle", color: "var(--text-dim)", fontFamily: "var(--font-mono)", fontSize: "var(--text-xs)" }}>
                            →
                          </td>

                          {/* Receiver */}
                          <td style={{ padding: "6px 10px", verticalAlign: "middle" }}>
                            <div style={{ display: "flex", flexDirection: "column", gap: "2px" }}>
                              {rcvIsKnown ? (
                                <span style={{
                                  fontFamily:  "var(--font-mono)",
                                  fontSize:    "var(--text-xs)",
                                  color:       "#f1f5f9",
                                  overflow:    "hidden",
                                  textOverflow: "ellipsis",
                                  whiteSpace:  "nowrap",
                                  maxWidth:    "130px",
                                }}>
                                  {rcvLabel}
                                </span>
                              ) : (
                                <CopyAddress address={signal.to_address} />
                              )}
                              {receiverCount > 1 && (
                                <span style={{
                                  fontFamily:  "var(--font-mono)",
                                  fontSize:    "0.58rem",
                                  color:       "#f59e0b",
                                  letterSpacing: "0.04em",
                                }}>
                                  seen ×{receiverCount}
                                </span>
                              )}
                            </div>
                          </td>

                          {/* Token */}
                          <td style={{ padding: "6px 10px", verticalAlign: "middle" }}>
                            {signal.token_symbol && <TokenBadge symbol={signal.token_symbol} />}
                          </td>

                          {/* Amount */}
                          <td style={{ padding: "6px 10px", verticalAlign: "middle" }}>
                            <div style={{ fontFamily: "var(--font-mono)", fontSize: "0.95rem", color: "#FFFFFF", fontWeight: 600 }}>
                              {formatUSD(signal.amount_usd)}
                            </div>
                          </td>

                          {/* Pattern */}
                          <td style={{ padding: "6px 10px", verticalAlign: "middle" }}>
                            <div style={{
                              fontFamily:   "var(--font-mono)",
                              fontSize:     "0.65rem",
                              color:        "var(--text-primary)",
                              overflow:     "hidden",
                              textOverflow: "ellipsis",
                              whiteSpace:   "nowrap",
                            }}>
                              {humanPattern(signal.pattern_type)}
                            </div>
                          </td>

                          {/* Time */}
                          <td style={{ padding: "6px 10px", verticalAlign: "middle" }}>
                            <div style={{ fontFamily: "var(--font-mono)", fontSize: "var(--text-xs)", color: "#94a3b8" }}>
                              {relativeTime(signal.created_at)}
                            </div>
                          </td>

                          {/* Ignore X */}
                          <td style={{ padding: "6px 6px", verticalAlign: "middle", textAlign: "center" }}>
                            <button
                              onClick={(e) => { e.stopPropagation(); handleIgnore(signal); }}
                              title="Ignore"
                              style={{
                                color:      "var(--text-dim)",
                                background: "none",
                                border:     "none",
                                cursor:     "pointer",
                                padding:    "3px",
                                borderRadius: "2px",
                                display:    "flex",
                                alignItems: "center",
                                transition: "color 0.12s",
                              }}
                              onMouseEnter={(e) => { e.currentTarget.style.color = "var(--accent-red)"; }}
                              onMouseLeave={(e) => { e.currentTarget.style.color = "var(--text-dim)"; }}
                            >
                              <XIcon size={10} />
                            </button>
                          </td>
                        </tr>

                        {/* Inline expanded drawer */}
                        {isExpanded && (
                          <InlineDrawer
                            signal={signal}
                            onInvestigate={onInvestigate}
                            onLabelAddress={onLabelAddress}
                            onGenerate={handleGenerate}
                            generating={isGenerating}
                            colCount={COL_COUNT}
                            related={relatedById[walletCacheKey(signal)]}
                            loadingRelated={loadingRelatedId === signal.id}
                            onSelectSignal={handleSelectRelated}
                            navHistory={navHistory}
                            onBack={handleBack}
                          />
                        )}
                      </Fragment>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </div>

        {/* RIGHT: detail or aggregate stats (35%) */}
        <div style={{
          width:    "35%",
          overflowY: "auto",
          background: "var(--bg-card)",
        }}>
          {selectedSignal ? (
            <SignalDetail
              key={selectedSignal.id}
              signal={selectedSignal}
              onInvestigate={onInvestigate}
              onLabelAddress={onLabelAddress}
              onGenerate={handleGenerate}
              generating={generatingId === selectedSignal.id}
              showNotes={showNotesId === selectedSignal.id}
              notes={notesById[selectedSignal.id] || ""}
              onNotesChange={(text) => setNotesById((prev) => ({ ...prev, [selectedSignal.id]: text }))}
              onGenerateWithNotes={() => doGenerate(selectedSignal, notesById[selectedSignal.id] || "")}
              onSkipNotes={() => handleSkipNotes(selectedSignal)}
              lifecycle={lifecycleByWallet[lifecycleCacheKey(selectedSignal)]}
              onReview={(disposition) => handleReview(selectedSignal, disposition)}
              reviewing={reviewingId === selectedSignal.id}
              onSignalUpdated={handleWorkflowSignalUpdated}
            />
          ) : (
            <AggregateStats signals={visibleSignals} />
          )}
        </div>
      </div>
    </div>
  );
}
