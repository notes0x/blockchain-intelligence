import test from "node:test";
import assert from "node:assert/strict";
import {
  balanceSheetStatusFields,
  formatBalanceSheetAmount,
} from "./balanceSheetDisplay.js";

test("balance-sheet amount formatting agrees with the legacy ETH display", () => {
  assert.equal(formatBalanceSheetAmount(1.5, undefined, "ETH"), "1.50000 ETH");
  assert.equal(formatBalanceSheetAmount(0.01, 26, "ETH"), "0.01000  (~$26 USD) ETH");
});

test("unavailable balances remain explicit rather than formatting as zero", () => {
  assert.equal(formatBalanceSheetAmount(null, undefined, "ETH"), null);
  assert.deepEqual(
    balanceSheetStatusFields({
      status: "unavailable",
      reconciliation_status: "unavailable",
      current_balance: null,
    }, {
      balance_status: "unavailable",
    }),
    {
      Status: "unavailable",
      "Reconciliation Status": "unavailable",
      "History Range": "unknown (legacy result)",
      "Opening Balance Block": "unavailable",
      "Opening Balance Status": "unavailable",
      "End Balance Snapshot Block": "unavailable",
      "Current Balance Status": "unavailable (RPC)",
    },
  );
});

test("coverage, provenance, and residual caveats are surfaced", () => {
  assert.deepEqual(
    balanceSheetStatusFields({
      status: "partial",
      reconciliation_status: "partial",
      coverage: {
        start_block: 100,
        end_block: 200,
        opening_balance_block: 99,
        opening_balance_status: "available",
        balance_snapshot_block: 200,
      },
      provenance: { source: "Etherscan txlist + txlistinternal; RPC" },
      residual_scope_note: "Residual may include unindexed native ETH activity.",
    }),
    {
      Status: "partial",
      "Reconciliation Status": "partial",
      "History Range": "100–200",
      "Opening Balance Block": 99,
      "Opening Balance Status": "available",
      "End Balance Snapshot Block": 200,
      Source: "Etherscan txlist + txlistinternal; RPC",
      "Residual Scope": "Residual may include unindexed native ETH activity.",
    },
  );
});

test("legacy summaries without coverage fail closed in the display", () => {
  assert.deepEqual(balanceSheetStatusFields({}), {
    Status: "partial",
    "Reconciliation Status": "partial",
    "History Range": "unknown (legacy result)",
    "Opening Balance Block": "unavailable",
    "Opening Balance Status": "unavailable",
    "End Balance Snapshot Block": "unavailable",
  });
});
