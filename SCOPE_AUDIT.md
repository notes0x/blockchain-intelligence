# Full System Scope Audit

**Audit mode:** Read-only inventory and product-fit assessment  
**Audit date:** 2026-09-24  
**Product contract:** [PRODUCT_ROADMAP.md](./PRODUCT_ROADMAP.md)  
**Output contract:** [INVESTIGATION_OUTPUT_SPEC.md](./INVESTIGATION_OUTPUT_SPEC.md)

## Executive conclusion

The repository is a substantial working prototype with two overlapping
operational systems:

1. a Layer 1 wallet investigation and multi-hop tracing toolkit; and
2. a Layer 2 exchange-flow, monitoring, triage, entity, signal, and draft
   platform.

It also contains a Flask/React dashboard that integrates both layers.

The system should **not be broadly deleted or rewritten yet**. The existing
tests are green and the retained core capabilities are aligned with the
product direction. However, the audit found important scope and trust issues
that should be addressed before feature expansion:

- the repository contains multiple triage and alert paths with overlapping
  responsibilities;
- provenance is not yet a uniform cross-system concept;
- web intelligence enrichment is not implemented;
- the live database contains constraints that are not declared in the
  repository SQL;
- several foundational tables are empty despite being modeled;
- frontend build dependencies are not installed in this worktree;
- several reference documents contain stale test counts and historical
  “remaining work” that no longer matches the code;
- runtime state is split across PostgreSQL, JSON, CSV, caches, generated
  investigation directories, dashboard state/evidence, and browser
  localStorage.

The highest-confidence recommendation is to **keep the forensic and
case-workflow core, consolidate duplicate operational paths, and harden
evidence/provenance and identity accuracy before adding more detectors or
LLM features**.

The target shared data shapes for that work are defined in
[CANONICAL_CONTRACTS.md](./CANONICAL_CONTRACTS.md).

---

## 1. Audit evidence and validation

### Repository footprint

The audit found:

- 202 tracked files before the new roadmap documents;
- 203 non-Git files visible in the worktree;
- 20 top-level Python modules/scripts;
- a 172 KB `wallet_investigator.py`;
- a 99 KB `multi_hop_tracer.py`;
- a 143 KB `dashboard/app.py`;
- a 180 KB `chain_monitor.py`;
- 38 frontend component files plus graph utilities and tests;
- 17 Python test files under `tests/`;
- 13 dashboard/superpowers design and planning documents.

### Baseline validation

| Check | Result | Interpretation |
|---|---:|---|
| `python -m pytest tests/ -q` | **510 passed** | Existing Python behavior is covered and currently green |
| `python -m compileall -q .` | **Passed** | Python sources compile |
| `cd dashboard/frontend && npm test` | **Passed** | Frontend unit tests pass when run from the frontend project |
| `cd dashboard/frontend && npm run build` | **Blocked** | `vite` is unavailable because frontend dependencies are not installed |
| Root-level `npm test` / `npm run build` | **Expected failure** | No root `package.json`; commands must run in `dashboard/frontend` |
| Live PostgreSQL inspection | **Blocked** | PostgreSQL is running, but role `digitalhub` does not exist and `sudo` cannot authenticate |

The frontend build failure is an environment/dependency issue, not evidence of
a source failure. It must be rerun after dependencies are installed according
to the repository's normal setup.

---

## 2. Implemented capability inventory

### A. Layer 1 forensic engine

**Locations:** `wallet_investigator.py`, `multi_hop_tracer.py`,
`investigation_toolkit.py`

