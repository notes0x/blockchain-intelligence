// Unit tests for investigateResult.js — mocks global fetch (no DOM/D3/React).
// Regression coverage for the restart-survival fix: a job_id from the
// in-memory `jobs` dict can 404 after a server restart even though the
// investigation_summary.json artifact is still on disk; fetchInvestigationSummary
// must fall back to the address-keyed route in that case.
import { test, describe, afterEach } from "node:test";
import assert from "node:assert/strict";
import { fetchInvestigationSummary } from "./investigateResult.js";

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
