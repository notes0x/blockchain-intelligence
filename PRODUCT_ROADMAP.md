# Blockchain Intelligence System — Product Roadmap and Scope Contract

## Mandatory first read for coding agents

Any coding agent, reviewer, or developer working on this repository **must read
this file before inspecting or changing code**. This document defines the
current product direction, the accuracy standard, the scope-audit requirement,
and the rules for deciding what should remain in the system.

Do not assume that every existing feature is still wanted merely because it is
implemented, tested, or visible in the dashboard. Before adding substantial
functionality, agents must check whether the feature supports the product
mission defined here.

This document is a product and engineering direction document. It is not a
request to immediately delete existing code. Removal or deprecation must follow
the scope-audit process below and must be supported by evidence.

For the detailed contract describing the expected result of every successful
wallet investigation and multi-hop trace, including combined scenarios and
dashboard output expectations, read
[INVESTIGATION_OUTPUT_SPEC.md](./INVESTIGATION_OUTPUT_SPEC.md).

**Critical accuracy blocker — wallet balance sheet:** Before moving on to the
next roadmap item, the next agent must read and resolve the findings in
[the October 8, 2026 balance-sheet audit](./docs/balance_sheet_audit_2026-10-08.md).
The current ETH reconciliation can omit internal outflows, include failed
inflows, hide data-fetch/RPC failures as empty or zero values, and compare
partial history to a live balance. Do not treat the balance sheet as reliable
or mark this blocker complete until the audit's acceptance criteria pass.

**Next accuracy priority — ERC-20 token triage:** After the balance-sheet
blocker, and before taking on other roadmap features, the next agent must read
and execute the self-contained handoff in
[the October 9, 2026 ERC-20 triage audit](./docs/erc20_token_triage_audit_2026-10-09.md).
The current token-flow filters are not a balance/value-aware pre-check: token
identity is partly symbol-based, per-transfer token units are treated like USD,
some transfer events are discarded by transaction-hash deduplication, and the
"all token flows" export is already filtered. Do not add per-token balance
queries until candidate selection preserves meaningful flow and dust evidence
and its call budget is explicit.

The current read-only repository inventory and product-fit assessment is
recorded in [SCOPE_AUDIT.md](./SCOPE_AUDIT.md). Agents must review it before
proposing removals, migrations, or broad refactors.

The shared target data contracts are defined in
[CANONICAL_CONTRACTS.md](./CANONICAL_CONTRACTS.md). New backend, CLI,
dashboard, database, and enrichment work must conform to those contracts.

---

## 1. Product direction

The system should become a high-trust on-chain intelligence product for
investigators and analysts.

Its purpose is not to replace Etherscan, Dune, Arkham, blockchain explorers,
search engines, or general-purpose LLMs. Those tools already provide much of
the raw data and broad discovery capability.

The product should provide the layer those tools do not provide reliably:

> Turn noisy on-chain activity and external intelligence into accurate,
> explainable, reproducible, evidence-backed investigations.

The core workflow is:

```text
Discover
  → Resolve identity
  → Validate and enrich evidence
  → Trace meaningful flows
  → Assess risk and uncertainty
  → Prioritize signals
  → Produce an auditable analyst result
```

Automated drafts and alerts are useful outputs, but they are not the product's
primary source of value. The product's primary value is trustworthy
intelligence.

---

## 2. Product principles

### 2.1 Precision over recall

The system should prefer fewer high-confidence findings over a large volume of
plausible but incorrect alerts.

### 2.2 Evidence before interpretation

Every material conclusion must be tied to:

- transaction hashes or other primary on-chain evidence;
- source URLs or source identifiers for external evidence;
- the rule, model, or analyst action that produced the conclusion;
- timestamps and relevant data versions;
- an explicit confidence level.

### 2.3 Identity claims are harder than activity claims

It is acceptable to state that an address sent funds to another address when
the transaction proves it. It is much harder to state who controls an address.
Identity attribution must therefore use stricter evidence and confidence rules
than transaction description.

### 2.4 Fail closed

When data is missing, contradictory, stale, or ambiguous, the system must say
so. It must not silently convert missing evidence into a confident result.

### 2.5 Human-in-the-loop for consequential conclusions

Automated enrichment may propose labels, entities, risk indicators, and
relationships. It must not silently make irreversible identity claims or merge
entities without an auditable analyst decision.

### 2.6 Reproducibility

An analyst should be able to understand what the system knew, which sources it
used, and why it produced a result at the time the result was generated.

### 2.7 External tools are dependencies, not authorities

External tools may disagree, change labels, rate-limit requests, or disappear.
The system must store provenance and represent disagreement rather than
blindly treating any one provider as truth.

---

## 3. Strategic priorities

The following priorities define what deserves the most engineering effort.

### Priority 1 — Entity resolution and attribution

Make the system excellent at answering:

- Who may control this address?
- Which addresses may belong to the same entity or operational cluster?
- Is this a CEX hot wallet, deposit wallet, cold wallet, protocol contract,
  market maker, fund, exploiter, or unknown actor?
- Which sources support the attribution?
- How strong is the attribution?
- What evidence contradicts it?

Required capabilities:

- normalized lowercase address identity;
- chain-aware address identity;
- entity-to-address relationships;
- aliases and historical labels;
- source-specific labels;
- confidence and reason codes;
- source agreement and disagreement;
- analyst confirmation and rejection;
- no automatic entity merge without human approval;
- immutable history of attribution changes.

**Reason:** A wrong identity produces a wrong investigation even when every
transaction calculation is technically correct.

### Priority 2 — Trace correctness and path quality

Make traces useful for investigation rather than visually impressive only.

Required capabilities:

- forward and backward tracing;
- native-token and relevant ERC-20/stablecoin tracing;
- exchange, bridge, mixer, DeFi, and infrastructure-aware halt logic;
- meaningful-path filtering;
- dust and routing-noise suppression;
- path confidence and quality indicators;
- explicit halt reasons;
- transaction-level evidence for each edge;
- detection of repeated paths and peel chains;
- clear separation of direct evidence from inference.

**Reason:** A trace can easily overstate a relationship by treating routing
infrastructure or common protocol activity as meaningful human intent.

### Priority 3 — Evidence and provenance

Every output that could influence an analyst or publication must be auditable.

Required capabilities:

- source URL or transaction hash;
- source type and provider;
- retrieval timestamp;
- data freshness;
- extraction method;
- rule/model version;
- input snapshot or content hash where practical;
- analyst actions and overrides;
- contradiction records;
- chain-of-custody manifest for sealed reports.

**Reason:** Trust is a product feature. A result without provenance is only a
lead, not intelligence.

### Priority 4 — Signal quality and calibration

Signals must be prioritized by likely investigative value, not just transaction
size.

Required capabilities:

- transparent score factors;
- calibrated thresholds;
- duplicate and near-duplicate suppression;
- confidence separate from severity;
- explanation of competing interpretations;
- analyst feedback on useful/noisy signals;
- historical evaluation of false positives and false negatives;
- idempotent processing.

**Reason:** A noisy alert stream trains analysts to ignore the system.

### Priority 5 — Analyst workflow

The system should reduce the time from detection to defensible conclusion.

Required capabilities:

- triage queues;
- investigation cases;
- connected investigations;
- side-by-side comparisons;
- saved traces and snapshots;
- annotations and analyst notes;
- labels and review decisions;
- evidence panels;
- case timelines;
- durable state;
- exportable reports.

**Reason:** A technically capable system that does not improve analyst
decision-making is not a successful product.

### Priority 6 — Grounded reporting and drafts

Generated reports and social drafts must be constrained by verified context.

Required capabilities:

- structured context before generation;
- no unsupported claims;
- links to supporting evidence;
- explicit uncertainty;
- validation of amounts, assets, names, and dates;
- analyst editing and approval;
- no automatic publishing.

**Reason:** A polished hallucination is more dangerous than a missing draft.

---

## 4. Web and external intelligence enrichment

### 4.1 Product objective

When an address is under investigation, the system should optionally perform an
on-demand search for prior public discussion, reporting, warnings, labels, or
investigations involving that address.

This enrichment can support entity resolution, but it must not become an
uncontrolled web crawler or an automatic accusation engine.

### 4.2 Operating mode

The initial product mode is:

- on-demand;
- initiated by an analyst or investigation workflow;
- bounded to a small number of search queries and results;
- cached with a freshness period;
- non-blocking when providers fail;
- visible as external evidence, not hidden inside a score.

Continuous background crawling may be considered later only after the
on-demand workflow is accurate, legally reviewed, and operationally stable.

### 4.3 Proposed workflow

1. Analyst starts or requests web enrichment for an address.
2. The backend searches approved providers using:
   - the address;
   - checksum and lowercase forms where useful;
   - address plus terms such as `scam`, `exploit`, `hack`, `stolen`,
     `sanctions`, `investigation`, `exchange`, `label`, and `reported`.
