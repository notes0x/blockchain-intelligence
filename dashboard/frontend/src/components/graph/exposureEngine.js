/**
 * exposureEngine.js
 * Direct/indirect % exposure to illicit categories (sanctioned / mixer /
 * high_risk), computed over the CURRENTLY LOADED trace graph — the flow the
 * analyst is actually looking at. Pure functions — no D3/DOM deps, no L2 DB
 * dependency (works under L2_AVAILABLE=false), unit-testable against real
 * /api/trace/result JSON exactly like entityClustering.js.
 *
 * SCOPE (read this before changing the algorithm): this is "exposure WITHIN
 * THIS TRACE", not a global/whole-chain exposure figure — the graph is
 * whatever depth the analyst traced to, and traversal naturally stops at its
 * edges. The UI must label this "exposure within this trace" so the scope
 * stays honest (see NodeInvestigationPanel.jsx).
 *
 * Categories reuse the exact classification the backend already produces via
 * _category_to_indicator() (dashboard/app.py:82-99) and surfaces as each
 * node's `node_type` in /api/trace/result — sanctioned, mixer, cex, defi,
 * bridge, high_risk, unknown. We do not invent a new taxonomy: illicit here
 * is exactly {sanctioned, mixer, high_risk}.
 *
 * MODEL: value-weighted proportional attribution ("haircut" taint model),
 * applied direction-aware:
 *   - Outbound exposure of node N: of the value N sent out, how much went
 *     straight to a flagged node (direct), and how much passed through
 *     non-flagged intermediaries and proportionally reached a flagged node
 *     within the graph (indirect)? An intermediary's outgoing value is
 *     assumed evenly mixed, so value arriving at it is split across its own
 *     outgoing edges (present in the loaded graph) in proportion to their
 *     size.
 *   - Inbound exposure of node N: mirror image — of the value N received,
 *     how much came straight from a flagged node (direct), and how much was
 *     forwarded by an intermediary who themselves received it from a flagged
 *     source further back (indirect)? Propagation for inbound walks each
 *     intermediary's OWN inbound edges (who fed them), not their outbound
 *     edges — "how much of what X received came from a flagged source"
 *     mirrors "how much of what X sent went to a flagged destination".
 *
 * Once attributed value reaches ANY flagged node, that path stops there —
 * the exposure has been "delivered"; funds moving on from a sanctioned/mixer
 * node are a new, separate flow, not additional exposure of the original N.
 *
 * Known approximation: if two different intermediary paths both reconverge
 * on the same flagged node, the model attributes value along both paths
 * (proportional taint models don't dedupe re-convergent flow without full
 * flow-network accounting). Percentages are clamped to 100 for display
 * sanity; this is a documented MVP limitation, not a bug.
 *
 * Value unit: usd_value when present, else ETH `weight` — but never MIXED
 * within one number (that would silently blend dollars and ETH). Mirrors the
 * existing fail-safe display rule (NodeInvestigationPanel's
 * inUsdAvailable/outUsdAvailable gate): USD is used only when every edge in
 * the loaded graph carries a usd_value; otherwise everything falls back to
 * ETH consistently.
 */

export const ILLICIT_CATEGORIES = ["sanctioned", "mixer", "high_risk"];
const ILLICIT_SET = new Set(ILLICIT_CATEGORIES);

// Safety valves against pathological/cyclic graphs — not a real depth policy;
// real depth is bounded by whatever the loaded trace graph actually contains.
const DEFAULT_MAX_HOPS = 12;
const DEFAULT_MAX_VISITS = 20000;

function isIllicitCategory(cat) {
  return ILLICIT_SET.has(cat);
}

function usdValueOf(e) {
  const v = e?.usd_value;
  if (v === undefined || v === null || v === "") return null;
  const n = parseFloat(v);
  return Number.isFinite(n) ? n : null;
}

function ethWeightOf(e) {
  const n = parseFloat(e?.weight);
  return Number.isFinite(n) ? n : 0;
}

/**
 * Decide which unit every exposure figure will be expressed in. USD is used
 * only when EVERY edge in the loaded graph carries a usd_value — otherwise
 * ETH is used throughout, so a single total never blends dollars and ETH.
 */
export function pickValueMode(edges) {
  const list = edges || [];
  if (list.length > 0 && list.every((e) => usdValueOf(e) != null)) return "usd";
  return "eth";
}

function edgeValue(e, mode) {
  return mode === "usd" ? usdValueOf(e) ?? 0 : ethWeightOf(e);
}

/**
 * Build from/to adjacency maps, aggregating multiple edges between the same
 * pair (the trace CSV expands to one row per transaction) into one summed
 * value per neighbour.
 */
function buildAdjacency(edges, mode) {
  const out = new Map(); // from -> Map(to -> summed value)
  const inn = new Map(); // to   -> Map(from -> summed value)
  for (const e of edges || []) {
    const from = e?.from, to = e?.to;
    if (!from || !to) continue;
    const v = edgeValue(e, mode);
    if (!out.has(from)) out.set(from, new Map());
    const om = out.get(from);
    om.set(to, (om.get(to) || 0) + v);
    if (!inn.has(to)) inn.set(to, new Map());
    const im = inn.get(to);
    im.set(from, (im.get(from) || 0) + v);
  }
  return { out, inn };
}

function sumMapValues(m) {
  let s = 0;
  for (const v of m.values()) s += v;
  return s;
}

function emptyCategoryTotals() {
  return { sanctioned: 0, mixer: 0, high_risk: 0 };
}

/**
 * Direction-agnostic proportional-attribution BFS. `adjMap` is the map to
 * walk at EVERY hop (outbound uses each node's own outbound edges; inbound
 * uses each node's own inbound edges) — that symmetry is what makes "where
 * did this ultimately come from" and "where did this ultimately go" mirror
 * images of the same traversal.
 */
