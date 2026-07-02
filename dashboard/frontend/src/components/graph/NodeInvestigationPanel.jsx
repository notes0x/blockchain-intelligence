import { useState, useEffect, useRef, useMemo, Fragment } from "react";
// NEW: ExposureEngine — direct/indirect % exposure to illicit categories,
// computed over the currently loaded trace graph (pure module, no DOM/D3).
import { computeNodeExposure, formatExposurePct, formatExposureAmount } from "./exposureEngine.js";

/**
 * NodeInvestigationPanel
 *
 * Lightweight node intelligence panel opened from the graph context menu.
 * Identity + risk come from GET /api/node/intelligence/<address>; graph
 * activity (inflow/outflow/degree/first-last-seen) is computed client-side
 * from the edges prop, so the panel still renders for addresses not in the DB.
 *
 * Props:
 *   address       string  — node address to inspect
 *   edges         array   — full edges array from graph (for client-side metrics)
 *   seedAddress   string  — current trace seed
 *   onClose       fn      — dismiss panel
 *   onInvestigate fn      — launch full investigation with address
 *   onTrace       fn(addr, dir) — trace forward/backward from this node
 */

// ── Theme (mirrors EdgeInvestigationPanel) ──────────────────────────
const C = {
  bg:      "var(--bg-elevated, #131722)",
  borderN: "var(--border-normal, #2A3142)",
  borderD: "var(--border-dim, #1E2433)",
  textP:   "var(--text-primary, #E2E8F0)",
  textS:   "var(--text-secondary, #64748B)",
  cyan:    "var(--accent-cyan, #00BCD4)",
  mono:    "var(--font-mono, monospace)",
};

const CATEGORY_COLORS = {
  cex:            { bg: "#1a3a6b", text: "#60A5FA", label: "CEX" },
  defi:           { bg: "#2d1b5e", text: "#A78BFA", label: "DeFi" },
  mixer:          { bg: "#5e1a1a", text: "#EF4444", label: "MIXER" },
  high_risk:      { bg: "#5e1a1a", text: "#EF4444", label: "HIGH RISK" },
  bridge:         { bg: "#3a2e10", text: "#F97316", label: "BRIDGE" },
  sanctioned:     { bg: "#5e1a1a", text: "#F59E0B", label: "SANCTIONED" },
  hot_wallet:     { bg: "#1a3a6b", text: "#60A5FA", label: "HOT WALLET" },
  deposit_wallet: { bg: "#1a3a6b", text: "#60A5FA", label: "DEPOSIT" },
  cold_storage:   { bg: "#1a3a6b", text: "#93C5FD", label: "COLD STORAGE" },
  whale:          { bg: "#2d1b5e", text: "#FBBF24", label: "WHALE" },
  contract:       { bg: "#1a2d3a", text: "#94A3B8", label: "CONTRACT" },
  scam:           { bg: "#5e1a1a", text: "#EF4444", label: "SCAM" },
  institution:    { bg: "#1a3a6b", text: "#93C5FD", label: "INSTITUTION" },
  unknown:        { bg: "#1a2d3a", text: "#64748B", label: "UNKNOWN" },
};

const FLAG_LABELS = {
  sanctioned_entity:  { label: "SANCTIONED",   color: "#F59E0B" },
  scam_address:       { label: "SCAM",         color: "#EF4444" },
  mixer_interaction:  { label: "MIXER",        color: "#EF4444" },
  high_risk_entity:   { label: "HIGH RISK",    color: "#EF4444" },
  bridge_contract:    { label: "BRIDGE",       color: "#F97316" },
  cex_deposit_wallet: { label: "CEX DEPOSIT",  color: "#60A5FA" },
  high_risk_signals:  { label: "RISK SIGNALS", color: "#FBBF24" },
};

// ── Format helpers ──────────────────────────────────────────────────
function fmtEth(v) {
  if (!v && v !== 0) return "—";
  return v >= 1000 ? `${(v / 1000).toFixed(2)}K ETH`
       : v >= 1    ? `${v.toFixed(2)} ETH`
       :             `${v.toFixed(4)} ETH`;
}