3. The system records result metadata and short excerpts.
4. Relevant pages may be fetched subject to provider terms, robots rules,
   rate limits, and legal review.
5. Content is normalized, deduplicated, and assigned a source type.
6. An LLM may summarize only the supplied evidence.
7. Claims are returned with supporting URLs, confidence, and contradiction
   markers.
8. The analyst may confirm, reject, or mark a claim for review.
9. Confirmed analyst decisions may influence entity resolution; raw web
   mentions must not silently change identity.

### 4.4 Source handling

Sources should be grouped by type and reliability rather than treated equally:

- official project or exchange sources;
- reputable news and investigative reporting;
- specialist blockchain intelligence providers;
- public repositories and security reports;
- forums and social media;
- unattributed or low-quality aggregators.

Repeated copies of the same report should count as one underlying source, not
as many independent confirmations.

### 4.5 Web evidence data requirements

The implementation should support a durable record containing at least:

- chain;
- address;
- URL;
- domain;
- title;
- short excerpt;
- source type;
- author where available;
- publication date where available;
- retrieval timestamp;
- HTTP/provider status;
- retrieval method;
- relevance score;
- deduplication/content hash;
- linked claims;
- analyst disposition.

If a database table is introduced, it should preserve historical records
instead of overwriting prior observations.

### 4.6 LLM safety requirements

The LLM must:

- receive extracted source material and URLs, not an instruction to browse
  freely;
- summarize only facts present in the supplied material;
- cite the URL supporting each claim;
- distinguish a source's allegation from a verified fact;
- identify conflicting sources;
- state when evidence is weak or inconclusive;
- never assign identity solely because a name appears near an address;
- never convert a social-media mention into a confirmed label automatically.

The LLM must not be the authority for entity resolution. It is a
grounded-summarization component.

### 4.7 Web-enrichment acceptance criteria

Before production use, test:

- exact-address matching versus substring and typo matches;
- checksum/lowercase normalization;
- duplicate syndicated articles;
- conflicting source claims;
- stale and changed pages;
- unavailable providers;
- malicious page content and prompt injection;
- unsupported LLM claims;
- rate limiting and timeout behavior;
- proper citation of every generated claim.

---

## 5. Full scope audit — mandatory before major feature work

The existing system must be vetted against this product direction. The audit
must happen before substantial refactoring, new architecture, or broad feature
expansion.

The purpose is to determine:

- what should stay;
- what should be corrected;
- what should be consolidated;
- what should be deprecated;
- what should be removed;
- what is unfinished or misleading;
- what is duplicated;
- what exists outside the obvious application paths.

### 5.1 Audit all surfaces

The agent must map every feature across:

- Python modules and standalone scripts;
- CLI commands and arguments;
- Flask routes and backend services;
- React tabs, components, hooks, and client utilities;
- database schemas, migrations, seeds, views, functions, and indexes;
- configuration files and environment variables;
- scheduled jobs and workers;
- caches;
- generated reports and exports;
- filesystem output directories;
- CSV, JSON, graph, PDF, and manifest formats;
- test fixtures and test-only behavior;
- shell scripts and startup commands;
- dependencies and integrations;
- logging, metrics, and alert outputs;
- undocumented or hidden state files.

### 5.2 Inspect hidden and persistent system state

The audit must explicitly search for:

- PostgreSQL databases and tables;
- schema files that are not referenced by the main README;
- SQLite files;
- local JSON databases or state files;
- CSV queues and alert logs;
- cache directories;
- watchlists;
- PID files and monitor state;
- localStorage/sessionStorage keys used by the frontend;
- generated investigation directories;
- report manifests and evidence files;
- environment variables and `.env` templates;
- cron, schedule, worker, or service definitions;
- Docker, deployment, or CI configuration;
- stale migrations and seed data;
- unused feature flags;
- API routes not linked from the UI;
- UI controls that call obsolete or missing endpoints.

The audit must be read-only by default. It must not delete data or reset a
database merely to inspect it.

### 5.3 Produce a feature inventory

The audit must produce a machine-readable or clearly structured inventory for
each feature with fields such as:

| Field | Description |
|---|---|
| Feature | Human-readable capability name |
| Location | Files, symbols, routes, tables, or components |
| User value | Problem it solves |
| Product priority | Core, supporting, optional, or out of scope |
| Evidence dependency | Data sources required |
| Output | User-visible and machine-readable results |
| Current status | Working, partial, broken, duplicated, or unknown |
| Accuracy risk | Low, medium, high, or critical |
| Usage | Who uses it and where |
| Test coverage | Existing tests and missing tests |
| Persistence | Tables, files, caches, or browser state |
| Recommendation | Keep, fix, consolidate, deprecate, or remove |
| Reason | Evidence supporting the recommendation |
| Migration impact | Data/API/UI compatibility concerns |

### 5.4 Feature disposition rules

**Keep** a feature when it supports the product mission and is sufficiently
accurate or can be made accurate without misleading users.

**Fix** a feature when the underlying capability is valuable but its current
logic, UX, data model, or failure behavior is unsafe or unreliable.

**Consolidate** features when multiple modules provide overlapping versions of
the same capability.

**Deprecate** a feature when it may still be useful but no longer belongs in
the primary product workflow. Deprecation requires a replacement path and a
clear warning period.

**Remove** a feature only when it is demonstrably obsolete, misleading,
duplicated without value, unmaintainable, or outside the agreed product scope.
Removal must include migration and test updates where applicable.

No feature should be removed solely because it is old or inconvenient to read.

---

## 6. Accuracy and reliability requirements

These requirements apply to every core feature.

### 6.1 Address normalization

- Normalize addresses consistently.
- Preserve chain context.
- Validate address format before querying.
- Never silently treat malformed input as a valid address.

### 6.2 Data freshness

Every external observation should have:

- source;
- retrieval time;
- freshness/TTL where applicable;
- failure state;
- stale-data indicator.

### 6.3 External API failures

External failures must be visible and non-destructive:

- log a useful warning;
- preserve the distinction between unavailable and empty;
- continue only where safe;
- do not return a success-shaped result that hides missing data.

### 6.4 Scores

Scores must be:

- bounded;
- explainable;
- separately represented from confidence;
- testable against fixtures;
- recalibrated using analyst outcomes.

### 6.5 Labels and identity

Every label must record:

- source;
- confidence;
- first-seen and updated timestamps;
- reason or evidence;
- whether it is automated or analyst-confirmed;
- whether it is current or superseded.

### 6.6 Generated text

Generated text must be validated for:

- factual consistency with structured context;
- asset and amount accuracy;
- date and entity accuracy;
- links;
- unsupported claims;
- prohibited speculation;
- absence of secrets or internal-only data.

### 6.7 Idempotency and historical integrity

Repeated ingestion must not create duplicate signals or corrupt history.

Records should be superseded or marked inactive rather than silently deleted.

---

## 7. Target product architecture

The final architecture should have clear boundaries:

```text
Data connectors
  ├─ blockchain / RPC / explorer data
  ├─ Dune or discovery providers
  ├─ entity and label providers
  └─ on-demand web evidence providers

Evidence and normalization
  ├─ address normalization
  ├─ transaction normalization
  ├─ provenance records
  ├─ caching and freshness
  └─ contradiction handling

Intelligence layer
  ├─ entity resolution
  ├─ clustering
  ├─ flow classification
  ├─ trace/path analysis
  ├─ risk and exposure analysis
  └─ signal scoring

Analyst workflow
  ├─ triage
  ├─ investigations
  ├─ cases
  ├─ annotations
  ├─ review decisions
  └─ reports

Communication outputs
  ├─ structured JSON
  ├─ CSV exports
  ├─ graph exports
  ├─ sealed reports
  └─ grounded drafts
```

The dashboard should be a workflow surface over these capabilities, not a
second implementation of business logic.

---

## 8. Roadmap phases

### Phase 0 — Scope and system audit

Deliverables:

- complete feature inventory;
- dependency and integration map;
- database and persistent-state inventory;
- API/route/UI map;
- data-flow diagram;
- obsolete and duplicate feature list;
- risk register;
- recommendation for each existing feature;
- baseline test and build results.

Exit criteria:

- no major directory, database, worker, route, or state store remains
  unexplained;
- every user-visible capability is mapped to implementation and persistence;
- proposed removals have evidence and migration notes.

### Phase 1 — Evidence foundation

Implement or standardize:

- provenance model;
- source and retrieval metadata;
- freshness and cache policy;
- address and transaction normalization;
- explicit unavailable/stale states;
- immutable observation history;
- consistent error reporting.

Exit criteria:

- an analyst can inspect where every material fact came from;
- missing data cannot masquerade as empty data;
- repeated runs are idempotent.

### Phase 2 — Entity-resolution foundation

Implement or improve:

- entity/address model;
- source-specific labels;
- confidence and reason codes;
- alias history;
- cluster evidence;
- analyst confirmation/rejection;
- conflict handling;
- no automatic merge policy.

