// dashboard/frontend/src/components/graph/visibility.test.js
// Unit tests for visibility.js — pure, no DOM/D3, runs under Node's
// built-in test runner: `node --test src/components/graph/visibility.test.js`
import { test, describe } from "node:test";
import assert from "node:assert/strict";
import { visEdgeKey, resolveVisibility, computePruneSet } from "./visibility.js";

// Seed A fans out to B and X; B continues to C then D (A→B→C→D, A→X).
function chainGraph() {
  return [
    { from: "A", to: "B", weight: 1, tx_hash: "h1" },
    { from: "B", to: "C", weight: 2, tx_hash: "h2" },
    { from: "C", to: "D", weight: 3, tx_hash: "h3" },
    { from: "A", to: "X", weight: 5, tx_hash: "h4" },
  ];
}

// Diamond: A→B→D and A→C→D — D reachable through two paths.
function diamondGraph() {
  return [
    { from: "A", to: "B", weight: 1, tx_hash: "d1" },
    { from: "B", to: "D", weight: 1, tx_hash: "d2" },
    { from: "A", to: "C", weight: 1, tx_hash: "d3" },
    { from: "C", to: "D", weight: 1, tx_hash: "d4" },
  ];
}

describe("visEdgeKey", () => {
  test("uses tx_hash when present", () => {
    assert.equal(visEdgeKey({ from: "A", to: "B", tx_hash: "0xAB" }, 0), "0xAB");
  });
  test("falls back to from|to|index when tx_hash missing/empty", () => {
    assert.equal(visEdgeKey({ from: "0xAA", to: "0xBB", tx_hash: "" }, 7), "0xaa|0xbb|7");
  });
  test("prefers a precomputed _visKey", () => {
    assert.equal(visEdgeKey({ _visKey: "K", from: "A", to: "B", tx_hash: "h" }, 0), "K");
  });
});

describe("resolveVisibility", () => {
  test("empty hidden sets -> everything visible, no orphans", () => {
    const r = resolveVisibility(chainGraph(), new Set(), new Set(), "A");
    assert.deepEqual([...r.visibleNodeIds].sort(), ["a", "b", "c", "d", "x"]);
    assert.equal(r.visibleEdgeKeys.size, 4);
    assert.equal(r.orphanedNodeIds.size, 0);
  });
  test("hiding a node hides its incident edges", () => {
    const r = resolveVisibility(chainGraph(), new Set(["x"]), new Set(), "A");
    assert.ok(!r.visibleNodeIds.has("x"));
    assert.ok(!r.visibleEdgeKeys.has("h4"));
    assert.ok(r.visibleEdgeKeys.has("h1"));
  });
  test("hiding an edge orphans a leaf endpoint (auto-hide)", () => {
    const r = resolveVisibility(chainGraph(), new Set(), new Set(["h4"]), "A");
    assert.ok(!r.visibleNodeIds.has("x"));
    assert.ok(r.orphanedNodeIds.has("x"));
  });
  test("primary seed is immune to hiding", () => {
    const r = resolveVisibility(chainGraph(), new Set(["a"]), new Set(), "A");
    assert.ok(r.visibleNodeIds.has("a"));
    assert.ok(r.visibleEdgeKeys.has("h1")); // seed's edges survive too
  });
  test("seed stays visible even when all its edges are hidden", () => {
    const r = resolveVisibility(chainGraph(), new Set(), new Set(["h1", "h4"]), "A");
    assert.ok(r.visibleNodeIds.has("a"));
  });
  test("a node hidden by name is not double-counted as orphan", () => {
    const r = resolveVisibility(chainGraph(), new Set(["d"]), new Set(), "A");
    assert.ok(!r.visibleNodeIds.has("d"));
    assert.ok(!r.orphanedNodeIds.has("d"));
  });
});

describe("computePruneSet", () => {
  test("pruning B on a chain takes B, C, D and their edges", () => {
    const p = computePruneSet(chainGraph(), "B", "A", new Set(), new Set());
    assert.deepEqual([...p.nodes].sort(), ["b", "c", "d"]);
    assert.deepEqual([...p.edges].sort(), ["h1", "h2", "h3"]);
  });
  test("pruning mid-chain C takes only C and D (multi-hop across segments)", () => {
    const p = computePruneSet(chainGraph(), "C", "A", new Set(), new Set());
    assert.deepEqual([...p.nodes].sort(), ["c", "d"]);
    assert.deepEqual([...p.edges].sort(), ["h2", "h3"]);
  });
  test("diamond: node reachable via another path survives", () => {
    const p = computePruneSet(diamondGraph(), "B", "A", new Set(), new Set());
    assert.deepEqual([...p.nodes].sort(), ["b"]);
    assert.deepEqual([...p.edges].sort(), ["d1", "d2"]);
    assert.ok(!p.nodes.has("d")); // D survives via A→C→D
  });
  test("pruning the primary seed is a no-op", () => {
    const p = computePruneSet(chainGraph(), "A", "A", new Set(), new Set());
    assert.equal(p.nodes.size, 0);
    assert.equal(p.edges.size, 0);
  });
  test("respects pre-existing hidden edges (already-cut bridge)", () => {
    // h2 (B→C) already hidden: C,D already invisible; pruning B takes only B+h1.
    const p = computePruneSet(chainGraph(), "B", "A", new Set(), new Set(["h2"]));
    assert.deepEqual([...p.nodes].sort(), ["b"]);
    assert.deepEqual([...p.edges].sort(), ["h1"]);
  });
});

describe("resolveVisibility — backward traces", () => {
  test("a node whose only edge points INTO the seed is visible (regression)", () => {
    // Backward trace: X funded the seed A. Visibility is incident-edge based,
    // not directed-reachability based — X must stay visible.
    const edges = [{ from: "X", to: "A", weight: 1, tx_hash: "b1" }];
    const r = resolveVisibility(edges, new Set(), new Set(), "A");
    assert.ok(r.visibleNodeIds.has("x"));
    assert.ok(r.visibleEdgeKeys.has("b1"));
    assert.equal(r.orphanedNodeIds.size, 0);
  });
});

describe("visEdgeKey — duplicate tx_hash rows", () => {
  test("two rows sharing one tx_hash share a key: hiding one hides both (documented coupling)", () => {
    // A swap tx can emit a native-ETH leg and a token leg with the same hash.
    // They intentionally share identity — toggling either toggles the pair.
    const edges = [
      { from: "A", to: "B", weight: 1, tx_hash: "0xSAME", token: "ETH" },
      { from: "A", to: "B", weight: 2, tx_hash: "0xSAME", token: "USDC" },
      { from: "A", to: "C", weight: 3, tx_hash: "0xOTHER" },
    ];
    assert.equal(visEdgeKey(edges[0], 0), visEdgeKey(edges[1], 1));
    const r = resolveVisibility(edges, new Set(), new Set(["0xSAME"]), "A");
    assert.equal(r.visibleEdgeKeys.size, 1);          // both 0xSAME legs hidden
    assert.ok(r.visibleEdgeKeys.has("0xOTHER"));
    assert.ok(r.orphanedNodeIds.has("b"));            // B lost both legs
    assert.ok(r.visibleNodeIds.has("c"));
  });
});
