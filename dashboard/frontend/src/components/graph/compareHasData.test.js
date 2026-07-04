// Unit tests for compareHasData.js — pure, no DOM/D3/React.
import { test, describe } from "node:test";
import assert from "node:assert/strict";
import { nodeIntelHasData } from "./compareHasData.js";

describe("nodeIntelHasData", () => {
  test("null apiData -> false", () => {
    assert.equal(nodeIntelHasData(null), false);
  });

  test("genuinely empty DB row (never labeled/investigated) -> false", () => {
    assert.equal(nodeIntelHasData({
      address: "0xabc", label: null, category: "unknown", is_sanctioned: false,
      is_cex_wallet: false, watchlist: false, confidence: null,
      signals: [], aliases: [], risk_flags: [],
    }), false);
  });

  test("has a label -> true", () => {
    assert.equal(nodeIntelHasData({ label: "Binance Hot Wallet 14" }), true);
  });

  test("no label but has a confidence score -> true", () => {
    assert.equal(nodeIntelHasData({ label: null, confidence: 0.5 }), true);
  });

  test("confidence 0 is a real (falsy-but-present) value -> true", () => {
    assert.equal(nodeIntelHasData({ label: null, confidence: 0 }), true);
  });

  test("no label but has signals -> true", () => {
    assert.equal(nodeIntelHasData({ label: null, signals: [{ id: 1 }] }), true);
  });

  test("no label but has aliases -> true", () => {
    assert.equal(nodeIntelHasData({ label: null, aliases: [{ label: "alt" }] }), true);
  });

  test("no label but has risk flags -> true", () => {
    assert.equal(nodeIntelHasData({ label: null, risk_flags: ["mixer_interaction"] }), true);
  });

  test("is_sanctioned true with no label -> true", () => {
    assert.equal(nodeIntelHasData({ label: null, is_sanctioned: true }), true);
  });

  test("watchlist true with no label -> true", () => {
    assert.equal(nodeIntelHasData({ label: null, watchlist: true }), true);
  });
});
