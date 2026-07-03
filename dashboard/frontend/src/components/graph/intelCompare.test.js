// Unit tests for intelCompare.js — pure, no DOM/D3/React, runs under Node's
// built-in test runner (mirrors pathHighlight.test.js / nodeIntelNormalize.test.js).
import { test, describe } from "node:test";
import assert from "node:assert/strict";
import { compareIntel } from "./intelCompare.js";

function norm(overrides = {}) {
  return {
    address: "0xa",
    identity: { label: "Wallet A", category: "cex", chain: "ethereum", source: null },
    risk: { score: 40, priorityLabel: null, flags: [], isSanctioned: false, confidence: 0.8, confidenceSource: "address" },
    exposure: null,
    activity: { firstSeen: null, lastSeen: null, txCount: null, inDegree: null, outDegree: null },
    volume: { inflowEth: 1, outflowEth: 1, inflowUsd: null, outflowUsd: null, balanceEth: 0 },
    counterparties: {
      funders:    [{ address: "0xshared", label: "Binance", eth: 5, txs: 2 }, { address: "0xonlyA", label: "0xonlyA", eth: 1, txs: 1 }],
      recipients: [],
    },
    signals: [], signalsAvailable: false,
    ...overrides,
  };
}

describe("compareIntel — identical inputs", () => {
  test("no diffs: zero delta, matches true, empty distinct sets", () => {
    const a = norm();
    const b = norm();
    const diff = compareIntel(a, b);
    assert.equal(diff.riskScore.delta, 0);
    assert.equal(diff.riskScore.available, true);
    assert.equal(diff.confidence.delta, 0);
    assert.equal(diff.category.match, true);
    assert.equal(diff.sanctioned.match, true);
    assert.equal(diff.counterparties.available, true);
    assert.equal(diff.counterparties.onlyA.length, 0);
    assert.equal(diff.counterparties.onlyB.length, 0);
    assert.equal(diff.counterparties.shared.length, 2); // both funders shared
  });
});

describe("compareIntel — differing fields", () => {
  test("risk score delta is b - a, correctly signed", () => {
    const a = norm({ risk: { ...norm().risk, score: 30 } });
    const b = norm({ risk: { ...norm().risk, score: 75 } });
    const diff = compareIntel(a, b);
    assert.equal(diff.riskScore.a, 30);
    assert.equal(diff.riskScore.b, 75);
    assert.equal(diff.riskScore.delta, 45);
    assert.equal(diff.riskScore.available, true);
  });

  test("negative risk score delta when b is lower than a", () => {
    const a = norm({ risk: { ...norm().risk, score: 80 } });
    const b = norm({ risk: { ...norm().risk, score: 20 } });
    const diff = compareIntel(a, b);
    assert.equal(diff.riskScore.delta, -60);
  });

  test("category mismatch flagged correctly", () => {
    const a = norm({ identity: { ...norm().identity, category: "cex" } });
    const b = norm({ identity: { ...norm().identity, category: "mixer" } });
    const diff = compareIntel(a, b);
    assert.equal(diff.category.match, false);
    assert.equal(diff.category.a, "cex");
    assert.equal(diff.category.b, "mixer");
  });

  test("sanctioned mismatch flagged correctly", () => {
    const a = norm({ risk: { ...norm().risk, isSanctioned: false } });
    const b = norm({ risk: { ...norm().risk, isSanctioned: true } });
    const diff = compareIntel(a, b);
    assert.equal(diff.sanctioned.match, false);
    assert.equal(diff.sanctioned.a, false);
    assert.equal(diff.sanctioned.b, true);
  });

  test("confidence delta computed and correctly signed", () => {
    const a = norm({ risk: { ...norm().risk, confidence: 0.9 } });
    const b = norm({ risk: { ...norm().risk, confidence: 0.4 } });
    const diff = compareIntel(a, b);
    assert.ok(Math.abs(diff.confidence.delta - (-0.5)) < 1e-9);
    assert.equal(diff.confidence.available, true);
  });
});

