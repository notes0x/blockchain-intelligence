// Unit tests for investigateResult.js — mocks global fetch (no DOM/D3/React).
// Regression coverage for the restart-survival fix: a job_id from the
// in-memory `jobs` dict can 404 after a server restart even though the
// investigation_summary.json artifact is still on disk; fetchInvestigationSummary
// must fall back to the address-keyed route in that case.
import { test, describe, afterEach } from "node:test";
import assert from "node:assert/strict";
import {
  addWebEvidenceToCase,
  compareWebIntelligence,
  fetchInvestigationSummary,
  getResultMetadata,
  reviewWebContradiction,
  reviewWebMention,
  runWebIntelligence,
} from "./investigateResult.js";

const originalFetch = global.fetch;
afterEach(() => { global.fetch = originalFetch; });

function mockFetch(responses) {
  let call = 0;
  global.fetch = async (url) => {
    const r = responses[call++];
    if (!r) throw new Error(`unexpected extra fetch call to ${url}`);
    return { ok: r.ok, json: async () => r.body, _url: url };
  };
}

describe("fetchInvestigationSummary", () => {
  test("job_id route succeeds -> returns its JSON, no fallback call", async () => {
    const calls = [];
    global.fetch = async (url) => { calls.push(url); return { ok: true, json: async () => ({ address: "0xa" }) }; };
    const result = await fetchInvestigationSummary({ jobId: "job-1", address: "0xa" });
    assert.deepEqual(result, { address: "0xa" });
    assert.deepEqual(calls, ["/api/investigate/result/job-1"]);
  });

  test("stale job_id (404 after restart) falls back to the address route", async () => {
    const calls = [];
    global.fetch = async (url) => {
      calls.push(url);
      if (url.includes("/by-address/")) return { ok: true, json: async () => ({ address: "0xa", fromDisk: true }) };
      return { ok: false, json: async () => ({ error: "job not found" }) };
    };
    const result = await fetchInvestigationSummary({ jobId: "stale-job", address: "0xa" });
    assert.deepEqual(result, { address: "0xa", fromDisk: true });
    assert.deepEqual(calls, ["/api/investigate/result/stale-job", "/api/investigate/result/by-address/0xa"]);
  });

  test("no jobId -> goes straight to the address route", async () => {
    mockFetch([{ ok: true, body: { address: "0xb" } }]);
    const result = await fetchInvestigationSummary({ address: "0xb" });
    assert.deepEqual(result, { address: "0xb" });
  });

  test("address route returns null (never investigated) -> resolves to null, not an error", async () => {
    mockFetch([{ ok: true, body: null }]);
    const result = await fetchInvestigationSummary({ address: "0xnever" });
    assert.equal(result, null);
  });

  test("neither jobId nor address -> resolves to null without fetching", async () => {
    let called = false;
    global.fetch = async () => { called = true; return { ok: true, json: async () => ({}) }; };
    const result = await fetchInvestigationSummary({});
    assert.equal(result, null);
    assert.equal(called, false);
  });

  test("network error on job_id fetch still falls back to address route", async () => {
    let call = 0;
    global.fetch = async (url) => {
      call++;
      if (call === 1) throw new Error("network down");
      return { ok: true, json: async () => ({ address: "0xc" }) };
    };
    const result = await fetchInvestigationSummary({ jobId: "job-x", address: "0xc" });
    assert.deepEqual(result, { address: "0xc" });
  });

  test("both routes fail -> resolves to null", async () => {
    global.fetch = async () => ({ ok: false, json: async () => ({}) });
    const result = await fetchInvestigationSummary({ jobId: "job-y", address: "0xd" });
    assert.equal(result, null);
  });
});

describe("getResultMetadata", () => {
  test("reads canonical metadata and normalizes message arrays", () => {
    const metadata = getResultMetadata({
      schema_version: "1.0",
      result_type: "wallet_investigation",
      result_id: "investigation:ethereum:0xa",
      status: "completed",
      generated_at: "2026-09-24T20:00:00Z",
      request: { address: "0xa" },
      warnings: [{ code: "STALE", message: "Cached result" }],
      errors: null,
      evidence: { status: "partial" },
      web_intelligence: { status: "not_requested" },
    });
    assert.deepEqual(metadata, {
      schemaVersion: "1.0",
      resultType: "wallet_investigation",
      resultId: "investigation:ethereum:0xa",
      status: "completed",
      generatedAt: "2026-09-24T20:00:00Z",
      request: { address: "0xa" },
      warnings: [{ code: "STALE", message: "Cached result" }],
      errors: [],
      evidence: { status: "partial" },
      webIntelligence: { status: "not_requested" },
    });
  });

  test("returns null for missing or legacy payloads without inventing status", () => {
    assert.equal(getResultMetadata(null), null);
    assert.deepEqual(getResultMetadata({ address: "0xa" }), {
      schemaVersion: null,
      resultType: null,
      resultId: null,
      status: null,
      generatedAt: null,
      request: null,
      warnings: [],
      errors: [],
      evidence: null,
      webIntelligence: null,
    });
  });
});