Exit criteria:

- identity claims show evidence and confidence;
- contradictory labels are visible;
- analyst decisions are durable and auditable.

**Status — chain-aware identity implemented (October 2, 2026):** the audited
address-only primary key is now `(chain, address)`. Chain is propagated
through entity/address access, enrichment, signals, activity history,
dashboard lookups and writes, and chain-bearing CEX/DEX registries. Migration
`db/migrations/006_chain_aware_address_identity.sql` passed on a disposable
clone restored from a pre-migration backup and was applied to the configured
local PostgreSQL 16.15 `onchain_intel` database. Row counts and key/FK
constraints were verified after application. The code was pushed to
`origin/main` in `1c9b40c`.

**Follow-up — chain-scoped watchlist and supplemental lookup (October 2,
2026):** watchlist membership now distinguishes `(chain, address)`, reads
legacy version-1 entries as Ethereum, scopes signal scoring and dashboard CRUD
by chain, and keeps the Ethereum monitor from injecting non-Ethereum entries.
trace dashboard node type/label lookup also reads namespaced supplement keys
(`chain:address`) without leaking Ethereum labels to other chains. This closes
those dashboard/watchlist lookup leaks. At that point, Layer 1
wallet-investigation and multi-hop label-enrichment still used address-only
static lookup; the October 6 follow-up below addresses that remaining code
path.

All 632 Python tests and 144 frontend tests pass, and the production frontend
build succeeds. The implementation commit `c789303` is included in
`d612339`, pushed to `origin/main`.

**Layer 1 label lookup follow-up (October 6, 2026):** `WalletInvestigator` and
`MultiHopTracer` now use `ChainAwareLabelEnricher`. Existing bare
`KNOWN_LABELS` entries remain Ethereum-scoped; other chains match only
namespaced `chain:address` entries. The same chain scoping is applied to
multi-hop graph fallback labels and to mixer/cluster risk checks. The
`NodeClassifier` halt hierarchy is unchanged. The legacy `LabelEnricher`
remains available for compatibility and defaults to its previous Ethereum
behavior.

The full Python suite passes (648 tests), including regression tests for
Ethereum-label non-leakage, matching-chain supplement lookup, cluster taint,
and NodeClassifier halt behavior. The 55 multi-hop tests additionally cover
cumulative sub-threshold ETH transfers, the inclusive threshold boundary, a
temporally plausible router path with unverified fund continuity, and a
router path with contradictory timestamps, plus an anonymized analyst-reviewed
repeated exact-amount flow fixture. The exact amount/time evidence addition
reports candidate matches only and retains the unverified fund-continuity
caveat. Both modified Layer 1 modules compile and `git diff --check` passes.
The chain-aware label change and additional route amount/time evidence were
included in `05485a4` and merged into local `main` (`7b92654`, not pushed).
Automated tests cover label isolation and candidate-only route interpretation;
multi-chain live-provider behavior and independent analyst validation remain
unverified.

### Phase 3 — Trace and path-quality hardening

Implement or improve:

- halt hierarchy;
- path quality;
- infrastructure suppression;
- dust filtering;
- token/native-asset consistency;
- transaction-level edge evidence;
- route confidence;
- peel-chain and exchange-path validation.

Exit criteria:

- trace fixtures cover common false positives;
- trace results distinguish facts from inferred relationships;
- output remains useful when enrichment providers fail.

**Trace safety fixtures (October 2, 2026):** regression tests now verify that
known exchanges, bridges, and mixers halt expansion before volume probes;
unlabeled contracts remain traceable without an identity claim; failed volume
probes do not falsely classify a wallet as high-volume infrastructure; and a
successful high-volume probe still halts as expected. Exchange-route fixtures
also verify that a reported multi-hop path is composed of observed,
transaction-backed edges and that destinations beyond the requested hop cutoff
are omitted. This improves coverage for false-positive and provider-failure
paths but does not by itself complete the Phase 3 exit criteria.

Exchange-route results now explicitly mark their summed native amount as gross
edge volume and leave fund continuity unverified; the CLI states this is not an
amount proven to reach the exchange. Peel-chain detection is documented as a
topology candidate only, not proof of intent. These interpretation safeguards
do not by themselves complete the Phase 3 exit criteria.

An additive peel-chain evidence assessor now reports observed transaction-hash
availability, per-edge amount/asset fields, and intermediate-wallet activity
against the detector's existing low-activity threshold. Above-threshold
forwarders and edges without observed hashes are made explicit; hash presence
does not imply complete transaction coverage or peel intent. The assessor is
integrated into multi-hop trace results and CLI output. It exposes cycle-safe
candidate assessments, forwarding-wallet activity, and per-edge transaction
evidence while explicitly disclaiming intent and fund continuity. Cyclic
strongly connected components are excluded from the legacy detector invocation
to avoid unbounded predecessor walks; the result reports excluded cycle counts.
This closes the evidence-display gap, but Phase 3 still needs broader fixtures
for routing noise, path quality, and other false-positive classes.

**Temporal route assessment (October 2, 2026):** exchange routes now include a
chronology status based on whether observed edge-transaction timestamps admit
at least one nondecreasing sequence along the directed path. Missing or
incomplete timestamps produce `unknown`; incompatible known timestamps produce
`not_supported`. Temporally plausible results expose the selected transaction
hashes, timestamps, observed amounts, and asset denominations per edge so the
assessment can be audited. Per-edge amounts are not compared across the route:
they may use different assets and do not prove fund continuity. This does not
filter paths or claim fund continuity.

**Adjacent amount/time candidate evidence (October 6, 2026):** route output
matches exact positive amounts across adjacent edges only when timestamps are
ordered and asset identity agrees. ERC-20 candidates must share the same
contract address; symbol-only matches are not accepted. A general collector
also scans directed two-edge paths regardless of endpoint labels, so candidate
activity is not gated on a CEX attribution. It checks at most 1,000 paths and
retains at most 100 matching paths; the CLI reports both scan and result
truncation, and prints up to ten retained paths with two transaction-pair
examples each. Missing transaction evidence remains unknown; matches are
leads, not proof that funds continued through the route. By default both edges
must be in the directional trace graph. The optional
`--include-seed-opposite-direction-candidates` flag adds the seed's opposite-
direction native, internal, and significant legitimate token transfers to a
matching-only graph. It reuses already-fetched seed transactions, does not
change BFS expansion or the exported graph/CSV, and marks the candidate
evidence scope in the result. It does not combine opposite-direction evidence
at downstream hops. Tests cover the synthetic seed inbound/outbound match and
confirm the returned trace graph remains unchanged. The focused multi-hop suite
passes 59 tests and the full Python suite passes all 652 tests. Python
compilation and `git diff --check` pass. An earlier offline run against the
user-supplied normal-transfer CSV found 70 candidate pairs across four
upstream-to-downstream paths; the generic collector has not yet been validated
against that dataset. The supplied files were not modified. Commit `cbd83a3`
contains the initial exchange-path matcher; elapsed seconds, generic two-edge
path reporting, and optional seed-direction matching are uncommitted
follow-ups.

**Current gap (October 6, 2026):** Phase 3 remains incomplete. The documented
fixtures cover selected infrastructure halts, provider failures, transaction-
backed exchange routes, hop cutoffs, and peel-chain evidence, but broader
path-quality coverage for routing noise, dust, and other false-positive
classes is still needed. New synthetic fixtures verify that individually
sub-threshold ETH transfers do not accumulate into a dust edge and that a
temporally plausible route through a router remains an unverified path
candidate, not evidence of fund continuity. These are targeted regression
fixtures, not broad empirical validation. Chronology and per-edge observations
are evidence checks, not proof that funds remained continuous across a route.

**Fetch and candidate completeness (October 6, 2026):** each trace now returns
per-address/per-transaction-type fetch counts and reports when the tracer's
local BFS record cap was reached. That indicates possible truncation, not proof
that additional provider records exist. Previously, exact result counts of
1,000 or 10,000 were flagged as possible response boundaries. That heuristic
was removed for trace fetches when the tracer gained explicit `page`/`offset`
requests: a full page is followed by another request, and a short or empty
page ends the scan. This addresses the observed page-1-only behavior where
1,000-row responses were returned despite a larger downstream local cap.
Provider-side completeness is still unverified.
Unknown transaction evidence on a two-edge path is counted separately from
observed non-matches; the CLI cautions that no observed candidates do not
establish absence of a matching flow. Local-cap hits qualify candidate output
as potentially incomplete. API failures remain
errors, not partial success reports. Tests cover cap detection, below-cap
uncertainty, page-sized totals without a boundary warning, skipped fetches,
unknown candidate evidence, and the CLI warning language. The established
investigator paginator remains
unchanged. Trace fetching uses a separate page-based path with 1,000 records
per request for normal, internal, and ERC-20 transactions. Additional pages
consume API quota and remain subject to the tracer's local BFS cap. Mocked
tests cover pagination, exhaustion, overlapping records, malformed results,
local caps, and API failures; no live API response has yet validated
provider-side completeness. Further validation against provider responses and
independently reviewed traces remains necessary.

