/**
 * nodeIntelNormalize.js
 * Maps two very different data sources — /api/node/intelligence + a loaded
 * trace graph's edges/nodes (trace context), or a Phase-6 investigation_
 * summary.json (Investigate context) — into ONE shared shape that
 * NodeIntelPanel.jsx renders. Pure functions — no D3/DOM/React deps, no L2
 * DB dependency (works under L2_AVAILABLE=false: a missing/failed
 * /api/node/intelligence response just yields identity/risk defaults, same
 * as today), unit-testable exactly like entityClustering.js / exposureEngine.js
 * / pathHighlight.js.
 *
 * SHARED SHAPE (both normalizers return exactly this):
 *   {
 *     address, identity: { label, category, chain, source,
 *                           aliases: [{label, source}] },
 *     risk: { score, priorityLabel, flags: [{key,label,color}], isSanctioned,
 *             confidence, confidenceSource },
 *     exposure: <computeNodeExposure() result> | null,
 *     activity: { firstSeen, lastSeen, txCount, inDegree, outDegree },
 *     volume: { inflowEth, outflowEth, inflowUsd, outflowUsd, balanceEth },
 *     counterparties: { funders, recipients } | null,
 *     signals, signalsAvailable,
 *   }
 *
 * Fields that only exist when a trace graph is loaded (exposure %, degree,
 * tx count, DB signals) are `null`/`[]` + an "available" flag set to false
 * from the summary-JSON path — NodeIntelPanel's existing Row component
 * already renders `value ?? "—"` for null, so this degrades for free rather
 * than requiring special-casing at render time.
 */

import { computeNodeExposure } from "./exposureEngine.js";

// ── Trace-context risk flags: DB flag keys (e.g. "mixer_interaction") ──────
// Mirrors NodeInvestigationPanel's former inline FLAG_LABELS lookup.
const TRACE_FLAG_LABELS = {
  sanctioned_entity:  { label: "SANCTIONED",   color: "#F59E0B" },
  scam_address:       { label: "SCAM",         color: "#EF4444" },
  mixer_interaction:  { label: "MIXER",        color: "#EF4444" },
  high_risk_entity:   { label: "HIGH RISK",    color: "#EF4444" },
  bridge_contract:    { label: "BRIDGE",       color: "#F97316" },
  cex_deposit_wallet: { label: "CEX DEPOSIT",  color: "#60A5FA" },
  high_risk_signals:  { label: "RISK SIGNALS", color: "#FBBF24" },
};

function mapTraceFlags(flagKeys) {
  return (flagKeys || []).map((f) => {
    const meta = TRACE_FLAG_LABELS[f] || { label: String(f).toUpperCase(), color: "#64748B" };
    return { key: f, label: meta.label, color: meta.color };
  });
}

// ── Summary-context risk flags: wallet_investigator's own rule engine,
// {rule, severity, evidence} — a different taxonomy from the DB's flag
// keys above, so it gets its own mapping rather than being forced through
// TRACE_FLAG_LABELS. ──────────────────────────────────────────────────────
function severityColor(severity) {
  switch (severity) {
    case "critical":
    case "high":   return "#EF4444";
    case "medium": return "#FBBF24";
    default:       return "#64748B";
  }
}

function prettifyRule(rule) {
  return String(rule || "").replace(/_/g, " ").trim() || "FLAG";
}

export function mapSummaryFlags(riskFlags) {
  return (riskFlags || []).map((f) => ({
    key:   f.rule || f.evidence || Math.random().toString(36).slice(2),
    label: prettifyRule(f.rule),
    color: severityColor(f.severity),
  }));
}

// Mirrors ScoreCard.jsx's priorityFromFlags (kept as an independent local
// copy rather than importing a .jsx module — this file must stay importable
// under Node's plain `node --test` runner with no JSX transform).
export function derivePriorityFromFlags(riskFlags) {
  const flags = riskFlags || [];
  if (flags.some((f) => f.severity === "critical")) return "CRITICAL";
  const highCount = flags.filter((f) => f.severity === "high").length;
  if (highCount >= 2) return "HIGH";
  if (highCount >= 1) return "ELEVATED";
  if (flags.length > 0) return "REVIEW";
  return "LOW";
}

const CATEGORY_FALLBACK = "unknown";

/**
 * Trace context: identity/risk from /api/node/intelligence/<address>
 * (`apiData`, may be null while loading or on fetch failure — same
 * degrade-to-defaults behavior NodeInvestigationPanel already had inline),
 * graph activity + exposure computed from the currently loaded `edges`/`nodes`.
 */
