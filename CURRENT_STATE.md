# Current State — October 2, 2026

## Latest handoff — October 2, 2026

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

The roadmap conflict during merge was resolved by retaining Phase 4's completed
status and adding the Phase 3 coverage note and Phase 5 provider updates to
`PRODUCT_ROADMAP.md`. After this handoff update is committed, local `main` will be
clean and three commits ahead of
`origin/main`; no push has been performed.

**Validation actually run:**
- On merged `main`, all 41 tests in `tests/test_multi_hop_tracer.py` passed.
- Before the latest test-only merge, 292 tests passed across the trace,
  web-intelligence, and API test files; the two additional route cases now
  bring that combined count to 294.
- Before merge, all 144 frontend tests passed and `npm run build` succeeded.
  The build reports the existing non-blocking large-bundle warning.
- One existing `websockets.legacy` deprecation warning appears in Python tests.

**Current roadmap status:** Phase 5's four safety exit criteria have coverage
for citations, non-promotion of reported leads, non-blocking visible failures,
and prompt-injection/unsupported-output handling. The provider interface
currently has only a Tavily implementation. Provider cooldown state is
process-local, so separate Flask workers do not share it. Phase 3 has new
classification-safety fixtures, but its broader path-quality exit criteria
remain incomplete; the fixtures do not themselves change production behavior.

**Next concrete step:** review peel-chain detection's topology-only heuristic
and identify a safe, evidence-grounded way to label candidate chains without
implying intent. Also assess whether exchange-route aggregate amounts can be
misread as value carried through the entire route. Do not reopen AI comparison
unless the user requests it.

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

## Next actions
1. Continue Phase 3 trace-accuracy work with path-level false-positive fixtures.
2. Keep `CURRENT_STATE.md` and `PRODUCT_ROADMAP.md` updated after each
   implementation, recording validation actually run and merge/push state.

To resume in a new chat, read `CURRENT_STATE.md`, `PRODUCT_ROADMAP.md`,
`CANONICAL_CONTRACTS.md`, and `INVESTIGATION_OUTPUT_SPEC.md`; verify the
current branch and worktree before editing. Continue on local `main` unless a
new feature branch is explicitly requested.

**Progress-maintenance instruction:** update this handoff section and the
relevant roadmap status after each implementation turn/result—include commit
or merge state, tests/builds actually run, current validation gaps, and the
next concrete action. Never describe a change as merged or pushed unless
verified.

## Just completed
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

## Current priority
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
