# FIXES_ROUND2.md — Stress-Test Remediation Round 2
**Branch:** `stress-fixes-round2`  
**Date:** 2026-06-15  
**Scope:** Part 0 (fixture cleanup) + MISMATCH-1 (entity_activity_log write gate)

---

## Commit List

| # | SHA | Description |
|---|-----|-------------|
| 1 | `f2566da` | test: remove dead global_db_no_cycle fixture |
| 2 | `47f4366` | fix: unblock entity_activity_log writes for all addresses (MISMATCH-1) |

---

## Part 0 — global_db_no_cycle fixture removal

**Finding:** The fixture was introduced to patch `flow_classifier.db.get_connection` to return
count=0, preventing `_check_cex_dex_cex` from polluting unrelated tests. Round 1 Fix 5
changed `_check_cex_dex_cex` to use `self.db.get_connection()` (the injected db), and
updated `_make_classifier()` to configure `mock_db.get_connection` with count=0 by default.
The fixture's `monkeypatch.setattr(flow_classifier.db, ...)` now patches a code-path that is
never reached — confirmed by grep (zero remaining `db.get_connection` calls in
flow_classifier.py after Fix 5).

**Action:** Removed the fixture definition and its 15 call-site parameters. None of the 15
tests asserted on the fixture's return value; they used it purely as a suppressor.

**Result:** 186 tests pass (unchanged count — no coverage was lost, `_make_classifier` handles
everything the fixture was doing).

---

## Part 1 — Diagnosis Findings

### Q1: entity_activity_log schema (complete column list)

```
entity_id   INTEGER        NOT NULL → FK to entities (this was the blocker)
address     VARCHAR(42)    nullable, independent column
action_type VARCHAR(50)    NOT NULL
tx_hash     VARCHAR(66)    nullable  ← column EXISTS; INSERT already passes it
block_time  TIMESTAMPTZ    nullable
... (token_symbol, amount, amount_usd, price_usd, counterparty_label,
     counterparty_address, signal_event_id, created_at)
PK: id (SERIAL)
Constraints: entity_activity_log_entity_id_fkey (FK to entities)
NO unique constraint on (address, action_type, tx_hash) — write-time dedup absent
```

### Q2: Consumer query WHERE clauses (exact)

**`_check_accumulation_series()` (flow_classifier.py:229–236):**
```sql
WHERE address = %s
  AND action_type = 'cex_withdrawal'
  AND block_time >= %s - INTERVAL '7 days'
  AND block_time < %s
```

**`_check_cex_dex_cex()` (flow_classifier.py:265–269):**
```sql
WHERE address = %s
  AND action_type IN ('dex_swap_out', 'cex_deposit')
  AND block_time >= NOW() - INTERVAL '24 hours'
```

**Neither query references entity_id.** Both filter exclusively by the standalone `address`
column. Entity linkage is not required conceptually or technically by either consumer.

### Q3: entity_manager.log_entity_activity() requirements

Signature: `log_entity_activity(self, entity_id: int, ...)` — `entity_id` is a required
positional int. Called from one place only: `dune_connector.py:289` under the now-removed
gate. Not called from signal_engine, main.py, any CLI command, or any test.

### Q4: Git history / original intent

Table created in commit `9cba76a` ("feat: add Layer 2 signal pipeline"). Schema comment:
*"Permanent record of all entity actions — Enables: 'entity has been accumulating since X'
statements."* `entity_id NOT NULL` was the original design. The gate in dune_connector.py
was not a leftover — it was there because the schema required NOT NULL and there was no
other way to insert for un-linked addresses.

### Q5: Addresses with entity_id populated

**1,166 of 8,014** (14.5%) have a non-null entity_id. 85.5% of addresses — and therefore
85.5% of CEX withdrawal transactions — silently skipped the entity_activity_log write.

### Q6: Conceptual need

