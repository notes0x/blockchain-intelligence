# FIXES_ROUND3.md — Stress-Test Remediation Round 3
**Branch:** `stress-fixes-round3`  
**Date:** 2026-06-16  
**Scope:** N-6 (entity_activity_log never populated via main.py path) + N-5 bug
(cex_dex_cex query fires on deposits-only, no swap required)

---

## Commit List

| # | SHA | Description |
|---|-----|-------------|
| 1 | `a314a14` | fix: write entity_activity_log from signal_engine.process_flow_event() (N-6) |
| 2 | `04a5544` | fix: _check_cex_dex_cex requires both swap+deposit, not combined count (N-5 bug) |

---

## Part 1 — Diagnosis Recap

### N-6: main.py never reaches ingest_results()

Full `run_pipeline()` call chain in `main.py`:

```
main.run_pipeline()
  L79   df = connector.fetch_latest(hours, min_usd)
  L87   deposit_df = connector.fetch_deposits(...)
  L128  flow_events = classifier.classify(transactions)   ← direct, bypasses ingest_results()
  L168  for event in flow_events:
            if not dry_run:
                signal_id = engine.process_flow_event(event)
```

`DuneConnector.ingest_results()` — and the entity_activity_log write added in
Round 2 (`dune_connector.py:289`) — are never called from `main.py`. The comment
at `main.py:125` documents this as intentional: *"dune_connector.ingest_results()
usually handles the full chain as per spec, but we'll follow the main.py
run_pipeline spec from BRIEF Part 2."*

`--dry-run` gates only `engine.process_flow_event()` — the entity_activity_log
write added by this round lives inside that function, so dry-run also skips it.
This is correct: a dry-run should not persist any data.

### N-5: No writer produces dex_swap_out or cex_deposit action_types

| File | Action written | Reachable from main.py? |
|------|---------------|------------------------|
| `dune_connector.py:294` | `'cex_withdrawal'` (hardcoded) | No — requires `ingest_results()` (N-6) |
| `entity_manager.py:132` | parameterized | Called from nowhere in production |
| `signal_engine.py` | *nothing before this fix* | N/A |

`_check_cex_dex_cex()` queries `action_type IN ('dex_swap_out', 'cex_deposit')`.
Neither action_type had any writer. Both patterns were permanently quiescent.

**Additional bug surfaced during diagnosis:** `_check_cex_dex_cex()`'s original
query used `COUNT(*) >= 2` over the combined action_type IN (...) set. Once this
round writes `cex_deposit` rows, two deposits alone would satisfy `count >= 2`,
mislabelling repeat deposits as a CEX→DEX→CEX laundering cycle. This must be
fixed in the same logical change.

---

## Part 2 — Approach

**N-6 fix:** Write to entity_activity_log inside `signal_engine.process_flow_event()`,
after entity resolution, before the score gate. This fires for every qualifying
FlowEvent (above `min_usd`, passed infrastructure filter), regardless of
`config.publish_threshold`.

**Pattern_type → action_type mapping:**

| FlowEvent.pattern_type | address column | action_type | Rationale |
|------------------------|---------------|-------------|-----------|
| `cex_withdrawal_hold` | `event.to_address` | `cex_withdrawal` | receiver got a CEX withdrawal |
| `accumulation_series` | `event.to_address` | `cex_withdrawal` | same |
| `dormant_activation` | `event.to_address` | `cex_withdrawal` | same |
| `cex_to_cex` | `event.to_address` | `cex_withdrawal` | initial withdrawal leg |
| `cex_dex_cex` | `event.to_address` | `cex_withdrawal` | same |
| `cex_dex_hold` | `event.to_address` | `cex_withdrawal` | receiver forwarded to DEX |
| `cex_defi` | `event.to_address` | `cex_withdrawal` | same |
| `cex_deposit` | `event.from_address` | `cex_deposit` | from_address is the depositor |

`dex_swap_out` — no mapping possible. No Dune query captures outbound DEX-swap
senders. `cex_dex_hold`'s `to_address` is the DEX contract itself, not the
individual swapper. Tracked as N-5 follow-up.