| Capability | Current assessment | Recommendation |
|---|---|---|
| Wallet transaction collection | Core product value | Keep; harden provenance and failure states |
| Internal transaction collection | Core product value | Keep; test against missing/partial explorer data |
| ERC-20 collection | Core product value | Keep; validate token/value normalization |
| Identity and label lookup | Core product value, high risk | Fix and make confidence/provenance explicit |
| Risk flags | Core product value, high risk | Fix/calibrate; separate evidence from inference |
| Sanctions screening | Important support capability | Keep; expose stale/unavailable state |
| Price/USD enrichment | Important support capability | Keep; make source/freshness visible |
| Counterparty analysis | Core product value | Keep; add evidence links and deterministic summaries |
| Graph construction and metrics | Core product value | Keep; distinguish direct and inferred edges |
| GEXF/GraphML export | Supporting analyst capability | Keep; validate export metadata |
| PDF/structured summary export | Core workflow output | Keep; PDF now has an unsigned SHA-256 sidecar manifest; validate source provenance and signed custody separately |
| Forward/backward BFS trace | Core product value | Keep; harden path quality and false-positive controls |
| Bridge detection | Supporting trace capability | Keep; record confidence and source |
| Cluster analysis | High-value but attribution-sensitive | Fix/calibrate before using as identity evidence |
| Mempool watcher | Optional operational feature | Deprioritize until integrated, tested, and justified |
| `investigation_toolkit.py` utilities | Useful analyst support, separate path | Keep provisionally; consolidate duplicate logic later |

The Layer 1 code is governed by historical additive-only constraints in
`CLAUDE.md` and `GEMINI.md`. Those constraints should be reconciled with the
new product roadmap before large changes are made.

### B. Layer 2 intelligence platform

**Locations:** `core/`, `entity_manager.py`, `flow_classifier.py`,
`dune_connector.py`, `signal_engine.py`, `enrichment.py`, `tweet_generator.py`,
`draft_queue.py`, `main.py`

| Capability | Current assessment | Recommendation |
|---|---|---|
| PostgreSQL entity/address store | Essential product foundation | Keep; add provenance and chain-safe identity |
| Address labels and historical labels | Essential | Keep; strengthen supersession and analyst decisions |
| Entity positions/P&L | Useful reporting context | Keep only with verified accounting semantics |
| CEX wallet reference data | Essential classifier input | Keep; add source/version/freshness |
| DEX/DeFi reference data | Essential classifier input | Keep; add source/version/freshness |
| Dune withdrawal ingestion | Discovery dependency | Keep behind provider abstraction |
| Dune deposit ingestion | Useful but optional | Keep; measure coverage and false positives |
| Flow pattern classification | Product-relevant | Keep; calibrate against reviewed fixtures |
| Signal scoring | Product-relevant but currently heuristic | Fix; separate score, severity, and confidence |
| Duplicate signal prevention | Essential reliability behavior | Keep and expand to near-duplicate detection |
| Address enrichment queue | Useful support workflow | Keep; unify with future web evidence queue |
| LLM tweet generation | Secondary output | Keep only as grounded draft generation |
| Draft review/approval queue | Important human control | Keep; align statuses and workflow terminology |
| Scheduled pipeline | Useful operational mode | Keep after observability and failure semantics improve |

The central product risk in Layer 2 is not missing features. It is that labels,
scores, and generated narratives can appear more certain than the evidence
supports.

### C. Monitoring and triage

**Locations:** `chain_monitor.py`, `triage_alerts.py`,
`auto_triage_worker.py`, `alerts/`, `watchlist.py`

| Capability | Current assessment | Recommendation |
|---|---|---|
| Known-address monitoring | Valuable detection input | Keep; add provenance and evaluation metrics |
| Fan-in detection | Valuable but noisy | Keep; calibrate and suppress infrastructure |
| Velocity detection | Valuable but noisy | Keep; calibrate thresholds and wallet-age effects |
| Spoof-token monitoring | Specialized detector | Keep provisionally; prove analyst value |
| Watchlist | Core analyst workflow | Keep; migrate toward durable audited storage |
| Manual triage | Core analyst workflow | Keep; unify records with cases/signals |
| Automated triage subprocess | Useful bridge; now shares CSV append/lock utility with manual triage | Consolidate remaining persistence and scoring paths only after parity tests |
| CSV triage logs | Legacy persistence path | Migrate or formally retain as append-only evidence |