// NEW: Feature3(USD trace) — $ formatting alongside fmtEth
function fmtUsd(v) {
  if (!v && v !== 0) return "—";
  return v >= 1_000_000 ? `$${(v / 1_000_000).toFixed(2)}M`
       : v >= 1_000     ? `$${(v / 1_000).toFixed(2)}K`
       :                  `$${v.toFixed(2)}`;
}

function fmtDate(iso) {
  if (!iso) return null;
  const d = new Date(iso);
  return isNaN(d) ? null
    : d.toLocaleString("en-US", { month: "short", day: "numeric",
                                  hour: "2-digit", minute: "2-digit", hour12: false });
}

function abbrev(addr) {
  if (!addr) return "—";
  return addr.length > 12 ? `${addr.slice(0, 6)}…${addr.slice(-4)}` : addr;
}

// ── Reusable building blocks ────────────────────────────────────────
const Section = ({ title, children }) => (
  <div style={{ padding: "12px 16px", borderBottom: "1px solid var(--border-dim, #1E2433)" }}>
    <div style={{ fontSize: 9, fontFamily: "var(--font-mono)", letterSpacing: "0.1em",
                  color: "var(--text-secondary)", marginBottom: 8, textTransform: "uppercase" }}>
      {title}
    </div>
    {children}
  </div>
);

const Row = ({ label, value }) => (
  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center",
                fontSize: 11, fontFamily: "var(--font-mono)", marginBottom: 4 }}>
    <span style={{ color: "var(--text-secondary)" }}>{label}</span>
    <span style={{ color: "var(--text-primary, #E2E8F0)" }}>{value ?? "—"}</span>
  </div>
);

// Copy-on-click abbreviated address chip (3-tier clipboard fallback).
function CopyAddr({ value }) {
  const [copied, setCopied] = useState(false);
  const copy = async (e) => {
    e.stopPropagation();
    const text = value || "";
    let ok = false;
    try { await navigator.clipboard.writeText(text); ok = true; } catch { /* fall through */ }
    if (!ok) {
      try {
        const el = document.createElement("textarea");
        el.value = text; el.style.position = "fixed"; el.style.opacity = "0";
        document.body.appendChild(el); el.select();
        document.execCommand("copy"); document.body.removeChild(el); ok = true;
      } catch { /* fall through */ }
    }
    if (!ok) { window.prompt("Copy address:", text); }
    if (ok) { setCopied(true); setTimeout(() => setCopied(false), 1000); }
  };
  return (
    <span onClick={copy} title={value}
      style={{ cursor: "pointer", fontFamily: C.mono, fontSize: 12,
               color: copied ? C.cyan : C.textP }}>
      {abbrev(value)} <span style={{ fontSize: 11 }}>{copied ? "✓" : "📋"}</span>
    </span>
  );
}

// NEW: ExposureEngine — row labels for the exposure grid (aggregate first).
const EXPOSURE_ROWS = [
  { key: "aggregate", label: "Any illicit" },
  { key: "sanctioned", label: "Sanctioned" },
  { key: "mixer", label: "Mixer" },
  { key: "high_risk", label: "High risk" },
];

// One "pct (amount)" cell — amber when non-zero, muted "0%" otherwise. Never
// renders NaN/$NaN: formatExposurePct/formatExposureAmount always fall back
// to "0%" / "—" for non-finite or zero input.
function ExposureCell({ block }) {
  const pct = block?.pct ?? 0;
  const amount = block?.amount ?? 0;
  return (
    <span style={{ color: pct > 0 ? "#F59E0B" : "var(--text-secondary)" }}>
      {formatExposurePct(pct)}
      {pct > 0 && <span style={{ color: "var(--text-secondary)" }}> ({amount})</span>}
    </span>
  );
}

