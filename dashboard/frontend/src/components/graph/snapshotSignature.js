// NEW: SnapshotInPlaceUpdate — a stable content signature of a trace snapshot
// that IGNORES node layout (x/y and pin/velocity state). Two snapshots with the
// same signature differ ONLY in how the nodes are arranged, so a save can update
// the existing snapshot in place instead of appending a duplicate. Any
// substantive change — a new/removed edge or node, different trace params, a
// label added, an image added — changes the signature and warrants a NEW
// snapshot. Moving a node (or an already-present image) does not.

const LAYOUT_NODE_FIELDS = new Set(
  ["x", "y", "fx", "fy", "vx", "vy", "pinned", "rdx", "rdy"]);

function stripNodeLayout(n) {
  const out = {};
  for (const k of Object.keys(n || {})) {
    if (!LAYOUT_NODE_FIELDS.has(k)) out[k] = n[k];
  }
  return out;
}

// Deterministic stringify: object keys are sorted, so key order never changes
// the result (a reordered-but-equal payload yields the same signature).
function stableStringify(v) {
  if (Array.isArray(v)) return "[" + v.map(stableStringify).join(",") + "]";
  if (v && typeof v === "object") {
    return "{" + Object.keys(v).sort().map(
      (k) => JSON.stringify(k) + ":" + stableStringify(v[k])
    ).join(",") + "}";
  }
  return JSON.stringify(v);
}

export function contentSignature(payload) {
  const p = payload || {};
  const core = {
    address:   (p.address || "").toLowerCase(),
    direction: p.direction ?? null,
    depth:     p.depth ?? null,
    minEth:    p.minEth ?? null,
    minUsd:    p.minUsd ?? null,
    chain:     p.chain ?? null,
    edges:     p.edges || [],
    nodes:     (p.nodes || []).map(stripNodeLayout),
    labels:    p.labels || {},
    // adding/removing an image counts as content; moving it (same key) does not.
    imageKeys: Object.keys(p.images || {}).sort(),
  };
  return stableStringify(core);
}

// True when two snapshots differ ONLY in node layout — safe to update in place.
export function isLayoutOnlyChange(a, b) {
  return contentSignature(a) === contentSignature(b);
}
