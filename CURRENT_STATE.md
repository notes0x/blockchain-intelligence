# Current State — October 17, 2026

## Latest verification — October 17, 2026

The latest complete Python run passed **844 tests** (one existing
`websockets.legacy` deprecation warning). The dashboard API suite passed **298
tests**. The frontend suite passed **160 tests**, and the Vite production
build succeeded with its existing large-chunk advisory. These are offline
checks; no live database migration, deployment, or push was performed.

The focused offline regression command was previously run on
`agents/wallet-balance-sheet-fix-implementation`:
`python -m pytest tests/test_token_triage.py tests/test_balance_sheet_transfers.py -q`
passed: **38 tests passed**. This confirms the token-triage and native
balance-sheet regression tests in that command only; it is not a rerun of the
full token-triage or balance-sheet operational validation.

**Signal deletion controls (October 12, 2026):** the Signals tab supports
permanently deleting selected signals or clearing the full `signal_events`
table, including ignored/published signals outside the current view. The
full-table action requires typing `DELETE ALL SIGNALS` and then confirming.
Signal reviews and Phase 7 workflow events associated with deleted signals are
also deleted; related activity-log rows are preserved but detached, and saved
case-artifact snapshots remain. The API transaction locks and deletes the requested records, and the
endpoint tests cover single, selected, full-table, invalid, missing, unavailable
Layer 2, and rollback cases. No live database deletion has been performed by
this feature implementation; existing database contents were not altered.

**Monitor alert deletion controls (October 16, 2026):** Monitor now supports
deleting one alert via its ID, deleting selected rows, or clearing the active
CSV after typing `DELETE ALL MONITOR ALERTS` and confirming. Archive CSVs and
monitor cursor/state are preserved. A shared OS file lock coordinates the
dashboard rewrite with monitor writes and rotation; a sidecar sequence keeps
IDs unique after rows are removed. The API deletion cases pass offline tests,
including checks that archived files, cursor data, and the sequence are
preserved. A running pre-change monitor process must be restarted before using
the delete controls so its logger uses the shared lock and durable sequence.

**Triage result deletion controls (October 16, 2026):** the Triage tab now
supports per-address selected deletion across both manual and automatic
triage logs, plus a separately confirmed full clear. It preserves monitor
alerts/state and investigation outputs. Manual and automatic triage writes and
dashboard deletion share a file lock; paired-file rewrites are staged and
rolled back on replace errors. In-flight triage runs may finish and write new
results after deletion. The offline API deletion tests, full Python suite,
frontend tests, and production build pass.

**Phase 7 implementation (October 16, 2026):** the Signals dashboard now
provides a deterministic structured report with stable, chain-aware evidence
references; editing; sentence-level evidence links; analyst attestation;
approval/rejection; workflow history; and recording an externally published
URL/time. Unsupported numeric claims and drafts without current evidence-linked
analyst review cannot be approved. Approval does not set `published_at`, and
the system never publishes automatically. CLI approval follows the same
review gate. `signal_workflow_events` is added to the fresh-install schema and in migration
`007_signal_draft_workflow.sql`; apply that migration before using the workflow
on an existing database. The migration was not applied to a live database in
this change. Structured reports and lexical checks do not prove semantic truth
or upstream provider completeness; the analyst must review the source and
attribution.

**Phase 8 initial increment (October 16, 2026):** automatic monitor triage now
uses the shared `triage_alert_store` CSV append path for both of its existing
outputs, serializing the writes with the same cross-process lock used by
manual triage and the dashboard. The files, data, CLI, and UI remain unchanged.
The targeted triage regression tests passed **33 tests**, and the full Python
suite passed **820 tests**. This is a safe consolidation seam; the CLI's
deduplicate/replace behavior and the dashboard's normalized CSV reader remain
separate, and no Phase 8 cleanup or migration is complete.

**Phase 9 initial implementation (October 2026):** the dashboard now has
case-artifact types for monitor alerts, triage results, and investigation
summaries, plus active-case attach controls for those records and signals.
New monitor alerts and triage CSV rows record their chain. Existing monitor
CSV headers are upgraded by appending an empty chain column without dropping
old rows; legacy triage rows remain chain-unassigned. Investigation and trace
navigation carries known chain context, and rows without chain provenance do
not auto-run an investigation. Offline verification now passes **844 Python
tests** and **160 frontend tests**, and the production frontend build succeeds
with the existing large-chunk advisory. This work remains in progress: the
database migration has not been applied to any live database, and the workflow
has not been validated against a database-backed or browser-driven end-to-end
session.

The native-ETH balance sheet now has operational evidence from four Ethereum
wallets. For the original wallet, CLI and local-dashboard runs matched their
own structured results. Two additional flagged wallets were checked through
text and JSON with a 100-normal-row cap; both remained `partial` with residual
unavailable, and text/JSON agreed. A fourth, low-activity wallet returned 32
normal and one internal record and reconciled to zero wei, while the overall
investigation remained `partial` because provider completeness was unverified.
These checks do not establish full provider completeness, dashboard parity for
the additional wallets, or production deployment behavior.