The monitoring system and Layer 2 signal system currently overlap in detection,
triage, and persistence. This is the highest-priority consolidation area.

### D. Dashboard

**Locations:** `dashboard/app.py`, `dashboard/frontend/src/`

Implemented dashboard areas:

- Home
- Control
- Monitor
- Triage
- Signals
- Investigate
- Trace
- Compare
- Cases

Implemented supporting capabilities include:

- streaming investigation and trace jobs;
- structured investigation summaries;
- interactive graph analysis;
- USD filtering;
- entity clustering;
- path highlighting;
- timeline controls;
- annotations;
- node intelligence;
- exposure scoring;
- evidence upload and manifests;
- sealed reports;
- durable dashboard state;
- watchlist controls;
- labels;
- cases and case artifacts;
- signal generation, ignoring, analyst reviews, permanent selected or
  full-table signal deletion, selected or full active Monitor-alert deletion,
  selected or full manual/automatic triage-log deletion, and draft numeric
  validation status in the Signals review panel;
- system monitor, pipeline, enrichment, and triage controls.

**Recommendation:** Keep the dashboard as the analyst workflow surface, but
make it consume shared backend contracts rather than duplicating business
logic. Add a dedicated web-evidence panel only after the backend evidence model
exists.

---

## 3. Persistent state and hidden surfaces

### PostgreSQL schemas

The repository defines two SQL entrypoints:

- `db/schema.sql`
- `db/cases_schema.sql`

The primary schema includes:

- `entities`
- `addresses`
- `address_labels`
- `entity_positions`
- `signal_events`
- `entity_activity_log`
- `dex_contracts`
- `cex_wallets`
- `enrichment_jobs`
- timestamp triggers and indexes

The case schema includes:

- `cases`
- `case_artifacts`

There is no formal migration framework. The case schema is applied separately
from the primary schema. This is a deployment and reproducibility risk.

### Files and local state

The audit identified these persistent or semi-persistent paths:

- `watchlist.json`
- `known_labels_supplement.json`
- `alerts/triage/triage_state.json`
- `alerts/triage/triage_log.csv` when runtime-generated
- `alerts/triage/auto_triage_results.csv` when runtime-generated
- `alerts/triage/.triage-logs.lock` for serialized triage-log reads/writes
- `alerts/chain_monitor_alerts.csv` when runtime-generated
- `alerts/chain_monitor_alerts.csv.sequence` and `.lock` for cross-process
  alert-log coordination and non-reused IDs
- `alerts/chain_monitor_state.json` when runtime-generated
- `alerts/fan_in_excludes.json` when runtime-generated
- `_cache/prices.json`
- sanctions cache files when created
- `logs/`
- `checkpoints/`
- per-address investigation directories
- `dashboard/evidence/`
- `dashboard/cache/`
- `dashboard/state/`
- frontend `localStorage` keys for navigation, history, compare state,
  graph state, filters, annotations, and recent activity
- frontend `.design-sync/` configuration and previews

The `.gitignore` excludes many runtime outputs, but
`alerts/triage/triage_state.json` is currently tracked despite being runtime
state. This must be deliberately classified as either fixture data or local
state and handled consistently.

### Live database reconciliation

Read-only access was subsequently provided and the live `onchain_intel`
database was inspected. It contains the expected 11 public tables:

- `address_labels`: 6,865 rows
- `addresses`: 8,027 rows
- `case_artifacts`: 11 rows
- `cases`: 4 rows
- `cex_wallets`: 0 rows
- `dex_contracts`: 10 rows
- `enrichment_jobs`: 127 rows
- `entities`: 10 rows
- `entity_activity_log`: 0 rows
- `entity_positions`: 0 rows
- `signal_events`: 396 rows

The expected extensions are present: `pg_trgm`, `plpgsql`, and `uuid-ossp`.

Verified data distributions:

