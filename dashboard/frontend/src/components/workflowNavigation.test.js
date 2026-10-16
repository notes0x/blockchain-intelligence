import { test } from "node:test";
import assert from "node:assert/strict";
import { investigationIntent } from "./workflowNavigation.js";

test("known source chain is preserved for automatic investigation launch", () => {
  assert.deepEqual(
    investigationIntent("  0xAbC  ", " Polygon "),
    { address: "0xAbC", chain: "polygon", autoRun: true },
  );
});

test("legacy source without chain keeps the address but requires analyst choice", () => {
  assert.deepEqual(
    investigationIntent("0xAbC", null),
    { address: "0xAbC", chain: null, autoRun: false },
  );
});