A bounded live ERC-20 triage run was also completed against the saved
Ethereum wallet fixture over blocks 0–26,163,294, with the seed capped at 250
records and at most two token-balance queries. It returned 135 transfer
events and 29 contract positions; two latest-balance reads succeeded and 27
positions were not eligible for a balance read. The result reported
`bounded_range_provider_unverified`; neither provider-side event completeness
nor the account-wide Etherscan quota was established. The balance-sheet
implementation remains in place, but provider-side history completeness and
broader wallet reliability remain unverified; results must continue to be
reported as `partial` where completeness is not established.

A read-only aggregate of persisted `signal_reviews` found 15 review rows for
14 distinct signals. Latest labels are 9 useful and 5 noisy, across only two
patterns; all reviewed signals are in the highest score band. This supports
preliminary case review, not representative precision/recall evaluation or
score calibration; no scoring thresholds were changed.

The token-trace summary now appends a tested caveat that metadata flags do not
establish token authenticity, victim impact, or sender intent. The CLI now
uses the neutral `Token metadata review at` label and prefers
`token_metadata_review_addresses`, falling back to the legacy
`spoof_token_addresses` field for older result objects. The legacy structured
field remains for compatibility. The separate chain-monitor spoof-alert
wording was not changed or validated; see the token-triage audit.

**Trace summary and price-failure regression (October 11, 2026):** the focused
multi-hop suite passes (**68 tests**). Coverage includes neutral output
wording and compatibility fallback, plus preservation of a qualifying ETH
edge with an unknown USD value when the price provider fails.

The latest trace work is committed as `c43c303`, `be7b2fd`, `dc33def`,
`2191f3a`, and `31c4891`; no push or merge was performed. Section 13 records
the updated scope: these targeted tests improve trace regressions but do not
complete Phase 3 or establish provider completeness, and Phase 4 still needs
broader analyst review evidence.

## Current handoff — move to Phase 6

Phase 6 has begun with a tested export-provenance increment: investigation and
trace PDFs now receive an adjacent unsigned SHA-256 manifest containing the
artifact size/digest, generation time, report type, and lowercase
chain/address. Seven tests cover manifest generation on both PDF paths,
verification of intact/tampered artifacts, digest and size, identity
normalization, traversal rejection, missing-artifact failure, and explicit
export failure when manifest storage fails. The manifest can detect a modified
PDF only when the sidecar itself is trusted;
it is not signed, does not prove source completeness, and is not a cryptographic
seal. Durable case attachment, source/input provenance, and an independently
verifiable seal remain open Phase 6 work.

The native-ETH balance-sheet fix was checked for one live wallet through CLI
and dashboard surfaces; their values and statuses agreed for their respective
runs, which ended at different blocks. The investigation remained `partial`.
This does not establish Etherscan history completeness, broader-wallet
reliability, or deployed production parity.

Two further saved flagged wallets were exercised on October 11 through the
text-report and JSON-summary pipeline with a 100-normal-row cap. Both had
available historical opening and end-block balances, hit the normal-history
cap, and remained `partial` with residual unavailable. Text and JSON amounts
matched. This broadens fail-closed operational evidence to three wallets but
does not establish provider completeness or dashboard parity for the two new
wallets. See the additional checks in the balance-sheet audit.

A fourth low-activity wallet returned 32 normal and one internal record with
pagination exhausted. Its fetched ledger reconciled to zero wei, but the
investigation remained `partial` because Etherscan provider completeness was
not verified. This is arithmetic evidence, not proof that the provider
returned every movement.

ERC-20 triage retains fetched events by event identity, computes exact
chain/wallet/contract positions, batch-prices by contract, ranks material
flow/net candidates before querying `tokenbalance`, and writes separate
all-event and candidate outputs. The API and `TraceTab` expose event counts,
raw/net units, gross-flow estimates, counterparties, explicit fetch coverage,
candidate/exclusion reasons, price and balance states, and request budgets.
Missing or malformed artifacts or a run with no ERC-20 fetch show
`unavailable`, not an empty result. Stale prices are not used for USD
valuation. The latest token-balance query uses Etherscan's `latest` tag and is
not block-pinned to history; USD is an estimate at current price.

**Validation actually run in this worktree:** the complete Python suite passed
(759), the focused triage/trace/API/contract suites passed (338, including
233 API endpoint tests), frontend tests passed (154), modified Python modules
compiled, and the Vite production build succeeded with the pre-existing
large-chunk advisory. A bounded live token-provider trace has now been run;
the 38-test focused offline regression run also passed. Etherscan transfer
completeness and total account-wide API quota remain unverified. The
token-specific daily limit meters only this feature's balance queries.

See [the token-triage audit](./docs/erc20_token_triage_audit_2026-10-09.md)
for acceptance coverage and limitations. Two bounded live runs were made:
one fetched 100 ERC-20 events and reached the configured local cap; another
fetched 135 events over a block-bounded range and successfully queried two
candidate balances at `latest`. These verify selected runtime paths only, not
complete history or same-block balances. No remote push was performed during
the October 11 verification pass. Current Section 13 work has moved to the
Phase 6 analyst-workflow/reporting gap rather than extending the same trace
fixture set. PDF digest manifests now exist, but durable case-linked exports,
source/input provenance, independently trusted signing, sealed reports, and
broader export validation remain open.

