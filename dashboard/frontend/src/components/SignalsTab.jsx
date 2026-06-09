import { useState, useEffect, useCallback, useRef } from "react";
import { SearchIcon, LinkIcon, CopyIcon, XIcon, EditIcon, RefreshIcon } from "./Icons.jsx";

// ── Helpers ──────────────────────────────────────────────────────────

const PATTERN_LABELS = {
  cex_withdrawal_hold: "CEX Withdrawal",
  cex_to_cex:         "CEX → CEX",
  cex_dex_hold:       "CEX → DEX Hold",
  cex_dex_cex:        "CEX → DEX → CEX",
  cex_defi:           "CEX → DeFi",
  accumulation_series:"Accumulation Series",
  dormant_activation: "Dormant Activation",
};

function humanPattern(p) {
  return PATTERN_LABELS[p] || (p || "").replace(/_/g, " ");
}

function scoreStyle(score) {
  if (score >= 80) return { badge: "bg-red-900/70 text-red-300 border border-red-700", dot: "bg-red-400" };
  if (score >= 65) return { badge: "bg-orange-900/70 text-orange-300 border border-orange-700", dot: "bg-orange-400" };
  if (score >= 40) return { badge: "bg-yellow-900/70 text-yellow-300 border border-yellow-700", dot: "bg-yellow-400" };
  return { badge: "bg-green-900/70 text-green-300 border border-green-700", dot: "bg-green-400" };
}

function tokenBadgeClass(symbol) {
  const s = (symbol || "").toUpperCase();
  if (s === "USDT")           return "bg-teal-900/70 text-teal-300 border border-teal-700";
  if (s === "USDC")           return "bg-blue-900/70 text-blue-300 border border-blue-700";
  if (s === "ETH" || s === "WETH") return "bg-indigo-900/70 text-indigo-300 border border-indigo-700";
  return "bg-navy-700 text-slate-300 border border-navy-600";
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

function formatTokenAmount(amount, symbol) {
  if (!amount) return "";
  return `${Number(amount).toLocaleString(undefined, { maximumFractionDigits: 2 })} ${symbol || ""}`;
}

function relativeTime(ts) {
  if (!ts) return "—";
  const diff = Date.now() - new Date(ts).getTime();
  const mins = Math.floor(diff / 60000);
  if (mins < 1) return "just now";
  if (mins < 60) return `${mins}m ago`;
  const hrs = Math.floor(mins / 60);
  if (hrs < 24) return `${hrs}h ago`;
  const days = Math.floor(hrs / 24);
  return `${days}d ago`;
}

function isRawAddress(str) {
  return /^0x[0-9a-fA-F]{40}$/i.test(str || "");
}

function truncate(str, len) {
  if (!str || str.length <= len) return str;
  return `${str.slice(0, len)}…`;
}

function twitterLength(text) {
  const urlPattern = /https?:\/\/\S+/g;
  const urls = text.match(urlPattern) || [];
  let len = text.length;
  for (const url of urls) len = len - url.length + 23;
  return len;
}

async function copyToClipboard(text) {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    const el = document.createElement("textarea");
    el.value = text;
    el.style.position = "fixed";
    el.style.opacity = "0";
    document.body.appendChild(el);
    el.select();
    document.execCommand("copy");
    document.body.removeChild(el);
    return true;
  }
}

// ── Loading skeleton ──────────────────────────────────────────────────

function SkeletonCard() {
  return (
    <div className="rounded-lg border border-navy-700 p-4 mb-3 animate-pulse">
      <div className="flex items-center justify-between mb-3">
        <div className="flex gap-2">
          <div className="h-5 w-12 bg-navy-700 rounded" />
          <div className="h-5 w-32 bg-navy-700 rounded" />
          <div className="h-5 w-8 bg-navy-700 rounded" />
          <div className="h-5 w-40 bg-navy-700 rounded" />
        </div>
        <div className="h-4 w-16 bg-navy-700 rounded" />
      </div>
      <div className="mb-2">
        <div className="h-7 w-24 bg-navy-700 rounded mb-1" />
        <div className="h-4 w-48 bg-navy-700 rounded" />
      </div>
      <div className="h-4 w-80 bg-navy-700 rounded mb-3" />
      <div className="flex gap-2">
        <div className="h-7 w-24 bg-navy-700 rounded" />
        <div className="h-7 w-28 bg-navy-700 rounded" />
        <div className="h-7 w-16 bg-navy-700 rounded" />
      </div>
    </div>
  );
}

