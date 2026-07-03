// Unit tests for pathHighlight.js — pure, no DOM/D3, runs under Node's
// built-in test runner (no extra devDependency): `node --test src/**/*.test.js`
import { test, describe } from "node:test";
import assert from "node:assert/strict";
import { pathHighlight, edgeKey } from "./pathHighlight.js";

function node(id) { return { id }; }

// A -> B -> C -> D, plus a dead-end branch A -> X (X has no outgoing edges).
function linearGraphWithDeadEnd() {
  const nodes = [node("A"), node("B"), node("C"), node("D"), node("X")];
  const edges = [
    { from: "A", to: "B", weight: 1, tx_hash: "h1" },
    { from: "B", to: "C", weight: 2, tx_hash: "h2" },
    { from: "C", to: "D", weight: 3, tx_hash: "h3" },
    { from: "A", to: "X", weight: 5, tx_hash: "h4" },
  ];
  return { nodes, edges };
}

describe("pathHighlight — MVP shortest directed path", () => {
  test("finds the full path A -> B -> C -> D and exactly its edges", () => {
    const { nodes, edges } = linearGraphWithDeadEnd();
    const result = pathHighlight(nodes, edges, "A", "D");

    assert.equal(result.found, true);
    assert.deepEqual([...result.pathNodeIds].sort(), ["A", "B", "C", "D"]);
    assert.equal(result.pathEdgeIds.size, 3);
    assert.ok(result.pathEdgeIds.has(edgeKey(edges[0])));
    assert.ok(result.pathEdgeIds.has(edgeKey(edges[1])));
    assert.ok(result.pathEdgeIds.has(edgeKey(edges[2])));
    // dead-end branch must not leak into the result
    assert.ok(!result.pathNodeIds.has("X"));
    assert.ok(!result.pathEdgeIds.has(edgeKey(edges[3])));
  });

  test("no route when target has no directed inbound path", () => {
    const { nodes, edges } = linearGraphWithDeadEnd();
    // D has no outgoing edges in this graph, so it can't reach X (or anything).
    const result = pathHighlight(nodes, edges, "D", "X");
    assert.equal(result.found, false);
    assert.equal(result.pathNodeIds.size, 0);
    assert.equal(result.pathEdgeIds.size, 0);
  });

  test("a direct one-hop edge is still found as a (trivial) shortest path", () => {
    const { nodes, edges } = linearGraphWithDeadEnd();
    const result = pathHighlight(nodes, edges, "A", "X");
    assert.equal(result.found, true);
    assert.deepEqual([...result.pathNodeIds].sort(), ["A", "X"]);
  });

  test("direction matters: D -> A finds nothing even though A -> ... -> D exists", () => {
    const { nodes, edges } = linearGraphWithDeadEnd();
    const forward = pathHighlight(nodes, edges, "A", "D");
    const reverse = pathHighlight(nodes, edges, "D", "A");
    assert.equal(forward.found, true);
    assert.equal(reverse.found, false);
    assert.equal(reverse.pathNodeIds.size, 0);
    assert.equal(reverse.pathEdgeIds.size, 0);
  });

  test("picks the shortest path when a longer alternate route also exists", () => {
    const nodes = [node("A"), node("B"), node("C"), node("D")];
    const edges = [
      { from: "A", to: "D", weight: 9, tx_hash: "direct" },       // 1-hop shortcut
      { from: "A", to: "B", weight: 1, tx_hash: "h1" },
      { from: "B", to: "C", weight: 1, tx_hash: "h2" },
      { from: "C", to: "D", weight: 1, tx_hash: "h3" },           // 3-hop alternate
    ];
    const result = pathHighlight(nodes, edges, "A", "D");
    assert.equal(result.found, true);
    assert.deepEqual([...result.pathNodeIds].sort(), ["A", "D"]);
    assert.equal(result.pathEdgeIds.size, 1);
  });

  test("source === target is a trivial found path with no edges", () => {
    const { nodes, edges } = linearGraphWithDeadEnd();
    const result = pathHighlight(nodes, edges, "B", "B");
    assert.equal(result.found, true);
    assert.deepEqual([...result.pathNodeIds], ["B"]);
    assert.equal(result.pathEdgeIds.size, 0);
  });

  test("unknown source or target reports not found, not a throw", () => {
    const { nodes, edges } = linearGraphWithDeadEnd();
    assert.equal(pathHighlight(nodes, edges, "GHOST", "D").found, false);
    assert.equal(pathHighlight(nodes, edges, "A", "GHOST").found, false);
    assert.equal(pathHighlight(nodes, edges, null, "D").found, false);
    assert.equal(pathHighlight(nodes, edges, "A", undefined).found, false);
  });

  test("missing nodes/edges arrays degrade gracefully", () => {
    assert.equal(pathHighlight(null, null, "A", "B").found, false);
    assert.equal(pathHighlight([], [], "A", "B").found, false);
  });

  test("includes every parallel edge (multi-tx) between consecutive path nodes", () => {
    const nodes = [node("A"), node("B"), node("C")];
    const edges = [
      { from: "A", to: "B", weight: 1, tx_hash: "h1" },
      { from: "A", to: "B", weight: 2, tx_hash: "h2" }, // second tx, same hop
      { from: "B", to: "C", weight: 3, tx_hash: "h3" },
    ];
    const result = pathHighlight(nodes, edges, "A", "C");
    assert.equal(result.found, true);
    assert.equal(result.pathEdgeIds.size, 3); // both A->B txs + the B->C tx
  });

  test("sums ETH weight along the path when usd_value is not present on every edge", () => {
    const nodes = [node("A"), node("B"), node("C")];
    const edges = [
      { from: "A", to: "B", weight: 1.5, tx_hash: "h1" },
      { from: "B", to: "C", weight: 2.5, tx_hash: "h2", usd_value: "100" }, // only one has usd
    ];
    const result = pathHighlight(nodes, edges, "A", "C");
    assert.equal(result.valueMode, "eth");
    assert.equal(result.totalValue, 4.0);
  });

  test("sums USD along the path only when every edge on it has usd_value", () => {
    const nodes = [node("A"), node("B"), node("C")];
    const edges = [
      { from: "A", to: "B", weight: 1, tx_hash: "h1", usd_value: "1000" },
      { from: "B", to: "C", weight: 2, tx_hash: "h2", usd_value: "2500" },
    ];
    const result = pathHighlight(nodes, edges, "A", "C");
    assert.equal(result.valueMode, "usd");
    assert.equal(result.totalValue, 3500);
  });
});

describe("edgeKey", () => {
  test("is stable and distinguishes parallel edges by tx_hash", () => {
    const e1 = { from: "A", to: "B", tx_hash: "h1" };
    const e2 = { from: "A", to: "B", tx_hash: "h2" };
    assert.notEqual(edgeKey(e1), edgeKey(e2));
    assert.equal(edgeKey(e1), edgeKey({ from: "A", to: "B", tx_hash: "h1" }));
  });

  test("falls back to from/to alone when there is no tx_hash", () => {
    assert.equal(edgeKey({ from: "A", to: "B" }), "A→B");
  });
});