### Phase 4 — Signal calibration and monitoring — PARTIAL

#### Implementation — Analyst feedback loop (October 1, 2026)

Analysts can now mark detected signals useful or noisy from the Signals detail
panel without deleting signals or changing scores. This feedback is append-only,
allows historical evaluation of true/false positive rates, and is restored on
reload. The feature directly addresses the analyst feedback loop requirement.

**Implementation details:**
- Database: `signal_reviews` table stores append-only reviews with disposition
  {useful, noisy}, timestamp, and reviewer name.
- Backend: `POST /api/signals/<id>/review` validates and inserts feedback;
  `GET /api/signals` returns the latest feedback via `LEFT JOIN LATERAL`.
- Frontend: **ANALYST FEEDBACK** section in Signals detail panel with ✓ USEFUL
  and ⚠ NOISY buttons; button state reflects latest saved choice.
- Tests: 8 test cases covering valid/invalid dispositions, missing signals,
  DB errors, and feedback persistence.
- Database migration: `db/migrations/005_signal_reviews.sql` applied to production.

**Exit-criteria status (reviewed October 6, 2026):**

- Partial — analyst reviews provide feedback labels, but this roadmap does not
  record a retrospective precision/recall evaluation using those reviews.
- Met — the system retains signal context to explain why an alert exists;
  feedback does not delete or hide signals.
- Met — append-only useful/noisy reviews persist and are restored on reload.
- Met — signal cards show pattern and confidence, and the detail panel shows
  supporting context.
- Unverified — calibrated thresholds, confidence/severity separation, and
  duplicate/near-duplicate suppression have not been evidenced here as a
  completed calibration process.

**Status qualification (October 6, 2026):** the analyst-feedback mechanism is
implemented and persists useful/noisy dispositions, but this roadmap does not
record a completed retrospective analysis or threshold recalibration using
those reviews. Feedback collection is complete; evidence that detector
precision has been measured and scores calibrated remains to be established.

**Signal deletion controls (October 12, 2026):** the Signals tab now supports
permanent deletion of selected signals and a separately confirmed full-table
clear, including ignored and published signals that are not in the visible
list. Associated signal reviews are deleted; activity-history records are
retained with their signal reference cleared, and saved case-artifact snapshots
are retained. Single, selected, full-table, validation, unavailable-Layer-2,
and transaction-rollback behavior are covered by API tests. This is an
intentional exception to review-history retention: useful/noisy reviews remain
append-only during normal operation but are removed when their signal is
explicitly deleted. Detector calibration remains partial as described above.

**Triage result deletion controls (October 16, 2026):** the Triage tab supports
deleting selected per-address results from both manual and automatic triage
logs, or clearing both logs after typing `DELETE ALL TRIAGE RESULTS` and
confirming. The operation preserves the log headers, Monitor alerts, monitor
state, and investigation output files. Dashboard deletion, manual-log writes,
and automatic-worker writes share a process lock; two-file rewrites are staged
and restored on a replacement failure. Results from triage work that is still
running may be written after a deletion completes. API tests cover single,
selected, full-clear, validation, missing-address, and malformed-log cases.

**Monitor alert search (October 6, 2026):** the Monitor tab now filters the
existing alert feed by case-insensitive text across each loaded alert record,
including address fields and sender/recipient data where present. It uses the
existing `/api/alerts` response and ten-second polling; it does not add a
server-side search endpoint or change alert collection. The frontend tests and
production build passed, and the user confirmed the control appeared and
worked after rebuilding the frontend bundle and hard-refreshing the page.

**Monitor alert deletion controls (October 16, 2026):** the Monitor tab now
supports deleting selected active alerts or clearing the active alert CSV
after typing `DELETE ALL MONITOR ALERTS` and confirming. Archived alert files,
the monitor block cursor, and other runtime records are retained. Active-file
rewrites are atomic and share an advisory lock with `AlertLogger`; a durable
sequence sidecar prevents alert IDs from being reused after deletion. API tests
cover single, selected, clear-all, malformed/duplicate identity, and
confirmation cases. Producer-side ID sequencing and deletion have offline
regression coverage. The feature has not been exercised against a live monitor
process in this worktree.

**Signal score explanation (October 6, 2026):** the Signals detail panel now
renders stored `context_json.score_factors` in a **WHY THIS SCORE** section,
distinguishing positive and negative factors. Missing/malformed rationale is
handled explicitly, and the UI states that the rule-based score is not a
probability or confidence estimate. The scoring algorithm and weights are
unchanged. Frontend tests pass and the production build succeeds with its
existing large-bundle advisory. The user visually confirmed the populated
factor display, color distinction, and score disclaimer in the feature
worktree. No signal without saved factors was available, so that fallback
state was not visually exercised.

**Signal wallet lifecycle window (October 6, 2026):** the initial empty-state
clarification did not solve the user’s report that all signals lacked
lifecycle data. Investigation established that the dashboard’s June 10
signals were being compared against the 30 days before the current October 6
date. The API and UI now anchor the window to the selected signal’s
`block_time` (or `created_at` fallback), showing detected exchange activity
in the preceding 30 days. Cache keys are signal-specific as well as
wallet/chain-specific. A live read-only check found 1–12 matching events for
each of the eight inspected signals. The full Python suite (648 tests), API
tests (229), frontend tests (144), and production build pass; the updated
display still needs user visual confirmation. This remains signal-derived
data, not a complete on-chain history.

**Commits:**
- `a136d5d feat: add analyst signal feedback` — database, API, UI, tests
- `cb712da refactor: share dashboard formatting helpers` — internal consolidation
- alert volume is manageable for a real analyst.

#### Acceptance review — Phases 1–4 (October 6, 2026)

This review compares the stated phase exit criteria with the current
implementation and repository tests. It is not a new live-database,
deployment, or analyst-outcome audit. “Partial” means some supporting
capability exists but the full criterion is not demonstrated; “unverified”
means the repository does not establish the operational result.

| Phase | Exit criterion | Status | Evidence and remaining gap |
|---|---|---|---|
| 1 | Inspectable provenance for every material fact | Partial | `core/contracts.py` and `core/evidence.py` define versioned provenance and result links; the evidence store and web-intelligence path persist source observations. The result envelopes also describe evidence placeholders. This does not demonstrate that every material fact in every investigation and trace is linked to persisted transaction/provider evidence. |
| 1 | Missing data cannot masquerade as empty data | Partial | `ProviderState` distinguishes `unavailable` from `empty`, and evidence-schema availability is explicit and tested. Error-state coverage exists for selected providers and routes, but this guarantee has not been verified end-to-end across every collector and result surface. |
| 1 | Repeated runs are idempotent | Partial | Signal writes use `(chain, tx_hash)` conflict handling and evidence-result links are idempotent. Evidence observations themselves are append-only by design; system-wide ingestion/replay idempotency is not established by these tests. |
| 2 | Identity claims show evidence and confidence | Partial | Entity/address records carry confidence, labels retain source/confidence and optional source URL, and the dashboard surfaces identity metadata. There is no demonstrated evidence link and confidence rationale for every static, imported, inferred, and analyst identity claim. |
| 2 | Contradictory labels are visible | Partial | Multiple label rows and aliases can be surfaced; web evidence also has a separately scoped possible-contradiction review. No complete cross-source identity conflict view or resolution workflow has been verified across all label sources. |
| 2 | Analyst decisions are durable and auditable | Partial | Address labels, evidence reviews, contradiction reviews, and signal reviews retain append-only records; entity assignment/confirmation is supported. End-to-end auditability of every identity confirmation/rejection and its supporting evidence has not been verified. |
| 3 | Fixtures cover common trace false positives | Partial | Tests cover infrastructure halt ordering, unknown contracts, failed/successful volume probes, transaction-backed routes and hop cutoff, chronology, peel-chain caveats, native/token amount separation, known-router route noise, and repeated sub-threshold dust transfers. Broader analyst-reviewed routes and other false-positive classes remain. |
| 3 | Trace results separate observed facts from inference | Partial | Route output carries observed edge transaction evidence, chronology status, and explicit fund-continuity caveats; peel chains are identified as topology candidates. A general path-confidence model and a consistent fact-versus-inference contract for all trace findings are not established. |
| 3 | Output remains useful when enrichment providers fail | Partial | Selected price and volume-probe failures have tested fallbacks; failed classification probes do not falsely halt a wallet. End-to-end partial-result behavior for all enrichment and trace data providers remains unverified. |
| 4 | Signal quality can be measured/calibrated | Partial | Persistent useful/noisy reviews provide feedback labels, but the configured database currently has only two review events covering one distinct signal (latest disposition: noisy) across 396 signals. This is insufficient for retrospective precision/recall analysis or threshold recalibration. |
| 4 | Explain why a signal exists | Partial | `signal_engine.py` stores score factors in `context_json`, and the Signals detail UI now renders them with an explicit no-rationale state. Automated frontend tests/build pass; the user visually confirmed the populated state and wording. No no-rationale signal was available to inspect, and feedback does not delete or hide the event. |
| 4 | Durable analyst feedback loop | Met for feedback collection | Useful/noisy reviews are append-only, restored on load, and covered by API/UI-related tests. This does not by itself prove detector calibration. |
| 4 | Score explanations | Partial | Pattern and score are displayed, and the detail UI now lists stored factors while clarifying that the score is not a probability/confidence estimate. The populated UI and wording were visually confirmed; the no-rationale fallback was not available for visual inspection. A distinct confidence value is not clearly presented. Score bounds and factor behavior have unit tests. |
| 4 | Alert volume is manageable for a real analyst | Unverified | No measured alert-volume review or operational analyst assessment is recorded. |

