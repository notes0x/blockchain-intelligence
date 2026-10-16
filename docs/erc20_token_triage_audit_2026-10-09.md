# ERC-20 Token Triage Audit

**Date:** October 9, 2026
**Status:** Offline implementation complete; operational validation pending
**Scope:** ERC-20 transfer collection, token identification, candidate triage,
per-token balances, price estimates, spam/dust handling, and trace output

## Answers to the requested questions

### Where does multi-hop currently list tokens, and which endpoint does it use?

The main collection path is `MultiHopTracer.trace()` in
`multi_hop_tracer.py`. When token tracing is enabled (the default), it calls
`EtherscanClient.get_erc20_transfers_paged()` for each visited address. That
method uses Etherscan's standard `account/tokentx` endpoint, with address,
block range, and pagination parameters. The records are normalized by
`DataNormalizer.erc20_transfers()` in `wallet_investigator.py`.

The current code does **not** call `account/tokenbalance` or the Pro
`addresstokenbalance` endpoint. The latter is not needed to implement a
candidate-first approach: use `tokentx` for inexpensive transfer-history
triage, then call single-token `tokenbalance` only for selected contracts.

Token information currently appears in the trace summary/report and in
`token_flows_<address>_<direction>.csv`; a signal-only CSV is also written.
However, the purported all-token CSV is not actually a complete export; see
the findings below.

### Does the script already have enough information to compute token net positions?

Etherscan's `tokentx` response includes token contract address, raw transfer
value, token decimals, sender, recipient, timestamp, and transaction hash.
Those fields are sufficient to calculate a **net position over the fetched
transfer range**, grouped by chain and lowercased contract address:

`net units = sum(received raw units) - sum(sent raw units)`

Apply token decimals for display and valuation. This is a triage estimate, not
an authoritative latest balance unless the complete transfer history is
available and the token's accounting follows emitted transfer events. The
current normalizer converts to floating-point token units and drops the raw
value/decimal fields, so a robust implementation should retain exact raw units
and the collection scope.

## Current behavior and important gaps

### High — no current-balance candidate pre-check or per-token balance stage

The current trace never computes a per-token net position and never calls
`tokenbalance`. Token presence/summary is derived from selected transfer rows.
Consequently it cannot distinguish a token still held from one fully spent,
or prioritize a currently valuable holding. `tokenbalance` is a single
contract/address balance lookup, so a query for every touched token is exactly
the API work that the requested pre-check should avoid.

### Critical — ERC-20 rows are de-duplicated by transaction hash

`DataNormalizer.erc20_transfers()` calls
`drop_duplicates(subset="hash")`. A transaction may emit multiple ERC-20
transfer events (including multiple transfers of one token or transfers of
different tokens) in a single transaction. Hash-only de-duplication can
discard real transfers and corrupt per-token net positions, volume, and
counterparty evidence.

Preserve transfer-event identity—using an event/log identifier where
available, or a carefully defined composite key—not one row per transaction.
Deduplicating overlapping pages must still avoid duplicate events.

### Critical — token identity and signal filtering rely on spoofable symbols

`_build_summary()` groups token rows by `tokenSymbol`, not by the token
contract. Different contracts can share a ticker; a malicious contract can
use a legitimate symbol. The whitelist likewise accepts tokens by symbol.
This can merge unrelated assets or allow spoof tokens into the clean summary.

Use `(chain, normalized contract address)` as the token identity. Treat name
and symbol as untrusted display metadata; validate decimals and retain the
contract in every summary and output row.

### High — the current “$100” filtering compares token units to dollars

Before selected rows enter `token_flows`, the code retains rows when the
symbol matches a stablecoin ticker or an individual transfer's
`value_norm >= min_token_usd`. For non-stablecoins this compares **token
units** to a parameter presented as a USD threshold. It is not a price-based
USD estimate or a net-flow calculation. The stablecoin exception also trusts
the symbol, not the contract.

There is a separate price-based path for graph edges when USD filtering is
enabled: non-stablecoin transfer rows may call the historical price lookup
through `PriceOracle.get_token_price()`. That is not a batch pre-check and
does not provide a price-aware candidate decision for the regular signal
summary. A provider/cache miss also falls back to the unit threshold, which
must not be presented as a dollar value.

### High — the “all token flows” CSV is already filtered

