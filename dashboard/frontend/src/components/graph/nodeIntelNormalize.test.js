// Unit tests for nodeIntelNormalize.js — pure, no DOM/D3/React, runs under
// Node's built-in test runner (mirrors pathHighlight.test.js).
import { test, describe } from "node:test";
import assert from "node:assert/strict";
import {
  normalizeTraceIntel,
  normalizeSummaryIntel,
  mapSummaryFlags,
  derivePriorityFromFlags,
} from "./nodeIntelNormalize.js";

describe("normalizeSummaryIntel — Investigate context (summary JSON only)", () => {
  function summary(overrides = {}) {
    return {
      schema_version: 1,
      address: "0xseed",
      chain: "ethereum",
      identity: { label: "Test Wallet", category: "cex", is_cex: true },
      activity: { first_seen: "2023-01-01T00:00:00Z", last_seen: "2026-01-01T00:00:00Z", active_days: 1096 },
      volume: { eth_in: 5.0, eth_out: 2.0, eth_in_usd: 12500.5, eth_out_usd: 4000 },
      counterparties: {
        total_unique: 2, bidirectional: 0,
        funders: [{ address: "0xaaa", label: "Binance", eth: 5.0, txs: 3 }],
        recipients: [{ address: "0xbbb", label: "0xbbb", eth: 2.0, txs: 1 }],
      },
      risk_flags: [{ rule: "LOW_NONCE", severity: "medium", evidence: "Nonce=10" }],
      sanctioned: false,
      ...overrides,
    };
  }

  test("maps identity and volume fields directly", () => {
    const intel = normalizeSummaryIntel(summary());
    assert.equal(intel.address, "0xseed");
    assert.equal(intel.identity.label, "Test Wallet");
    assert.equal(intel.identity.category, "cex");
    assert.equal(intel.identity.chain, "ethereum");
    assert.equal(intel.volume.inflowEth, 5.0);
    assert.equal(intel.volume.outflowEth, 2.0);
    assert.equal(intel.volume.inflowUsd, 12500.5);
    assert.equal(intel.volume.outflowUsd, 4000);
    assert.equal(intel.volume.balanceEth, 3.0);
  });

  test("graph-only fields (exposure, degree, tx count) become null/unavailable", () => {
    const intel = normalizeSummaryIntel(summary());
    assert.equal(intel.exposure, null);
    assert.equal(intel.activity.inDegree, null);
    assert.equal(intel.activity.outDegree, null);
    assert.equal(intel.activity.txCount, null);
    assert.equal(intel.signalsAvailable, false);
    assert.deepEqual(intel.signals, []);
  });

  test("activity first/last seen map from summary.activity", () => {
    const intel = normalizeSummaryIntel(summary());
    assert.equal(intel.activity.firstSeen, "2023-01-01T00:00:00Z");
    assert.equal(intel.activity.lastSeen, "2026-01-01T00:00:00Z");
  });

  test("counterparties pass through funders/recipients", () => {
    const intel = normalizeSummaryIntel(summary());
    assert.equal(intel.counterparties.funders.length, 1);
    assert.equal(intel.counterparties.funders[0].label, "Binance");
    assert.equal(intel.counterparties.recipients[0].eth, 2.0);
  });

  test("risk flags mapped with a prettified label and severity color, no numeric score", () => {
    const intel = normalizeSummaryIntel(summary());
    assert.equal(intel.risk.score, null);
    assert.equal(intel.risk.flags.length, 1);
    assert.equal(intel.risk.flags[0].label, "LOW NONCE");
    assert.equal(intel.risk.flags[0].color, "#FBBF24"); // medium
    assert.equal(intel.risk.priorityLabel, "REVIEW"); // one non-critical/high flag
  });

  test("sanctioned true/false/null pass through as isSanctioned", () => {
    assert.equal(normalizeSummaryIntel(summary({ sanctioned: true })).risk.isSanctioned, true);
    assert.equal(normalizeSummaryIntel(summary({ sanctioned: false })).risk.isSanctioned, false);
    assert.equal(normalizeSummaryIntel(summary({ sanctioned: null })).risk.isSanctioned, false);
  });

  test("missing optional sections degrade gracefully, not throw", () => {
    const intel = normalizeSummaryIntel({ address: "0xbare" });
    assert.equal(intel.identity.label, null);
    assert.equal(intel.identity.category, "unknown");
    assert.equal(intel.volume.inflowEth, null);
    assert.equal(intel.volume.balanceEth, null); // both sides missing -> null, not NaN
    assert.deepEqual(intel.counterparties, { funders: [], recipients: [] });
    assert.equal(intel.risk.priorityLabel, "LOW");
  });

  test("handles null/undefined summary without throwing", () => {
    assert.doesNotThrow(() => normalizeSummaryIntel(null));
    assert.doesNotThrow(() => normalizeSummaryIntel(undefined));
    const intel = normalizeSummaryIntel(null);
    assert.equal(intel.address, "");
    assert.equal(intel.risk.priorityLabel, "LOW");
  });

  test("balanceEth only computed when both in and out are present", () => {
    const intel = normalizeSummaryIntel(summary({ volume: { eth_in: 5.0 } }));
    assert.equal(intel.volume.inflowEth, 5.0);
    assert.equal(intel.volume.outflowEth, null);
    assert.equal(intel.volume.balanceEth, null);
  });

  // NEW: SurfaceConfidence — the summary schema has no DB confidence
  // (Layer 1 has no DB); always null here regardless of other fields.
  test("confidence is always null — no DB confidence in the summary schema", () => {
    assert.equal(normalizeSummaryIntel(summary()).risk.confidence, null);
    assert.equal(normalizeSummaryIntel(summary()).risk.confidenceSource, null);
    assert.equal(normalizeSummaryIntel({ address: "0xbare" }).risk.confidence, null);
    assert.equal(normalizeSummaryIntel(null).risk.confidence, null);
  });

  // NEW: EntityAliases — the summary carries a single Layer-1 label, no
  // multi-source aliases; always empty in this context.
  test("aliases is always an empty array — no multi-source aliases in the summary schema", () => {
    assert.deepEqual(normalizeSummaryIntel(summary()).identity.aliases, []);
    assert.deepEqual(normalizeSummaryIntel({ address: "0xbare" }).identity.aliases, []);
    assert.deepEqual(normalizeSummaryIntel(null).identity.aliases, []);
  });
});

