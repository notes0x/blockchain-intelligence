import test from "node:test";
import assert from "node:assert/strict";
import {
  formatEdgeAmount,
  formatEth,
  formatUsd,
  formatDate,
  abbrev,
  abbrevAddr,
} from "./formatters.js";

test("formatters preserve graph amount and node intelligence display formats", () => {
  assert.equal(formatEdgeAmount(0.125), "0.1250 ETH");
  assert.equal(formatEdgeAmount(1500, "USDC"), "1.5K USDC");
  assert.equal(formatEth(0.125), "0.1250 ETH");
  assert.equal(formatEth(1500), "1.50K ETH");
  assert.equal(formatUsd(2500, 2), "$2.50K");
  assert.equal(formatUsd(2500), "$2.5K");
});

test("formatters handle missing values consistently", () => {
  assert.equal(formatEth(null), "—");
  assert.equal(formatUsd("not-a-number"), "—");
  assert.equal(formatDate(null), null);
  assert.equal(abbrev(""), "—");
  assert.equal(abbrevAddr(""), "");
});

test("address formatters retain their panel-specific ellipsis conventions", () => {
  const address = "0x1234567890123456789012345678901234567890";
  assert.equal(abbrev(address), "0x1234…7890");
  assert.equal(abbrevAddr(address), "0x1234···7890");
});
