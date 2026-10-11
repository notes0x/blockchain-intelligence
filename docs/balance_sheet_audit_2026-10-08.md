# Wallet Investigation Balance-Sheet Audit

**Date:** October 8, 2026
**Status:** Critical accuracy blocker; audit only, no implementation changes made
**Scope:** Native ETH balance-sheet calculations, ETH direction handling, recipient
classification, counterparty totals, and dashboard display

## Handoff — read before taking the next roadmap item

This is an important product correctness issue. The current balance sheet is
not yet a dependable reconciliation ledger. **The next agent must fix and
verify the findings below before moving forward to the next roadmap feature.**
Do not close this blocker because the UI renders, tests pass unrelated to this
path, or the balance sheet happens to show a small residual for one wallet.

The roadmap links to this audit in its mandatory agent guidance, current-status
snapshot, and immediate work order. Implement the repair as a focused,
test-driven accuracy change. Do not combine it with unrelated roadmap work.

## Current calculation

The balance sheet is built in `WalletInvestigator.get_balance_sheet()` in
`wallet_investigator.py`.

- `total_received` is the sum of normal incoming ETH value and internal
  incoming ETH value.
- `fees_paid` sums `gasUsed × gasPrice` for normal transactions whose top-level
  sender is the investigated address.
- Successful normal outgoing transaction values are grouped by the direct
  recipient's address category: CEX, DeFi, bridge, mixer, or unknown.
- `current_balance` is the latest native balance read by the configured RPC.
- `unaccounted` is calculated as
  `total_received - normal_outflows - fees_paid - current_balance`.
- `accounted_pct` is the known-category normal outflows divided by
  `total_received`. It measures the share sent to recognized labels; it is not
  a reconciliation percentage.

The raw transaction data is normalized in `DataNormalizer.normal_txs()` and
`DataNormalizer.internal_txs()`. Top funders and recipients are aggregated in
`WalletInvestigator.get_counterparties()`, then rendered through the text
report and structured dashboard summary.

## Findings

### Critical — the reconciliation omits successful internal ETH outflows

Internal ETH inflows are included in `total_received`, but internal outflows
are not subtracted or categorized. Contract-mediated native-ETH transfers
from the investigated address can therefore appear as unexplained residuals.
The volume panel already reports internal ETH in and out, but the balance-sheet
formula does not use internal ETH out.

**Required:** Include successful internal ETH outflows in both the reconciliation
and destination categorization, without double-counting normal transaction
value or trace rows.

### Critical — failed rows can be included as received ETH

Normal incoming rows are summed without filtering `isError`. Internal rows
are also summed without filtering failure status, and `DataNormalizer`
currently discards the internal error field. A reverted transaction or failed
internal call must not contribute a value transfer. Fees from a failed
top-level transaction are still a real sender cost and should remain counted.

The counterparty aggregation similarly does not exclude failed normal
transactions, so failed rows can inflate funder/recipient amounts and counts.

**Required:** Preserve success/failure state for internal transactions and
apply success filtering consistently to transfer amounts, while retaining
fees paid for failed top-level transactions.

### Critical — RPC balance failure becomes a success-shaped zero

`get_identity()` retries its live balance read and then uses `0.0` as fallback.
The warning in console output does not prevent the returned report and
dashboard from presenting that numeric value as a real current balance.

**Required:** Keep unavailable balance distinct from a confirmed zero; propagate
an explicit warning/error or unavailable status to the structured result.

### High — Etherscan fetch failures can look like empty history

`EtherscanClient._paginate()` treats a non-list result as completion without
validating response status/message. Etherscan documents that status `0` may
represent either no records or an error. If an error payload is treated as
empty data, downstream metrics can display zeros without communicating that
the investigation is incomplete.

**Required:** Distinguish valid empty responses from API errors, rate limits,
malformed responses, and incomplete pagination. Expose fetch completeness in
the investigation result and do not label incomplete figures as reconciled.

### High — fetched history and current balance can refer to different scopes

Investigation supports a `start_block`, but compares the returned partial
flows with the latest on-chain balance. A partial-history flow sum cannot
reconcile with a live balance unless the opening balance at the beginning of
that history window is included. Record caps and pagination limitations can
create the same mismatch.

**Required:** Either reconcile complete history from a known zero/opening
balance, or obtain an opening balance at the history boundary and clearly
record the exact end-block balance snapshot. If neither is available, present
the result as partial activity, not an account reconciliation. Ensure normal
and internal fetch pagination both report whether their full requested range
was retrieved.

### High — direct recipient labels are incomplete for service flows