// ── Signal card ───────────────────────────────────────────────────────

function SignalCard({ signal, onInvestigate, onGenerate, onIgnore, generating, expanded, onToggleExpand, fading, receiverCount }) {
  const [copiedAddr, setCopiedAddr] = useState(false);
  const [copiedTweet, setCopiedTweet] = useState(false);
  const sc = scoreStyle(signal.score);
  const exchangeName = signal.from_entity_name_full || signal.from_entity_name || "Unknown Exchange";
  const receiverLabel = signal.receiver_label || signal.to_address;
  const receiverIsKnown = !isRawAddress(receiverLabel);

  async function handleCopyAddr() {
    await copyToClipboard(signal.to_address);
    setCopiedAddr(true);
    setTimeout(() => setCopiedAddr(false), 2000);
  }

  async function handleCopyTweet() {
    await copyToClipboard(signal.tweet_draft || "");
    setCopiedTweet(true);
    setTimeout(() => setCopiedTweet(false), 2000);
  }

  const tweetLen = signal.tweet_draft ? twitterLength(signal.tweet_draft) : 0;
  const showDraft = (signal.tweet_status === "drafted" || signal.tweet_status === "approved") && signal.tweet_draft;

  // Border color by score
  const borderClass =
    signal.score >= 80 ? "border-red-800" :
    signal.score >= 65 ? "border-orange-800" :
    signal.score >= 40 ? "border-yellow-800" :
    "border-green-900";

  const bgClass =
    signal.score >= 80 ? "bg-red-950/20" :
    signal.score >= 65 ? "bg-orange-950/20" :
    signal.score >= 40 ? "bg-yellow-950/20" :
    "bg-green-950/10";

  return (
    <div
      className={`rounded-lg border p-4 mb-3 transition-all duration-300 shadow-lg ${borderClass} ${bgClass} ${fading ? "opacity-0" : "opacity-100"}`}
    >
      {/* ── Header row ── */}
      <div className="flex items-start justify-between gap-4 mb-3">
        <div className="flex items-center flex-wrap gap-2">
          <span className={`w-2 h-2 rounded-full shrink-0 ${sc.dot}`} />
          <span className={`text-xs px-2 py-0.5 rounded font-mono font-bold ${sc.badge}`}>
            {signal.score}
          </span>
          <span className="text-xs text-slate-300 font-mono">{humanPattern(signal.pattern_type)}</span>
          <span className="text-xs text-slate-500 font-mono">{exchangeName}</span>
          <span className="text-slate-600 text-xs">→</span>
          <span
            className="text-xs font-mono text-slate-400 truncate max-w-[160px]"
            title={receiverLabel}
          >
            {truncate(receiverLabel, 20)}
          </span>
          {receiverCount > 1 && (
            <span className="text-xs px-1.5 py-0.5 rounded bg-amber-900/60 text-amber-300 border border-amber-700 font-mono shrink-0">
              Seen {receiverCount}×
            </span>
          )}
        </div>
        <div className="flex items-center gap-2 shrink-0">
          <span className="text-xs text-slate-500">{relativeTime(signal.created_at)}</span>
          {signal.token_symbol && (
            <span className={`text-xs px-2 py-0.5 rounded font-mono font-bold ${tokenBadgeClass(signal.token_symbol)}`}>
              {signal.token_symbol}
            </span>
          )}
        </div>
      </div>

      {/* ── Body ── */}
      <div className="mb-3 space-y-1.5">
        <div className="text-2xl font-bold text-slate-100">
          {formatUSD(signal.amount_usd)}
        </div>
        {signal.amount && signal.token_symbol && (
          <div className="text-xs text-slate-400 font-mono">
            {formatTokenAmount(signal.amount, signal.token_symbol)}
          </div>
        )}

        {/* Receiver address — copyable */}
        <div className="flex items-center gap-2">
          <button
            onClick={handleCopyAddr}
            className="text-xs font-mono text-cyan-400 hover:text-cyan-300 hover:underline break-all text-left"
            title="Copy address"
          >
            {signal.to_address}
          </button>
          {copiedAddr && <span className="text-xs text-green-400">Copied!</span>}
        </div>

        {/* Known label badge */}
        {receiverIsKnown && (
          <span className="inline-block text-xs px-2 py-0.5 rounded bg-amber-900/60 text-amber-300 border border-amber-700 font-mono">
            Known: {truncate(receiverLabel, 30)}
          </span>
        )}

        {/* CEX wallet badge */}
        {signal.is_cex_wallet && (
          <span className="inline-block text-xs px-2 py-0.5 rounded bg-red-900/60 text-red-300 border border-red-700 font-mono ml-1">
            CEX Wallet — review
          </span>
        )}

      </div>

      {/* ── Generate error ── */}
      {signal._generateError && (
        <div className="mb-2 text-xs text-red-400 bg-red-950/30 border border-red-800 rounded px-2 py-1.5">
          Generation failed: {signal._generateError}
        </div>
      )}

      {/* ── Footer: action buttons ── */}
      <div className="flex gap-2 flex-wrap">
        {/* Transaction */}
        {signal.tx_hash && (
          <a
            href={`https://etherscan.io/tx/${signal.tx_hash}`}
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex items-center gap-1.5 px-3 py-1.5 text-sm border border-blue-500 text-blue-400 rounded hover:bg-blue-500/10 transition-colors"
          >
            <LinkIcon size={12} />
            Transaction
          </a>
        )}

        {/* Investigate */}
        <button
          onClick={() => onInvestigate?.(signal.to_address)}
          className="flex items-center gap-1.5 text-xs px-3 py-1.5 rounded border border-slate-600 bg-navy-700 hover:bg-navy-600 text-slate-300 transition-colors font-mono"
        >
          <SearchIcon size={10} />
          Investigate
        </button>

        {/* Generate Tweet */}
        <button
          onClick={() => onGenerate(signal)}
          disabled={generating}
          className={`flex items-center gap-1.5 text-xs px-3 py-1.5 rounded font-mono transition-colors ${
            generating
              ? "bg-blue-900/40 text-blue-400 border border-blue-700 cursor-not-allowed"
              : showDraft
                ? "border border-blue-600 bg-navy-700 hover:bg-navy-600 text-blue-400"
                : "bg-blue-700 hover:bg-blue-600 text-white border border-blue-600"
          }`}
        >
          {generating ? (
            <>
              <span className="w-2 h-2 rounded-full bg-blue-400 animate-pulse" />
              Generating…
            </>
          ) : (
            <>
              <EditIcon size={10} />
              {showDraft ? "Regenerate Tweet" : "Generate Tweet"}
            </>
          )}
        </button>

        {/* Ignore */}
        <button
          onClick={() => onIgnore(signal)}
          className="flex items-center gap-1.5 text-xs px-3 py-1.5 rounded border border-navy-600 bg-navy-800 hover:bg-navy-700 text-slate-400 hover:text-slate-300 transition-colors font-mono"
        >
          <XIcon size={10} />
          Ignore
        </button>

        {/* Toggle tweet preview if drafted */}
        {showDraft && (
          <button
            onClick={onToggleExpand}
            className="ml-auto text-xs text-slate-500 hover:text-slate-300 font-mono underline"
          >
            {expanded ? "Hide tweet" : "Show tweet"}
          </button>
        )}
      </div>

      {/* ── Tweet draft ── */}
      {showDraft && expanded && (
        <div className="mt-3 bg-navy-900/80 border border-navy-600 rounded-lg p-3">
          <div className="flex items-center justify-between mb-2">
            <span className="text-xs font-bold text-slate-400 uppercase tracking-wider">Tweet Draft</span>
            <div className="flex items-center gap-2">
              <span className={`text-xs font-mono px-2 py-0.5 rounded ${tweetLen <= 280 ? "bg-green-900/60 text-green-300" : "bg-red-900/60 text-red-300"}`}>
                {tweetLen}/280
              </span>
              <button
                onClick={handleCopyTweet}
                className="flex items-center gap-1 text-xs px-2 py-0.5 rounded border border-navy-500 bg-navy-700 hover:bg-navy-600 text-slate-300 font-mono transition-colors"
              >
                <CopyIcon size={10} />
                {copiedTweet ? "Copied!" : "Copy Tweet"}
              </button>
            </div>
          </div>
          <div className="text-xs text-slate-200 font-mono whitespace-pre-wrap break-words leading-relaxed">
            {signal.tweet_draft}
          </div>
          {signal.tx_hash && (
            <div className="mt-2 pt-2 border-t border-navy-700">
              <a
                href={`https://etherscan.io/tx/${signal.tx_hash}`}
                target="_blank"
                rel="noopener noreferrer"
                className="text-xs text-slate-500 hover:text-slate-300 font-mono flex items-center gap-1 w-fit"
              >
                <LinkIcon size={11} />
                {signal.tx_hash}
              </a>
            </div>
          )}
        </div>
      )}
    </div>
  );
}