describe("normalizeTraceIntel — trace/graph context", () => {
  function edges() {
    return [
      { from: "0xseed", to: "0xbbb", weight: 2.0, block_time: "2026-01-02T00:00:00Z" },
      { from: "0xaaa", to: "0xseed", weight: 5.0, block_time: "2026-01-01T00:00:00Z", usd_value: "12000" },
    ];
  }
  const nodes = [{ id: "0xseed", node_type: "unknown" }, { id: "0xaaa", node_type: "cex" }, { id: "0xbbb", node_type: "unknown" }];

  test("computes graph activity (inflow/outflow/degree/tx count) from edges", () => {
    const intel = normalizeTraceIntel({ address: "0xseed", apiData: null, edges: edges(), nodes });
    assert.equal(intel.volume.inflowEth, 5.0);
    assert.equal(intel.volume.outflowEth, 2.0);
    assert.equal(intel.volume.balanceEth, 3.0);
    assert.equal(intel.activity.txCount, 2);
    assert.equal(intel.activity.inDegree, 1);
    assert.equal(intel.activity.outDegree, 1);
  });

  test("USD inflow only available when every inbound edge carries usd_value", () => {
    const intel = normalizeTraceIntel({ address: "0xseed", apiData: null, edges: edges(), nodes });
    assert.equal(intel.volume.inflowUsd, 12000); // sole inbound edge has usd_value
    assert.equal(intel.volume.outflowUsd, null); // sole outbound edge has none
  });

  test("exposure is computed (non-null) — unlike the summary path", () => {
    const intel = normalizeTraceIntel({ address: "0xseed", apiData: null, edges: edges(), nodes });
    assert.notEqual(intel.exposure, null);
    assert.ok("outbound" in intel.exposure && "inbound" in intel.exposure);
  });

  test("identity/risk default sensibly when apiData is null (DB unavailable / L2_AVAILABLE=false)", () => {
    const intel = normalizeTraceIntel({ address: "0xseed", apiData: null, edges: edges(), nodes });
    assert.equal(intel.identity.label, null);
    assert.equal(intel.identity.category, "unknown");
    assert.equal(intel.risk.score, 0);
    assert.deepEqual(intel.risk.flags, []);
    assert.equal(intel.risk.isSanctioned, false);
    assert.equal(intel.signalsAvailable, true);
  });

  test("maps DB flag keys through the trace flag label table", () => {
    const apiData = { label: "Binance", category: "cex", risk_score: 40, risk_flags: ["mixer_interaction"], is_sanctioned: false, signals: [] };
    const intel = normalizeTraceIntel({ address: "0xseed", apiData, edges: [], nodes: [] });
    assert.equal(intel.risk.flags.length, 1);
    assert.equal(intel.risk.flags[0].label, "MIXER");
    assert.equal(intel.risk.priorityLabel, null); // trace context never sets a priority chip
  });

  test("counterparties is null (not computed client-side) — the summary path is the one that has it", () => {
    const intel = normalizeTraceIntel({ address: "0xseed", apiData: null, edges: [], nodes: [] });
    assert.equal(intel.counterparties, null);
  });

  // NEW: SurfaceConfidence — maps confidence/confidence_source from
  // /api/node/intelligence straight through into the shared shape.
  test("maps confidence and confidence_source when present", () => {
    const apiData = { risk_score: 40, confidence: 0.85, confidence_source: "address" };
    const intel = normalizeTraceIntel({ address: "0xseed", apiData, edges: [], nodes: [] });
    assert.equal(intel.risk.confidence, 0.85);
    assert.equal(intel.risk.confidenceSource, "address");
  });

  test("confidence null when apiData is null (unknown address / DB unavailable)", () => {
    const intel = normalizeTraceIntel({ address: "0xseed", apiData: null, edges: [], nodes: [] });
    assert.equal(intel.risk.confidence, null);
    assert.equal(intel.risk.confidenceSource, null);
  });

  test("confidence null when apiData omits it (older response shape)", () => {
    const apiData = { risk_score: 40 };
    const intel = normalizeTraceIntel({ address: "0xseed", apiData, edges: [], nodes: [] });
    assert.equal(intel.risk.confidence, null);
    assert.equal(intel.risk.confidenceSource, null);
  });

  test("confidence 0 (edge of range) is not coerced to null", () => {
    const apiData = { risk_score: 0, confidence: 0, confidence_source: "label" };
    const intel = normalizeTraceIntel({ address: "0xseed", apiData, edges: [], nodes: [] });
    assert.equal(intel.risk.confidence, 0);
    assert.equal(intel.risk.confidenceSource, "label");
  });

  // NEW: EntityAliases — maps apiData.aliases straight through.
  test("maps aliases when present", () => {
    const apiData = { risk_score: 40, aliases: [{ label: "Binance", source: "etherscan" }, { label: "Binance 14", source: "dune" }] };
    const intel = normalizeTraceIntel({ address: "0xseed", apiData, edges: [], nodes: [] });
    assert.deepEqual(intel.identity.aliases, [{ label: "Binance", source: "etherscan" }, { label: "Binance 14", source: "dune" }]);
  });

  test("aliases empty array when apiData has none or is null", () => {
    assert.deepEqual(normalizeTraceIntel({ address: "0xseed", apiData: { aliases: [] }, edges: [], nodes: [] }).identity.aliases, []);
    assert.deepEqual(normalizeTraceIntel({ address: "0xseed", apiData: null, edges: [], nodes: [] }).identity.aliases, []);
  });

  test("aliases empty array when apiData omits it (older response shape)", () => {
    const apiData = { risk_score: 40 };
    const intel = normalizeTraceIntel({ address: "0xseed", apiData, edges: [], nodes: [] });
    assert.deepEqual(intel.identity.aliases, []);
  });
});

