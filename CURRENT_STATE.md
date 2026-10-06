# Current State — October 6, 2026

## Latest handoff — October 6, 2026

The Monitor tab now has a wallet-address search field. It searches the alert
records returned by the existing `/api/alerts` endpoint, case-insensitively,
across each alert's serialized fields; this includes matched addresses,
counterparties, and sender/recipient data where present. It filters the
currently loaded alert feed and works with the existing alert-type, ETH, and
date filters. The Monitor feed continues polling every 10 seconds unless
paused. This is a client-side feed filter, not a new server-side search API.

The change was committed as `cca8cd9 feat(monitor): add wallet search to alert
feed` and merged to local `main` in `7265c44`. At the time of this update,
`main` and `origin/main` both point to `7265c44`. The user confirmed the
search appeared and worked after the production frontend bundle was rebuilt
and the page was hard-refreshed.

**Validation actually run for the Monitor search:**
- Frontend tests passed.
- `cd dashboard/frontend && npm run build` succeeded; Vite reported its
  existing non-blocking large-bundle advisory.
- `git diff --check` passed.
- The built bundle was verified to contain the search control and was served
  by the local dashboard. The user visually confirmed the result.
- No dedicated automated test was added for the new search interaction.

**Current priorities from the roadmap review:**
1. Review Phases 1–4 explicitly against their acceptance criteria; do not
   treat feature presence or passing tests alone as proof that a phase is
   complete.
2. Address the known Layer 1 chain-identity gap: wallet-investigation and
   multi-hop label enrichment still rely on address-only static lookups.
3. Continue Phase 3 path-quality coverage for routing noise, dust, and other
   false-positive classes.
4. Keep the completed on-demand web-evidence workflow bounded; do not resume
   AI-comparison work unless the user asks.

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
an Ethereum label. The older Layer 1 `LabelEnricher` and multi-hop classification
still use address-only static lookup; that integration remains a known gap
rather than being described as solved.

**Validation:** the complete Python suite passes (632 tests); all 144
frontend tests pass and the production build succeeds with its existing
large-bundle advisory. Modified Python modules compile and `git diff --check`
passes. Implementation commit `c789303` was merged into `main` at `d612339`
and pushed to `origin/main` as recorded in the October 2 handoff.

**Remaining chain gap:** Layer 1 wallet-investigation and multi-hop
classification still use address-only static label lookups. Continue by
assessing an additive-only integration for these paths; do not claim full
multi-chain identity until that behavior is addressed and tested.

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