**N-5 bug fix:** Replace the combined COUNT query with CASE WHEN aggregation
that returns (swaps, deposits) separately. Return True only when swaps >= 1
AND deposits >= 1.

---

## Part 3 — Implementation

### Commit 1: signal_engine.py (N-6 write-path fix)

**Insertion point:** After entity resolution (lines 97–98 in the original file),
before `self.score()`. Entity resolution happens first so `entity_id` is
available for the log row (populated when the address is entity-linked; NULL when
not — nullable since Round 2).

**Code added to `process_flow_event()`:**
```python
if event.tx_hash:
    try:
        if event.pattern_type == 'cex_deposit':
            act_address      = event.from_address
            act_action_type  = 'cex_deposit'
            act_entity_id    = from_entity.id if from_entity else None
            act_counterparty = event.to_address
        else:
            act_address      = event.to_address
            act_action_type  = 'cex_withdrawal'
            act_entity_id    = to_entity.id if to_entity else None
            act_counterparty = event.from_address
        with self.db.get_connection() as _conn:
            with _conn.cursor() as _cur:
                _cur.execute(
                    """INSERT INTO entity_activity_log ... ON CONFLICT DO NOTHING""",
                    (act_entity_id, act_address, act_action_type, ...)
                )
                _conn.commit()
    except Exception as _e:
        logger.warning(f"[SignalEngine] Failed to write activity log for {event.tx_hash}: {_e}")
```

### Commit 2: flow_classifier.py (_check_cex_dex_cex bug fix)

**Old query (broken):**
```sql
SELECT COUNT(*) FROM entity_activity_log
WHERE address = %s
  AND action_type IN ('dex_swap_out', 'cex_deposit')
  AND block_time >= NOW() - INTERVAL '24 hours'
-- return count >= 2
```

**New query (fixed):**
```sql
SELECT
    SUM(CASE WHEN action_type = 'dex_swap_out' THEN 1 ELSE 0 END),
    SUM(CASE WHEN action_type = 'cex_deposit'  THEN 1 ELSE 0 END)
FROM entity_activity_log
WHERE address = %s
  AND action_type IN ('dex_swap_out', 'cex_deposit')
  AND block_time >= NOW() - INTERVAL '24 hours'
-- return swaps >= 1 AND deposits >= 1
```

`CASE WHEN` used instead of PostgreSQL's `FILTER` clause to match existing SQL
conventions in this codebase (no `FILTER` usage found anywhere else).

---

## Transaction Semantics — Explicit Design Choice

The entity_activity_log write in `process_flow_event()` uses a **separate
connection and explicit `conn.commit()`**, isolated in its own `try/except`.
This is intentional, not accidental copy-paste:

- The entity_activity_log is non-critical telemetry. Pattern-detection queries
  read from it on the NEXT pipeline run, not the current one. A log failure
  loses one data point, not a signal.
- The `signal_events` INSERT that follows uses a different `get_connection()`
  call in a separate block. The two operations are not in the same transaction.
- If the log write fails (DB error, constraint violation, timeout), the warning
  is logged but execution continues. The signal is still saved.
- This is proven by `TestActivityLogWrite.test_activity_log_failure_does_not_prevent_signal_save`:
  first `get_connection()` raises RuntimeError; second call (signal_events INSERT)
  returns the new signal id successfully.

---

## Relationship to ingest_results() Write

`DuneConnector.ingest_results()` writes `action_type = 'cex_withdrawal'` for
ALL Dune rows (all $500K+ transactions, not filtered by score) via the `main.py`
→ `ingest_results()` path that is currently dead (N-6 root cause).

After this fix, `signal_engine.process_flow_event()` writes `cex_withdrawal`
OR `cex_deposit` per FlowEvent, triggered via `main.py`'s live pipeline path.

Coverage comparison:
- `ingest_results()` — all Dune rows including those that don't produce FlowEvents
- `signal_engine` — all FlowEvents (every row above $500K produces one)

In the current production topology, `signal_engine` is the ONLY active write
path. If `ingest_results()` is ever called directly (e.g. backfill script), the
`ON CONFLICT (address, action_type, tx_hash) DO NOTHING` constraint from Round 2
handles overlaps silently — no duplicate rows, no conflicts.