Both patterns are per-address checks, not per-entity:
- `accumulation_series`: "has receiver address gotten CEX withdrawals 3+ times in 7 days?"
- `cex_dex_cex`: "has receiver address done a DEX swap + CEX deposit within 24h?"

Entity aggregation was the design aspiration; per-address behaviour is the actual need.

### Added Check: write-time deduplication

**tx_hash column:** Present in entity_activity_log (`VARCHAR(66)`, nullable). The existing
INSERT already passes `tx.get('tx_hash')`.

**Duplicate prevention before fix:** None. Plain `INSERT ... VALUES (...)` with no
`ON CONFLICT` clause. No unique constraint.

**Re-run scenario:** Without dedup, a second pipeline run over an overlapping Dune window
would insert a second row for the same `(address, action_type, tx_hash)`. Both consumer
queries use raw `COUNT(*)` — duplicate rows from re-runs would inflate counts and produce
false-positive pattern fires. "Permanently False" would trade for "False-Positive on every
re-run," which is worse for an intelligence tool.

---

## Part 2 — Option Chosen

**Option A**, with one addition for dedup safety:

1. `ALTER TABLE entity_activity_log ALTER COLUMN entity_id DROP NOT NULL`
2. `ALTER TABLE entity_activity_log ADD CONSTRAINT entity_activity_log_addr_action_tx_unique UNIQUE (address, action_type, tx_hash)`
3. Remove `if address_obj.entity_id is not None:` gate; replace with `if tx.get('tx_hash'):`
4. Change INSERT to `ON CONFLICT (address, action_type, tx_hash) DO NOTHING`
5. Update `db/schema.sql` to match

Options B and C were eliminated: B inflates the entities table and misrepresents anonymous
addresses as known actors; C (redirect to signal_events) has no `dex_swap_out`/`cex_deposit`
entries and would create circular dependency for accumulation_series.

---

## Part 3 — Implementation Summary

### Schema changes (applied to live DB)

```sql
ALTER TABLE entity_activity_log ALTER COLUMN entity_id DROP NOT NULL;
ALTER TABLE entity_activity_log ADD CONSTRAINT entity_activity_log_addr_action_tx_unique
    UNIQUE (address, action_type, tx_hash);
```

`db/schema.sql` updated to match.

### Application change (dune_connector.py)

Replaced:
```python
if address_obj.entity_id is not None:
    INSERT ... VALUES (%s, ...)
    conn.commit()
```

With:
```python
if tx.get('tx_hash'):   # skip untraceable rows (consistent with Round 1 Fix 3)
    INSERT ... VALUES (%s, ...)  -- entity_id is address_obj.entity_id (NULL when not linked)
    ON CONFLICT (address, action_type, tx_hash) DO NOTHING
    conn.commit()
```

Also removed the dead no-op stat update (`stats['flow_events_classified'] = stats.get(...)`)
that was inside the old gate block.

---

## Synthetic Verification Results

All tests run inside `BEGIN...ROLLBACK` — zero rows persisted.

### Test 1 — _check_accumulation_series can now fire

Seeded 3 `cex_withdrawal` rows for `0xaaa...0001` within the last 7 days with NULL entity_id.

```
prior_withdrawals | would_fire_accumulation_series
------------------+--------------------------------
               3  | t
```

**Before fix:** 0 rows in entity_activity_log for any address with no entity_id (85.5% of
the population). Count always 0. Pattern permanently False.  
**After fix:** Data-driven. Returns True when 3+ rows exist. ✓

### Test 2 — _check_cex_dex_cex can now fire

Seeded 1 `dex_swap_out` + 1 `cex_deposit` row for `0xbbb...0002` within 24h.

```
cycle_actions | would_fire_cex_dex_cex
--------------+------------------------
            2 | t
```

**Before fix:** Same issue — permanently 0 for un-linked addresses.  
**After fix:** Data-driven. Returns True when ≥2 cycle actions exist. ✓

