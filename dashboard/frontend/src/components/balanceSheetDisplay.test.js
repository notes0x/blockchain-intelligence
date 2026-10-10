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

test("small nonzero wei amounts remain visible in balance-sheet displays", () => {
  assert.equal(
    formatBalanceSheetAmount(1e-18, undefined, "ETH", "1"),
    "0.000000000000000001 ETH",
  );
  assert.equal(
    formatBalanceSheetAmount(1, undefined, "ETH", "1000000000000000000"),
    "1.00000 ETH",
  );
});

test("a confirmed zero remains distinct from an unavailable balance", () => {
  assert.equal(
    formatBalanceSheetAmount(0, undefined, "ETH", "0"),
    "0.00000 ETH",
  );
  assert.equal(formatBalanceSheetAmount(null, undefined, "ETH", null), null);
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
      usd_valuation_basis: "ETH spot estimate",
      usd_valuation_status: "available",
      usd_valuation_timestamp: "2026-10-08T12:00:00Z",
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
      "USD Valuation Basis": "ETH spot estimate",
      "USD Valuation Status": "available",
      "USD Valuation Timestamp": "2026-10-08T12:00:00Z",
      "Residual Scope": "Residual may include unindexed native ETH activity.",
    },
  );
});

test("label coverage is shown separately from known-destination share", () => {
  assert.deepEqual(
    balanceSheetStatusFields({
      labeled_recipient_addresses: 3,
      recipient_addresses_total: 3,
      recipient_label_coverage_pct: 100,
      recipient_label_coverage_basis: "Fetched ETH destinations",
    }),
    {
      Status: "partial",
      "Reconciliation Status": "partial",
      "History Range": "unknown (legacy result)",
      "Opening Balance Block": "unavailable",
      "Opening Balance Status": "unavailable",
      "End Balance Snapshot Block": "unavailable",
      "Labeled Recipient Addresses": "3 / 3 (100.0%)",
      "Label Coverage Scope": "Fetched ETH destinations",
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