export function normalizeTraceIntel({ address, apiData, edges = [], nodes = [] }) {
  const addr = (address || "").toLowerCase();
  const inEdges  = (edges || []).filter((e) => (e.to   || "").toLowerCase() === addr);
  const outEdges = (edges || []).filter((e) => (e.from || "").toLowerCase() === addr);

  const inflowEth  = inEdges.reduce((s, e)  => s + (parseFloat(e.weight) || 0), 0);
  const outflowEth = outEdges.reduce((s, e) => s + (parseFloat(e.weight) || 0), 0);

  const usdValueOf = (e) =>
    e.usd_value !== undefined && e.usd_value !== null && e.usd_value !== ""
      ? parseFloat(e.usd_value) : null;
  const inUsdAvailable  = inEdges.length > 0  && inEdges.every((e)  => usdValueOf(e) != null);
  const outUsdAvailable = outEdges.length > 0 && outEdges.every((e) => usdValueOf(e) != null);

  const allTimes = [...inEdges, ...outEdges].map((e) => e.block_time).filter(Boolean).sort();

  return {
    address,
    identity: {
      label:    apiData?.label || null,
      category: apiData?.category || CATEGORY_FALLBACK,
      chain:    apiData?.chain || "ethereum",
      source:   apiData?.best_label_source || null,
      // NEW: EntityAliases — the address's other active labels (already
      // excludes the primary and is de-duped server-side).
      aliases:  apiData?.aliases || [],
    },
    risk: {
      score:         apiData?.risk_score ?? 0,
      priorityLabel: null, // trace context uses the numeric score, not a priority chip
      flags:         mapTraceFlags(apiData?.risk_flags),
      isSanctioned:  !!apiData?.is_sanctioned,
      // NEW: SurfaceConfidence — 0-1 DB confidence (address -> entity ->
      // label fallback, resolved server-side by /api/node/intelligence).
      // null when the address is unknown, the DB is unavailable, or no
      // tier has a value — NodeIntelPanel renders "—" for null.
      confidence:       apiData?.confidence ?? null,
      confidenceSource: apiData?.confidence_source ?? null,
    },
    exposure: computeNodeExposure(edges, nodes, address),
    activity: {
      firstSeen: allTimes[0] || null,
      lastSeen:  allTimes[allTimes.length - 1] || null,
      txCount:   inEdges.length + outEdges.length,
      inDegree:  new Set(inEdges.map((e)  => e.from)).size,
      outDegree: new Set(outEdges.map((e) => e.to)).size,
    },
    volume: {
      inflowEth, outflowEth,
      inflowUsd:  inUsdAvailable  ? inEdges.reduce((s, e)  => s + usdValueOf(e), 0)  : null,
      outflowUsd: outUsdAvailable ? outEdges.reduce((s, e) => s + usdValueOf(e), 0) : null,
      balanceEth: inflowEth - outflowEth,
    },
    counterparties: null, // not computed client-side today — trace-only omission, see header
    signals: apiData?.signals || [],
    signalsAvailable: true,
  };
}

/**
 * Investigate context: everything comes from the Phase-6
 * investigation_summary.json (via /api/investigate/result/<job_id>) — no
 * loaded trace graph, so exposure/degree/tx-count are unavailable (null;
 * NodeIntelPanel's Row renders "—" for null automatically).
 */
export function normalizeSummaryIntel(summary) {
  const s = summary || {};
  const ident = s.identity || {};
  const act   = s.activity || {};
  const vol   = s.volume || {};
  const cps   = s.counterparties || {};
  const flags = s.risk_flags || [];

  const inflowEth  = vol.eth_in  ?? null;
  const outflowEth = vol.eth_out ?? null;

  return {
    address: s.address || "",
    identity: {
      label:    ident.label || null,
      category: ident.category || CATEGORY_FALLBACK,
      chain:    s.chain || "ethereum",
      source:   null, // no equivalent in the summary schema
      // NEW: EntityAliases — the Phase-6 summary carries a single Layer-1
      // label, no multi-source aliases; always empty in this context.
      aliases:  [],
    },
    risk: {
      score:         null, // no numeric 0-100 score in the summary — priority chip instead
      priorityLabel: derivePriorityFromFlags(flags),
      flags:         mapSummaryFlags(flags),
      isSanctioned:  s.sanctioned === true,
      // NEW: SurfaceConfidence — the Phase-6 summary JSON has no DB
      // confidence (Layer 1 has no DB); degrades to "—" in this context.
      confidence:       null,
      confidenceSource: null,
    },
    exposure: null, // requires a loaded trace graph — SEAM, not solved here
    activity: {
      firstSeen: act.first_seen || null,
      lastSeen:  act.last_seen || null,
      txCount:   null,  // no raw tx count in the summary schema
      inDegree:  null,  // graph-only
      outDegree: null,  // graph-only
    },
    volume: {
      inflowEth, outflowEth,
      inflowUsd:  vol.eth_in_usd ?? null,
      outflowUsd: vol.eth_out_usd ?? null,
      balanceEth: (inflowEth != null && outflowEth != null) ? inflowEth - outflowEth : null,
    },
    counterparties: {
      funders:    cps.funders || [],
      recipients: cps.recipients || [],
    },
    signals: [],
    signalsAvailable: false,
  };
}
