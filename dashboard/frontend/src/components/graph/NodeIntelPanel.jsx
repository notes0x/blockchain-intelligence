import { useState, useEffect, Fragment } from "react";
import { formatExposurePct, formatExposureAmount } from "./exposureEngine.js";
// NEW: NodeTxAnnotations — notes + tags on this address, persisted as a
// Phase-10 note case artifact (ref_id = address). Purely additive: a new
// Section below, nothing existing changes.
import AnnotationEditor from "./AnnotationEditor.jsx";
// NEW: ConnectedCases — "this address also appears in case #12." Fetches
// its own data (GET /api/address/<address>/cases) independent of the intel
// source, so it works in both the trace/drawer and Investigate/inline
// contexts. Hides itself entirely when empty.
import ConnectedCasesSection from "./ConnectedCasesSection.jsx";

/**
 * NodeIntelPanel — the shared, presentational node-intelligence panel.
 *
 * NEW: InvestigateIntelPanel — this used to be NodeInvestigationPanel's own
 * render tree, driving itself off `/api/node/intelligence` + client-computed
 * graph metrics. It's now pure presentation: everything it renders comes
 * from the single `intel` prop, already shaped by nodeIntelNormalize.js's
 * normalizeTraceIntel() (trace/graph context, via NodeInvestigationPanel.jsx)
 * or normalizeSummaryIntel() (Investigate context, via
 * InvestigateIntelPanel.jsx — fed from the Phase-6 investigation_summary.json).
 * Fields that don't apply to a context (exposure %, degree, tx count, DB
 * signals) are null/[] in `intel` and render as "—" / a short unavailable
 * note, same component either way.
 *
 * Props:
 *   variant  "drawer" | "inline" — "drawer" is the original fixed, slide-in,
 *            Escape-to-close right panel (trace context, unchanged
 *            behavior); "inline" renders as a normal in-flow block with no
 *            close button (Investigate context).
 *   intel    normalized shape (see nodeIntelNormalize.js header) | null
 *   loading  bool — identity/risk section shows skeletons
 *   error    string | null — identity section shows a failure notice
 *   address  string — header display + copy chip
 *   actions  [{ key, label, onClick }] — rendered in the Actions section
 *   onClose  fn — only used when variant === "drawer"
 */

// ── Theme (unchanged from the original NodeInvestigationPanel) ─────────────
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

const PRIORITY_COLORS = {
  CRITICAL: "#EF4444", HIGH: "#EF4444", ELEVATED: "#F97316", REVIEW: "#FBBF24", LOW: "#22C55E",
};

// ── Format helpers ──────────────────────────────────────────────────
function fmtEth(v) {
  if (!v && v !== 0) return "—";
  return v >= 1000 ? `${(v / 1000).toFixed(2)}K ETH`
       : v >= 1    ? `${v.toFixed(2)} ETH`
       :             `${v.toFixed(4)} ETH`;
}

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

const EXPOSURE_ROWS = [
  { key: "aggregate", label: "Any illicit" },
  { key: "sanctioned", label: "Sanctioned" },
  { key: "mixer", label: "Mixer" },
  { key: "high_risk", label: "High risk" },
];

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

const skeleton = (w) => (
  <div style={{ height: 12, width: w, borderRadius: 2, marginBottom: 8,
    background: "linear-gradient(90deg,#1A2030,#222a3a,#1A2030)",
    backgroundSize: "200% 100%", animation: "nodeShimmer 1.2s infinite" }} />
);

