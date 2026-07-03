/**
 * intelCompare.js
 * Pure diff layer over two nodeIntelNormalize.js-shaped objects (see that
 * file's SHARED SHAPE header) — "show two addresses' intelligence side by
 * side, with differences highlighted." No D3/DOM/React deps, no L2 DB
 * dependency, unit-testable exactly like pathHighlight.js / nodeIntelNormalize.js.
 *
 * Every comparator returns an `available` flag. `available: false` means at
 * least one side is missing that field (e.g. a summary-context panel has no
 * numeric risk.score, a trace-context panel has no counterparties) — the
 * caller renders "n/a", never fabricates a match/delta from incomplete data.
 * This is the difference between "both sides are 0" (a real match) and
 * "we don't actually know" (comparable to neither being present).
 */

function isFiniteNumber(v) {
  return typeof v === "number" && Number.isFinite(v);
}

/** Numeric delta (b - a). Both sides must be real numbers, or it's n/a. */
function diffNumeric(valA, valB) {
  const availableA = isFiniteNumber(valA);
  const availableB = isFiniteNumber(valB);
  if (!availableA || !availableB) {
    return { a: availableA ? valA : null, b: availableB ? valB : null, delta: null, available: false };
  }
  return { a: valA, b: valB, delta: valB - valA, available: true };
}

/** Boolean match. Both sides must actually be booleans, or it's n/a. */
function compareBoolean(valA, valB) {
  const availableA = typeof valA === "boolean";
  const availableB = typeof valB === "boolean";
  if (!availableA || !availableB) {
    return { a: availableA ? valA : null, b: availableB ? valB : null, match: null, available: false };
  }
  return { a: valA, b: valB, match: valA === valB, available: true };
}

/**
 * String/categorical match. "unknown" (nodeIntelNormalize's own fallback
 * for a genuinely absent category) is still a real, comparable string here
 * — both sides showing "unknown" is a real (if uninformative) match. Only a
 * missing/empty value on either side is n/a.
 */
function compareCategorical(valA, valB) {
  const availableA = valA != null && valA !== "";
  const availableB = valB != null && valB !== "";
  if (!availableA || !availableB) {
    return { a: availableA ? valA : null, b: availableB ? valB : null, match: null, available: false };
  }
  return { a: valA, b: valB, match: valA === valB, available: true };
}

/**
 * Shared vs distinct counterparties, matched by address (case-insensitive),
 * combining funders + recipients per side into one set — a wallet that's a
 * funder of A and a recipient of B still shares a real-world connection.
 * n/a unless BOTH sides actually have a counterparties object (only the
 * Investigate/summary context computes this today — see
 * nodeIntelNormalize.js's normalizeTraceIntel, which always returns null).
 */
function compareCounterparties(cpsA, cpsB) {
  const availableA = !!cpsA && (Array.isArray(cpsA.funders) || Array.isArray(cpsA.recipients));
  const availableB = !!cpsB && (Array.isArray(cpsB.funders) || Array.isArray(cpsB.recipients));
  if (!availableA || !availableB) {
    return { shared: [], onlyA: [], onlyB: [], available: false };
  }

  const indexByAddress = (cps) => {
    const map = new Map();
    [...(cps.funders || []), ...(cps.recipients || [])].forEach((cp) => {
      const addr = (cp?.address || "").toLowerCase();
      if (!addr) return;
      if (!map.has(addr)) map.set(addr, cp.label || cp.address);
    });
    return map;
  };

  const mapA = indexByAddress(cpsA);
  const mapB = indexByAddress(cpsB);

  const shared = [];
  const onlyA = [];
  mapA.forEach((label, address) => {
    if (mapB.has(address)) shared.push({ address, labelA: label, labelB: mapB.get(address) });
    else onlyA.push({ address, label });
  });
  const onlyB = [];
  mapB.forEach((label, address) => {
    if (!mapA.has(address)) onlyB.push({ address, label });
  });

  return { shared, onlyA, onlyB, available: true };
}

/**
 * compareIntel(normA, normB) — the main entry point. `normA`/`normB` are
 * whatever normalizeTraceIntel()/normalizeSummaryIntel() returned (or null
 * while a side is still loading/failed — every comparator tolerates that).
 *
 * Returns:
 *   {
 *     riskScore:      { a, b, delta, available },     // delta = b - a
 *     confidence:     { a, b, delta, available },     // delta = b - a, both 0-1
 *     category:       { a, b, match, available },
 *     sanctioned:     { a, b, match, available },
 *     counterparties: { shared, onlyA, onlyB, available },
 *   }
 */
export function compareIntel(normA, normB) {
  const a = normA || {};
  const b = normB || {};
  return {
    riskScore:      diffNumeric(a?.risk?.score, b?.risk?.score),
    confidence:     diffNumeric(a?.risk?.confidence, b?.risk?.confidence),
    category:       compareCategorical(a?.identity?.category, b?.identity?.category),
    sanctioned:     compareBoolean(a?.risk?.isSanctioned, b?.risk?.isSanctioned),
    counterparties: compareCounterparties(a?.counterparties, b?.counterparties),
  };
}