function traceExposure(startId, adjMap, nodeTypeMap, opts = {}) {
  const maxHops = opts.maxHops ?? DEFAULT_MAX_HOPS;
  let visitBudget = opts.maxVisits ?? DEFAULT_MAX_VISITS;

  const neighbors = adjMap.get(startId);
  const total = neighbors ? sumMapValues(neighbors) : 0;
  const direct = emptyCategoryTotals();
  const indirect = emptyCategoryTotals();

  if (total <= 0 || !neighbors) {
    return { total, direct, indirect };
  }

  // hop 1 — direct exposure; non-illicit hop-1 neighbours seed the indirect BFS
  const queue = [];
  for (const [nb, v] of neighbors) {
    if (v <= 0) continue;
    const cat = nodeTypeMap.get(nb) || "unknown";
    if (isIllicitCategory(cat)) {
      direct[cat] += v;
    } else {
      queue.push({ nodeId: nb, attributed: v, path: new Set([startId, nb]) });
    }
  }

  let head = 0;
  while (head < queue.length) {
    const { nodeId, attributed, path } = queue[head++];
    if (visitBudget-- <= 0) break;            // pathological-graph safety valve
    if (path.size > maxHops + 1) continue;    // hop cap safety valve

    const nextMap = adjMap.get(nodeId);
    if (!nextMap) continue;                   // dead end within the loaded graph
    const w = sumMapValues(nextMap);
    if (w <= 0) continue;

    for (const [nb2, v2] of nextMap) {
      if (v2 <= 0 || path.has(nb2)) continue; // skip cycles back along this path
      const share = attributed * (v2 / w);
      if (share <= 0) continue;
      const cat = nodeTypeMap.get(nb2) || "unknown";
      if (isIllicitCategory(cat)) {
        indirect[cat] += share;               // exposure "delivered" — stop here
      } else {
        const nextPath = new Set(path);
        nextPath.add(nb2);
        queue.push({ nodeId: nb2, attributed: share, path: nextPath });
      }
    }
  }

  return { total, direct, indirect };
}

function pctOf(amount, total) {
  if (!(total > 0) || !Number.isFinite(amount) || amount <= 0) return 0;
  return Math.min(100, (amount / total) * 100);
}

function categoryBlock(amount, total) {
  const amt = Number.isFinite(amount) ? Math.max(0, amount) : 0;
  return { pct: pctOf(amt, total), amount: amt };
}

function formatBucket(totals, total) {
  const sanctioned = categoryBlock(totals.sanctioned, total);
  const mixer      = categoryBlock(totals.mixer, total);
  const high_risk  = categoryBlock(totals.high_risk, total);
  const aggAmount  = sanctioned.amount + mixer.amount + high_risk.amount;
  return {
    sanctioned, mixer, high_risk,
    aggregate: categoryBlock(aggAmount, total),
  };
}

function formatDirection(raw) {
  return {
    total: raw.total,
    direct: formatBucket(raw.direct, raw.total),
    indirect: formatBucket(raw.indirect, raw.total),
  };
}

/**
 * Main entry point. Computes inbound and outbound direct/indirect exposure
 * to sanctioned/mixer/high_risk for `address`, over `edges`/`nodes` exactly
 * as returned by /api/trace/result.
 *
 * Returns:
 *   {
 *     valueMode: "usd" | "eth",
 *     outbound: { total, direct: {sanctioned,mixer,high_risk,aggregate}, indirect: {...} },
 *     inbound:  { ...same shape... },
 *   }
 * Each category/aggregate entry is `{ pct, amount }` (never NaN — 0 when the
 * node is clean or has no graph activity in that direction).
 */
export function computeNodeExposure(edges, nodes, address, opts = {}) {
  const safeEdges = edges || [];
  const nodeTypeMap = new Map((nodes || []).map((n) => [n.id, n.node_type]));
  const valueMode = pickValueMode(safeEdges);
  const { out, inn } = buildAdjacency(safeEdges, valueMode);

  const emptyDirection = { total: 0, direct: formatBucket(emptyCategoryTotals(), 0), indirect: formatBucket(emptyCategoryTotals(), 0) };

  if (!address) {
    return { valueMode, outbound: emptyDirection, inbound: emptyDirection };
  }

  const outboundRaw = traceExposure(address, out, nodeTypeMap, opts);
  const inboundRaw = traceExposure(address, inn, nodeTypeMap, opts);

  return {
    valueMode,
    outbound: formatDirection(outboundRaw),
    inbound: formatDirection(inboundRaw),
  };
}

// ── Display formatting (pure — safe to unit-test, no DOM) ──────────────────

/** "34.2%" / "0%" — never NaN%. */
export function formatExposurePct(pct) {
  if (!Number.isFinite(pct) || pct <= 0) return "0%";
  return `${pct.toFixed(1)}%`;
}

/** "$12.4K" / "3.20 ETH" / "—" for zero/invalid — matches Phase 1's fail-safe display rule. */
export function formatExposureAmount(amount, valueMode) {
  if (!Number.isFinite(amount) || amount <= 0) return "—";
  if (valueMode === "usd") {
    if (amount >= 1_000_000) return `$${(amount / 1_000_000).toFixed(2)}M`;
    if (amount >= 1_000) return `$${(amount / 1_000).toFixed(2)}K`;
    return `$${amount.toFixed(2)}`;
  }
  if (amount >= 1_000) return `${(amount / 1_000).toFixed(2)}K ETH`;
  if (amount >= 1) return `${amount.toFixed(2)} ETH`;
  return `${amount.toFixed(4)} ETH`;
}