## Historical handoff — October 10, 2026: balance-sheet merge and label coverage

The native-ETH balance-sheet accuracy implementation (audit steps 1–6) and
the manual recipient-label coverage follow-up were merged into local `main` in
`3b6b329`. The merge and follow-up documentation changes are local only; no
push or deployment was performed. One live-wallet spot-check is now complete,
but the balance-sheet blocker remains open pending provider-side history
completeness, validation across more wallets, and actual production surface
parity.

**Live operational spot-check:** A rate-limited Ethereum run for
`0xe8b6e5c8433dddf68a2ee968393e25e40f1c169e` covered block 0 through
26,163,223 (69 normal transactions; internal history returned empty).
Historical RPC reads returned an available 0-wei opening snapshot at block 0
and an available closing snapshot at the fetched end block. Received
`185905010212774168042` wei; outflows `140847469666344536917` wei; sender fees
`225230094067337` wei; closing balance `45057315316335563788` wei; residual
`0` wei. Terminal text and structured summary matched. The investigation was
`partial`, while the balance sheet was `reconciled`: Etherscan pagination
reported complete but provider completeness was not verified. This is evidence
of arithmetic agreement for this response, not proof that the provider
returned every on-chain movement. The dashboard's specific live rendering was
not exercised.

**Saved-wallet review:** For `0xe8b6e5c8433dddf68a2ee968393e25e40f1c169e`,
the saved summary and CSVs reconcile 185.905010212774168042 ETH received
against 140.847469666344536917 ETH sent, 0.000225230094067337 ETH in sender
fees, and a 45.057315316335563788 ETH closing balance: the exact residual is
zero wei. The overall investigation status is `partial`; Etherscan
`txlist`/`txlistinternal` provider completeness is unverified. Therefore,
`reconciled` means the recorded flows match the balance snapshot, not that
every possible source of ETH movement was captured.

**Label coverage limitation:** Recipient coverage measures matches against
the local static labels and manual supplement; it does not fetch Etherscan
nametags. Three checked recipients in an earlier saved wallet were manually
labelled with sourced metadata. The separate wallet above had 0/15 recipients
matching local labels; that is not evidence that none have external labels.
Check addresses individually and add supported labels to the supplement
before treating a recipient as identified.

**Spoof-token wording finding (not changed):** The trace detector flags every
non-ASCII token symbol as spoofed, then labels an outbound-only sender as
having “distributed fake tokens to victims.” The saved transfer rows support
that symbols were non-ASCII and tokens were sent outward; they do not by
themselves establish fake-token status, victims, or operator intent. Treat the
alert as a heuristic and the “victims” assertion as unsupported pending a
separately scoped wording/detection fix.

**Validation recorded:** implementation Python suite baseline 690 and final
728 passed; API tests 232 passed at baseline and final; frontend tests 144
baseline and 150 after the balance-sheet change (151 after the manual-label
follow-up); production build passed with the existing large-bundle advisory.
For this operational check, 62 targeted Python tests and 7 targeted dashboard
formatter tests passed, and the production build passed with the same advisory.
No full suite was rerun for the spot-check.

## Historical handoff — October 6, 2026

The Monitor tab now has a wallet-address search field. It searches the alert
records returned by the existing `/api/alerts` endpoint, case-insensitively,
across each alert's serialized fields; this includes matched addresses,
counterparties, and sender/recipient data where present. It filters the
currently loaded alert feed and works with the existing alert-type, ETH, and
date filters. The Monitor feed continues polling every 10 seconds unless
paused. This is a client-side feed filter, not a new server-side search API.

The search change was committed as `cca8cd9 feat(monitor): add wallet search
to alert feed` and merged to local `main` in `7265c44`. The October 6
documentation update was merged in `9e58294`; local `main` is now two commits
ahead of `origin/main`, and neither commit has been pushed. The user confirmed
the search appeared and worked after the production frontend bundle was
rebuilt and the page was hard-refreshed.

**Validation actually run for the Monitor search:**
- Frontend tests passed.
- `cd dashboard/frontend && npm run build` succeeded; Vite reported its
  existing non-blocking large-bundle advisory.
- `git diff --check` passed.
- The built bundle was verified to contain the search control and was served
  by the local dashboard. The user visually confirmed the result.
- No dedicated automated test was added for the new search interaction.

## Latest implementation — Chain-aware Layer 1 labels (October 6, 2026)

The chain-aware helper existed but the Layer 1 investigator and tracer were
still using the address-only `LabelEnricher`. Both entry points now use an
additive `ChainAwareLabelEnricher`: unqualified static labels remain Ethereum
labels, while non-Ethereum labels are resolved only from exact
`chain:address` supplement keys. The implementation also applies that scope
to trace graph fallback labels, mixer risk checks, and cluster risk tainting.
The Ethereum lookup behavior and the NodeClassifier halt sequence are
preserved. The base `LabelEnricher` remains available with its legacy,
Ethereum-default behavior for compatibility.

