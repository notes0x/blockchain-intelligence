// Unit tests for compareInvestigate.js — pure, no DOM/D3/React.
import { test, describe } from "node:test";
import assert from "node:assert/strict";
import { nextPollAction, hasTimedOut, planRestoredSide, INVESTIGATE_TIMEOUT_MS } from "./compareInvestigate.js";

describe("nextPollAction", () => {
  test("running -> poll", () => {
    assert.equal(nextPollAction({ httpStatus: 200, status: "running" }), "poll");
  });

  test("done -> check-address", () => {
    assert.equal(nextPollAction({ httpStatus: 200, status: "done" }), "check-address");
  });

  test("error -> failed", () => {
    assert.equal(nextPollAction({ httpStatus: 200, status: "error" }), "failed");
  });

  test("cancelled -> failed", () => {
    assert.equal(nextPollAction({ httpStatus: 200, status: "cancelled" }), "failed");
  });

  test("404 (job unknown, e.g. server restart) -> check-address, not failed", () => {
    assert.equal(nextPollAction({ httpStatus: 404 }), "check-address");
  });

  test("transient non-200/non-404 -> poll (retry)", () => {
    assert.equal(nextPollAction({ httpStatus: 500 }), "poll");
  });

  test("network error (no response at all) -> poll", () => {
    assert.equal(nextPollAction({}), "poll");
  });

  test("unrecognized status string -> poll (fail open, not stuck)", () => {
    assert.equal(nextPollAction({ httpStatus: 200, status: "weird" }), "poll");
  });
});

describe("hasTimedOut", () => {
  test("no startedAt -> false", () => {
    assert.equal(hasTimedOut(null), false);
  });

  test("just started -> false", () => {
    const now = 1_000_000;
    assert.equal(hasTimedOut(now - 1000, now), false);
  });

  test("elapsed past the timeout -> true", () => {
    const now = 1_000_000;
    assert.equal(hasTimedOut(now - INVESTIGATE_TIMEOUT_MS - 1, now), true);
  });

  test("exactly at the timeout boundary -> true", () => {
    const now = 1_000_000;
    assert.equal(hasTimedOut(now - INVESTIGATE_TIMEOUT_MS, now), true);
  });

  test("custom timeoutMs is honored", () => {
    const now = 1_000_000;
    assert.equal(hasTimedOut(now - 5000, now, 10_000), false);
    assert.equal(hasTimedOut(now - 15000, now, 10_000), true);
  });
});

describe("planRestoredSide", () => {
  test("has data -> has-data, regardless of a stale in-flight job", () => {
    assert.equal(planRestoredSide({ hasData: true, persistedJob: { jobId: "j1" } }), "has-data");
  });

  test("no data, in-flight job persisted -> resume-poll", () => {
    assert.equal(planRestoredSide({ hasData: false, persistedJob: { jobId: "j1", address: "0xa" } }), "resume-poll");
  });

  test("no data, no persisted job -> idle", () => {
    assert.equal(planRestoredSide({ hasData: false, persistedJob: null }), "idle");
  });

  test("no data, persisted job present but missing jobId -> idle", () => {
    assert.equal(planRestoredSide({ hasData: false, persistedJob: { address: "0xa" } }), "idle");
  });

  test("no args at all -> idle", () => {
    assert.equal(planRestoredSide(), "idle");
  });
});