- `signal_events`: 300 `pending`, 94 `drafted`, 2 `ignored`
- `signal_events`: 244 `cex_withdrawal_hold`, 152 `cex_deposit`
- `addresses`: all 8,027 are on Ethereum
- `enrichment_jobs`: 102 `queued`, 25 `skipped`
- all 4 cases are `open` with `REVIEW` priority

Verified integrity checks:

- zero orphaned address-to-entity references;
- zero orphaned signal entity references;
- zero orphaned case artifacts;
- zero duplicate non-null signal transaction hashes;
- zero null signal transaction hashes;
- zero null signal sender or receiver addresses.

Important live-schema differences from the repository SQL:

1. `entities` has a live unique constraint on `name`, but `db/schema.sql`
   does not declare it.
2. `enrichment_jobs` has a live unique constraint on `address`, but
   `db/schema.sql` does not declare it.
3. The live database has the expected signal, activity, and position unique
   constraints from the schema.
4. The live `cex_wallets`, `entity_activity_log`, and `entity_positions` tables
   are empty. These are modeled as active product capabilities but are not
   currently populated in this database.
5. 102 enrichment jobs remain queued, so enrichment operational state is not
   fully drained.

The live database is structurally healthy enough for read-only development, but
the repository SQL is not a complete representation of deployed schema state.
A migration/schema reconciliation must be completed before fresh environments
can be assumed to behave like this database.

---

## 4. Scope and product-fit decisions

### Keep as core

- wallet investigation;
- multi-hop tracing;
- entity/address intelligence;
- evidence-backed risk and exposure analysis;
- monitoring and signal triage;
- cases and durable analyst workflow;
- structured reports and graph exports;
- grounded draft generation with human approval;
- watchlists.

### Fix before expansion

- identity confidence and source provenance;
- source freshness and unavailable-state handling;
- trace path quality and infrastructure suppression;
- risk-score calibration;
- duplicate/near-duplicate signal handling;
- consistency between CLI, dashboard, database, JSON, and CSV outputs;
- case and evidence persistence;
- database migration/deployment process;
- generated draft factual validation;
- frontend build/documentation setup;
- runtime-state classification.

### Consolidate

- `triage_alerts.py`, `auto_triage_worker.py`, and dashboard triage flow;
- CSV triage state with database-backed case/signal history;
- labels in `KNOWN_LABELS`, `known_labels_supplement.json`, PostgreSQL, and
  provider caches;
- investigation/trace output contracts between CLI and dashboard;
- configuration and threshold definitions;
- duplicate graph/entity/risk helper logic between backend and frontend.

### Deprioritize or make opt-in

- `MempoolWatcher` until it has a clear analyst use case and operational
  integration;
- specialized spoof-token monitoring unless evaluation shows material value;
- broad new detectors before existing detector precision is measured;
- automatic continuous web crawling;
- automatic public publishing.

### Do not remove yet

The audit does not provide sufficient evidence to remove:

- `investigation_toolkit.py`;
- existing graph features;
- case artifacts;
- bridge/sanctions/price enrichment;
- monitor detectors;
- legacy CSV triage outputs.

These may be consolidated or deprecated after usage, accuracy, and migration
evidence is collected.

---

## 5. Highest-priority risks

### Critical product risks

1. Incorrect entity attribution presented as fact.
2. Trace paths that imply meaningful relationships when they are routing or
   infrastructure noise.
3. Risk scores without clear evidence and calibration.
4. Web or LLM claims being treated as verified identity.
5. Data loss or inconsistency caused by split persistence paths.

### High operational risks

1. No migration framework for two separately applied database schemas.
2. Repository SQL is missing two constraints present in the live database.
3. Runtime JSON/CSV state is mixed with durable product history.
4. Frontend build is not reproducible in the current worktree without
   dependency installation.
5. Historical documentation gives stale test counts and status.

### Medium risks

