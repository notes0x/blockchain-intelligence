import { test, afterEach } from "node:test";
import assert from "node:assert/strict";
import { addWorkflowArtifact, createCase } from "./workflowArtifacts.js";

const originalFetch = global.fetch;
afterEach(() => { global.fetch = originalFetch; });

test("posts a self-contained workflow snapshot to the selected case", async () => {
  let request;
  global.fetch = async (url, options) => {
    request = { url, options };
    return { ok: true, json: async () => ({ id: 12 }) };
  };

  const result = await addWorkflowArtifact({
    caseId: 4,
    artifactType: "monitor_alert",
    refId: "ALERT-000001",
    payload: { address: "0xabc", chain: "ethereum" },
  });

  assert.equal(request.url, "/api/cases/4/artifacts");
  assert.equal(request.options.method, "POST");
  assert.deepEqual(JSON.parse(request.options.body), {
    artifact_type: "monitor_alert",
    ref_id: "ALERT-000001",
    payload: { address: "0xabc", chain: "ethereum" },
  });
  assert.deepEqual(result, { id: 12 });
});

test("surfaces API errors instead of reporting a successful save", async () => {
  global.fetch = async () => ({
    ok: false,
    json: async () => ({ error: "payload.chain is required" }),
  });
  await assert.rejects(
    addWorkflowArtifact({
      caseId: 4, artifactType: "triage_result", refId: "0x1", payload: {},
    }),
    /payload\.chain is required/,
  );
});

test("creates a case with the investigation wallet and chain", async () => {
  let request;
  global.fetch = async (url, options) => {
    request = { url, options };
    return { ok: true, json: async () => ({ id: 23, title: "Investigation case" }) };
  };

  const result = await createCase({
    title: " Investigation case ",
    description: "  Follow this wallet ",
    seedAddress: "0xABCDEF",
    seedChain: " Ethereum ",
    priority: "HIGH",
  });

  assert.equal(request.url, "/api/cases");
  assert.deepEqual(JSON.parse(request.options.body), {
    title: "Investigation case",
    description: "Follow this wallet",
    seed_address: "0xabcdef",
    seed_chain: "ethereum",
    priority: "HIGH",
  });
  assert.equal(result.id, 23);
});

test("surfaces errors when creating an investigation case", async () => {
  global.fetch = async () => ({
    ok: false,
    json: async () => ({ error: "title is required" }),
  });
  await assert.rejects(
    createCase({ title: "" }),
    /title is required/,
  );
});