**Validation actually run:**
- All 648 Python tests pass, including new tests for chain selection,
  cross-chain no-leak behavior, cluster taint, and NodeClassifier halting.
- The multi-hop suite passes all 55 tests. Phase 3 fixtures cover cumulative
  sub-threshold ETH transfers, the inclusive ETH threshold boundary, a
  temporally plausible router path with unverified fund continuity, and a
  router path with contradictory timestamps that is not marked
  temporally-plausible. An anonymized analyst-reviewed fixture also covers
  repeated exact-amount in/out transfers as a candidate route without asserting
  fund continuity.
- `wallet_investigator.py` and `multi_hop_tracer.py` compile; `git diff --check`
  passes.
- One existing `websockets.legacy` deprecation warning remains.

The Layer 1 code is included in feature-branch commit `c408deb`; it has not
been merged into `main` or pushed.

## Latest dashboard implementation — Signal score explanation (October 6, 2026)

The Signals detail panel now renders the saved `context_json.score_factors`
under **WHY THIS SCORE**. Positive and negative rule factors use distinct
colors, malformed/missing factors are filtered, and older signals without
stored factors show an explicit “Score rationale was not saved” state. The
panel also clarifies that the score is rule-based and is not a probability or
confidence estimate. No scoring weights or signal records were changed.

**Validation actually run:**
- `cd dashboard/frontend && npm test` passed.
- `cd dashboard/frontend && npm run build` succeeded with the existing
  non-blocking large-bundle advisory.
- The generated bundle contains the new score explanation section;
  `git diff --check` passes.
- The user visually confirmed in the feature worktree that factors render,
  positive and negative factors are distinguishable, and the score disclaimer
  is visible. No signal without saved factors was available in the current
  dataset, so the missing-rationale state was not visually exercised; it
  remains explicitly handled by the UI.

The score-explanation JSX is included in feature-branch commit `c408deb`; it
is not in `main` and has not been pushed.

## Signals wallet lifecycle window (October 6, 2026)

The first empty-state correction still used a rolling 30-day window ending
today. The user reported that every signal showed no lifecycle data. A
read-only check of the configured database confirmed that the displayed signal
batch was created on June 10; its event times are more than 30 days before
October 6, so a wall-clock-relative window correctly returned no rows but did
not provide useful context for those historical signals.

The lifecycle API now accepts an `at` timestamp and aggregates detected
exchange signals in the 30 days ending at the selected signal’s
`block_time` (falling back to `created_at`). Results are cached separately per
signal and chain, so selecting another event for the same wallet cannot reuse
a summary anchored to a different date. The UI names the period as 30 days
before the signal. It remains a detected-signal summary, not a complete
on-chain transaction history.

**Validation actually run:**
- Full Python suite: 648 passed, with one existing
  `websockets.legacy` deprecation warning.
- `tests/test_api_endpoints.py`: 229 passed, including the anchored time
  range, wallet-specific aggregation, chain filtering, invalid timestamp,
  and empty-result cases.
- A read-only check against the configured database confirmed the eight
  inspected June signals now return 1–12 matched events in their
  signal-relative windows.
- Frontend tests and Vite production build passed; Vite retains its existing
  non-blocking large-bundle advisory.
- `python -m py_compile dashboard/app.py` and `git diff --check` passed.
- The updated lifecycle display still needs visual confirmation in the
  feature-worktree dashboard. Restart Flask so it loads the API change, then
  refresh the Signals page.

These lifecycle changes are included in feature-branch commit `c408deb`; they
are not in `main` or pushed.

**Current remaining priorities:**
1. Advance Phase 6 report/export provenance and chain-of-custody coverage,
   starting with a bounded, testable export-manifest capability.
2. Continue Phase 3 trace-accuracy work with additional false-positive
   scenarios and analyst-reviewed fixtures. The new route amount/time matching
   is candidate evidence only; do not infer fund continuity or change
   thresholds based on synthetic tests alone.
3. Collect more independent Phase 4 analyst reviews before estimating signal
   quality or changing score thresholds. The configured database review
   sample is still too narrow for calibration.
4. Keep the web-evidence workflow bounded; do not resume AI-comparison work
   unless the user asks.

The October 6 criterion-by-criterion review of Phases 1–4 is recorded in
`PRODUCT_ROADMAP.md`. It is a repository/code/test review, not a fresh live
database or deployment audit; partial and unverified items remain open.

**Phase 4 feedback-data check (October 6, 2026):** a read-only aggregate
against the configured database found 396 signal events and two review events
covering one distinct signal. Its latest disposition is noisy. This sample is
not sufficient for precision/recall estimates, score-band comparisons, or
threshold calibration; collect more independent analyst reviews first.

