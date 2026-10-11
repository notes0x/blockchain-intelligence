import test from "node:test";
import assert from "node:assert/strict";
import { normalizeTokenTriage } from "./tokenTriage.js";

test("missing token triage remains unavailable rather than appearing empty", () => {
  const result = normalizeTokenTriage(null);

  assert.equal(result.status, "unavailable");
  assert.equal(result.reason, "artifact_not_available");
  assert.equal(result.transferEventCount, null);
  assert.deepEqual(result.positions, []);
});

test("available empty event results remain distinct from unavailable data", () => {
  const result = normalizeTokenTriage({
    status: "available",
    transfer_event_count: 0,
    positions: [],
    fetches: [{ address: "0xabc", transaction_type: "erc20" }],
  });

  assert.equal(result.status, "available");
  assert.equal(result.transferEventCount, 0);
  assert.deepEqual(result.positions, []);
});

test("malformed available results fail closed", () => {
  const result = normalizeTokenTriage({
    status: "available",
    positions: [],
  });

  assert.equal(result.status, "unavailable");
  assert.equal(result.reason, "malformed_artifact");
});