**Phase 3 test increment (October 6, 2026):** the multi-hop suite now includes
boundary coverage proving that a transfer exactly at `min_eth` is retained
while a just-below-threshold transfer is excluded, and a router-path fixture
whose edge timestamps run backwards. The latter remains a directed graph path
with `chronology_status: not_supported`, no chronology evidence, and
`fund_continuity: unverified`; it is not mislabeled as temporally plausible.
An analyst-reviewed trace from the user's prior run was also provided. In its
normal-transfer CSV, 70 of 73 high-value inbound transfers had exact-amount
outbound counterparts within 13.2 minutes (67 within 10 minutes), through two
upstream and two downstream counterparties. The user judged this a repeated
pass-through pattern worth investigating. Matching values and close timing
support a candidate route but do not prove fund continuity; the test fixture
therefore asserts candidate chronology while retaining `fund_continuity:
unverified`. The 372-row normal CSV also contains 223 transfers below
1e-6 ETH, totalling about 0.000004 ETH, and the user identified these tiny
transfers as incidental rather than the principal pattern. The 1,000-row
internal CSV contains only 1e-10/1e-11 ETH entries from four sources and may
reflect a capped collection. The ERC-20 CSV has 108 contracts and many
ETH-like symbols; symbols alone cannot establish token identity. Both graph
exports have blank node labels/classifications and zero node ETH totals,
limiting their standalone provenance value.

All 55 multi-hop tests and the full 648-test Python suite pass. Further work
should use additional analyst-reviewed traces before changing thresholds or
asserting a generalized detector.

**Phase 3 fixture increment (October 11, 2026):** two deterministic trace
fixtures now verify that a known router's unrelated outflow cannot produce a
false exchange route and that multiple individually sub-threshold transfers
do not accumulate into a dust edge. An additional trace regression verifies
the token-metadata warning explicitly disclaims token authenticity, victim
impact, and sender intent. A further end-to-end case makes the ETH price
provider fail under a USD filter and verifies the qualifying native-ETH edge
remains present with an unknown USD value. The targeted multi-hop suite passes
**68 tests** and the full Python suite now passes **752 tests**. Phase 3 remains
partial pending broader analyst-reviewed routing cases, other provider-failure
coverage, and empirical validation.

**Signals visual check (October 6, 2026):** the user inspected the built
feature-worktree page and confirmed the saved-factor explanation, positive /
negative distinction, and score disclaimer are visible. No signal lacking
saved rationale was available; that fallback remains implemented but not
visually confirmed. The user check unblocks continuing other roadmap work.

**Lifecycle UI follow-up (October 6, 2026):** after the user reported every
wallet was empty, investigation found the current-date cutoff excluded the
historical June signal dataset. Lifecycle periods are now measured backward
from the selected signal, not today, so historical signals show their
contemporaneous preceding activity. An explicit empty state remains for
signals with no matching events in that anchored window. The source
limitation (detected signals, not full chain activity) remains visible. The
user has not yet confirmed the updated display visually.

**Phase 4 feedback-data check (October 6, 2026):** a read-only aggregate query
against the configured database found 396 signal events and two append-only
review events, both for the same signal; its latest disposition is noisy.
One reviewed signal cannot establish precision/recall, compare score bands, or
justify threshold recalibration. Continue collecting independent analyst
reviews before attempting any calibration claim or changing score weights.

### Phase 5 — On-demand web evidence

Implement:

- provider abstraction;
- bounded search;
- source and excerpt storage;
- deduplication;
- claim/provenance model;
- grounded LLM summarization;
- contradiction detection;
- analyst review actions;
- dashboard evidence panel;
- cache and rate-limit controls.

Exit criteria:

- every generated web claim cites source evidence;
- low-quality mentions do not automatically alter identity;
- failures are non-blocking and visible;
- prompt injection and unsupported claims are tested.

### Phase 6 — Analyst workflow and reports

Implement or refine:

- cases;
- evidence attachments;
- connected investigations;
- annotations;
- comparison;
- durable state;
- sealed reports;
- chain-of-custody manifests;
- export formats.

**Phase 6 increment (October 12, 2026):** investigation and trace PDFs now
write an adjacent JSON sidecar with the PDF SHA-256 digest, byte size,
generation time, report type, and chain/address identity. The manifest is
written atomically, and an export reports failure if it cannot be written.
`ReportExporter.verify_export_manifest()` checks the digest and size, rejects
artifact path traversal, and reports whether the artifact matches the
presented sidecar. This is an unsigned local integrity record, not a
cryptographic seal or an independent chain-of-custody trust anchor. Seven
deterministic tests cover both PDF export paths, manifest and digest shape,
tampering, path traversal, and missing-artifact/write failures. Phase 6 remains
partial: independently trusted signatures, structured input/source provenance,
sealed HTML, and durable case-linked report attachments remain unimplemented.

Exit criteria:

- a complete investigation can be resumed and audited;
- evidence and analyst decisions survive browser and process restarts.

### Phase 7 — Grounded reporting and publication workflow

Implement or refine:

- structured report generation;
- draft generation from verified context;
- factual validation;
- analyst editing;
- approval/rejection;
- no automatic publishing;
- publication history.

Exit criteria:

- drafts are useful without adding unsupported interpretation;
- every draft can be traced to underlying evidence.

**Phase 7 implementation (October 16, 2026): implemented; analyst operation
and production database migration remain to be performed.** Draft generation
now rejects unsupported numeric claims, validates cached drafts before reuse,
and records generated drafts in the workflow history. Deterministic signal
reports expose stable evidence IDs and chain-aware transaction links from
stored signal fields and `context_json`. The Signals detail panel displays the
report, source limitations, evidence references, draft editor, per-sentence
evidence selection, analyst attestation, workflow history, and approve/reject
controls. Approval is blocked unless the current draft has a current saved
review, each sentence cites known evidence, cited numeric values match, and
the analyst attests to checking wording and attribution. CLI approval enforces
the same saved-review requirement. Reject reasons and externally published
URLs/timestamps are appended to `signal_workflow_events`; publication is
recorded only after the analyst says the post already exists. No automatic
publishing is implemented. Apply
[`007_signal_draft_workflow.sql`](./db/migrations/007_signal_draft_workflow.sql)
before using the workflow; the fresh-install schema and README include it.
Explicit signal deletion also removes its workflow events in the same
transaction, matching the existing delete semantics.

**Exit-criteria assessment:** the workflow provides a deterministic,
source-linked report and prevents unreviewed or mechanically unsupported
drafts from being approved. It does not automatically prove semantic truth:
analyst attestation is a human control, and the stored provider records are not
independently verified by the report. This limitation is visible in the UI
and report. Tests cover report evidence IDs and chain links, missing/malformed
source context, sentence-level citations, stale mappings, unsupported
numbers, the analyst-review gate, generated/saved/approved/rejected/
publication-record events, manual publication recording, deletion cleanup,
and the rule that approval is not publication. Therefore Phase 7's
implementation scope is complete as an analyst-controlled workflow; factual
quality in operational use still requires analyst diligence and has not been
represented as automated fact-checking.

### Phase 8 — Decommissioning and simplification

After the audit and replacement features are validated:

- remove obsolete routes and UI;
- remove duplicate implementations;
- retire unsupported integrations;
- migrate or archive obsolete data;
- update documentation;
- remove dead configuration;
- reduce dependency and operational complexity.

Exit criteria:

- the system is smaller or clearer where possible;
- no removed feature leaves broken references, stale tables, or hidden jobs;
- regression tests confirm retained behavior.