describe("runWebIntelligence", () => {
  test("posts an explicit address research request", async () => {
    let request;
    global.fetch = async (url, options) => {
      request = { url, options };
      return { ok: true, json: async () => ({ status: "empty", mentions: [], summary: null }) };
    };
    const result = await runWebIntelligence({
      address: "0xabc",
      chain: "ethereum",
      resultId: "investigation:ethereum:0xabc",
      relatedAddresses: ["0xdef"],
    });

    assert.equal(result.status, "empty");
    assert.equal(request.url, "/api/investigate/web-intelligence");
    assert.deepEqual(JSON.parse(request.options.body), {
      address: "0xabc",
      chain: "ethereum",
      result_id: "investigation:ethereum:0xabc",
      related_addresses: ["0xdef"],
    });
  });

  test("attaches a reported source snapshot to a case", async () => {
    let request;
    global.fetch = async (url, options) => {
      request = { url, options };
      return { ok: true, json: async () => ({ id: 14, artifact_type: "web_evidence" }) };
    };
    const mention = {
      evidence_id: "ev-1",
      title: "Incident report",
      url: "https://news.example/report",
      snippet: "A reported excerpt.",
      source_type: { code: "journalism", label: "Established journalism" },
      relevance: { code: "direct", label: "Direct mention" },
    };

    const result = await addWebEvidenceToCase({
      caseId: 4,
      address: "0xabc",
      chain: "ethereum",
      mention,
    });

    assert.equal(result.artifact_type, "web_evidence");
    assert.equal(request.url, "/api/cases/4/artifacts");
    assert.deepEqual(JSON.parse(request.options.body), {
      artifact_type: "web_evidence",
      ref_id: "0xabc",
      payload: {
        evidence_id: "ev-1",
        chain: "ethereum",
        title: "Incident report",
        source_url: "https://news.example/report",
        source_type: mention.source_type,
        relevance: mention.relevance,
        snippet: "A reported excerpt.",
        claim_status: "reported",
      },
    });
  });

  describe("reviewWebMention", () => {
    test("posts an append-only relevance disposition", async () => {
      let posted;
      global.fetch = async (url, options) => {
        posted = { url, body: JSON.parse(options.body) };
        return { ok: true, json: async () => ({ disposition: "relevant" }) };
      };

      const result = await reviewWebMention({
        evidenceId: "ev-1",
        address: "0xabc",
        disposition: "relevant",
      });

      assert.equal(result.disposition, "relevant");
      assert.equal(posted.url, "/api/investigate/web-intelligence/review");
      assert.deepEqual(posted.body, {
        evidence_id: "ev-1",
        address: "0xabc",
        chain: "ethereum",
        disposition: "relevant",
        notes: "",
      });
    });
  });

  test("reviewWebContradiction posts a decision for both sources and case context", async () => {
    let posted;
    global.fetch = async (url, options) => {
      posted = { url, body: JSON.parse(options.body) };
      return {
        ok: true,
        json: async () => ({ disposition: "not_a_contradiction", case_id: 12 }),
      };
    };

    const result = await reviewWebContradiction({
      evidenceAId: "ev-a",
      evidenceBId: "ev-b",
      address: "0xabc",
      chain: "ethereum",
      disposition: "not_a_contradiction",
      resultId: "investigation:ethereum:0xabc",
      caseId: 12,
    });

    assert.equal(result.case_id, 12);
    assert.equal(
      posted.url,
      "/api/investigate/web-intelligence/contradiction-review",
    );
    assert.deepEqual(posted.body, {
      evidence_a_id: "ev-a",
      evidence_b_id: "ev-b",
      address: "0xabc",
      chain: "ethereum",
      disposition: "not_a_contradiction",
      result_id: "investigation:ethereum:0xabc",
      case_id: 12,
    });
  });

  test("compareWebIntelligence only posts selected persisted evidence IDs", async () => {
    let posted;
    global.fetch = async (url, options) => {
      posted = { url, body: JSON.parse(options.body) };
      return { ok: true, json: async () => ({ status: "none_found" }) };
    };

    const result = await compareWebIntelligence({
      evidenceIds: ["ev-a", "ev-b"],
      address: "0xabc",
      chain: "ethereum",
    });

    assert.equal(result.status, "none_found");
    assert.equal(posted.url, "/api/investigate/web-intelligence/compare");
    assert.deepEqual(posted.body, {
      evidence_ids: ["ev-a", "ev-b"],
      address: "0xabc",
      chain: "ethereum",
    });
  });
});
