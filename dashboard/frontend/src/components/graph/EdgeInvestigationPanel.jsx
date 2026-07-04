import { useState, useEffect, useRef, useCallback } from "react";
// NEW: NodeTxAnnotations — notes + tags on this transaction, persisted as a
// Phase-10 note case artifact (ref_id = tx_hash). Purely additive.
import AnnotationEditor from "./AnnotationEditor.jsx";

// ── Helpers ─────────────────────────────────────────────────────────
// formatEdgeAmount mirrors the helper in TraceGraph.jsx (kept local so the
// panel has no dependency on the graph module's internals).
function formatEdgeAmount(weight, symbol = "ETH") {
  const w = parseFloat(weight) || 0;
  if (w >= 1_000_000) return `${(w / 1_000_000).toFixed(1)}M ${symbol}`;
  if (w >= 1_000)     return `${(w / 1_000).toFixed(1)}K ${symbol}`;
  if (w >= 1)         return `${w.toFixed(2)} ${symbol}`;
  return `${w.toFixed(4)} ${symbol}`;
}

function formatUsd(v) {
  if (v == null) return "—";
  const n = Number(v);
  if (!Number.isFinite(n)) return "—";
  if (n >= 1_000_000) return `$${(n / 1_000_000).toFixed(2)}M`;
  if (n >= 1_000)     return `$${(n / 1_000).toFixed(1)}K`;
  return `$${n.toFixed(2)}`;
}

function abbrev(addr) {
  if (!addr) return "—";
  return addr.length > 12 ? `${addr.slice(0, 6)}…${addr.slice(-4)}` : addr;
}

// "MMM DD HH:MM" — block number is not available, so show "No timestamp" when empty.
function formatTimestamp(blockTime) {
  if (!blockTime) return "No timestamp";
  const d = new Date(typeof blockTime === "number" ? blockTime * 1000 : blockTime);
  if (isNaN(d.getTime())) return String(blockTime);
  const mon = d.toLocaleDateString("en-US", { month: "short" });
  const day = String(d.getDate()).padStart(2, "0");
  const hh = String(d.getHours()).padStart(2, "0");
  const mm = String(d.getMinutes()).padStart(2, "0");
  return `${mon} ${day} ${hh}:${mm}`;
}

function dateOnly(blockTime) {
  if (!blockTime) return null;
  const d = new Date(typeof blockTime === "number" ? blockTime * 1000 : blockTime);
  if (isNaN(d.getTime())) return null;
  return d.toLocaleDateString("en-US", { month: "short", day: "numeric" });
}

const C = {
  bg:        "var(--bg-elevated, #131722)",
  borderN:   "var(--border-normal, #2A3142)",
  borderD:   "var(--border-dim, #1E2433)",
  textP:     "var(--text-primary, #E2E8F0)",
  textS:     "var(--text-secondary, #64748B)",
  cyan:      "var(--accent-cyan, #00BCD4)",
  amber:     "var(--accent-amber, #E89820)",
  mono:      "var(--font-mono, monospace)",
};

// Small copy-on-click address chip.
function CopyAddr({ value, full = false, style }) {
  const [copied, setCopied] = useState(false);
  const copy = (e) => {
    e.stopPropagation();
    try {
      navigator.clipboard.writeText(value);
      setCopied(true);
      setTimeout(() => setCopied(false), 1000);
    } catch { /* clipboard unavailable */ }
  };
  return (
    <span
      onClick={copy}
      title={value}
      style={{
        cursor: "pointer", fontFamily: C.mono, color: copied ? C.cyan : C.textP,
        ...style,
      }}
    >
      {full ? value : abbrev(value)}{copied ? " ✓" : ""}
    </span>
  );
}

/**
 * EdgeInvestigationPanel — right-anchored panel listing the transactions
 * between two nodes of the current trace. Reads /api/trace/edges.
 */