**Phase 8 first increment (October 16, 2026):** the monitor-spawned automatic
triage worker no longer maintains its own CSV append/locking implementation.
It now delegates both existing CSV outputs to `triage_alert_store`, which
serializes the paired writes under the same lock already used by the manual
triage CLI and dashboard. Both files and all current CLI/dashboard workflows
are retained; no data was migrated or deleted. A deterministic test covers
header creation, repeated append, multiple outputs, and extra-field handling.
This is an initial shared-persistence seam, not completion of triage
consolidation or Phase 8. The manual CLI still uses pandas for deduplicating
and replacing its log, and the dashboard still has its own legacy CSV reader;
those paths need separate compatibility tests before further refactoring.

### Phase 9 — Connected analyst workflow

Connect Monitor alerts, Triage decisions, Signals, wallet investigations, and
multi-hop traces through the existing case system. This is a workflow layer:
the underlying tools and data stores remain independent.

Acceptance criteria:

- analysts can attach monitor alerts, triage results, signals, and completed
  wallet-investigation summaries to the active case as durable snapshots;
- a case can reopen a trace and navigate from saved wallet evidence back to
  investigation without re-entering the address;
- navigation preserves `(chain, address)` when the source records that
  identity; legacy rows without chain provenance are visibly identified and
  must not auto-launch on an assumed chain;
- monitor and triage records carry chain provenance for new rows, while old
  CSV rows remain readable and explicitly unassigned;
- tests cover artifact validation/persistence payloads, chain separation,
  legacy compatibility, and context handoff;
- no underlying monitor, triage, signal, investigation, or trace capability is
  merged, removed, or silently rewritten.

**Implementation status (October 2026): in progress.** The first increment
adds case snapshots for monitor alerts, triage results, signals, and completed
investigations; it adds chain provenance to new monitor/triage output and
preserves it across investigation/trace navigation. Existing trace snapshots
remain the trace-to-case path. Offline regression tests and the production
build pass, but the database migration has not been applied or validated
against a live database, and a browser-driven workflow run remains
outstanding; Phase 9 is not complete. The October 2026 Cases follow-up adds
saved investigation-summary viewing, separate rerun navigation, editable case
metadata including seed chain, surfaced request errors, and reversible
archive/restore. Migration `009_case_archive_and_seed_chain.sql` is pending;
the end-to-end browser flow and shared-server active-case behavior still need
deployment-level validation.

**Cases follow-up verification (October 17, 2026):** full Python tests pass
**844**, the dashboard API suite passes **298**, frontend tests pass **160**,
and the production build succeeds. The archive/seed-chain migration is not
applied to a live database; these results do not complete Phase 9 acceptance.

---

## 9. Testing strategy

Testing must measure correctness, not merely code coverage.

Required test categories:

- address normalization;
- chain separation;
- transaction normalization;
- known exchange and protocol fixtures;
- CEX internal-transfer false positives;
- dust and routing noise;
- bridge and mixer halt behavior;
- clustering and entity attribution;
- conflicting labels;
- sanctions and high-risk exposure;
- signal scoring and calibration;
- duplicate ingestion;
- provider failure and stale-cache behavior;
- web-result deduplication;
- web claim citation;
- LLM grounding and prompt-injection resistance;
- report reproducibility;
- dashboard API/UI contract tests;
- database migration and seed validation.

For high-risk rules, maintain hand-reviewed fixtures with expected results.

Every bug involving an incorrect identity, trace, risk result, or generated
claim should become a regression test.

---

## 10. Operational and security requirements

- Secrets must remain in environment configuration or a proper secret store.
- Logs must not expose API keys or sensitive credentials.
- External content must be treated as untrusted input.
- Web pages and social content must not be allowed to override system
  instructions or execute commands.
- Provider terms, rate limits, robots rules, and copyright constraints must be
  respected.
- Generated reports must not expose internal-only notes accidentally.
- Database access must use least privilege.
- Destructive migrations require explicit review and backups.
- Persistent state must be inventoried before cleanup.
- External-service outages must degrade gracefully.

---

## 11. Definition of done for a major feature

A major feature is not complete when code exists. It is complete when:

1. The product reason is documented.
2. The feature is mapped across backend, frontend, persistence, configuration,
   and operations.
3. Inputs and outputs are explicitly defined.
4. Accuracy risks and failure modes are identified.
5. Provenance is included where relevant.
6. Errors are visible and non-misleading.
7. Existing behavior and compatibility are assessed.
8. Targeted tests cover normal, edge, failure, and adversarial cases.
9. The dashboard and CLI behavior are consistent where both expose it.
10. Documentation and examples are updated.
11. The scope inventory is updated.
12. Removal or deprecation impact is recorded if the feature replaces existing
    functionality.

---

## 12. Decision filter for future work

Before implementing a feature, ask:

- Does this improve identity accuracy?
- Does this improve trace or path correctness?
- Does this improve evidence and provenance?
- Does this reduce analyst time or false positives?
- Does this make uncertainty clearer?
- Is this better implemented by integrating an external tool?
- Does it duplicate an existing capability?
- What persistent state, database, API, or UI surfaces does it touch?
- How will it be tested against incorrect results?
- What happens when the data source fails?

If the feature does not materially improve trusted intelligence or analyst
workflow, it should not be prioritized merely because it is technically
interesting.

---

## 13. Current status and immediate next action

### Critical blocker 0 — native ETH balance-sheet accuracy

**Implementation status (October 2026):** Steps 1–6 of
[the balance-sheet audit](./docs/balance_sheet_audit_2026-10-08.md) have been
implemented and committed separately, then merged to local `main` in
`3b6b329` (not pushed). Deterministic
synthetic-ledger tests cover source failure/empty distinctions, transfer
validity and trace identity, bounded reconciliation, native-ETH counterparties,
metric semantics, display precision, and USD valuation provenance. CLI,
structured summary, PDF, and dashboard output contracts are documented in
[INVESTIGATION_OUTPUT_SPEC.md](./INVESTIGATION_OUTPUT_SPEC.md) and
[CANONICAL_CONTRACTS.md](./CANONICAL_CONTRACTS.md).

**Resolution status: implementation complete; blocker remains open pending
broader operational validation.** Four Ethereum wallets have now been
exercised: the original live wallet through CLI and local dashboard in
separate runs, two additional flagged wallets through text/JSON with a
100-normal-row cap, and one low-activity wallet with 32 normal and one
internal record. The additional text and JSON outputs matched; capped
histories remained `partial` with residual unavailable. The low-activity
fetched ledger had a zero-wei residual, but its investigation remained
`partial` because provider completeness was unverified. No dashboard checks
were run for the additional wallets, and no production deployment was
validated. See [CURRENT_STATE.md](./CURRENT_STATE.md) and the
[balance-sheet audit](./docs/balance_sheet_audit_2026-10-08.md).

**Additional operational checks (October 11, 2026):** two more saved flagged
wallets were exercised through the text-report/JSON pipeline with a 100-row
normal-history cap. Both produced matching output values, used successful
opening and end-block RPC snapshots, and correctly remained `partial` with
unavailable residuals because normal history hit the cap. This demonstrates
the fail-closed state on more than one wallet, not provider completeness,
full-ledger reconciliation, dashboard parity, or production behavior. Exact
figures and the saved-before-data limitation are in the balance-sheet audit.

A fourth low-activity saved wallet fetched 32 normal and one internal record
without reaching the pagination cap. Its fetched ledger reconciled exactly to
zero residual, while provider completeness remained unverified and the overall
investigation remained `partial`. This confirms arithmetic on another response
but is not independent evidence of provider completeness.

### ERC-20 token triage — implemented; validation remains partial

Candidate-first token triage is implemented and merged into local `main` as
`05485a4` (not pushed).
Offline coverage verifies event-preserving normalization/pagination,
contract-keyed raw-unit positions and current-price estimates, candidate-only
balance-query selection and budgets, separately retained all-event and
candidate outputs, unavailable-versus-empty API behavior, and the dashboard
view model. The full Python suite passes (752); the focused token/trace/API/
contract suites pass (338, including 233 API endpoint tests); 154 frontend
tests pass; and the production build
succeeds with the existing large-bundle advisory. Two bounded live
token-provider checks have run: an earlier 100-event run reached its local
cap, and an October 11 bounded-range run returned 135 events and 29 contract
positions with two latest-balance reads succeeding. See the triage audit for
scope and retrieval times. Etherscan history completeness, broader runtime
behavior, and the overall account daily quota remain unverified. Details and
remaining limits are in the
[ERC-20 triage audit](./docs/erc20_token_triage_audit_2026-10-09.md).

**Token-metadata wording finding (October 11, 2026):** trace output now appends
an explicit caveat that metadata flags do not establish authenticity, victim
impact, or intent; a regression test protects that warning. The legacy summary
display and `spoof_token_addresses` field were legacy-compatible at the time.
The CLI now uses the neutral label `Token metadata review at` and reads the
canonical `token_metadata_review_addresses` field, falling back to the legacy
field for older result objects. The legacy field remains in structured output
for compatibility. The separate chain-monitor spoof-alert wording has not
been validated as part of this trace change.