**Phase 3 analyst-reviewed trace (October 6, 2026):** the user supplied a
GEXF/GraphML export and matching normal, internal, and ERC-20 CSVs for a prior
Ethereum run. The analyst judged the repeated high-value flow worth
investigating. In the normal-transfer CSV, 70 of 73 high-value incoming
transfers had an exact-amount outgoing counterpart within 13.2 minutes (67
within 10 minutes); they involve two upstream and two downstream counterparties.
This is a temporally compelling candidate, not proof the same funds continued
through the wallet. The analyst also confirmed the tiny repeated transfers are
not the main investigative signal. The 1,000-row internal-transfer CSV
contains only 1e-10 and 1e-11 ETH incoming records from four senders; treat its
coverage as potentially capped rather than complete. ERC-20 entries span 108
contracts and often use ETH-like token symbols, which are not trusted as asset
identity without contract verification. The graph export also has blank
labels/classifications and zero node ETH totals, so it is not self-sufficient
for provenance or attribution.

## Latest Trace improvement — Adjacent and unlabeled amount/time candidates

Exchange-path reports identify exact positive-amount matches across each pair
of adjacent route edges when asset identity is available and the outgoing
transfer is not earlier than the incoming transfer. The general trace result
also scans directed two-edge paths regardless of endpoint labels, so unlabeled
wallet/contract paths can surface the same candidate evidence without being
exchange routes. This scan is capped at 1,000 paths and retains at most 100
candidate paths; the CLI reports scan or display truncation and prints at most
ten candidate paths with up to two examples each. Native ETH uses the
native-asset marker; ERC-20 comparisons require the same contract address.
Incomplete transaction evidence remains `unknown`, while observed non-matches
are distinct from missing data. Exact amount/time matches are leads only and
never change `fund_continuity: unverified`.

By default, matching uses the trace-direction graph. Pass
`--include-seed-opposite-direction-candidates` (or set
`include_seed_opposite_direction_candidates=True` in the API) to add the
seed's opposite-direction native, internal, and significant legitimate token
transfers to a matching-only graph. This does not alter BFS expansion, the
returned trace graph, or its CSV. The candidate result identifies the scope as
`trace_direction_plus_opposite_seed_edges`. This lets a forward run compare
transfers into the seed with its observed outflows; it does not add opposite-
direction activity at downstream hops.

**Trace completeness reporting:** results now include per-address/per-type
record counts, the local record limit, whether that local limit was reached,
and why a transfer type was not fetched. Reaching the configured BFS cap is
reported as *possible* truncation; it does not assert that more records exist.
Trace fetches use explicit Etherscan `page`/`offset` requests at 1,000 records
per page for normal transactions, internal transactions, and ERC-20 transfers.
This addresses the prior page-1-only fetch behavior without changing the
existing investigator paginator. Reaching the configured BFS cap is still
reported as *possible* truncation, not proof that additional records exist.
The local cap is shared across pages; each extra page consumes API quota and is
rate-limited. The client stops on a short or empty page, and fails explicitly
on malformed results, API errors, or a repeated page that adds no records.
Exact 1,000- or 10,000-record totals are no longer treated as suspected
boundaries because the trace client now requests following pages. Results
remain unverified for provider-level completeness. Candidate reporting counts
paths whose transaction evidence is unknown separately from observed
non-matches; local caps warn that candidate results may be incomplete. “No
candidates observed” is explicitly not presented as proof that no matching
flows exist. API exceptions continue to raise rather than being converted into
a success-shaped partial result.

**Trace pagination implementation:** mocked tests cover subsequent pages,
empty-page exhaustion, exact local caps, overlapping-page deduplication,
repeated-page and malformed-response protection, API error propagation, and all
three trace endpoint wrappers. No live API call was made; provider-side
completeness therefore remains unverified.

**Validation:** all 672 Python tests pass, including page continuation,
exhaustion, deduplication, malformed responses, API failures, local caps,
provider-completeness caveats, skipped fetches, and unknown-candidate cases.
`py_compile` and `git diff --check` pass. The supplied October 6 trace
predates this page-based fetch implementation. No live API calls were made;
the pagination changes and documentation updates remain uncommitted in the
current feature worktree.

## Historical handoff — October 2, 2026

Local `main` includes merge commits `b3894d2` and `ab91b6a`. The latter brings
in commit `40b045a test: cover exchange route evidence and cutoff`, adding
fixtures that confirm exchange routes consist of observed transaction-backed
edges and exclude destinations beyond the requested hop cutoff. No production
logic changed in this increment.

Merge `b3894d2` brings in three earlier commits from the feature branch:

- `14a5911 feat: back off after public search rate limits` — honors bounded
  `Retry-After` cooldowns, suppresses repeated provider requests, continues
  serving fresh cached evidence, and explains throttling in the Investigate UI.
- `b146c4d refactor: isolate Tavily behind search provider interface` — adds
  `WebSearchProvider` and a Tavily adapter while preserving existing behavior.
- `5808597 test: add trace classification safety fixtures` — regression tests
  for known infrastructure halts, unknown contracts, volume-probe failure,
  and successful high-volume classification.

The roadmap merge conflict was resolved by retaining Phase 4's completed
status and incorporating the Phase 3 trace evidence and chain-aware identity
updates. Merge commit `200ac0e` includes the chain-aware identity implementation
from `5e851a9`. Migration 006 has now been applied to the configured local
`onchain_intel` database after a backup and successful disposable-clone test.

