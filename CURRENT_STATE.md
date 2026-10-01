# Current State — October 1, 2026

## Handoff summary — October 1, 2026

The feature branch `agents/system-capabilities-and-results` was fast-forward
merged into local `main`. Latest commit: `d353be1 feat: make source comparison
manual`. The local `main` worktree is clean. No remote push was performed.

The latest product change makes cross-source AI comparison manual: run
**PUBLIC INTELLIGENCE** to retrieve and persist mentions, then click the
prominent amber **RUN AI COMPARISON** button if you want to spend AI credits
screening the snippets. Search-time exact-quote selection is a separate AI
call and can still run during search if `WEB_INTELLIGENCE_LLM_ENABLED=true`.
Comparison inputs are persisted evidence IDs; the server reloads their source
snippets and never trusts browser-provided quote text.

Validation on merged `main`: **586 Python tests passed**, **141 frontend tests
passed**, and the Vite production build succeeded. There is one existing
websockets deprecation warning and a non-blocking Vite large-bundle warning.

Before the manual trigger was implemented, the user tested Public Intelligence
and saw eight mentions plus many possible-contradiction candidates. Some
appeared to be corroborating or differently rounded reports rather than real
conflicts. This is the reason the comparison was made analyst-triggered; AI
candidates still require human verification. The manual-comparison flow has
passed automated tests and build on `main`, but still needs a live UI check
after restarting the dashboard from the main project folder.

## Next actions
1. Restart the dashboard from `/home/digitalhub/work/notebooks/py_analysis`
   and hard-refresh the browser. Confirm Public Intelligence still works and
   comparison does not run until **RUN AI COMPARISON** is clicked.
2. Click the comparison button once on a result with at least two persisted
   mentions; check candidates and citations, and record analyst dispositions.
   Do not treat AI candidates as verified conflicts.
3. If comparison precision remains poor, improve the candidate criteria and
   add regression fixtures for corroborating reports, rounded figures,
   duplicate coverage, and genuinely incompatible claims.
4. Review roadmap Phases 1–4 against their exit criteria, then select the next
   accuracy-focused implementation from verified gaps.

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

The immediate next step is live validation of the manual comparison control
on local `main`, followed by precision improvements if controlled examples
show excessive false-positive candidates. Then review Phases 1–4 against
their acceptance criteria before selecting another accuracy implementation.
Tavily's POST REST adapter is the default, with keyless Search mode when
`WEB_SEARCH_API_KEY` is unset; its live response shape was smoke-tested
separately.

Historical “remaining” items from earlier sessions are not authoritative
without verification against the current code and product roadmap.

## Test count: 586 Python + 141 frontend
## Build: `cd dashboard/frontend && npm run build` (NOT react-scripts)
## DB: UNIQUE(tx_hash) on signal_events