`sig_erc20` removes non-stablecoin transfer rows below the unit threshold,
and spoof-named tokens are removed from `erc20_df` before that. Only
`sig_erc20` rows are appended to `token_flows`. Later, the report writer calls
that frame the “Full token flows (all tokens including spam)” CSV. The
user-provided sample runs also print that suppressed tokens were “all saved
to token_flows CSV,” but this source path shows that below-threshold rows and
spoof rows are not all retained there.

The constraint that dust remain reviewable with counterparties is therefore
not satisfied. The separate `spoof_symbols` summary retains aggregate counts
and volumes, but not the individual sender/recipient evidence for suppressed
transfers.

Maintain an unfiltered, event-complete transfer dataset/export separately
from candidate and display filters. Attach triage decisions and suppression
reasons rather than deleting evidence. Preserve counterparties for dust and
spam rows so analysts can inspect noteworthy senders and active token
distribution.

### High — signal-token filter is not wallet-position or flow-value triage

`_is_signal_token()` applies whitelist and symbol heuristics and tests
outbound aggregate volume against a fixed 100 **token-unit** threshold.
Inbound-only non-whitelisted tokens are suppressed, even when total flow is
material or the sender is notable. The list is oriented toward noisy ticker
filtering and outgoing BFS behavior; it is not an implementation of:

- net received-minus-sent position;
- current balance or current holding value;
- total flow value in USD;
- the union of current-value and flow-value candidates;
- dust leads from notable senders.

Also, ERC-20 recipient BFS expansion is built from all non-spoofed outgoing
rows, not only the significant rows. Thus the current report filtering does
not necessarily prevent low-value token activity from expanding the search
and consuming subsequent API calls.

### Medium — prices and balances need explicit scope and budget

The proposed pre-check requires price estimates from a batch source keyed by
contract address. Existing history pricing is per token/transfer timestamp and
is not a batched current-value candidate service. Price absence must mean
“unpriced/unknown,” not worthless or spam.

`tokenbalance` returns a raw balance for one token contract and address; its
returned integer must be converted with contract decimals. Balance queries
should be reserved for ranked candidates, cached with the relevant chain,
address, contract, block/tag, and retrieval time, and metered against the
provider's actual free-plan limits. The existing paged trace path enforces a
minimum 1/3-second request interval; new balance calls must share a limiter
that respects the stated three-calls-per-second plan limit rather than
creating a parallel unthrottled client.

The proposed filename in the original request was a placeholder, not a
required project document. This audit records the operative requirements and
implementation plan. The next agent should follow this handoff and its
acceptance criteria directly; no additional spec file is required to begin.

## Recommended design and implementation order

1. **Preserve complete transfer evidence.** Keep all returned transfer events,
   raw integer values, decimals, normalized contract, sender/recipient,
   transaction hash, and event identity. Fix hash-only deduplication and
   account for pagination/completeness. Group by chain plus contract address,
   never ticker.
2. **Calculate per-token triage features without Etherscan balance calls.**
   For each contract in the fetched scope calculate exact incoming units,
   outgoing units, net units, gross volume, transfer counts, first/last seen,
   and sender/recipient sets. Mark history scope and whether it is complete;
   an incomplete or capped fetch must not imply zero holdings.
3. **Batch-price token contracts.** Request estimates from a batch price
   source by contract address, not symbol. Distinguish priced, unpriced,
   stale, and failed lookups. Label the valuation timestamp/basis and cache
   responses. Do not use token units as USD or treat missing price as zero.
4. **Select candidates by the union of investigative reasons.** Candidate
   tokens should pass when estimated current balance value is material **or**
   total flow value is material, even if net/current balance is zero. Keep
   additional candidates for notable counterparties, suspicious outbound
   token distribution, or analyst selection. Treat dust/spam as a review
   annotation, not deletion; preserve transfer rows and counterparties.
5. **Budget and execute per-token balance calls.** Rank candidates by
   explainable reasons/value, use `tokenbalance` only for selected contracts,
   obey the shared provider rate limiter and daily budget, cache results, and
   report queried, skipped, unpriced, failed, and deferred counts with
   reasons. Never run full analysis on every token by default.
6. **Run deeper analysis on selected contracts only.** Store exact current
   balance and its block/tag. Compare it with transfer-derived net flow as a
   validation signal; discrepancies should prompt review (e.g., incomplete
   history, nonstandard token behavior), not be silently reconciled away.
7. **Keep evidence and views aligned.** Export an all-events file separately
   from a candidate report. Show per-contract balance, net position, gross
   flow, estimated USD, price status, candidate reasons, spam/dust flags, and
   notable senders/recipients. Avoid presenting ticker-only matches as
   verified asset identities.