Outgoing categorization relies on an exact category label for the normal
transaction's direct `to` address. An EOA call into a router is categorized by
the router's label; native ETH transferred through internal calls is
currently omitted; an unlabeled service falls into “unknown.” This does not
reliably identify the ultimate economic destination or the protocol involved.
ERC-20 transfers and swap assets are not native ETH and should not be silently
treated as ETH flows.

**Required:** Report the actual native-ETH movement endpoints available from
normal transactions and successful internal traces. Keep “transaction call
target” distinct from “ETH value recipient” where they differ. Classify only
using evidenced labels and preserve an explicit unknown category. Do not imply
that token-only DeFi, bridge, or mixer calls represent an ETH transfer.

### High — counterparties are normal-transaction-only and include failures

Top funders/recipients aggregate normal transaction values by direct `from`
and `to`. They omit internal ETH transfers and currently do not filter failed
normal transactions. For contract wallets, the figures can miss actual ETH
counterparties. The report and dashboard also rank lists differently: the
summary helper explicitly sorts by ETH amount, while the text report consumes
the interaction-sorted counterparty table.

**Required:** Define counterparties as native-ETH value-transfer relationships,
aggregate successful normal and internal transfers consistently, and rank by
the displayed ETH amount on every surface. If useful, expose call-target
interactions separately from ETH value counterparties.

### Medium — “Accounted For” label overstates what is measured

`accounted_pct` divides known CEX/DeFi/bridge/mixer outflows by total receipts.
Unknown outflows are excluded from the numerator even though they are included
in the outflow subtraction. Thus `0.0%` can mean “no outflow recipient had a
recognized category,” not “zero value could be accounted for.” It is not the
percentage of inflows reconciled.

**Required:** Rename/redefine it as a known-destination share, or implement a
separate true reconciliation/completeness metric with documented numerator,
denominator, and coverage. Never show partial or unavailable data as 0%.

### Medium — fixed ETH decimal formatting hides small nonzero values

The structured dashboard summary formats ETH fields to five decimals.
Nonzero transfers below the rounding threshold can appear as `0.00000`.
The text and dashboard paths also use different precision for some fields.

**Required:** Preserve full numeric values in structured data and use a
consistent display policy that makes small nonzero values visible (for example
significant digits or a precision/rounding tooltip). A displayed zero must not
conceal a nonzero amount.

### Medium — USD values are not comparable between panels

Normal transaction volume USD values are enriched using prices per
transaction, while balance-sheet USD values use the ETH price at the last
normal transaction. The screenshot shows materially different dollar totals
for the same ETH volume as a result.

**Required:** Clearly label the valuation basis and timestamp. Prefer
transaction-time USD valuations for transaction sums, or explicitly label
balance-sheet USD as a last-transaction spot-price estimate. Do not imply the
two are equivalent valuations.

## Recommended implementation order

1. **Make source completeness and failures explicit.** Validate Etherscan
   status/message and response shapes; track completeness for normal and
   internal fetches; distinguish empty data, failed fetch, capped history, and
   partial history. Replace success-shaped RPC balance fallback with an
   explicit unavailable value and structured warning.
2. **Normalize transfer validity and precision.** Preserve `isError` and
   transaction/trace identifiers for internal rows; use exact integer/decimal
   wei conversion rather than lossy floating conversion where practical. Apply
   status filtering to all transfer aggregation while retaining actual fees
   from failed top-level transactions.
3. **Define a coherent reconciliation scope.** Choose and document complete
   history or bounded-history reconciliation with opening balance. Obtain
   current/end balance at a known block and make history coverage visible.
   Reconcile incoming and outgoing successful normal plus internal movements
   against fees and balance without duplication. Preserve residuals as useful
   diagnostics, not proof by themselves of an API data gap.
4. **Unify value-transfer classification and counterparties.** Aggregate
   successful native-ETH movements from the same canonical transfer rows.
   Keep call targets distinct from actual ETH recipients. Apply consistent
   categorization and amount-based top-N ranking to CLI, structured output,
   and dashboard.
5. **Correct metric labels and display.** Separate known-destination share,
   data coverage, and reconciliation residual; disclose unavailable/partial
   states; retain small nonzero values in the UI; disclose USD valuation basis.
6. **Add regression fixtures before marking complete.** Cover the acceptance
   tests below using deterministic synthetic records; no live API dependency
   should be needed for unit tests.

## Acceptance criteria

- A confirmed zero balance is distinguishable from an RPC read failure in CLI,
  JSON summary, and dashboard.
- A valid no-transactions response is distinct from API error, bad payload,
  rate limit, and partial/capped history.
- Failed normal and internal rows never count as ETH inflows or counterparties;
  failed top-level transaction fees are still included in fees paid.
- Successful internal ETH in **and** out appear in volume and the appropriate
  reconciliation/counterparty calculations.