---

## Synthetic Verification Results

All tests run inside `BEGIN...ROLLBACK` — zero rows persisted.

### Test 1 — accumulation_series can now fire

Seeded 3 `cex_withdrawal` rows for `0xacc...0001` within the last 7 days with
NULL entity_id.

```
prior_withdrawals | would_fire_accumulation_series
------------------+--------------------------------
               3  | t
```

`_check_accumulation_series()` checks `COUNT(*) >= 2` (2 prior + 1 current = 3
total). Returns True. ✓

### Test 2a — Regression: 2 cex_deposit rows, 0 dex_swap_out → no false positive

Seeded 2 `cex_deposit` rows for `0xcyc...0002`, zero `dex_swap_out` rows.

```
swaps | deposits | new_query_fires | old_broken_query_fires
------+----------+-----------------+-----------------------
    0 |        2 | f               | t
```

**Before fix:** `COUNT(*) = 2 >= 2 → t` — false positive, would mislabel as a
laundering cycle.
**After fix:** `swaps=0 < 1 → f` — correct. ✓

### Test 2b — Positive: 1 dex_swap_out + 1 cex_deposit → fires correctly

Seeded 1 `dex_swap_out` + 1 `cex_deposit` for `0xcyc...0003` within 24h.

```
swaps | deposits | new_query_fires
------+----------+----------------
    1 |        1 | t
```

Query logic is correct and ready for whenever a real dex_swap_out writer is
added. ✓

### Test 3 — Re-run dedup: ON CONFLICT holds

Re-inserted `0xacc...0001`'s first row (same `tx_hash`):

```
row_count_after_rerun | dedup_held
----------------------+-----------
                    3  | t
```

Duplicate silently dropped. Row count stayed at 3. ✓

---

## pytest Results

```
191 passed, 1 warning
```

Baseline was 186 (end of Round 2). Net additions: +5 tests.

| File | New tests |
|------|-----------|
| `test_signal_engine.py` | `test_withdrawal_event_writes_activity_log`, `test_deposit_event_uses_from_address_and_cex_deposit_action`, `test_activity_log_failure_does_not_prevent_signal_save` |
| `test_flow_classifier.py` | `test_two_deposits_without_swap_does_not_fire`, `test_genuine_cycle_both_actions_fires` |

---

## Diff Stat (vs stress-fixes-round2)

```
flow_classifier.py            | 35 +++++++++++++++++++----
signal_engine.py              | 65 +++++++++++++++++++++++++++++++++++++++++++
tests/test_flow_classifier.py | 51 +++++++++++++++++++++++++++++----
tests/test_signal_engine.py   | 63 +++++++++++++++++++++++++++++++++++++++++
4 files changed, 202 insertions(+), 12 deletions(-)
```

---

## New Findings Noticed But Not Fixed

### N-5 (partial) — dex_swap_out rows still have no production writer

`_check_cex_dex_cex()` now correctly requires BOTH a dex_swap_out AND a
cex_deposit row. The `cex_deposit` side will now be populated by the Round 3
signal_engine write. The `dex_swap_out` side will not: no existing Dune query
captures outbound DEX-swap senders (the sender in `cex_dex_hold` is identified
as a DEX contract, not the individual who initiated the swap). `cex_dex_cex`
remains quiescent in production until a new Dune query is written. The method's
docstring now documents this explicitly with a pointer to N-5.

### N-5 data-gap resolution (future work)

To unblock `cex_dex_cex` in production, a new Dune query is needed that:
- Watches addresses from the `addresses` table (or a seed list)
- Detects outbound swaps from those addresses to DEX routers
- Writes `action_type = 'dex_swap_out'` rows to entity_activity_log

This is a new Dune query + a new pipeline path, not a code-path bug. Separate
round.

---

*Not started: MISMATCH-3 (is_defi_contract column ignored), MISMATCH-7 (triage
URL chain propagation), MISMATCH-8 (MempoolWatcher duplication), MISMATCH-9
(SanctionsChecker double instantiation). Branch left for review; not merged.*