## Acceptance criteria for the next agent

- The trace's source is documented as Etherscan `account/tokentx`; no
  `tokenbalance` or Pro bulk-balance query occurs before candidate selection.
- A token with zero current/net position but material total flow remains a
  deep-analysis candidate.
- A dust token received from a notable address remains visible with its
  contract and sender address even if it is not balance-query eligible.
- Two contracts with the same symbol remain separate; a fake `USDC` ticker
  cannot inherit stablecoin treatment solely from its symbol.
- Multiple transfer events in one transaction are all retained, while
  overlapping pages do not duplicate them.
- Net positions are calculated from raw integer units and correct contract
  decimals, with chain + contract grouping and explicit history coverage.
- Batch pricing is keyed by contract; unpriced tokens remain unknown rather
  than being assumed worthless. Unit counts are never labeled as USD values.
- Tokenbalance is called only for the candidate set, respects the shared
  three-calls-per-second/daily budget, and reports cached/queried/skipped/
  failed states.
- The all-transfer evidence export actually contains all fetched rows,
  including dust and spam; any filtered/candidate view is a separate output
  with a reason for each inclusion/exclusion.
- Candidate selection, exact balances, price failures, pagination limits,
  and repeated transfer-event cases have deterministic offline regression
  tests.

## References

- [Etherscan `tokentx`: Get ERC-20 Token Transfers by Address](https://docs.etherscan.io/api-reference/endpoint/tokentx) — transfer endpoint and fields including contract, raw value, decimals, sender, recipient, timestamp, and transaction hash.
- [Etherscan `tokenbalance`: Get ERC20-Token Account Balance for TokenContractAddress](https://docs.etherscan.io/api-reference/endpoint/tokenbalance) — single-token balance endpoint for a wallet and token contract.

## Resolution status — October 11, 2026

The candidate-first token-triage implementation is merged into local `main` as
`05485a4` (merge commit `7b92654`, not pushed) and has deterministic offline
tests. Implemented: event-level ERC-20
identity with overlap pagination handling; raw-unit net/gross positions keyed
by chain, wallet, and contract; first/last observation times and fetch range;
contract-keyed batch current-price estimates; visible unpriced/failed states;
retained all-event and separate candidate CSV outputs; notable counterparty
and metadata review annotations; candidate-only `tokenbalance` reads with a
shared per-client 3 calls/second limiter, persistent feature-specific daily
budget, and short-lived balance cache; and trace API/CLI/dashboard surfaces.
Unavailable triage artifacts fail closed rather than becoming an empty result.
Existing trace edges/nodes and legacy candidate CSV name are preserved.

Offline validation passes the full Python suite (751), the frontend suite
(154), and the production Vite build; the focused triage/trace/API/contract set
passes 338, including 233 API endpoint tests. The production build retains the
existing large-chunk advisory.

| Acceptance criterion | Regression coverage / current evidence |
|---|---|
| Use Etherscan `account/tokentx`; do not balance-query before candidate selection | The trace path calls paged `tokentx`; candidate-only balance selection is covered by `test_balance_reads_are_candidate_only_rate_limited_by_budget_and_cached`. |
| Zero net but material gross flow remains a candidate | `test_zero_net_but_material_gross_flow_remains_balance_candidate`. |
| Notable-sender dust remains visible but is not balance-query eligible | `test_notable_sender_dust_stays_visible_but_is_not_balance_query_eligible`; the all-event CSV test retains dust rows. |
| Same ticker contracts remain separate; ticker alone grants no stablecoin value | `test_position_groups_by_chain_wallet_and_contract_not_symbol` and the existing token USD filter tests. |
| Repeated events survive, overlapping pages deduplicate | Normalizer event-ID tests and `test_token_page_pagination_preserves_repeated_events_and_deduplicates_overlap`. |
| Raw-unit arithmetic, decimals, chain/wallet/contract identity, and time/range scope | Position tests cover raw/net units and first/last timestamps; trace positions and artifact carry the requested block scope and scope status. |
| Batch pricing is contract-keyed; stale/unpriced/failed values do not become USD zero | Contract-keyed batch/cache test and `test_expired_price_cache_is_reported_as_stale_and_not_used_for_valuation`. |
| Candidate-only balance queries use rate limiter, allowlist, cache, and daily/per-trace budgets | Candidate/cache, 3 calls/second limiter, unsupported-chain, and daily-budget tests. |
| All transfer rows stay separate from the candidate view, with reasons/counterparties | Artifact test verifies both event rows and candidate subset; non-candidates receive `no_candidate_trigger`; positions retain sender/recipient counterparties. |
| API/dashboard distinguish unavailable from empty; legacy graph fields remain | API artifact/missing-artifact tests, frontend normalization tests, and production build. |
| Token metadata warnings remain review leads, not verified fraud claims | `test_non_ascii_symbol_is_review_annotation_not_fake_token_claim` and `test_print_trace_surfaces_candidate_evidence_as_advisory` cover the review annotation and explicit CLI caveat. |

**Bounded live smoke test (October 11, 2026):** a rate-limited Ethereum trace
for the saved wallet requested history from block 0 through the default
end-block sentinel (`99,999,999`); Etherscan reported head block `26,169,378`.
The seed returned 73 normal transactions, zero internal transfers, and 100
ERC-20 events. The configured 100-event local cap was reached, so coverage was
`local_cap_reached` and the history was incomplete. The run retained 100 event
rows, produced 11 contract positions, selected two balance-query candidates,
and both `latest` balance calls succeeded. The corresponding CSV/JSON
artifacts were written to the wallet's local output directory.

This confirms the live collection-to-artifact path and candidate-only balance
queries for one bounded sample. It does not establish full `tokentx` provider
coverage, account-wide daily quota, completeness beyond the local cap, or
same-block balance reconciliation.

**Bounded live smoke check (October 11, 2026):** using the saved Ethereum
wallet fixture, the trace ran over blocks 0–26,163,294 with a 250-record seed
cap and a maximum of two token-balance requests. It returned 135 transfer
events, 29 contract positions, and 29 candidate positions. Two balance reads
were successful; 27 positions were not balance-query eligible, with no query
failures or daily-budget deferrals. The two successful `latest` balance
responses were retrieved at 2026-10-11 14:20:49Z and 14:20:51Z. The fetch
reported `bounded_range_provider_unverified`; the local cap was not reached.
The result was not persisted as a new trace artifact.

This confirms one additional bounded runtime path only. It does not establish
provider completeness, full-history event coverage, account-wide Etherscan
daily quota, or same-block reconciliation. The feature daily budget meters only this
feature's tokenbalance reads. `tokenbalance` uses the `latest` tag and is not
pinned to the trace end block; therefore it is a sampled current state, not a
same-block reconciliation. Current-price valuations are estimates, not
historical prices. Candidate selection includes material priced gross flow or
net estimate plus review reasons; suspicious metadata and notable
counterparties do not by themselves trigger tokenbalance calls. Deeper tracing
expansion is restricted to material price-qualified contracts.

The criteria for externally verified provider completeness and live end-to-end
behavior are not satisfied by offline tests. Do not interpret fetched-range
net units as authoritative holdings. Preserve these limitations in analyst
reports.

**Second bounded live check (October 11, 2026):** using the saved Ethereum
wallet fixture, the trace ran over blocks 0–26,163,294 with a 250-record seed
cap and at most two token-balance requests. It returned 135 transfer events
and 29 contract positions. Two latest-balance reads succeeded; 27 positions
were not balance-query eligible, with no query failures or daily-budget
deferrals. Retrieval times were 2026-10-11 14:20:49Z and 14:20:51Z. The fetch
reported `bounded_range_provider_unverified`, and the result was not persisted
as a new trace artifact.

This demonstrates one additional bounded runtime path only. It does not
establish provider completeness, full-history event coverage, account-wide
Etherscan daily quota, or same-block reconciliation. The feature daily budget
meters only this feature's tokenbalance reads. `tokenbalance` uses the `latest`
tag and is not pinned to the trace end block; it is a sampled current state,
not a same-block reconciliation. Current-price valuations are estimates, not
historical prices. Candidate selection includes material priced gross flow or
net estimate plus review reasons; suspicious metadata and notable
counterparties do not by themselves trigger tokenbalance calls. Deeper tracing
expansion is restricted to material price-qualified contracts.

**Interpretation finding — trace CLI wording updated (October 11, 2026):** the
trace report uses `Token metadata review at`, prefers the canonical
`token_metadata_review_addresses` summary field, and falls back to the legacy
`spoof_token_addresses` field for older result objects. The old structured
field remains unchanged for API compatibility. The CLI caveat states that
metadata flags do not establish token authenticity, victim impact, or sender
intent, and regression tests cover the neutral wording and legacy fallback.
Treat metadata flags as review leads, not confirmed attribution. The separate
chain-monitor spoof-alert wording was not changed or validated here.