- EOA-to-EOA, EOA-to-contract, contract-to-EOA, and contract-to-contract
  native-ETH transfers are handled, including zero-value contract calls that
  transfer tokens but no ETH.
- Service categories derive from the actual movement/call evidence and labels;
  unknown recipients remain visible, and labels do not claim a token flow is
  native ETH.
- Top funder and recipient amounts and rankings match across text and
  dashboard views and include the explicitly documented transfer scope.
- Partial history cannot be presented as a complete ledger reconciliation;
  balance snapshots have a known block/scope.
- The reconciliation residual is tested with a known synthetic ledger where
  inflows, internal movements, fees, and end balance are all specified.
- Small nonzero ETH values do not display as zero without an explicit
  precision indication.
- USD fields state and consistently follow a declared valuation basis.

## Etherscan references

- [Get Normal Transactions By Address (`txlist`)](https://docs.etherscan.io/api-reference/endpoint/txlist) — documents normal transaction `value` in wei, `gasUsed`, `gasPrice`, receipt status, and `isError`.
- [Get Internal Transactions by Address (`txlistinternal`)](https://docs.etherscan.io/api-reference/endpoint/txlistinternal) — documents internal transfer `value` in wei, trace identifiers, call types, and `isError`.
- [Get Native Balance for an Address (`balance`)](https://docs.etherscan.io/api-reference/endpoint/balance) — documents the returned native balance in wei and latest/specific block tags.

Etherscan is the source for these endpoint field semantics; the product must
still independently make completeness and reconciliation scope explicit.

## Resolution status

**Implementation:** Steps 1–6 were implemented in separate commits on the
wallet-balance-sheet-fix feature branch. The implementation is offline-tested;
it did not add ERC-20 token-triage behavior or the excluded multi-hop
pagination change.

**Tested acceptance criteria:**

- confirmed zero versus unavailable balance in CLI, JSON, and dashboard
  formatting;
- valid empty, API-error, malformed, rate-limited, and capped history states;
- failed normal/internal transfer exclusion while failed top-level fees remain;
- successful internal inflows/outflows, exact trace identity, and exact
  normal/root-trace duplicate suppression;
- normal and internal native-ETH movements, contract creation, self-transfer,
  zero-value call targets, and WETH wrap/unwrap as native ETH only;
- known versus unknown destination handling and amount-based counterparty
  rankings;
- partial/unavailable history and missing snapshots preventing a reconciled
  status;
- exact synthetic-ledger residual and wei values;
- visible small nonzero ETH values and explicit USD valuation basis/time.

Final offline validation:

| Check | Baseline | Final |
|---|---:|---:|
| Python suite (`python -m pytest tests/ -q`) | 690 passed | 728 passed |
| API endpoints (`python -m pytest tests/test_api_endpoints.py -q`) | 232 passed | 232 passed |
| Frontend (`cd dashboard/frontend && npm test`) | 144 passed | 150 passed |
| Frontend production build | Passed | Passed; existing >500 kB chunk warning |

Acceptance tests are deterministic and do not require live API calls.

**Still unverified:** provider-side history completeness across wallets and
production deployment parity. Live-wallet behavior and historical RPC reads
have now been exercised on four Ethereum addresses, including block 0 and
block 24,783,700, but this small sample does not establish general provider or
RPC behavior. Etherscan free-tier access was not used for implementation; the
rate-limited operational checks below use the existing client. Keep the
roadmap blocker open until provider-dependent conditions are independently
established.

**Operational spot-check (October 10, 2026):** A live Ethereum investigation
of `0xe8b6e5c8433dddf68a2ee968393e25e40f1c169e` fetched normal history from
block 0 through block 26,163,223 (69 records) and an empty internal-history
response over the same range. The configured RPC returned an available zero
opening balance at block 0 and the closing balance at block 26,163,223.
Received value was `185905010212774168042` wei, outflows were
`140847469666344536917` wei, sender fees were `225230094067337` wei, and the
closing balance was `45057315316335563788` wei; recomputation gives exactly
zero residual. Values and status matched the saved investigation, apart from
the later end block. The overall investigation status was `partial`, and
Etherscan marked pagination complete while explicitly leaving
`provider_completeness_verified` false for both endpoints. The terminal report
and structured summary agreed on the amounts and block scope.

**Dashboard surface check (October 10, 2026):** the same wallet was submitted
through the running local dashboard in a separate run ending at block
26,163,294. The rendered balance sheet showed received
`185.905010212774168042 ETH`, outflows `140.847469666344536917 ETH`, fees
`0.000225230094067337 ETH`, closing balance `45.057315316335563788 ETH`, and
zero residual. The dashboard showed 69 normal transactions, empty internal
history, and local recipient-label coverage `0 / 15`. The CLI operational run
ended at block 26,163,223, so these were separate live snapshots; both
surfaces' displayed amounts and statuses agreed with their respective
structured run data. The investigation remained `partial` because provider
completeness was unverified.

This establishes successful spot-checks for one wallet only; it does not
establish Etherscan provider-side completeness or broader-wallet behavior.
Dashboard formatter regression tests passed (7 tests), the production
frontend build passed with its existing large-chunk advisory, and the targeted
Python source, transfer, and summary suites passed (62 tests); the full suites
were not rerun for these spot-checks. A production deployment was not
exercised. The roadmap blocker therefore remains open.

**Additional wallet checks (October 11, 2026):** two addresses from the saved
April 1 flagged-wallet data were checked over blocks
24,783,700–26,169,557/26,169,561 using the Python investigation pipeline's
text report and structured JSON summary. Normal history was deliberately
capped at 100 rows; this cap was reached for both wallets, so neither result
claims a complete ledger or computes a reconciliation residual.

| Wallet | Normal / internal history | Opening balance | Received | Outflows | Fees | Closing balance | Result |
|---|---|---:|---:|---:|---:|---:|---|
| `0x8e5a…f743` | 100 / 0; normal partial, internal empty | 13,072,087,843,444 wei at block 24,783,700 | 188,774,571,228,090,763,009 wei | 188,774,304,066,166,546,609 wei | 257,104,015,508,144 wei | 43,543,159,405,440 wei | `partial`; residual unavailable |
| `0xa9ac…4573` | 100 / 79; normal partial, internal available | 64,790,063,343,094,839,403,887 wei at block 24,783,700 | 314,606,756,646,320,258,734 wei | 339,878,946,800,000,000,000 wei | 2,331,740,734,509,478 wei | 38,555,212,281,747,133,655,337 wei | `partial`; residual unavailable |
| `0x72b6…f628` | 32 / 1; both pagination-complete | 0 wei at block 0 | 11,523,192,830,237,730,562 wei | 11,521,236,135,349,431,385 wei | 1,956,694,888,299,177 wei | 0 wei | Balance sheet `reconciled`, 0 wei residual; investigation remains `partial` |

The third wallet's known-bridge outflow was 4,232,232,344,642,681,677 wei.
Its arithmetic identity is exact: opening + received − outflows − fees −
closing = 0 wei. Both endpoint pagination states were complete for the
requested range, but `provider_completeness_verified` remained false for both;
therefore the overall investigation correctly remained `partial`.

The opening historical RPC reads succeeded at the requested start block; all
end snapshots were pinned to their respective recorded end blocks. For both
capped runs, the text report and generated `investigation_summary.json` agree
on amounts, blocks, and `partial` status. The prior saved flagged-wallet CSV
contains scan-window `total_eth_observed` values (5.960903 ETH and 404.808751
ETH respectively), not prior balance-sheet summaries; no comparable
before CLI/JSON balance-sheet snapshot exists for these two wallets.

For bounded execution, ENS resolution was disabled on the label enricher; the
local static/supplement labels remained available. No dashboard request or
production deployment was exercised for these three wallets. The legacy
ERC-20 history call also reported 1,000 rows despite a requested 100-row cap;
this does not affect the native-ETH balance-sheet rows above and is not fixed
by this audit. Provider-side Etherscan completeness remains unverified for
every endpoint. These checks broaden operational evidence to four wallets,
but do not close the roadmap blocker.

### Follow-up — manual recipient labels (October 10, 2026)

Review of the saved investigation CSVs and summary found three unique native
ETH recipients: `0x4c6a8d0c26a3567f79caf6adc976a7d92c15256f`
(5,908.216779551079 ETH), `0xb3dd4fe6369c63a18c6db0af8c2a88c843a82d5a`
(2,811.194995334490 ETH), and `0x83d9f3d4fa51a2ccb5edc2435967a331804e7af9`
(365.075482435282 ETH). Etherscan currently displays the first as
`Fake_Phishing4309467` / a poisoning address and the latter two as Binance
deposit addresses. The local `known_labels_supplement.json` entries record the
source URL, retrieval date, confidence, and category; the poisoning-label
confidence describes Etherscan's displayed warning, not independent
attribution.

The report now shows unique labeled-recipient coverage separately from known
destination share, and separates high-risk-labeled ETH outflows from truly
uncategorized outflows. This additive follow-up is covered by offline
regression tests. The manually reviewed labels are stored with their evidence
in the tracked supplement file. The status in the roadmap remains pending
operational validation. These labels are a local, manually maintained subset;
the tool does not automatically retrieve or mirror Etherscan's address labels.