1. Multiple thresholds and priority vocabularies exist across components.
2. Some optional providers can fail without a consistent evidence status.
3. Specialized detectors may add noise before their precision is known.
4. Dashboard APIs and CLI outputs have evolved incrementally rather than from
   one versioned result contract.

---

## 6. Immediate implementation order

No broad removal should happen until the live database has been inspected by an
authorized operator and the findings below are reviewed.

Recommended order:

1. Establish a versioned evidence/provenance model.
2. Reconcile the live PostgreSQL schema and data with both SQL files.
3. Define one canonical entity/address/label authority model.
4. Define one canonical investigation and trace result contract.
5. Consolidate triage persistence and score terminology.
6. Add high-value accuracy fixtures for identity and path quality.
7. Implement on-demand web evidence enrichment.
8. Add web evidence to the dashboard and reports.
9. Re-evaluate specialized detectors and MempoolWatcher.
10. Deprecate or remove only after migration and regression coverage.

---

## 7. Audit confidence

| Area | Confidence | Reason |
|---|---:|---|
| Repository file/module inventory | 9/10 | Direct filesystem and source inspection |
| CLI/backend/frontend surface mapping | 9/10 | Direct entrypoint, route, component, and API inspection |
| Persistence-path inventory | 8/10 | Direct code, ignore rules, and runtime artifact inspection |
| PostgreSQL schema-file inventory | 9/10 | Direct SQL inspection |
| Live database contents | 8/10 | Read-only inventory completed; deployment history and runtime-host context still need confirmation |
| Existing test baseline | 9/10 | 510 Python tests and frontend tests executed |
| Product-fit recommendations | 8/10 | Based on roadmap/output contract and implementation evidence |
| Obsolete-feature removal decisions | 5/10 | Usage and live-data evidence are not yet sufficient for deletion |

The recommendations are strong enough to guide the next implementation phase,
but not strong enough to justify destructive cleanup of the live database or
removal of ambiguous features.

## Phase 8 initial consolidation (October 16, 2026)

`auto_triage_worker.py` previously owned a private CSV append helper and
per-file lock in addition to the cross-process lock used by the manual triage
CLI and dashboard. Its two existing outputs now use
`triage_alert_store.append_triage_csv_rows()`, which holds the shared triage
lock while appending both CSV rows. The existing unified and auto-result CSVs
remain in place and their data/consumers are unchanged. A targeted regression
test covers multiple output files, header-once behavior, repeated appends, and
ignored extra fields.

This refactor does not consolidate scoring, manual-log deduplication, or
dashboard CSV normalization, and it does not migrate or delete persisted
history. Those operations have separate compatibility semantics and need
focused tests before being centralized. No route, CLI command, table,
integration, or runtime data was removed in this initial Phase 8 increment.

---

## 8. Required follow-up from the next coding agent

The next agent should read this audit, then:

1. compare the live constraints and row-state findings above with deployment
   history and intended code behavior;
2. inspect runtime state and generated outputs on the deployment host;
3. verify the dashboard build after installing the declared frontend
   dependencies;
4. create a canonical feature-to-surface matrix;
5. propose migrations and deprecations for review;
6. avoid deleting or broadly refactoring until those proposals are approved.

## Balance-sheet surface update (October 2026)

The native ETH balance-sheet implementation now records source completeness,
history and balance snapshot coverage, retrieval provenance, opening/closing
balance status, and reconciliation status. Its summary fields are exposed
through the CLI/text/PDF report, JSON summary, and dashboard `ScoreCard`.
The report also separates labeled high-risk recipients from unknown
destinations and reports labeled-address coverage for the fetched history.
Additive canonical metadata is defined in `core/contracts.py`; legacy metric
fields remain available. Manually checked Etherscan labels and their source
metadata are in `known_labels_supplement.json`. The deterministic coverage is recorded in
`docs/balance_sheet_audit_2026-10-08.md`. Live-provider completeness and
historical RPC support remain operational validation items; this update does
not represent those as verified. A live dashboard run and a separate CLI
operational run on the same wallet displayed matching balance-sheet numbers
and status; they ended at different recorded blocks and do not establish
provider completeness or broader-wallet behavior. Three further saved wallets
were exercised in the text-report/JSON path: two deliberately capped histories
remained partial with residual unavailable, and one low-activity fetched
ledger reconciled to zero while the overall investigation remained partial.
These checks do not establish provider completeness, additional-wallet
dashboard parity, or production behavior.