**Validation actually run:**
- After merge, all 625 Python tests passed; all 144 frontend tests passed and
  `npm run build` succeeded. The build reports the existing non-blocking
  large-bundle warning.
- Migration 006 succeeded on a disposable clone restored from the backup and
  on the configured local PostgreSQL 16.15 database. Verification confirmed
  the new composite primary/unique keys and chain-aware label foreign key, with
  existing table row counts retained.
- A private pre-migration database dump was saved under session storage; it was
  not added to the repository.
- One existing `websockets.legacy` deprecation warning appears in Python tests.
- The merge and documentation commits were pushed to `origin/main` at
  `9597b62`.

**Current roadmap status:** Phase 5's four safety exit criteria have coverage
for citations, non-promotion of reported leads, non-blocking visible failures,
and prompt-injection/unsupported-output handling. The provider interface
currently has only a Tavily implementation. Provider cooldown state is
process-local, so separate Flask workers do not share it. Phase 3 has new
classification-safety fixtures, but its broader path-quality exit criteria
remain incomplete; the fixtures do not themselves change production behavior.

## Implementation history — Chain-aware address identity

The Phase 1–2 audit confirmed that the `addresses` table treated a bare
address as globally unique even though it already stored a chain. This could
conflate the same EVM address on Ethereum, Polygon, or Arbitrum. The current
implementation changes the canonical identity to `(chain, address)` and adds
migration `db/migrations/006_chain_aware_address_identity.sql`.

Chain scope is now carried through entity/address resolution, enrichment jobs,
signal idempotency and activity history, Ethereum-scoped Dune/classifier work,
the dashboard's address lookups and label writes, signal joins, trace node
intelligence, and the CEX/DEX reference-table keys. Provider calls use the
requested Etherscan chain ID only for Ethereum, Polygon, and Arbitrum; the
existing funder heuristic remains Ethereum-only. Static `KNOWN_LABELS` are
treated as Ethereum-only in the trace dashboard so an Ethereum attribution
does not leak to a same-address node on another chain.

The migration preserves existing rows, backfills legacy label/job chains,
normalizes chain names, and replaces address-only keys and transaction
deduplication constraints. It passed on a disposable restored clone and was
applied to the configured local PostgreSQL 16.15 `onchain_intel` database.
The implementation was merged and pushed to `origin/main` in `1c9b40c`; row
counts and key/FK constraints were verified after migration.

## Follow-up — chain-scoped watchlist and supplemental lookup

Watchlist entries now carry chain identity and are independently addressable;
legacy version-1 entries without chain metadata load as Ethereum. Signal
scoring and dashboard watchlist CRUD use the event/request chain, while the
Ethereum-only `chain_monitor.py` filters its injection and hot-reload to
Ethereum records. The Signals tab passes chain to watchlist check/add/remove.

Dashboard trace node labels and categories use chain-aware supplement
resolution: Ethereum uses unqualified keys and other chains use
`chain:address`. There is no fallback from an unknown other-chain address to
an Ethereum label. At the October 2 handoff, the Layer 1 investigator and
multi-hop classifier still used address-only static lookup; see the October 6
implementation section above for the follow-up.

**Validation:** the complete Python suite passes (632 tests); all 144
frontend tests pass and the production build succeeds with its existing
large-bundle advisory. Modified Python modules compile and `git diff --check`
passes. Implementation commit `c789303` was merged into `main` at `d612339`
and pushed to `origin/main` as recorded in the October 2 handoff.

**Historical remaining chain gap (October 2):** Layer 1 wallet-investigation
and multi-hop classification still used address-only static label lookups.
This gap is addressed in the October 6 implementation section above, pending
merge and integration in `main`.

## Implementation history — Exchange route chronology

The trace review found that paths to exchange endpoints were assembled from
observed address-to-address edges but could lack a plausible temporal ordering.
Exchange-route results now include `chronology_status`, `chronology_start`,
`chronology_end`, and `chronology_evidence` fields. The evidence lists the
specific observed transaction hash (when available), directed edge, and
timestamp chosen for the nondecreasing candidate sequence, plus the observed
amount and asset for that transaction. Amounts remain per-edge observations;
they are not compared or presented as a continuous balance across the route.

- `temporally_plausible` means the available edge timestamps admit at least
  one nondecreasing sequence along the route;
- `not_supported` means all required edge timestamps were available but no
  such sequence exists;
- `unknown` means a route edge has missing or incomplete timestamp evidence.

This is a consistency check only: it neither removes routes nor proves that
the same funds moved through each address. The existing `total_eth` remains
gross edge transfer volume, with unverified fund continuity documented in its
metadata and CLI explanation. Peel-chain output is likewise described as a
topology candidate, not proof of intent.

**Validation:** all 43 tests in `tests/test_multi_hop_tracer.py` pass, and
`multi_hop_tracer.py` compiles. The base chronology change is committed as
`11b0a45`, auditable evidence in `b0620a7`, and per-edge amount/asset display
in `371bfeb`.

## Peel-chain candidate evidence