describe("compareIntel — missing/null fields degrade to n/a, never a false match", () => {
  test("null risk.score on one side -> available:false, not a fabricated delta", () => {
    const a = norm({ risk: { ...norm().risk, score: null } }); // summary context shape
    const b = norm({ risk: { ...norm().risk, score: 50 } });
    const diff = compareIntel(a, b);
    assert.equal(diff.riskScore.available, false);
    assert.equal(diff.riskScore.delta, null);
    assert.equal(diff.riskScore.a, null);
    assert.equal(diff.riskScore.b, 50);
  });

  test("null confidence on both sides -> n/a, not '0 vs 0 match'", () => {
    const a = norm({ risk: { ...norm().risk, confidence: null } });
    const b = norm({ risk: { ...norm().risk, confidence: null } });
    const diff = compareIntel(a, b);
    assert.equal(diff.confidence.available, false);
    assert.equal(diff.confidence.delta, null);
  });

  test("missing category on one side -> n/a, not a false mismatch/match", () => {
    const a = norm({ identity: { ...norm().identity, category: null } });
    const b = norm({ identity: { ...norm().identity, category: "cex" } });
    const diff = compareIntel(a, b);
    assert.equal(diff.category.available, false);
    assert.equal(diff.category.match, null);
  });

  test("both sides 'unknown' category IS a real match (not n/a) — both actually returned that value", () => {
    const a = norm({ identity: { ...norm().identity, category: "unknown" } });
    const b = norm({ identity: { ...norm().identity, category: "unknown" } });
    const diff = compareIntel(a, b);
    assert.equal(diff.category.available, true);
    assert.equal(diff.category.match, true);
  });

  test("null counterparties on one side (trace context) -> n/a, no shared/distinct fabricated", () => {
    const a = norm({ counterparties: null });
    const b = norm();
    const diff = compareIntel(a, b);
    assert.equal(diff.counterparties.available, false);
    assert.deepEqual(diff.counterparties.shared, []);
    assert.deepEqual(diff.counterparties.onlyA, []);
    assert.deepEqual(diff.counterparties.onlyB, []);
  });

  test("entirely null norm on one side does not throw", () => {
    assert.doesNotThrow(() => compareIntel(null, norm()));
    assert.doesNotThrow(() => compareIntel(norm(), undefined));
    assert.doesNotThrow(() => compareIntel(null, null));
    const diff = compareIntel(null, null);
    assert.equal(diff.riskScore.available, false);
    assert.equal(diff.category.available, false);
    assert.equal(diff.counterparties.available, false);
  });
});

describe("compareIntel — shared vs distinct counterparties", () => {
  test("correctly buckets shared / onlyA / onlyB by address, case-insensitive", () => {
    const a = norm({
      counterparties: {
        funders: [{ address: "0xShared", label: "Binance" }, { address: "0xOnlyA", label: "OnlyA Wallet" }],
        recipients: [],
      },
    });
    const b = norm({
      counterparties: {
        funders: [],
        recipients: [{ address: "0xshared", label: "Binance (dup label)" }, { address: "0xOnlyB", label: "OnlyB Wallet" }],
      },
    });
    const diff = compareIntel(a, b);
    assert.equal(diff.counterparties.available, true);
    assert.equal(diff.counterparties.shared.length, 1);
    assert.equal(diff.counterparties.shared[0].address, "0xshared");
    assert.equal(diff.counterparties.shared[0].labelA, "Binance");
    assert.equal(diff.counterparties.shared[0].labelB, "Binance (dup label)");
    assert.equal(diff.counterparties.onlyA.length, 1);
    assert.equal(diff.counterparties.onlyA[0].address, "0xonlya");
    assert.equal(diff.counterparties.onlyB.length, 1);
    assert.equal(diff.counterparties.onlyB[0].address, "0xonlyb");
  });

  test("counterparty appearing as funder on one side and recipient on the other still counts as shared", () => {
    const a = norm({ counterparties: { funders: [{ address: "0xX", label: "X" }], recipients: [] } });
    const b = norm({ counterparties: { funders: [], recipients: [{ address: "0xX", label: "X" }] } });
    const diff = compareIntel(a, b);
    assert.equal(diff.counterparties.shared.length, 1);
    assert.equal(diff.counterparties.onlyA.length, 0);
    assert.equal(diff.counterparties.onlyB.length, 0);
  });

  test("empty counterparties on both sides -> available, all buckets empty (no crash)", () => {
    const a = norm({ counterparties: { funders: [], recipients: [] } });
    const b = norm({ counterparties: { funders: [], recipients: [] } });
    const diff = compareIntel(a, b);
    assert.equal(diff.counterparties.available, true);
    assert.deepEqual(diff.counterparties.shared, []);
  });
});