describe("mapSummaryFlags / derivePriorityFromFlags", () => {
  test("prettifies rule names and colors by severity", () => {
    const flags = mapSummaryFlags([
      { rule: "SANCTIONS_HIT", severity: "critical" },
      { rule: "MIXER_INTERACTION", severity: "high" },
      { rule: "LOW_NONCE", severity: "medium" },
      { rule: "OLD_WALLET", severity: "low" },
    ]);
    assert.deepEqual(flags.map((f) => f.label), ["SANCTIONS HIT", "MIXER INTERACTION", "LOW NONCE", "OLD WALLET"]);
    assert.deepEqual(flags.map((f) => f.color), ["#EF4444", "#EF4444", "#FBBF24", "#64748B"]);
  });

  test("priority escalates with flag count/severity, matching ScoreCard's rule", () => {
    assert.equal(derivePriorityFromFlags([]), "LOW");
    assert.equal(derivePriorityFromFlags([{ severity: "medium" }]), "REVIEW");
    assert.equal(derivePriorityFromFlags([{ severity: "high" }]), "ELEVATED");
    assert.equal(derivePriorityFromFlags([{ severity: "high" }, { severity: "high" }]), "HIGH");
    assert.equal(derivePriorityFromFlags([{ severity: "critical" }]), "CRITICAL");
  });
});
