# Current State — October 2, 2026 (Trace Evidence)

## Latest implementation — Chain-aware address identity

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
applied to the configured local PostgreSQL database. The implementation was
merged and pushed to `origin/main` in `1c9b40c`.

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
passes. The follow-up is not yet committed or merged.

**Next step:** decide whether to extend chain-aware label resolution into the
Layer 1 investigator/tracer without violating their additive-only constraint,
then commit and merge the validated watchlist/dashboard increment.

## Latest implementation — Exchange route chronology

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
in `371bfeb`. These increments have not been merged or pushed.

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
`agents/i-want-you-to-take-a-look-at`; it has not been merged or pushed.

Phase 1–2 review has started; the chain-aware identity gap and implementation
status are recorded above. After validating this increment, continue with the
remaining Phase 1–2 exit criteria and then the next highest-impact roadmap gap
outside trace work.

## Background implementation notes

## Handoff summary — October 1, 2026

The feature branch `agents/system-capabilities-and-results` was fast-forward
merged into local `main`; its comparison change is `d353be1 feat: make source
comparison manual`. The conservative comparison criteria were committed as
`66c550d fix: tighten source comparison criteria`; status-specific comparison
diagnostics were committed as `590c05d fix: clarify comparison failure
diagnostics`. The progress update was committed as
`bd70b1a docs: update comparison diagnostics handoff`. No remote push was
performed.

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
candidates still require human verification. The user has confirmed the live
flow works on `main`: Public Intelligence results load, comparison is not
automatic, and the user-triggered comparison works. This closes the
outstanding live-validation item for this feature.

The source titles in extracted quotations and comparison cards are already
clickable links to their reports; this was verified in the existing frontend
code, so no duplicate link implementation was needed. The latest precision
refinement makes the comparison prompt more conservative: it tells the model
to require explicit incompatible claims about the same fact, scope, metric,
units, and timeframe, and to omit differences explainable by rounding,
estimation, corroboration, or different event stages. This is prompt guidance,
not deterministic fact verification; its effect still needs controlled live
evaluation.

In the user's latest live run on the same address, **RUN AI COMPARISON** was
clicked but the UI displayed “AI screening could not produce validated,
source-cited candidate conflicts.” This is a failed/rejected screening result,
not a verified “no conflicts” result. The user had previously seen candidates
for this address. It is not established whether the changed prompt caused the
difference; the response's exact analysis status/warning and matching server
log were not captured. The local `logs/dashboard.log` has no matching
comparison entry.

The UI has now been updated to distinguish `failed`, `rejected`,
`evidence_unavailable`, and `insufficient_evidence`, explain what each means,
and display returned warning codes/messages. Frontend tests and the production
build pass for this diagnostic change. The user considers the AI-comparison
feature complete and wants to move on. Do not make further comparison changes
or require another comparison retest unless the user reopens this area. Keep
the rejected run documented as a known limitation, not a “no conflicts” result
or proof of improved precision.

## Next actions
1. Move on from AI comparison. Review roadmap Phases 1–4 against their exit
   criteria and identify the highest-impact accuracy gap outside comparison.
2. Propose or begin the next bounded implementation based on that audit, with
   tests and progress-document updates.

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

The manual comparison control has passed live validation on local `main`. A
conservative prompt refinement is in place and all 586 Python tests pass; it
has not yet been evaluated against real model responses on controlled source
pairs. The next priority is that precision evaluation, followed by review of
Phases 1–4 against their acceptance criteria.
Tavily's POST REST adapter is the default, with keyless Search mode when
`WEB_SEARCH_API_KEY` is unset; its live response shape was smoke-tested
separately.

Historical “remaining” items from earlier sessions are not authoritative
without verification against the current code and product roadmap.

## Test count: 586 Python + 141 frontend
## Build: `cd dashboard/frontend && npm run build` (NOT react-scripts)
## DB: UNIQUE(tx_hash) on signal_events