function ExposureDirectionTable({ label, data, valueMode }) {
  return (
    <div style={{ marginBottom: 10 }}>
      <div style={{ fontSize: 9, color: "var(--text-secondary)", fontWeight: 700,
                    letterSpacing: "0.08em", marginBottom: 5, textTransform: "uppercase" }}>
        {label}
      </div>
      <div style={{ display: "grid", gridTemplateColumns: "1.1fr 1fr 1fr",
                    columnGap: 8, rowGap: 4, fontSize: 11 }}>
        <span />
        <span style={{ color: "var(--text-secondary)", fontSize: 9, letterSpacing: "0.04em" }}>DIRECT</span>
        <span style={{ color: "var(--text-secondary)", fontSize: 9, letterSpacing: "0.04em" }}>INDIRECT</span>
        {EXPOSURE_ROWS.map(({ key, label: rowLabel }) => (
          <Fragment key={key}>
            <span style={{ color: "var(--text-secondary)" }}>{rowLabel}</span>
            <ExposureCell block={{ ...data.direct[key], amount: formatExposureAmount(data.direct[key].amount, valueMode) }} />
            <ExposureCell block={{ ...data.indirect[key], amount: formatExposureAmount(data.indirect[key].amount, valueMode) }} />
          </Fragment>
        ))}
      </div>
    </div>
  );
}

