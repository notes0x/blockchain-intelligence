import test from "node:test";
import assert from "node:assert/strict";
import { claimSelectionsForDraft, splitDraftClaims } from "./signalWorkflow.js";

test("sentence splitting preserves decimals and thread claim boundaries", () => {
  assert.deepEqual(
    splitDraftClaims("1/2: Wallet A received $2.5M. More activity followed.\n2/2: The source is Etherscan."),
    [
      "Wallet A received $2.5M",
      "More activity followed.",
      "The source is Etherscan.",
    ],
  );
});

test("citation selections survive only unchanged claim text", () => {
  const saved = [
    { text: "Wallet A received 10 ETH.", evidence_ids: ["E-AMOUNT"] },
  ];
  assert.deepEqual(
    claimSelectionsForDraft("Wallet A received 10 ETH.", saved)[0].evidence_ids,
    ["E-AMOUNT"],
  );
  assert.deepEqual(
    claimSelectionsForDraft("Wallet A received 11 ETH.", saved)[0].evidence_ids,
    [],
  );
});