**Recipient-label follow-up (October 10, 2026):** Etherscan page checks for the
three saved top recipients identified two Binance Deposit addresses and one
address Etherscan marks as `Fake_Phishing4309467` / a poisoning address.
Source, retrieval date, confidence, and source URL are recorded in the manual
label supplement. The balance-sheet report now separates labeled high-risk
outflows from unknown outflows and displays labeled recipient coverage
separately from known-destination share. Re-running the saved CSVs offline
produced **3/3 labeled recipients**, **3,176.2705 ETH** to Binance-labeled
addresses, **5,908.2168 ETH** to the Etherscan high-risk-labeled address, and
**34.96%** known-destination share. These labels are a manually maintained
local subset, not automatic Etherscan label coverage. A separate saved-wallet
review found **0/15** recipients matched local labels; this means only that
none of those recipients were labeled in the local data, not that none have
Etherscan or other external labels. Provider completeness and live wallet
behavior remain unverified.

**Current status snapshot (October 16, 2026):** Phase 0 is complete. Phases 1–2
have substantial evidence and chain-aware identity foundations. The native-ETH
balance sheet is implemented and has been exercised on four wallets; arithmetic
agreement does not prove provider completeness, and results remain `partial`
where required. ERC-20 triage is implemented and merged locally; offline
tests pass and two bounded live checks succeeded, but provider completeness
and the account-wide quota remain unverified.
Phase 3 remains incomplete. Phase 4's
analyst-feedback workflow is implemented, while retrospective calibration is
unverified. Phase 5 has a working bounded on-demand release. Phase 6 remains
incomplete for report/export provenance and chain-of-custody coverage; its
first unsigned PDF digest manifests are implemented, but durable case-linked
exports, trusted signing, and source provenance remain open. Phase 7's
analyst-controlled reporting and publication workflow implementation is
complete; it does not automatically prove semantic truth and remains
dependent on careful analyst review. Phase 8 has started with a non-destructive
consolidation of automatic triage CSV writes; no obsolete routes, data, or
integrations have been removed. The wallet balance-sheet accuracy blocker
also remains open pending broader operational validation. See the
[balance-sheet](./docs/balance_sheet_audit_2026-10-08.md) and
[token-triage](./docs/erc20_token_triage_audit_2026-10-09.md) audits and the
current handoff at the end of this section for remaining validation and
accuracy work. Phase 9 has started with a connected analyst workflow; its
acceptance criteria and validation remain incomplete.

**Latest verification (October 17, 2026):** the connected case workflow commit
`11b6a3c` is merged into local `main` (not pushed). The full Python suite
passes **844 tests**, the dashboard API suite passes **298 tests**, the
frontend suite passes **160 tests**, and the production build succeeds with
the existing large-chunk advisory. Migration `009_case_archive_and_seed_chain.sql`
has not been applied to a live database; a browser-driven end-to-end workflow
and shared-server active-case behavior remain unverified.

**Latest verification (October 16, 2026):** Phase 6 PDF digest-manifest work
was committed as `1554762` and merged into local `main` as `9917719` (no push
or deployment). The Phase 7 implementation was committed as `82ba309` and
merged as `140b6ad`; its full Python suite passed **819 tests** (one existing
`websockets.legacy` deprecation warning), the API endpoint suite passed **279
tests**, the frontend suite passed **156 tests**, and the production build
succeeded with the existing large-chunk advisory. Phase 8's initial
non-destructive triage-store change was committed as `e48e4ff`; its targeted
triage tests passed **33 tests** and the full Python suite passed **820 tests**.
No live wallet/provider or production-database operation was part of these
checks. The latest bounded token-provider check remains the previously
recorded October 11 run: 135 transfer events and 29 contract positions over
blocks 0–26,163,294, with two candidate `latest`-balance reads. That run was
capped at 250 seed records and reported `bounded_range_provider_unverified`;
provider-side completeness and the account-wide quota remain unverified. The
Phase 6 verification remains as recorded above; Phase 7/8 tests do not close
Phase 6 or the balance-sheet operational-validation gaps.

**Phase 9 initial verification (October 16, 2026):** the full Python suite
passes **832 tests** (baseline 820), including API, triage, and monitor-chain
provenance regressions. The standalone API suite passes **286 tests** (baseline
279), the frontend suite passes **160 tests** (baseline 156), and the
production build succeeds with the existing large-chunk advisory. Frontend
workflow tests cover request shape/error propagation and known-versus-missing
chain navigation intent. This does not validate a live PostgreSQL migration,
database-backed artifact lifecycle, or browser-operated end-to-end workflow;
Phase 9 remains in progress.

Phase 0 scope audit is complete; findings and limitations are recorded in
[SCOPE_AUDIT.md](./SCOPE_AUDIT.md). Canonical contracts are implemented
additively in `core/contracts.py` and are exposed by wallet-investigation
summaries and multi-hop trace results while preserving legacy fields.

The evidence foundation is in place: append-only evidence records, result
links, freshness, review dispositions, and case-artifact persistence are
implemented, with local migrations `001`–`004` applied.

Phase 5, on-demand web evidence, has a working initial release: exact-address
matching, bounded source-tier-ranked results, citations, persistence, analyst
reviews, and case attachments. The initial implementation covers the four
Phase 5 exit criteria: generated summaries/excerpts retain source citations,
mentions remain `reported` rather than changing identity, failures are
non-blocking and visible, and prompt-injection/unsupported-output tests are in
place. The search service now uses a provider interface with a Tavily adapter;
provider-specific requests and response normalization are isolated from
address verification, persistence, and caching. Only Tavily is currently
implemented, so adding a second provider remains future work.

**Provider rate-limit handling (October 2, 2026):** when a search provider
returns HTTP 429, the service now honors `Retry-After` (seconds or HTTP date),
uses a 60-second fallback when absent or invalid, and caps cooldowns at one
hour. Repeated requests to that endpoint are suppressed during the
process-local cooldown, while fresh cached evidence is still served. The
Investigate panel explains when the provider is throttling requests and when
to retry. This is intentionally a per-process guard; deployments with multiple
Flask workers do not yet share cooldown state.

**Provider abstraction (October 2, 2026):** `WebSearchProvider` defines the
normalized address-search contract, and `TavilySearchProvider` owns the
current endpoint's request/authentication and response parsing. Existing
endpoint/key configuration and result behavior are preserved; another provider
can be injected without changing evidence verification or persistence.

Phase 6 also has review and attachment capabilities, while broader reporting,
chain-of-custody, and export goals remain future work.

**Public-intelligence hardening completed in the current implementation:**
the excerpt-selection prompt treats titles and snippets as untrusted data,
and adversarial regression tests verify that prompt-injection text cannot
induce fabricated quotations or override persisted citations and `reported`
claim status. Optional model assistance remains disabled by default.

When `WEB_INTELLIGENCE_LLM_ENABLED=true`, an analyst can explicitly trigger a
separate comparison of persisted snippets with **RUN AI COMPARISON**; public
mention search does not automatically invoke contradiction screening. The
comparison accepts only exact quotes tied to two distinct evidence IDs and
displays both source citations for analyst review. A candidate is not a
verified contradiction; the model does not decide which source is correct or
change entity labels. Search-time exact excerpt selection remains a separate
model call. Both model tasks use required structured tool outputs;
non-conforming output is rejected instead of being parsed as free-form JSON
or treated as no conflict.

Analyst decisions on candidate pairs are now append-only in
`evidence_contradiction_reviews`, with the dispositions
`possible_contradiction_confirmed`, `not_a_contradiction`, and
`needs_follow_up`. Each decision is scoped to the source pair and subject and
may be associated with an investigation result and active case. The latest
decision is restored on subsequent searches. Migration
`db/migrations/004_web_contradiction_reviews.sql` is applied locally.

**Current implementation status (October 1, 2026 — Analyst Feedback Release):**

source comparison is manual and available through **RUN AI COMPARISON** after
Public Intelligence results load. The change is merged into local `main` as
`d353be1`; automated backend/frontend tests and the production build pass. The
user has confirmed that the live Public Intelligence search and manual
comparison both work.

**Signal calibration** now has an analyst feedback loop: the **Signals** tab's
detail panel records append-only `useful` / `noisy` reviews in the
**ANALYST FEEDBACK** section, and restores the latest choice when signals are
loaded again. Feedback does not change a signal's score, allows analysts to
mark false positives/negatives without deleting signals, and enables
historical evaluation of detector precision. Migration
`db/migrations/005_signal_reviews.sql` has been applied to the production
database; the feature is live and verified working. Merged into local `main`
as `a136d5d`.

**Formatting consolidation** reduced frontend duplication: shared ETH, USD,
date, and address formatters are now centralized in
`dashboard/frontend/src/components/graph/formatters.js` and used across 6+
components. Merged into local `main` as `cb712da`.

At the time of this October 1 implementation note, 217 API tests and 144
frontend tests passed and the production build succeeded. The recorded local
`main`-ahead-of-`origin/main` status is historical, not the current branch
status.