export default function NodeIntelPanel({
  variant = "drawer", intel, loading = false, error = null, address, actions = [], onClose,
}) {
  const [mounted, setMounted] = useState(variant !== "drawer");

  // Slide-in transition on mount (drawer only).
  useEffect(() => {
    if (variant !== "drawer") return;
    const t = requestAnimationFrame(() => setMounted(true));
    return () => cancelAnimationFrame(t);
  }, [variant]);

  // Escape closes the panel (drawer only).
  useEffect(() => {
    if (variant !== "drawer") return;
    const onKey = (e) => { if (e.key === "Escape") onClose?.(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [variant, onClose]);

  const wrapperStyle = variant === "drawer"
    ? {
        position: "fixed", right: 0, top: 0, height: "100vh",
        width: "min(400px, 92vw)", zIndex: 500,
        background: C.bg, borderLeft: `1px solid ${C.borderN}`,
        color: C.textP, fontFamily: C.mono, fontSize: "12px",
        display: "flex", flexDirection: "column", overflowY: "auto",
        transform: mounted ? "translateX(0)" : "translateX(100%)",
        transition: "transform 0.22s ease",
        boxShadow: "-8px 0 28px rgba(0,0,0,0.45)",
      }
    : {
        background: C.bg, border: `1px solid ${C.borderN}`, borderRadius: "4px",
        color: C.textP, fontFamily: C.mono, fontSize: "12px",
        display: "flex", flexDirection: "column", overflow: "hidden",
      };

  const actionBtn = {
    width: "100%", textAlign: "left", fontFamily: C.mono, fontSize: 11,
    padding: "8px 12px", marginBottom: 6, borderRadius: 3, cursor: "pointer",
    background: "transparent", border: `1px solid ${C.borderN}`, color: C.textP,
  };

  const category   = intel?.identity?.category || "unknown";
  const catMeta    = CATEGORY_COLORS[category] || CATEGORY_COLORS.unknown;
  const riskScore  = intel?.risk?.score;
  const priorityLabel = intel?.risk?.priorityLabel;
  const riskFlags  = intel?.risk?.flags || [];
  // NEW: SurfaceConfidence — 0-1 DB confidence, shown as a percentage. null
  // (unknown address, DB unavailable, or the Investigate/summary context,
  // which has no DB confidence at all) renders as "—", never NaN%.
  const confidenceRaw = intel?.risk?.confidence;
  const confidencePct = (typeof confidenceRaw === "number" && Number.isFinite(confidenceRaw))
    ? Math.round(confidenceRaw * 100) : null;
  const confidenceSource = intel?.risk?.confidenceSource;
  const isSanctioned = !!intel?.risk?.isSanctioned;
  const exposure   = intel?.exposure;
  const activity   = intel?.activity || {};
  const volume     = intel?.volume || {};
  const counterparties = intel?.counterparties;
  const signals    = intel?.signals || [];
  const signalsAvailable = intel?.signalsAvailable !== false;
  const activityTitle = exposure ? "Graph Activity" : "Activity";

  const barColor = (riskScore ?? 0) >= 85 ? "#EF4444"
                 : (riskScore ?? 0) >= 65 ? "#F97316"
                 : (riskScore ?? 0) >= 35 ? "#FBBF24"
                 :                          "#22C55E";

  return (
    <div style={wrapperStyle} onClick={(e) => e.stopPropagation()}>
      <style>{`@keyframes nodeShimmer{0%{background-position:200% 0}100%{background-position:-200% 0}}`}</style>

      {/* HEADER */}
      <div style={{ padding: "12px 16px", borderBottom: `1px solid ${C.borderD}` }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
          <span style={{ fontSize: 11, letterSpacing: "0.08em", color: C.cyan, fontWeight: 700 }}>
            NODE INTELLIGENCE
          </span>
          {variant === "drawer" && (
            <button onClick={onClose} title="Close"
              style={{ background: "transparent", border: "none", color: C.textS,
                cursor: "pointer", fontSize: 16, lineHeight: 1, padding: "0 2px" }}>×</button>
          )}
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
            <Row label="Label" value={intel?.identity?.label || "Unknown"} />
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center",
                          fontSize: 11, marginBottom: 4 }}>
              <span style={{ color: C.textS }}>Category</span>
              <span style={{ background: catMeta.bg, color: catMeta.text, fontWeight: 700,
                fontSize: 9, letterSpacing: "0.06em", padding: "2px 7px", borderRadius: 3 }}>
                {catMeta.label}
              </span>
            </div>
            <Row label="Chain"  value={intel?.identity?.chain || "ethereum"} />
            <Row label="Source" value={intel?.identity?.source || "—"} />
            {/* NEW: EntityAliases — other active labels for this address
                (excludes the primary "Label" above, already de-duped
                server-side). Hidden entirely when empty rather than "—",
                matching how Top Counterparties degrades elsewhere in this
                file. */}
            {intel?.identity?.aliases?.length > 0 && (
              <div style={{ marginTop: 6 }}>
                <div style={{ color: C.textS, fontSize: 11, marginBottom: 4 }}>Also known as</div>
                <div style={{ display: "flex", flexWrap: "wrap", gap: 5 }}>
                  {intel.identity.aliases.map((a, i) => (
                    <span key={`${a.label}-${i}`} title={a.source ? `via ${a.source}` : undefined}
                      style={{ fontSize: 10, color: C.textP, background: "var(--bg-elevated)",
                        border: `1px solid ${C.borderD}`, borderRadius: 3, padding: "2px 7px" }}>
                      {a.label}
                      {a.source && <span style={{ color: C.textS }}> · {a.source}</span>}
                    </span>
                  ))}
                </div>
              </div>
            )}
          </>
        )}
      </Section>

      {/* RISK */}
      <Section title="Risk">
        {riskScore != null ? (
          <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 8 }}>
            <div style={{ background: "var(--border-dim)", borderRadius: 3, height: 6, flex: 1 }}>
              <div style={{ width: `${riskScore}%`, height: "100%", background: barColor,
                borderRadius: 3, transition: "width 0.4s ease" }} />
            </div>
            <span style={{ fontSize: 12, fontWeight: 700, color: barColor, minWidth: 24, textAlign: "right" }}>
              {riskScore}
            </span>
          </div>
        ) : priorityLabel ? (
          // NEW: InvestigateIntelPanel — the summary schema has no numeric
          // 0-100 score, only rule-based risk_flags; show the same
          // CRITICAL/HIGH/ELEVATED/REVIEW/LOW chip the ScoreCard uses.
          <div style={{ marginBottom: 8 }}>
            <span style={{ background: `${PRIORITY_COLORS[priorityLabel]}22`, color: PRIORITY_COLORS[priorityLabel],
              fontWeight: 700, fontSize: 11, letterSpacing: "0.06em", padding: "3px 9px", borderRadius: 3,
              border: `1px solid ${PRIORITY_COLORS[priorityLabel]}55` }}>
              {priorityLabel}
            </span>
          </div>
        ) : (
          <Row label="Score" value="—" />
        )}
        {/* NEW: SurfaceConfidence — same bar+figure treatment as the risk
            score above, distinct color so it doesn't read as a danger
            signal. "(source)" only shown when there's an actual value to
            attribute — a trivial addition, not a separate row. */}
        <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 2 }}>
          <span style={{ fontSize: 9, color: C.textS, letterSpacing: "0.06em",
                        textTransform: "uppercase", minWidth: 62, flexShrink: 0 }}>
            Confidence
          </span>
          {confidencePct != null ? (
            <>
              <div style={{ background: "var(--border-dim)", borderRadius: 3, height: 6, flex: 1 }}>
                <div style={{ width: `${confidencePct}%`, height: "100%", background: C.cyan,
                  borderRadius: 3, transition: "width 0.4s ease" }} />
              </div>
              <span style={{ fontSize: 12, fontWeight: 700, color: C.cyan, minWidth: 32, textAlign: "right" }}>
                {confidencePct}%
              </span>
            </>
          ) : (
            <span style={{ fontSize: 11, color: C.textS, marginLeft: "auto" }}>—</span>
          )}
        </div>
        {confidencePct != null && confidenceSource && (
          <div style={{ fontSize: 9, color: C.textS, marginBottom: 6 }}>
            from {confidenceSource}-level record
          </div>
        )}
        {isSanctioned && (
          <div style={{ display: "inline-block", background: "#5e1a1a", color: "#F59E0B",
            fontSize: 9, fontWeight: 700, letterSpacing: "0.06em", padding: "3px 8px",
            borderRadius: 3, marginBottom: 6 }}>🔴 SANCTIONED</div>
        )}
        <div style={{ display: "flex", flexWrap: "wrap", gap: 5 }}>
          {riskFlags.length === 0 ? (
            <span style={{ color: C.textS, fontSize: 11 }}>No risk flags.</span>
          ) : riskFlags.map((f) => (
            <span key={f.key} style={{ fontSize: 9, fontWeight: 700, letterSpacing: "0.04em",
              padding: "2px 7px", borderRadius: 3, color: f.color,
              border: `1px solid ${f.color}`, background: "transparent" }}>
              {f.label}
            </span>
          ))}
        </div>
      </Section>

      {/* EXPOSURE — computed client-side over a loaded trace graph; when
          there isn't one (Investigate context), degrade to a short note
          rather than an empty/broken grid. */}
      <Section title="Exposure (within this trace)">
        {exposure ? (
          <>
            <ExposureDirectionTable label="Outbound" data={exposure.outbound} valueMode={exposure.valueMode} />
            <ExposureDirectionTable label="Inbound" data={exposure.inbound} valueMode={exposure.valueMode} />
          </>
        ) : (
          <span style={{ color: C.textS, fontSize: 11 }}>
            — Not available here; open this address in a trace to compute exposure.
          </span>
        )}
      </Section>

      {/* ACTIVITY */}
      <Section title={activityTitle}>
        <Row label="Inflow"
             value={volume.inflowUsd != null ? `${fmtUsd(volume.inflowUsd)} (${fmtEth(volume.inflowEth)})` : fmtEth(volume.inflowEth)} />
        <Row label="Outflow"
             value={volume.outflowUsd != null ? `${fmtUsd(volume.outflowUsd)} (${fmtEth(volume.outflowEth)})` : fmtEth(volume.outflowEth)} />
        <Row label="Balance"
             value={volume.balanceEth != null
               ? `${volume.balanceEth >= 0 ? "+" : ""}${fmtEth(Math.abs(volume.balanceEth)).replace("ETH", "").trim()} ETH`
               : "—"} />
        <Row label="Tx count" value={activity.txCount} />
        <Row label="In-degree"  value={activity.inDegree != null ? `${activity.inDegree} senders` : "—"} />
        <Row label="Out-degree" value={activity.outDegree != null ? `${activity.outDegree} receivers` : "—"} />
        <Row label="First seen" value={fmtDate(activity.firstSeen) || "—"} />
        <Row label="Last seen"  value={fmtDate(activity.lastSeen) || "—"} />
      </Section>

      {/* COUNTERPARTIES — NEW: InvestigateIntelPanel. Summary-only today
          (trace context doesn't compute this client-side); omitted rather
          than shown-empty when unavailable, since it's an added capability
          rather than a graph-only field being degraded. */}
      {counterparties && (counterparties.funders.length > 0 || counterparties.recipients.length > 0) && (
        <Section title="Top Counterparties">
          {counterparties.funders.length > 0 && (
            <div style={{ marginBottom: 8 }}>
              <div style={{ fontSize: 9, color: C.textS, letterSpacing: "0.06em", marginBottom: 4, textTransform: "uppercase" }}>Funders</div>
              {counterparties.funders.map((f, i) => (
                <div key={i} style={{ display: "flex", justifyContent: "space-between", fontSize: 11, marginBottom: 3 }}>
                  <span style={{ color: C.textP }}>{f.label || abbrev(f.address)}</span>
                  <span style={{ color: "#60A5FA" }}>{fmtEth(f.eth)} ({f.txs} txs)</span>
                </div>
              ))}
            </div>
          )}
          {counterparties.recipients.length > 0 && (
            <div>
              <div style={{ fontSize: 9, color: C.textS, letterSpacing: "0.06em", marginBottom: 4, textTransform: "uppercase" }}>Recipients</div>
              {counterparties.recipients.map((r, i) => (
                <div key={i} style={{ display: "flex", justifyContent: "space-between", fontSize: 11, marginBottom: 3 }}>
                  <span style={{ color: C.textP }}>{r.label || abbrev(r.address)}</span>
                  <span style={{ color: "#F97316" }}>{fmtEth(r.eth)} ({r.txs} txs)</span>
                </div>
              ))}
            </div>
          )}
        </Section>
      )}

      {/* SIGNALS (DB-backed, trace context only) */}
      <Section title="Signals">
        {!signalsAvailable ? (
          <span style={{ color: C.textS, fontSize: 11 }}>
            — Only available when investigated from a loaded trace.
          </span>
        ) : loading ? (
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

      {/* NEW: ConnectedCases — "this address also appears in case #12."
          Self-contained: renders nothing when there are no connected cases. */}
      <ConnectedCasesSection address={address} />

      {/* NEW: NodeTxAnnotations — notes + tags on this address, saved into a
          case file (Phase-10 note artifact, ref_id = address). */}
      <Section title="Annotations">
        <AnnotationEditor refId={address} targetType="node" />
      </Section>

      {/* ACTIONS */}
      {actions.length > 0 && (
        <Section title="Actions">
          {actions.map((a) => (
            <button key={a.key} style={actionBtn} onClick={a.onClick}
              onMouseEnter={(e) => { e.currentTarget.style.borderColor = C.cyan; }}
              onMouseLeave={(e) => { e.currentTarget.style.borderColor = C.borderN; }}>
              {a.label}
            </button>
          ))}
        </Section>
      )}
    </div>
  );
}