export default function EdgeInvestigationPanel({ from, to, seed, direction, onClose, onInvestigate }) {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [page, setPage] = useState(1);
  const [sort, setSort] = useState("time_desc");
  const [expandedIdx, setExpandedIdx] = useState(null);
  const [mounted, setMounted] = useState(false);
  const abortRef = useRef(null);

  const PER_PAGE = 25;

  // Reset to page 1 whenever the pair or sort changes.
  useEffect(() => { setPage(1); setExpandedIdx(null); }, [from, to, sort]);

  // Slide-in transition on mount.
  useEffect(() => {
    const t = requestAnimationFrame(() => setMounted(true));
    return () => cancelAnimationFrame(t);
  }, []);

  // Escape closes the panel.
  useEffect(() => {
    const onKey = (e) => { if (e.key === "Escape") onClose?.(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const buildUrl = useCallback((overrides = {}) => {
    const p = new URLSearchParams({
      seed: seed || "",
      direction: direction || "forward",
      from_addr: from || "",
      to_addr: to || "",
      page: String(overrides.page ?? page),
      per_page: String(overrides.per_page ?? PER_PAGE),
      sort: overrides.sort ?? sort,
    });
    return `/api/trace/edges?${p.toString()}`;
  }, [seed, direction, from, to, page, sort]);

  useEffect(() => {
    if (abortRef.current) abortRef.current.abort();
    const ctrl = new AbortController();
    abortRef.current = ctrl;
    setLoading(true);
    setError(null);
    fetch(buildUrl(), { signal: ctrl.signal })
      .then((r) => r.json().then((j) => ({ ok: r.ok, j })))
      .then(({ ok, j }) => {
        if (!ok) throw new Error(j?.error || "request failed");
        setData(j);
        setLoading(false);
      })
      .catch((err) => {
        if (err.name === "AbortError") return;
        setError(err.message || "failed");
        setLoading(false);
      });
    return () => ctrl.abort();
  }, [buildUrl]);

  // CSV export — fetch all rows (no pagination) and trigger a Blob download.
  const exportCsv = async () => {
    try {
      const url = buildUrl({ page: 1, per_page: 10000 });
      const resp = await fetch(url);
      const j = await resp.json();
      // Derive per-row direction relative to the pair's `from` endpoint.
      const rows = (j.edges || []).map((r) => ({
        ...r,
        direction: (r.from || "").toLowerCase() === (seed || "").toLowerCase() ? "OUT" : "IN",
      }));
      const cols = ["block_time", "direction", "from", "to", "amount_eth", "amount_usd", "tx_hash", "is_internal", "etherscan_url"];
      const esc = (v) => {
        const s = v == null ? "" : String(v);
        return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
      };
      const lines = [cols.join(",")].concat(
        rows.map((r) => cols.map((c) => esc(r[c])).join(","))
      );
      const blob = new Blob([lines.join("\n")], { type: "text/csv" });
      const dl = document.createElement("a");
      dl.href = URL.createObjectURL(blob);
      dl.download = `edge_${abbrev(from)}_${abbrev(to)}.csv`.replace(/[…]/g, "");
      document.body.appendChild(dl);
      dl.click();
      document.body.removeChild(dl);
      URL.revokeObjectURL(dl.href);
    } catch { /* export best-effort */ }
  };

  const total = data?.total ?? 0;
  const pages = data?.pages ?? 0;
  const edges = data?.edges ?? [];

  const dateRange = (() => {
    const a = dateOnly(data?.first_block_time);
    const b = dateOnly(data?.last_block_time);
    if (a && b) return a === b ? a : `${a}–${b}`;
    return a || b || "—";
  })();

  // ── Styles ────────────────────────────────────────────────────────
  const panelStyle = {
    position: "fixed", right: 0, top: 0, height: "100vh",
    width: "min(420px, 92vw)", zIndex: 500,
    background: C.bg, borderLeft: `1px solid ${C.borderN}`,
    color: C.textP, fontFamily: C.mono, fontSize: "12px",
    display: "flex", flexDirection: "column",
    transform: mounted ? "translateX(0)" : "translateX(100%)",
    transition: "transform 0.22s ease",
    boxShadow: "-8px 0 28px rgba(0,0,0,0.45)",
  };
  const sectionBorder = { borderBottom: `1px solid ${C.borderD}` };
  const btn = (active) => ({
    fontFamily: C.mono, fontSize: "10px", padding: "4px 9px",
    borderRadius: "3px", cursor: "pointer",
    background: active ? "rgba(0,188,212,0.12)" : "transparent",
    border: `1px solid ${active ? C.cyan : C.borderN}`,
    color: active ? C.cyan : C.textS,
  });
  const th = { textAlign: "left", color: C.textS, fontSize: "9px",
    textTransform: "uppercase", letterSpacing: "0.04em", padding: "6px 8px",
    fontWeight: 600 };
  const td = { padding: "6px 8px", fontSize: "11px", verticalAlign: "top" };

  return (
    <div style={panelStyle} onClick={(e) => e.stopPropagation()}>
      {/* HEADER */}
      <div style={{ ...sectionBorder, padding: "12px 14px" }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
          <span style={{ fontSize: "11px", letterSpacing: "0.08em", color: C.cyan, fontWeight: 700 }}>
            EDGE INTELLIGENCE
          </span>
          <button
            onClick={onClose}
            style={{ background: "transparent", border: "none", color: C.textS,
              cursor: "pointer", fontSize: "16px", lineHeight: 1, padding: "0 2px" }}
            title="Close"
          >×</button>
        </div>
        <div style={{ marginTop: "8px", fontSize: "11px", color: C.textS }}>
          <div>from: <CopyAddr value={from} /></div>
          <div style={{ marginTop: "2px" }}>↔ to: <CopyAddr value={to} /></div>
        </div>
      </div>

      {/* SUMMARY BAR */}
      <div style={{ ...sectionBorder, padding: "10px 14px", fontSize: "11px" }}>
        {loading && !data ? (
          <span style={{ color: C.textS }}>Loading summary…</span>
        ) : (
          <div style={{ display: "flex", flexWrap: "wrap", gap: "4px 12px", color: C.textP }}>
            <span><b style={{ color: C.cyan }}>{total}</b> transactions</span>
            <span>{formatEdgeAmount(data?.total_eth || 0, "ETH")}</span>
            <span style={{ color: C.amber }} title="Valued at the ETH price on each transaction's date">{formatUsd(data?.total_usd)} <span style={{ color: C.textS, fontWeight: 400 }}>at tx time</span></span>
            <span style={{ color: C.textS }}>{dateRange}</span>
          </div>
        )}
      </div>

      {/* SORT / FILTER ROW */}
      <div style={{ ...sectionBorder, padding: "8px 14px", display: "flex", gap: "6px", flexWrap: "wrap" }}>
        <button style={btn(sort === "time_desc")} onClick={() => setSort("time_desc")}>↓ Newest</button>
        <button style={btn(sort === "time_asc")}  onClick={() => setSort("time_asc")}>↑ Oldest</button>
        <button style={btn(sort === "amount_desc")} onClick={() => setSort("amount_desc")}>↑ Amount</button>
        <button style={{ ...btn(false), marginLeft: "auto" }} onClick={exportCsv} title="Export CSV">CSV ↓</button>
      </div>

      {/* TABLE */}
      <div style={{ flex: 1, overflowY: "auto" }}>
        {error ? (
          <div style={{ padding: "20px 14px", color: C.amber, fontSize: "11px" }}>
            Failed to load transactions. The trace may have expired — run a new trace to refresh.
          </div>
        ) : loading ? (
          <div style={{ padding: "10px 14px" }}>
            {[0, 1, 2].map((i) => (
              <div key={i} style={{ display: "flex", gap: "8px", marginBottom: "10px" }}>
                {[90, 50, 50, 60].map((w, k) => (
                  <div key={k} style={{ height: "12px", width: `${w}px`, borderRadius: "2px",
                    background: "linear-gradient(90deg,#1A2030,#222a3a,#1A2030)",
                    backgroundSize: "200% 100%", animation: "edgeShimmer 1.2s infinite" }} />
                ))}
              </div>
            ))}
            <style>{`@keyframes edgeShimmer{0%{background-position:200% 0}100%{background-position:-200% 0}}`}</style>
          </div>
        ) : edges.length === 0 ? (
          <div style={{ padding: "20px 14px", color: C.textS, fontSize: "11px" }}>
            No direct transactions found between these addresses in the current trace.
          </div>
        ) : (
          <table style={{ width: "100%", borderCollapse: "collapse" }}>
            <thead>
              <tr style={{ borderBottom: `1px solid ${C.borderD}` }}>
                <th style={th}>Timestamp</th>
                <th style={{ ...th, textAlign: "right" }}>ETH</th>
                <th style={{ ...th, textAlign: "right" }}>USD</th>
                <th style={th}>Tx</th>
                <th style={th}>Direction</th>
              </tr>
            </thead>
            <tbody>
              {edges.map((e, i) => {
                const isOpen = expandedIdx === i;
                // Direction relative to the SEED: OUT = seed sent (neutral),
                // IN = seed received (green, matches incoming edges).
                const dir = (e.from || "").toLowerCase() === (seed || "").toLowerCase() ? "OUT" : "IN";
                const dirColor = dir === "IN" ? "#22C55E" : "#94A3B8";
                return (
                  <>
                    <tr
                      key={`r-${i}`}
                      onClick={() => setExpandedIdx(isOpen ? null : i)}
                      style={{ cursor: "pointer", borderBottom: `1px solid ${C.borderD}`,
                        background: isOpen ? "rgba(232,152,32,0.04)" : "transparent" }}
                      onMouseEnter={(ev) => { ev.currentTarget.style.background = "rgba(232,152,32,0.04)"; }}
                      onMouseLeave={(ev) => { ev.currentTarget.style.background = isOpen ? "rgba(232,152,32,0.04)" : "transparent"; }}
                    >
                      <td style={{ ...td, color: C.textP }}>{formatTimestamp(e.block_time)}</td>
                      <td style={{ ...td, textAlign: "right", color: C.cyan }}>{formatEdgeAmount(e.amount_eth, "")}</td>
                      <td style={{ ...td, textAlign: "right", color: C.textS }}>{formatUsd(e.amount_usd)}</td>
                      <td style={td}>
                        {e.tx_hash ? (
                          <a href={e.etherscan_url} target="_blank" rel="noreferrer"
                            onClick={(ev) => ev.stopPropagation()}
                            style={{ color: C.cyan, textDecoration: "none" }}>{abbrev(e.tx_hash)}</a>
                        ) : "—"}
                      </td>
                      <td style={td}>
                        <span style={{ color: dirColor, fontWeight: 700, fontSize: "10px" }}>{dir}</span>
                        {e.is_internal && (
                          <span style={{ color: C.amber, fontSize: "9px", marginLeft: "5px",
                            border: `1px solid ${C.amber}`, borderRadius: "2px", padding: "1px 4px" }}>· INT</span>
                        )}
                      </td>
                    </tr>
                    {isOpen && (
                      <tr key={`x-${i}`} style={{ background: "rgba(0,0,0,0.2)" }}>
                        <td colSpan={5} style={{ padding: "8px 12px", fontSize: "11px" }}>
                          <div style={{ marginBottom: "6px" }}>
                            <span style={{ color: C.textS }}>tx: </span>
                            {e.tx_hash ? <CopyAddr value={e.tx_hash} full /> : "—"}
                          </div>
                          <div style={{ marginBottom: "6px", display: "flex", alignItems: "center", gap: "8px" }}>
                            <span style={{ color: C.textS }}>from:</span>
                            <CopyAddr value={e.from} />
                            <button style={btn(false)} onClick={(ev) => { ev.stopPropagation(); onInvestigate?.(e.from); }}>Investigate</button>
                          </div>
                          <div style={{ marginBottom: "6px", display: "flex", alignItems: "center", gap: "8px" }}>
                            <span style={{ color: C.textS }}>to:</span>
                            <CopyAddr value={e.to} />
                            <button style={btn(false)} onClick={(ev) => { ev.stopPropagation(); onInvestigate?.(e.to); }}>Investigate</button>
                          </div>
                          <div style={{ marginBottom: "8px" }}><span style={{ color: C.textS }}>block: </span>{e.block || "—"}</div>
                          {/* NEW: NodeTxAnnotations — notes + tags on this
                              specific transaction, saved into a case file
                              (Phase-10 note artifact, ref_id = tx_hash). */}
                          {e.tx_hash && (
                            <div style={{ borderTop: `1px solid ${C.borderD}`, paddingTop: "8px", marginTop: "4px" }}
                              onClick={(ev) => ev.stopPropagation()}>
                              <div style={{ fontSize: "9px", color: C.textS, letterSpacing: "0.06em",
                                textTransform: "uppercase", marginBottom: "6px" }}>Annotations</div>
                              <AnnotationEditor refId={e.tx_hash} targetType="transaction" />
                            </div>
                          )}
                        </td>
                      </tr>
                    )}
                  </>
                );
              })}
            </tbody>
          </table>
        )}
      </div>

      {/* PAGINATION */}
      {pages > 1 && (
        <div style={{ borderTop: `1px solid ${C.borderD}`, padding: "8px 14px",
          display: "flex", justifyContent: "center", alignItems: "center", gap: "12px" }}>
          <button style={btn(false)} disabled={page <= 1}
            onClick={() => setPage((p) => Math.max(1, p - 1))}>←</button>
          <span style={{ color: C.textS, fontSize: "11px" }}>Page {page} of {pages}</span>
          <button style={btn(false)} disabled={page >= pages}
            onClick={() => setPage((p) => Math.min(pages, p + 1))}>→</button>
        </div>
      )}
    </div>
  );
}