**Acceptance-status review (October 6, 2026):** the criterion-by-criterion
review of Phases 1–4 is recorded in the table under Phase 4. The Layer 1
chain-label implementation was subsequently merged into local `main` in
`05485a4`; automated regression tests pass, but multi-chain live-provider
behavior and remote publication/deployment remain unverified.
The review identifies partial or unverified criteria in each of Phases 1–4;
do not infer full phase completion solely from feature presence or passing
tests.

The comparison prompt has since been tightened to require explicit
incompatibility over the same fact, subject, metric, scope, units, and
timeframe; it directs the model to omit mere corroboration, different event
stages, or amount differences that may be rounding or estimation. This is a
conservative prompt-level guardrail, not a deterministic truth check.

In a live retest of the same address, comparison displayed a failed/rejected
screening message rather than candidates. This is not evidence that no
conflicts were found, and it is not established whether the prompt refinement
caused the difference. The UI now distinguishes failure, citation rejection,
and unavailable-evidence statuses and displays the returned warning. The user
later showed a successful run for the same address with cited candidates and
an analyst decision saved. These differing runs show variable outcomes, not
that every candidate is correct or that a rejected run found no conflicts.
“Excerpt selection: rejected” is a separate search-time quotation feature.
The user considers AI comparison complete and wants to move on; retain these
outcomes as limitations and do not schedule further comparison work unless
the user reopens the feature.

**Current remaining work and recommended order (October 16, 2026):**

1. Continue native-ETH operational validation only where it adds evidence.
   Four wallets have been exercised, but Etherscan provider completeness and
   production parity remain unverified. Keep results `partial` where required;
   arithmetic agreement alone cannot close the blocker.
2. ERC-20 triage has two bounded live checks: one 100-event run hit its local
   cap, while a separate block-bounded run returned 135 events and 29 contract
   positions with two successful latest-balance reads. Provider-side event
   completeness and the account-wide daily quota remain unverified.
3. Done (October 11): the trace CLI summary now uses neutral metadata-review
   wording and prefers the canonical field while retaining legacy structured
   output and fallback behavior. The separate chain-monitor spoof alert is
   outside this change and remains unverified.
4. Close the partial/unverified Phase 1–4 acceptance gaps identified in the
   Phase 1–4 review; do not treat code presence as acceptance.
5. Phase 6 is active. PDF exports now receive unsigned local digest manifests;
   next, connect reports to durable case artifacts and define trusted signing.
   Treat the current manifest as tamper-evident metadata only when independently
   trusted, not as a cryptographic seal.
6. Continue Phase 3 path-quality validation beyond the synthetic router-noise
   and dust fixtures, with additional analyst-reviewed cases and provider-
   failure scenarios, using
   [INVESTIGATION_OUTPUT_SPEC.md](./INVESTIGATION_OUTPUT_SPEC.md) as the output
   contract.
7. For Phase 4, the read-only feedback aggregate now contains 15 review rows
   for 14 distinct signals (latest labels: 9 useful, 5 noisy). Reviews cover
   only two patterns and all reviewed signals are in the highest score band.
   This supports preliminary case review, not representative precision/recall
   or threshold calibration. Collect broader feedback across patterns and
   score bands before changing thresholds.
8. Done (October 16): Phase 7 structured reporting and analyst-controlled
   publication workflow are implemented. Keep semantic validity as a human
   review responsibility; never auto-publish.

The Layer 1 chain-label implementation described under Phase 2 is verified in
local `main`; this worktree's feature commit is an ancestor of that local
branch. Remote publication/deployment is not verified, and this does not by
itself close the broader multi-chain identity acceptance criteria.

Phase 5's on-demand web-evidence workflow is a working initial release with
bounded search, citations, persistence, analyst dispositions, and visible
failure states. It currently has one provider implementation, and rate-limit
cooldown is process-local. AI comparison is explicitly out of the current
work queue unless the user reopens it.

The canonical contract design is recorded in
[CANONICAL_CONTRACTS.md](./CANONICAL_CONTRACTS.md). The additive builders are
implemented in `core/contracts.py`, and the first production result paths now
expose canonical metadata while preserving legacy dashboard fields:

- wallet investigation summaries include result identity, request metadata,
  provider/evidence placeholders, and warnings/errors;
- multi-hop trace results include the same metadata plus trace request and
  graph counts;
- legacy `edges`, `nodes`, `address`, and investigation summary fields remain
  available during migration.

The additive provenance migration at `db/migrations/001_canonical_evidence.sql`
creates append-only evidence records and result links with explicit source,
status, freshness, subject, retrieval, and content-hash fields. It has been
applied to the local database.

`core/evidence.py` now exposes `EvidenceStore.is_available()` so integrations
can verify that both tables exist before attempting persistence. Missing
evidence tables must remain an explicit unavailable state, never an empty
successful evidence result.

The bounded public-mention service is implemented in
`core/web_intelligence.py`. It is intentionally on-demand and provider
agnostic: it searches the exact normalized address, caps and deduplicates
results, stores mentions as `reported` web evidence, and never promotes a
mention into an entity label or confirmed identity. It uses Tavily's REST
`POST /search` endpoint by default; keyless Search mode is used when
`WEB_SEARCH_API_KEY` is unset. Set `WEB_SEARCH_ENDPOINT` to an empty value to
disable the provider.
Fresh persisted mentions are cached for six hours and remain marked as
reported leads. A result qualifies only when the exact address appears in its
title, provider excerpt, or returned source text; an address appearing only in
the URL does not qualify. The UI distinguishes checked searches with no exact
matches from candidates whose source text could not be verified.
The Tavily adapter sends a bounded JSON query and normalizes `results[]`,
including Tavily's `content` and `published_date` fields.

The first analyst-facing workflow is now available through
`POST /api/investigate/web-intelligence` and the Investigate result panel.
The prominent amber action is explicit, shows provider state and cited
mentions, and does not run automatically for every investigation.

Public-intelligence results now receive explainable, rule-based publisher-type
and relevance labels. A search candidate is only displayed and persisted when
the exact target address is found in its title, provider excerpt, or returned
source text; query relevance and an address in the URL alone do not qualify.
Tavily is asked for raw text for candidates so unrelated query matches can be
discarded. Candidates without retrievable text are suppressed and reported as
unverifiable rather than treated as proof that no public mentions exist.
Relevance uses returned title/excerpt/URL and up to 50 top investigation
counterparties; it does not score credibility or confirm a claim. Analysts can
attach a saved, reported web mention to the active case as a
provenance-preserving case artifact.

Search requests consider up to 20 Tavily candidates, rank recognized publisher
types in the supplied authority tiers (1 through 6) ahead of unclassified
domains, and display 10 initially. Analysts can reveal five more per click
until all available results are shown or the 20-result ceiling is reached.
The publisher directory is an explicit, maintainable allowlist; tier
assignment describes the publisher category and is not confirmation that an
individual claim is accurate.

The result includes a deterministic citation-backed summary marked
`reported`. Optional model-assisted excerpt selection is controlled by
`WEB_INTELLIGENCE_LLM_ENABLED=true`; it accepts only exact quotations from
persisted snippets with known evidence IDs. Each excerpt is server-marked
`reported` and requires analyst review. Paraphrases and invalid citations are
rejected, and model output never changes labels or entity resolution.
Current model assistance is extractive and candidate-screening only; it does
not generate paraphrased claim narratives, determine factual contradictions,
resolve which source is correct, or fetch full article bodies. Those require
further grounding, legal/provider review, and acceptance tests before being
enabled.

Analysts can append one of three evidence dispositions—`relevant`,
`not_relevant`, or `needs_follow_up`—through the result panel. Dispositions are
stored separately in `evidence_reviews`, are scoped to the source address,
and do not confirm the address identity or alter labels. The table is created
by `db/migrations/002_evidence_reviews.sql`.

Phase 0 audit checklist (completed):

1. Read this document completely.
2. Inspect the entire repository without changing behavior.
3. Inventory every feature and implementation surface.
4. Inspect all database schemas, configured databases, seeds, migrations, local
   state, caches, generated outputs, workers, and hidden persistence.
5. Map every frontend capability to backend routes and data stores.
6. Identify obsolete, duplicated, incomplete, misleading, and out-of-scope
   functionality.
7. Run the existing targeted and baseline tests where practical.
8. Produce a prioritized keep/fix/consolidate/deprecate/remove decision set.
9. Stop for review before deleting or broadly refactoring functionality.

The audit must not quietly become an implementation sprint. First establish
what the system actually is, what it promises, what it stores, and what should
remain. That read-only audit has now been completed; implementation should
proceed only after its live-database access limitation and recommendations are
reviewed.

After the scope audit, agents must use
[INVESTIGATION_OUTPUT_SPEC.md](./INVESTIGATION_OUTPUT_SPEC.md) as the target
contract for the retained investigation and tracing workflow.
