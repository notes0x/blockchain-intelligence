// ── Shared formatter helpers ──────────────────────────────────────────────
// Edge amounts are ETH/token (trace weights), not USD. formatEdgeAmount is shared
// between TraceGraph.jsx and EdgeInvestigationPanel.jsx to avoid duplication.
export function formatEdgeAmount(weight, symbol = "ETH") {
  const w = parseFloat(weight) || 0;
  if (w >= 1_000_000) return `${(w / 1_000_000).toFixed(1)}M ${symbol}`;
  if (w >= 1_000)     return `${(w / 1_000).toFixed(1)}K ${symbol}`;
  if (w >= 1)         return `${w.toFixed(2)} ${symbol}`;
  return `${w.toFixed(4)} ${symbol}`;
}

export function formatUsd(v, compactDecimals = 1) {
  if (v == null) return "—";
  const n = Number(v);
  if (!Number.isFinite(n)) return "—";
  if (n >= 1_000_000) return `$${(n / 1_000_000).toFixed(2)}M`;
  if (n >= 1_000)     return `$${(n / 1_000).toFixed(compactDecimals)}K`;
  return `$${n.toFixed(2)}`;
}

export function formatEth(v) {
  if (!v && v !== 0) return "—";
  return v >= 1000 ? `${(v / 1000).toFixed(2)}K ETH`
       : v >= 1    ? `${v.toFixed(2)} ETH`
       :             `${v.toFixed(4)} ETH`;
}

export function formatDate(iso) {
  if (!iso) return null;
  const d = new Date(iso);
  return Number.isNaN(d.getTime())
    ? null
    : d.toLocaleString("en-US", {
        month: "short",
        day: "numeric",
        hour: "2-digit",
        minute: "2-digit",
        hour12: false,
      });
}

export function abbrev(addr) {
  if (!addr) return "—";
  return addr.length > 12 ? `${addr.slice(0, 6)}…${addr.slice(-4)}` : addr;
}

export function abbrevAddr(addr) {
  return !addr || addr.length < 12 ? addr : `${addr.slice(0, 6)}···${addr.slice(-4)}`;
}