**Production note:** No current writer produces `action_type IN ('dex_swap_out', 'cex_deposit')`.
`ingest_results()` writes only `cex_withdrawal`. So `cex_dex_cex` remains quiescent in
production until a writer for these action_types is added (separate follow-up). The fix
correctly *unblocks* the pattern — it does not supply the missing writer.

### Test 3 — Re-run dedup: ON CONFLICT holds

Attempted to insert a duplicate of addr1's first row (`0xaaaa...0001` tx_hash):

```
row_count_after_rerun | dedup_held | count_still_correct
----------------------+------------+--------------------
                    3 | t          | t
```

Duplicate was silently dropped by `ON CONFLICT DO NOTHING`. Row count stayed at 3, not 4.
The consumer query's count remains accurate. ✓

---

## pytest Results

```
186 passed, 1 warning
```

(Unchanged from Round 1 baseline — no new tests added for the schema-level fix; synthetic
verification is the proof. The DDL change is not testable via unit mocks.)

---

## Dry-Run Results (×2)

```
Run 1: Pipeline complete: {dune_rows: 787, flow_events: 787, signals_created: 0, ...}
        Pattern distribution (preview): {'cex_deposit': 787}

Run 2: Pipeline complete: {dune_rows: 786, flow_events: 786, signals_created: 0, ...}
        Pattern distribution (preview): {'cex_deposit': 786}
```

Both runs clean. No `accumulation_series` or `cex_dex_cex` in the pattern distribution —
expected: `main.py` calls `fetch_latest()` / `fetch_deposits()` then `classifier.classify()`
directly; it **never calls `ingest_results()`**, so `entity_activity_log` is not written
during a `main.py run` invocation (the entity_activity_log write path is only reached
when code calls `DuneConnector.run_pipeline()` or `ingest_results()` directly). The
synthetic BEGIN…ROLLBACK tests above are the correct proof of correctness for the write path.

Row count delta (787 → 786) is a Dune window slide, not a bug.

---

## Diff Stat (vs main — includes Round 1 commits)

```
FIXES_ROUND1.md               | 177 ++++++++++++++++++++++++++++++++++++++++++
db/schema.sql                 |   5 +-
dune_connector.py             |  21 +++--
enrichment.py                 |  14 ++--
flow_classifier.py            |  36 ++++++---
tests/test_dune_connector.py  |   2 +-
tests/test_flow_classifier.py | 108 +++++++++++++++-----------
wallet_investigator.py        |   9 +--
8 files changed, 290 insertions(+), 82 deletions(-)
```

---

## New Findings Noticed But Not Fixed

### N-5 — _check_cex_dex_cex has no writer for its required action_types
`action_type IN ('dex_swap_out', 'cex_deposit')` is consumed by `_check_cex_dex_cex` but
no writer anywhere in the codebase produces these values. The pattern is now unblocked but
will produce 0 matches in production until a writer is added. Likely fix: `ingest_results()`
should also write rows when the DEX Dune query or deposit query surfaces dex_swap events;
or `signal_engine` should backfill `entity_activity_log` after classifying a `cex_deposit`
FlowEvent. Separate round.

### N-6 — ingest_results() entity_activity_log write bypassed by main.py
`main.py.run_pipeline()` calls `fetch_latest()`, `fetch_deposits()`, then `classify()`
directly — it never calls `ingest_results()`. The entity_activity_log population path only
fires when `DuneConnector.run_pipeline()` or `ingest_results()` is called standalone.
In the current production topology, `main.py` is the entrypoint — meaning
entity_activity_log will never be populated via the normal run path. To fix:
either move the entity_activity_log write into `main.py`'s pipeline (between fetch and
classify), or have `main.py` call `ingest_results()` as part of its flow.

---

*Not started: MISMATCH-3 (is_defi_contract column ignored), MISMATCH-7 (triage URL chain
propagation), MISMATCH-8 (MempoolWatcher duplication), MISMATCH-9 (SanctionsChecker double
instantiation). Branch left for review; not merged.*