export default function NodeInvestigationPanel({
  address, edges = [], nodes = [], seedAddress, onClose, onInvestigate, onTrace,
}) {
  const [data, setData]       = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError]     = useState(null);
  const [mounted, setMounted] = useState(false);
  const abortRef = useRef(null);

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

  // Fetch intelligence on mount and whenever the address changes.
  useEffect(() => {
    if (abortRef.current) abortRef.current.abort();
    const ctrl = new AbortController();
    abortRef.current = ctrl;
    setLoading(true);
    setError(null);
    fetch(`/api/node/intelligence/${address}`, { signal: ctrl.signal })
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
  }, [address]);

  // ── Client-side graph metrics (computed inline, no API) ───────────
  const addr = (address || "").toLowerCase();
  const inEdges  = edges.filter((e) => (e.to   || "").toLowerCase() === addr);
  const outEdges = edges.filter((e) => (e.from || "").toLowerCase() === addr);

  const inflow   = inEdges.reduce((s, e)  => s + (parseFloat(e.weight) || 0), 0);
  const outflow  = outEdges.reduce((s, e) => s + (parseFloat(e.weight) || 0), 0);
  const balance  = inflow - outflow;
  const txCount  = inEdges.length + outEdges.length;

  // NEW: Feature3(USD trace) — USD totals, only "available" when every edge
  // in that direction carries a usd_value (otherwise fall back to ETH-only)
  const usdValueOf = (e) =>
    e.usd_value !== undefined && e.usd_value !== null && e.usd_value !== ""
      ? parseFloat(e.usd_value) : null;
  const inUsdAvailable  = inEdges.length > 0  && inEdges.every((e)  => usdValueOf(e) != null);
  const outUsdAvailable = outEdges.length > 0 && outEdges.every((e) => usdValueOf(e) != null);
  const inflowUsd  = inUsdAvailable  ? inEdges.reduce((s, e)  => s + usdValueOf(e), 0)  : null;
  const outflowUsd = outUsdAvailable ? outEdges.reduce((s, e) => s + usdValueOf(e), 0) : null;
  const inDegree  = new Set(inEdges.map((e)  => e.from)).size;
  const outDegree = new Set(outEdges.map((e) => e.to)).size;

  const allTimes = [...inEdges, ...outEdges]
    .map((e) => e.block_time).filter(Boolean).sort();
  const firstSeen = allTimes[0] || null;
  const lastSeen  = allTimes[allTimes.length - 1] || null;

  // NEW: ExposureEngine — direct/indirect % exposure to illicit categories,
  // computed over the currently loaded trace graph. Recomputed only when the
  // inspected address or the graph's edges/nodes actually change.
  const exposure = useMemo(
    () => computeNodeExposure(edges, nodes, address),
    [edges, nodes, address]
  );

  // ── Derived display values (fall back to client metrics when no DB) ─
  const category   = data?.category || "unknown";
  const catMeta    = CATEGORY_COLORS[category] || CATEGORY_COLORS.unknown;
  const riskScore  = data?.risk_score ?? 0;
  const riskFlags  = data?.risk_flags || [];
  const signals    = data?.signals || [];
  const isSanctioned = !!data?.is_sanctioned;

  const barColor = riskScore >= 85 ? "#EF4444"
                 : riskScore >= 65 ? "#F97316"
                 : riskScore >= 35 ? "#FBBF24"
                 :                   "#22C55E";

  // ── Styles ────────────────────────────────────────────────────────
  const panelStyle = {
    position: "fixed", right: 0, top: 0, height: "100vh",
    width: "min(400px, 92vw)", zIndex: 500,
    background: C.bg, borderLeft: `1px solid ${C.borderN}`,
    color: C.textP, fontFamily: C.mono, fontSize: "12px",
    display: "flex", flexDirection: "column", overflowY: "auto",
    transform: mounted ? "translateX(0)" : "translateX(100%)",
    transition: "transform 0.22s ease",
    boxShadow: "-8px 0 28px rgba(0,0,0,0.45)",
  };

  const actionBtn = {
    width: "100%", textAlign: "left", fontFamily: C.mono, fontSize: 11,
    padding: "8px 12px", marginBottom: 6, borderRadius: 3, cursor: "pointer",
    background: "transparent", border: `1px solid ${C.borderN}`, color: C.textP,
  };

  const skeleton = (w) => (
    <div style={{ height: 12, width: w, borderRadius: 2, marginBottom: 8,
      background: "linear-gradient(90deg,#1A2030,#222a3a,#1A2030)",
      backgroundSize: "200% 100%", animation: "nodeShimmer 1.2s infinite" }} />
  );

  return (
    <div style={panelStyle} onClick={(e) => e.stopPropagation()}>
      <style>{`@keyframes nodeShimmer{0%{background-position:200% 0}100%{background-position:-200% 0}}`}</style>

      {/* HEADER */}
      <div style={{ padding: "12px 16px", borderBottom: `1px solid ${C.borderD}` }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
          <span style={{ fontSize: 11, letterSpacing: "0.08em", color: C.cyan, fontWeight: 700 }}>
            NODE INTELLIGENCE
          </span>
          <button onClick={onClose} title="Close"
            style={{ background: "transparent", border: "none", color: C.textS,
              cursor: "pointer", fontSize: 16, lineHeight: 1, padding: "0 2px" }}>×</button>
        </div>
        <div style={{ marginTop: 8 }}>
          <CopyAddr value={address} />
        </div>
      </div>

      {/* IDENTITY */}
      <Section title="Identity">
        {error ? (
          <div style={{ color: "#F59E0B", fontSize: 11 }}>Failed to load intelligence data.</div>
        ) : loading ? (
          <>{skeleton("70%")}{skeleton("50%")}{skeleton("60%")}</>
        ) : (
          <>
            <Row label="Label" value={data?.label || "Unknown"} />
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center",
                          fontSize: 11, marginBottom: 4 }}>
              <span style={{ color: C.textS }}>Category</span>
              <span style={{ background: catMeta.bg, color: catMeta.text, fontWeight: 700,
                fontSize: 9, letterSpacing: "0.06em", padding: "2px 7px", borderRadius: 3 }}>
                {catMeta.label}
              </span>
            </div>
            <Row label="Chain"  value={data?.chain || "ethereum"} />
            <Row label="Source" value={data?.best_label_source || "—"} />
          </>
        )}
      </Section>

      {/* RISK */}
      <Section title="Risk">
        <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 8 }}>
          <div style={{ background: "var(--border-dim)", borderRadius: 3, height: 6, flex: 1 }}>
            <div style={{ width: `${riskScore}%`, height: "100%", background: barColor,
              borderRadius: 3, transition: "width 0.4s ease" }} />
          </div>
          <span style={{ fontSize: 12, fontWeight: 700, color: barColor, minWidth: 24, textAlign: "right" }}>
            {riskScore}
          </span>
        </div>
        {isSanctioned && (
          <div style={{ display: "inline-block", background: "#5e1a1a", color: "#F59E0B",
            fontSize: 9, fontWeight: 700, letterSpacing: "0.06em", padding: "3px 8px",
            borderRadius: 3, marginBottom: 6 }}>🔴 SANCTIONED</div>
        )}
        <div style={{ display: "flex", flexWrap: "wrap", gap: 5 }}>
          {riskFlags.length === 0 ? (
            <span style={{ color: C.textS, fontSize: 11 }}>No risk flags.</span>
          ) : riskFlags.map((f) => {
            const meta = FLAG_LABELS[f] || { label: f.toUpperCase(), color: C.textS };
            return (
              <span key={f} style={{ fontSize: 9, fontWeight: 700, letterSpacing: "0.04em",
                padding: "2px 7px", borderRadius: 3, color: meta.color,
                border: `1px solid ${meta.color}`, background: "transparent" }}>
                {meta.label}
              </span>
            );
          })}
        </div>
      </Section>

      {/* NEW: ExposureEngine — direct/indirect % exposure to illicit
          categories, computed client-side over the currently loaded trace
          graph. Scope is intentionally named "within this trace" — this is
          not a global/whole-chain exposure figure. */}
      <Section title="Exposure (within this trace)">
        <ExposureDirectionTable label="Outbound" data={exposure.outbound} valueMode={exposure.valueMode} />
        <ExposureDirectionTable label="Inbound" data={exposure.inbound} valueMode={exposure.valueMode} />
      </Section>

      {/* GRAPH ACTIVITY (client-side) */}
      <Section title="Graph Activity">
        <Row label="Inflow"
             value={inflowUsd != null ? `${fmtUsd(inflowUsd)} (${fmtEth(inflow)})` : fmtEth(inflow)} />
        <Row label="Outflow"
             value={outflowUsd != null ? `${fmtUsd(outflowUsd)} (${fmtEth(outflow)})` : fmtEth(outflow)} />
        <Row label="Balance"  value={`${balance >= 0 ? "+" : ""}${fmtEth(Math.abs(balance)).replace("ETH", "").trim()} ETH`} />
        <Row label="Tx count" value={txCount} />
        <Row label="In-degree"  value={`${inDegree} senders`} />
        <Row label="Out-degree" value={`${outDegree} receivers`} />
        <Row label="First seen" value={fmtDate(firstSeen) || "—"} />
        <Row label="Last seen"  value={fmtDate(lastSeen) || "—"} />
      </Section>

      {/* SIGNALS (from DB) */}
      <Section title="Signals">
        {loading ? (
          skeleton("80%")
        ) : signals.length === 0 ? (
          <span style={{ color: C.textS, fontSize: 11 }}>No signals detected for this address.</span>
        ) : (
          signals.map((s) => {
            const scoreColor = s.score >= 80 ? "#EF4444" : s.score >= 60 ? "#FBBF24" : C.textS;
            const amt = s.amount != null ? `${s.amount} ETH` : "—";
            return (
              <div key={s.id} style={{ border: `1px solid ${C.borderD}`, borderRadius: 4,
                padding: "8px 10px", marginBottom: 8 }}>
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                  <span style={{ color: C.textP, fontSize: 11, fontWeight: 600 }}>{s.pattern_type}</span>
                  <span style={{ color: scoreColor, fontSize: 11, fontWeight: 700 }}>{s.score}</span>
                </div>
                <div style={{ color: C.textS, fontSize: 10, marginTop: 3 }}>
                  {fmtDate(s.block_time) || "—"} · {amt} · {(s.severity || "").toUpperCase()}
                </div>
                {s.tx_hash && (
                  <div style={{ color: C.textS, fontSize: 10, marginTop: 2 }}>{abbrev(s.tx_hash)}</div>
                )}
              </div>
            );
          })
        )}
      </Section>

      {/* ACTIONS */}
      <Section title="Actions">
        <button style={actionBtn}
          onClick={() => { onInvestigate?.(address); onClose(); }}
          onMouseEnter={(e) => { e.currentTarget.style.borderColor = C.cyan; }}
          onMouseLeave={(e) => { e.currentTarget.style.borderColor = C.borderN; }}>
          🔍 Investigate
        </button>
        <button style={actionBtn}
          onClick={() => { onTrace?.(address, "forward"); onClose(); }}
          onMouseEnter={(e) => { e.currentTarget.style.borderColor = C.cyan; }}
          onMouseLeave={(e) => { e.currentTarget.style.borderColor = C.borderN; }}>
          → Trace forward
        </button>
        <button style={actionBtn}
          onClick={() => { onTrace?.(address, "backward"); onClose(); }}
          onMouseEnter={(e) => { e.currentTarget.style.borderColor = C.cyan; }}
          onMouseLeave={(e) => { e.currentTarget.style.borderColor = C.borderN; }}>
          ← Trace backward
        </button>
      </Section>
    </div>
  );
}
