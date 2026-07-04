import { test } from "node:test";
import assert from "node:assert/strict";
import { contentSignature, isLayoutOnlyChange } from "./snapshotSignature.js";

const base = {
  address: "0xABC", direction: "both", depth: 1, minEth: 1, minUsd: "", chain: "ethereum",
  edges: [{ from: "0xa", to: "0xb", weight: 1, tx_hash: "0x1" }],
  nodes: [{ id: "0xa", x: 10, y: 20 }, { id: "0xb", x: 30, y: 40 }],
  labels: {}, images: {},
};

test("moving/pinning nodes is a layout-only change (same signature)", () => {
  const moved = { ...base, nodes: [{ id: "0xa", x: 999, y: 1 }, { id: "0xb", x: 2, y: 3, pinned: true }] };
  assert.equal(isLayoutOnlyChange(base, moved), true);
});

test("adding a node is substantive", () => {
  const added = { ...base, nodes: [...base.nodes, { id: "0xc", x: 0, y: 0 }] };
  assert.equal(isLayoutOnlyChange(base, added), false);
});

test("adding an edge is substantive", () => {
  const added = { ...base, edges: [...base.edges, { from: "0xb", to: "0xc", weight: 2, tx_hash: "0x2" }] };
  assert.equal(isLayoutOnlyChange(base, added), false);
});

test("changing trace params is substantive", () => {
  assert.equal(isLayoutOnlyChange(base, { ...base, depth: 2 }), false);
  assert.equal(isLayoutOnlyChange(base, { ...base, minUsd: 50000 }), false);
  assert.equal(isLayoutOnlyChange(base, { ...base, direction: "forward" }), false);
});

test("adding a label is substantive", () => {
  assert.equal(isLayoutOnlyChange(base, { ...base, labels: { "0xa": { label: "Binance" } } }), false);
});

test("adding an image is substantive; moving it (same key) is not", () => {
  const withImg  = { ...base, images: { img1: { src: "d", x: 0, y: 0 } } };
  const movedImg = { ...base, images: { img1: { src: "d", x: 99, y: 99 } } };
  assert.equal(isLayoutOnlyChange(base, withImg), false);     // added an image
  assert.equal(isLayoutOnlyChange(withImg, movedImg), true);  // moved the same image
});

test("signature is order-insensitive and address case-insensitive", () => {
  const reordered = { chain: "ethereum", direction: "both", address: "0xabc", depth: 1,
                      minEth: 1, minUsd: "", edges: base.edges, nodes: base.nodes, labels: {}, images: {} };
  assert.equal(contentSignature(base), contentSignature(reordered));
});

test("null/empty payloads never throw", () => {
  assert.equal(typeof contentSignature(null), "string");
  assert.equal(typeof contentSignature({}), "string");
});