## ERC-20 token-triage surface update (October 11, 2026)

Multi-hop trace results now preserve normalized transfer-event evidence and
write separate all-event and candidate CSVs plus a structured triage artifact.
The Flask `/api/trace/result` response exposes the triage state and summary;
the React `TraceTab` shows contract-keyed positions, price/balance query states,
candidate reasons, and budget counts. Legacy graph edges/nodes and the existing
candidate-view CSV alias remain. Missing artifacts are explicitly unavailable.
The CLI trace summary now uses neutral `Token metadata review at` wording,
prefers `token_metadata_review_addresses`, and retains the
`spoof_token_addresses` fallback/field for compatibility. It appends a tested
caveat that metadata flags do not establish token authenticity, victim impact,
or sender intent. Two bounded live token traces have run: one returned 100 events and
reached its local cap; another returned 135 events and 29 contract positions
over blocks 0–26,163,294, with two latest-balance reads succeeding. The latter
did not persist a trace artifact. Provider completeness and account-wide quota
remain unverified. The full Python suite now passes 751 tests; earlier
frontend/API coverage and the production build are recorded in the token
triage audit.

## Phase 7 reporting and analyst workflow update (October 16, 2026)

The Signals dashboard now displays a deterministic report built from stored
signal fields and structured context, with stable evidence references and
chain-specific transaction links. Analysts can edit a draft, link each
sentence to report evidence, attest to checking wording/attribution, and then
approve or reject it with a reason. Approval is not publication. The analyst
can record an HTTPS URL and timestamp for a post already published elsewhere;
no publishing integration or automatic posting was introduced. Workflow
events are append-only through the application and are written atomically with
status transitions. Explicit signal deletion removes that signal's workflow
events in the same transaction.

The mechanical checks establish evidence references and numeric support only;
they do not prove semantic truth or source-provider completeness. The
attestation is a human control, not a machine fact-check. Existing deployments
must apply `db/migrations/007_signal_draft_workflow.sql` before using the new
history-backed routes. This migration was not applied to a live database for
this update.

## Phase 9 workflow update — October 2026

The dashboard's existing cases and active-case selector are being used as the
shared analyst-workflow anchor without merging the underlying tools. Monitor
alerts, triage results, signals, and completed investigations gain case-attach
affordances; saved monitor/triage/investigation evidence includes chain and
address when known. New monitor and triage rows record chain provenance, and
triage API merging keeps equal addresses on different chains separate. Legacy
rows without chain data remain unassigned rather than being relabeled. The
case-artifact CHECK constraint is extended by migration
`008_workflow_case_artifacts.sql`. This is an in-progress implementation
update, not a completed scope audit or production validation.

### Cases usability follow-up — October 2026

Case creation and editing now expose the metadata already supported by the
API, including seed chain. Investigation-result artifacts can render their
saved structured summary without fetching fresh data, with a separate action
to run a new investigation. Address-label and seed-wallet cards distinguish
copying from opening a wallet. Case list/detail failures are surfaced instead
of being presented as empty or successfully saved.

Cases can be archived and restored; archive preserves artifacts and timeline
records and is not permanent deletion. Archived cases are hidden by default,
read-only, and excluded from active-case selection. Migration
`009_case_archive_and_seed_chain.sql` adds the archive marker and seed-chain
field. The migration has not been applied to a live database. A shared
server-side active-case value remains deployment-dependent for multi-user
installations, and the case timeline still records only a last-updated marker,
not field-by-field change history.
