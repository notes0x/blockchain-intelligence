import { useState, useEffect, useCallback, useMemo, useRef, Fragment } from "react";
import { LinkIcon, XIcon, SearchIcon, RefreshIcon } from "./Icons.jsx";
import ScoreBadge from "./ScoreBadge.jsx";
import TokenBadge from "./TokenBadge.jsx";
import CopyAddress from "./CopyAddress.jsx";

// ── Helpers ──────────────────────────────────────────────────────────

const PATTERN_LABELS = {
  cex_withdrawal_hold:  "CEX Withdrawal",
  cex_to_cex:           "CEX → CEX",
  cex_dex_hold:         "CEX → DEX Hold",
  cex_dex_cex:          "CEX → DEX → CEX",
  cex_defi:             "CEX → DeFi",
  accumulation_series:  "Accumulation",
  dormant_activation:   "Dormant Act.",
};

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

function FilterBar({ filters, setFilter, signals, onRefresh, loading }) {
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
            {signals.length} signal{signals.length !== 1 ? "s" : ""} · {now}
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

function SignalDetail({ signal, onInvestigate, onGenerate, generating }) {
  const [copiedTweet, setCopiedTweet] = useState(false);
  const [revealText, setRevealText]   = useState("");
  const [revealing, setRevealing]     = useState(false);
  const revealRef = useRef(null);

  const showDraft = (signal.tweet_status === "drafted" || signal.tweet_status === "approved") && signal.tweet_draft;
  const tweetLen  = signal.tweet_draft ? twitterLength(signal.tweet_draft) : 0;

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

  const exchangeName = signal.from_entity_name_full || signal.from_entity_name || "Unknown Exchange";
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

      {/* Addresses */}
      <div>
        <SectionLabel text="Addresses" />
        <div style={{ display: "flex", flexDirection: "column", gap: "6px" }}>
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
          onClick={() => onInvestigate?.(signal.to_address)}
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
      </div>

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
              {revealText || signal.tweet_draft}
              {revealing && (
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
        </div>
      )}
    </div>
  );
}

// ── Inline expanded drawer ────────────────────────────────────────────

function InlineDrawer({ signal, onInvestigate, onGenerate, generating, colCount }) {
  const showDraft = (signal.tweet_status === "drafted" || signal.tweet_status === "approved") && signal.tweet_draft;

  return (
    <tr style={{ background: "var(--bg-elevated)" }}>
      <td colSpan={colCount} style={{ padding: 0, borderBottom: "1px solid var(--border-normal)" }}>
        <div style={{
          padding:  "12px 16px",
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

          {/* Actions */}
          <div style={{ display: "flex", alignItems: "center", gap: "8px", marginLeft: "auto" }}>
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
              onClick={(e) => { e.stopPropagation(); onInvestigate?.(signal.to_address); }}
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

export default function SignalsTab({ onInvestigate }) {
  const [signals, setSignals]           = useState([]);
  const [loading, setLoading]           = useState(true);
  const [error, setError]               = useState(null);
  const [generatingId, setGeneratingId] = useState(null);
  const [selectedId, setSelectedId]     = useState(null);
  const [expandedId, setExpandedId]     = useState(null);
  const [fadingIds, setFadingIds]       = useState(new Set());
  const [filters, setFilters]           = useState({ minScore: 65, status: "pending", exchange: "" });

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
        .then((data) => { setSignals(data); setError(null); })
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

  function setFilter(key, val) {
    setFilters((prev) => ({ ...prev, [key]: val }));
  }

  async function handleGenerate(signal) {
    setGeneratingId(signal.id);
    setSignals((prev) => prev.map((s) => s.id === signal.id ? { ...s, _generateError: null } : s));
    try {
      const res  = await fetch(`/api/signals/${signal.id}/generate`, { method: "POST" });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || "Generation failed");
      setSignals((prev) => prev.map((s) =>
        s.id === signal.id
          ? { ...s, tweet_draft: data.tweet_draft, tweet_status: "drafted", _generateError: null }
          : s
      ));
      setSelectedId(signal.id);
      setExpandedId(signal.id);
    } catch (e) {
      setSignals((prev) => prev.map((s) => s.id === signal.id ? { ...s, _generateError: e.message } : s));
    } finally {
      setGeneratingId(null);
    }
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

  function handleRowClick(signal) {
    const id = signal.id;
    if (selectedId === id) {
      setSelectedId(null);
      setExpandedId(null);
    } else {
      setSelectedId(id);
      setExpandedId(id);
    }
  }

  const receiverCounts = useMemo(() => {
    return signals.reduce((acc, s) => { acc[s.to_address] = (acc[s.to_address] || 0) + 1; return acc; }, {});
  }, [signals]);

  const selectedSignal = signals.find((s) => s.id === selectedId) ?? null;

  const COL_COUNT = 9;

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
        signals={signals}
        onRefresh={() => fetchSignals(false)}
        loading={loading}
      />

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
          {!loading && !error && signals.length === 0 && <EmptyState />}

          {/* Table */}
          {!loading && !error && signals.length > 0 && (
            <div style={{ flex: 1, overflowY: "auto", overflowX: "auto" }}>
              <table style={{ width: "100%", borderCollapse: "collapse", tableLayout: "fixed" }}>
                <colgroup>
                  <col style={{ width: "60px" }} />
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
                    <th style={thStyle}>SCORE</th>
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
                  {signals.map((signal) => {
                    const isSelected  = selectedId === signal.id;
                    const isExpanded  = expandedId === signal.id;
                    const isFading    = fadingIds.has(signal.id);
                    const receiverCount = receiverCounts[signal.to_address] || 1;
                    const isGenerating  = generatingId === signal.id;
                    const rcvLabel = signal.receiver_label;
                    const rcvIsKnown = rcvLabel && !/^0x[0-9a-fA-F]{40}$/i.test(rcvLabel);
                    const exName = (signal.from_entity_name || signal.from_entity_name_full || "Unknown").replace(/\.(com|io|exchange)$/i, "");

                    return (
                      <Fragment key={signal.id}>
                        <tr
                          className={isSelected ? "" : "intel-row"}
                          onClick={() => handleRowClick(signal)}
                          style={{
                            height:        "44px",
                            opacity:       isFading ? 0 : 1,
                            transition:    "opacity 0.25s",
                            background:    isSelected ? "var(--bg-elevated)" : undefined,
                            borderLeft:    isSelected ? "3px solid #F59E0B" : "2px solid transparent",
                            borderBottom:  "1px solid var(--border-dim)",
                            cursor:        "pointer",
                          }}
                        >
                          {/* Score */}
                          <td style={{ padding: "6px 10px", verticalAlign: "middle" }}>
                            <ScoreBadge score={signal.score} size="sm" />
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
                            onGenerate={handleGenerate}
                            generating={isGenerating}
                            colCount={COL_COUNT}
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
              onGenerate={handleGenerate}
              generating={generatingId === selectedSignal.id}
            />
          ) : (
            <AggregateStats signals={signals} />
          )}
        </div>
      </div>
    </div>
  );
}