// ── Main component ────────────────────────────────────────────────────

export default function SignalsTab({ onInvestigate }) {
  const [signals, setSignals]         = useState([]);
  const [loading, setLoading]         = useState(true);
  const [error, setError]             = useState(null);
  const [generatingId, setGeneratingId] = useState(null);
  const [expandedId, setExpandedId]   = useState(null);
  const [fadingIds, setFadingIds]     = useState(new Set());
  const [filters, setFilters]         = useState({ minScore: 65, exchange: "", status: "pending" });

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
        .then((r) => {
          if (!r.ok) throw new Error(`HTTP ${r.status}`);
          return r.json();
        })
        .then((data) => {
          setSignals(data);
          setError(null);
        })
        .catch((e) => setError(e.message))
        .finally(() => { if (!silent) setLoading(false); });
    },
    [filters, buildURL]
  );

  // Initial load
  useEffect(() => {
    fetchSignals(false);
  }, [fetchSignals]);

  // Auto-refresh every 60s — silent (no loading spinner)
  useEffect(() => {
    const id = setInterval(() => fetchSignals(true), 60000);
    return () => clearInterval(id);
  }, [fetchSignals]);

  async function handleGenerate(signal) {
    setGeneratingId(signal.id);
    setSignals((prev) => prev.map((s) => s.id === signal.id ? { ...s, _generateError: null } : s));
    try {
      const res = await fetch(`/api/signals/${signal.id}/generate`, { method: "POST" });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || "Generation failed");
      setSignals((prev) =>
        prev.map((s) =>
          s.id === signal.id
            ? { ...s, tweet_draft: data.tweet_draft, tweet_status: "drafted", _generateError: null }
            : s
        )
      );
      setExpandedId(signal.id);
    } catch (e) {
      setSignals((prev) =>
        prev.map((s) => s.id === signal.id ? { ...s, _generateError: e.message } : s)
      );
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
        setFadingIds((prev) => {
          const next = new Set(prev);
          next.delete(signal.id);
          return next;
        });
      }, 300);
    } catch {
      setFadingIds((prev) => {
        const next = new Set(prev);
        next.delete(signal.id);
        return next;
      });
    }
  }

  function updateFilter(key, value) {
    setFilters((prev) => ({ ...prev, [key]: value }));
  }

  const hasFilters = filters.minScore > 0 || filters.exchange || filters.status !== "all";

  return (
    <div className="h-full flex flex-col overflow-hidden">
      {/* Filter bar */}
      <div className="bg-navy-800 border-b border-navy-600 px-6 py-3 shrink-0">
        <div className="flex items-center flex-wrap gap-3">
          {/* Min score */}
          <select
            value={filters.minScore}
            onChange={(e) => updateFilter("minScore", Number(e.target.value))}
            className="bg-navy-700 border border-navy-600 text-slate-300 text-xs rounded px-2 py-1.5 font-mono"
          >
            <option value={0}>All scores</option>
            <option value={65}>High (65+)</option>
            <option value={80}>Critical (80+)</option>
          </select>

          {/* Status */}
          <select
            value={filters.status}
            onChange={(e) => updateFilter("status", e.target.value)}
            className="bg-navy-700 border border-navy-600 text-slate-300 text-xs rounded px-2 py-1.5 font-mono"
          >
            <option value="pending">Pending</option>
            <option value="drafted">Drafted</option>
            <option value="all">All statuses</option>
          </select>

          {/* Exchange filter */}
          <input
            type="text"
            value={filters.exchange}
            onChange={(e) => updateFilter("exchange", e.target.value)}
            placeholder="Filter by exchange…"
            className="bg-navy-700 border border-navy-600 text-slate-300 text-xs rounded px-3 py-1.5 w-44 font-mono placeholder-slate-600"
          />

          {hasFilters && (
            <button
              onClick={() => setFilters({ minScore: 65, exchange: "", status: "pending" })}
              className="text-xs text-slate-500 hover:text-slate-300 underline"
            >
              Reset
            </button>
          )}

          <div className="ml-auto flex items-center gap-3">
            {!loading && (
              <span className="text-xs text-slate-500 font-mono">
                {signals.length} signal{signals.length !== 1 ? "s" : ""}
              </span>
            )}
            <button
              onClick={() => fetchSignals(false)}
              className="flex items-center gap-1.5 text-xs px-2.5 py-1.5 rounded border border-navy-600 bg-navy-700 hover:bg-navy-600 text-slate-300 font-mono transition-colors"
            >
              <RefreshIcon size={10} />
              Refresh
            </button>
          </div>
        </div>
      </div>

      {/* Content area */}
      <div className="flex-1 overflow-y-auto px-6 py-4">
        {/* Loading skeleton */}
        {loading && (
          <>
            <SkeletonCard />
            <SkeletonCard />
            <SkeletonCard />
          </>
        )}

        {/* Error state */}
        {!loading && error && (
          <div className="flex flex-col items-center justify-center py-16 text-slate-500">
            <div className="text-sm text-red-400 mb-3">
              Could not load signals. Is the pipeline running?
            </div>
            <div className="text-xs text-slate-600 mb-4">{error}</div>
            <button
              onClick={() => fetchSignals(false)}
              className="text-xs px-3 py-1.5 rounded border border-navy-600 bg-navy-700 hover:bg-navy-600 text-slate-300 font-mono"
            >
              Retry
            </button>
          </div>
        )}

        {/* Empty state */}
        {!loading && !error && signals.length === 0 && (
          <div className="flex flex-col items-center justify-center py-24 text-slate-600">
            <div className="text-sm mt-2">No signals match your filters.</div>
            <button
              onClick={() => fetchSignals(false)}
              className="mt-4 text-xs px-3 py-1.5 rounded border border-navy-600 bg-navy-700 hover:bg-navy-600 text-slate-300 font-mono"
            >
              Refresh
            </button>
          </div>
        )}

        {/* Signal cards */}
        {!loading && !error && (() => {
          const receiverCounts = signals.reduce((acc, s) => {
            acc[s.to_address] = (acc[s.to_address] || 0) + 1;
            return acc;
          }, {});
          return signals.map((signal) => (
            <SignalCard
              key={signal.id}
              signal={signal}
              onInvestigate={onInvestigate}
              onGenerate={handleGenerate}
              onIgnore={handleIgnore}
              generating={generatingId === signal.id}
              expanded={expandedId === signal.id}
              onToggleExpand={() => setExpandedId((prev) => (prev === signal.id ? null : signal.id))}
              fading={fadingIds.has(signal.id)}
              receiverCount={receiverCounts[signal.to_address] || 1}
            />
          ));
        })()}
      </div>
    </div>
  );
}