Added `assess_peel_chain_evidence()` as an additive helper for auditing
topology candidates from `detect_peel_chain()`. It reports transaction hashes
and observed amounts/assets per edge, and reports forwarding-wallet activity
against the existing 10-transaction threshold. A synthetic service-wallet
fixture confirms that an above-threshold intermediate is explicitly surfaced
even when the path is linear. Hash presence is reported as evidence availability,
not completeness; neither this helper nor the detector establishes intent or
fund continuity.

The trace result now carries `peel_chain_evidence` and the count of excluded
cyclic nodes. CLI output displays each candidate's path, intermediate activity
status, edge transaction records (up to three per edge), and an explicit
warning that topology does not prove intent or continuous fund identity.
Strongly connected components are excluded before invoking the existing
detector so cycles cannot cause its predecessor walk to loop indefinitely.
Excluded cycle count is surfaced; candidates adjacent to removed cyclic nodes
are individually marked. The legacy detector remains unchanged.

**Validation:** all 47 tests in `tests/test_multi_hop_tracer.py` pass, and
`multi_hop_tracer.py` compiles. The implementation is committed on
the feature branch and is included in the pending merge to `main`.

The chain-aware address identity implementation and migration status are
recorded above. Continue with migration preflight, then review the remaining
Phase 1–2 gaps, including chain scope for the file-backed watchlist and Layer 1
supplemental label sources.

## Background implementation notes

## Handoff summary — October 1, 2026

The feature branch `agents/i-want-you-to-take-a-look-at` was fast-forward
merged into local `main` and brings two implementations:

1. **Shared dashboard formatting helpers** (`cb712da refactor: share dashboard formatting helpers`)
   — centralized ETH, USD, date, and address formatting across 6+ component surfaces; reduces
   duplication and ensures consistency.

2. **Analyst signal feedback** (`a136d5d feat: add analyst signal feedback`)
   — append-only `useful` / `noisy` reviews in the Signals detail panel; feedback is saved
   as history and restored when signals reload; feedback does not change detector scores.
   Migration: `db/migrations/005_signal_reviews.sql`.

The latest product change introduces signal calibration: analysts can now mark detected
signals useful or noisy **from the Signals detail panel**. These reviews are stored
append-only and retrieved on reload. The feature closes a Phase 4 gap (analyst feedback loop
for signal quality).

Validation on merged `main`: **217 Python API tests passed**, **144 frontend tests
passed**, and the Vite production build succeeded. The user confirmed both features are
visible and functional on the live dashboard.

**Signal feedback workflow:** select a signal in **Signals** tab, scroll to the
**ANALYST FEEDBACK** section in the right-hand detail panel, and choose **✓ USEFUL**
or **⚠ NOISY**. The button color and border highlight the current saved choice.
Feedback is append-only (only the latest choice is displayed), does not change
the signal's score or pattern, and persists across browser sessions.

**Implementation details:**
- Backend: `POST /api/signals/<id>/review` appends to `signal_reviews` table;
  `GET /api/signals` returns the latest `analyst_feedback` disposition via a
  `LEFT JOIN LATERAL` subquery.
- Frontend: `SignalDetail` component accepts `onReview` callback; `handleReview`
  POSTs disposition and updates local state; error handling shows feedback failures.
- Database: `signal_reviews` table is append-only with `UNIQUE` constraint on
  `(signal_id, created_at DESC, id DESC)` index for fast latest-lookup;
  `ON DELETE RESTRICT` prevents accidental signal deletion.
- Tests: 8 new test cases cover useful/noisy feedback, invalid dispositions,
  missing signals, L2 unavailability, and database errors.

The feedback feature addresses **Priority 4 — Signal quality and calibration**:
it provides a mechanism for analysts to tag signals as true/false positives
without deleting or hiding them, enabling historical evaluation of detector
false-positive and false-negative rates.
The analyst-feedback feature is complete; do not make further comparison changes
or require another comparison retest unless the user reopens this area. Keep
both the rejected and successful runs documented as variable live outcomes;
the rejected run is not a “no conflicts” result, and the successful candidates
are not verified contradictions. The separate “Excerpt selection: rejected”
message applies to search-time quotation selection, not comparison.

## Historical next actions — October 2, 2026
1. Continue Phase 3 trace-accuracy work with path-level false-positive fixtures.
2. Keep `CURRENT_STATE.md` and `PRODUCT_ROADMAP.md` updated after each
   implementation, recording validation actually run and merge/push state.

To resume in a new chat, read `CURRENT_STATE.md`, `PRODUCT_ROADMAP.md`,
`CANONICAL_CONTRACTS.md`, and `INVESTIGATION_OUTPUT_SPEC.md`; verify the
current branch and worktree before editing. Continue in the user-selected
worktree, and do not switch branches, merge, or push unless requested.

**Progress-maintenance instruction:** update this handoff section and the
relevant roadmap status after each implementation turn/result—include commit
or merge state, tests/builds actually run, current validation gaps, and the
next concrete action. Never describe a change as merged or pushed unless
verified.

## Historical completed-work notes
- Watchlist system (watchlist.py singleton, watchlist.json, signal_engine
  floor score 75, chain_monitor hot-reload every 30 blocks, Flask CRUD API,
  WatchButton.jsx in SignalsTab, Watch + Label in TraceGraph context menu)
- 586 Python tests and 141 frontend tests passing; Vite production build succeeds
- Manual Public Intelligence and comparison workflow confirmed working live by
  the user after merge to `main`
- Source links in extracted quotations and comparison candidates point to the
  original report
- Comparison prompt has conservative same-fact/scope/timeframe criteria;
  automated suite passes, but live precision impact remains unverified
- Graph enhancements: right-click menu, edge labels, category filters,
  node tooltips, risk indicators — all already built before this session

## Historical priority notes — October 1, 2026
The scope audit and live PostgreSQL reconciliation are complete. Canonical
contracts are documented in `CANONICAL_CONTRACTS.md`, implemented additively
in `core/contracts.py`, and now exposed by investigation summaries and
multi-hop trace results without removing legacy dashboard fields. The
contradiction-review workflow is durable, including append-only analyst
decisions. Migrations
`db/migrations/001_canonical_evidence.sql`,
`db/migrations/002_evidence_reviews.sql`,
`db/migrations/003_web_evidence_case_artifacts.sql`, and
`db/migrations/004_web_contradiction_reviews.sql` are applied to the local
database. The evidence store contains nine web mention records from the
analyst's latest search. `core/evidence.py` provides result-linked,
append-only persistence and analyst dispositions.

The first bounded web-intelligence service is now available in
`core/web_intelligence.py`. It supports exact-address searches, result
deduplication, explicit provider failure states, and persistence of public
mentions as `reported` evidence. It is not yet enabled by default in the
investigation CLI and does not perform identity confirmation.

The service is now reachable from the Investigate UI through the explicit
`PUBLIC INTELLIGENCE` action and the
`POST /api/investigate/web-intelligence` route. It remains opt-in and displays
compact source cards with a report-details dialog, publisher-type labels, and
explainable direct/related/contextual/no-detail relevance categories. The
PUBLIC INTELLIGENCE action is styled as a prominent amber button. These
relevance categories are text-based heuristics, not credibility scores or
claim verification.
Search considers up to 20 Tavily results, then prioritizes classified Tier 1–6
publisher domains over unclassified results. It displays 10 initially and
reveals five more per click, up to the 20-result ceiling. Tier identifies
publisher category, not claim truth.
Only results whose title, provider excerpt, or returned source text contains
the exact target address are displayed and persisted. Candidates with no
retrievable source text are suppressed; the UI reports verification as
incomplete instead of claiming no sources exist.
Search results now include a deterministic citation-backed summary with
`reported` claim status. Optional model-assisted excerpt selection is disabled
by default and only permits exact quotes from persisted snippets with valid
evidence IDs;
excerpts remain `reported` and require analyst review. Fresh mentions are
cached in PostgreSQL for six hours. A mention is shown only when the exact
address appears in its title, provider excerpt, or returned source text; an
address appearing only in the URL does not qualify. The UI distinguishes
checked searches with no exact matches from candidates whose source text could
not be verified. It can append relevant, not-relevant, and follow-up
dispositions; these do not change identity labels.
Saved mentions can be attached to the active case as `web_evidence` artifacts,
using the persisted source snapshot and linking evidence to the case. Model
assistance remains limited to exact excerpt selection; contradiction
resolution, full-page retrieval, and paraphrased claim summaries remain future
work. The excerpt-selection prompt explicitly treats source text as untrusted.
Adversarial tests verify that prompt-injection text cannot induce fabricated
quotes or override source citations and `reported` claim status.

The opt-in AI screen flags *possible* cross-source contradictions from
persisted snippets. It now runs only after the analyst explicitly clicks
**RUN AI COMPARISON**; public mention search does not trigger that comparison.
The endpoint accepts persisted evidence IDs and reloads the source snippets
server-side. It requires exact quotes tied to two distinct evidence IDs,
displays both citations for analyst review, and cannot resolve the conflict or
alter entity labels. `WEB_INTELLIGENCE_LLM_ENABLED=true` enables the model
features, while comparison remains a separate user action. Search-time exact
excerpt selection is still a separate model call. Both model tasks require
Anthropic structured tool output; malformed responses are rejected, not
treated as evidence that no conflict exists.

Analyst decisions are stored append-only in
`evidence_contradiction_reviews` with dispositions
`possible_contradiction_confirmed`, `not_a_contradiction`, and
`needs_follow_up`. Decisions are scoped to the pair and subject and may
reference the investigation result and active case. The latest decision is
restored on subsequent searches.

The manual comparison control passed live validation on local `main`. A
conservative prompt refinement is in place; its precision impact has not been
evaluated against controlled real-model source pairs. The user has asked to
move on from comparison; do not schedule further comparison work unless asked.
Tavily's POST REST adapter is the default, with keyless Search mode when
`WEB_SEARCH_API_KEY` is unset; its live response shape was smoke-tested
separately.

Historical “remaining” items from earlier sessions are not authoritative
without verification against the current code and product roadmap.

## Historical baseline: 586 Python + 141 frontend tests
## Frontend build: `cd dashboard/frontend && npm run build` (NOT react-scripts)
## DB: UNIQUE(tx_hash) on signal_events
