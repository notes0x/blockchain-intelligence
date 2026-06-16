# Fixes Round 5
**Branch:** `stress-fixes-round5`  
**Date:** 2026-06-16  
**Base:** `41215ad` (Merge stress-fixes-round3)  
**Tests added:** 20 new (242 total, up from 222)  
**Tests updated:** 5 (test_api_endpoints.py: 4, test_stress_round4.py: 1)

---

## Fix 1 — N-9 (HIGH): Dune Column Drift Schema Validation

**Commit:** `2a84789`  
**Files:** `dune_connector.py`, `tests/test_stress_round5.py`

### Problem
`fetch_latest()` accessed `df['exchange_wallet']` (line 160) and `df['receiver']`
(line 163) without any column guard. If Dune renames either column, these raise
`KeyError` inside the retry loop's `except Exception`, which retries 3× (burning 14s)
before raising `RuntimeError` — aborting the entire pipeline run. The Fix 2 classify
try/except does NOT protect these columns because the crash happens before classify().

### Fix
- Added `WITHDRAWAL_REQUIRED_COLUMNS` and `DEPOSIT_REQUIRED_COLUMNS` frozensets
- Added `DuneConnector._validate_schema()`: raises `ValueError` (not generic Exception)
  with an actionable error message listing the missing column(s). Empty DataFrames pass
  unconditionally (0 rows = quiet day, not schema drift)
- Called immediately after `pd.DataFrame(results.get_rows())` in both `fetch_latest()`
  and `fetch_deposits()`, before any column access
- Added `except ValueError: raise` in both retry loops so schema errors propagate
  immediately without burning backoff retries

### Verification (10 tests)
- `test_empty_df_passes_unconditionally` — 0-row quiet day: no raise
- `test_complete_schema_passes` — all required columns: no raise
- `test_missing_exchange_wallet_raises_value_error` — clear error, 'exchange_wallet' in message
- `test_missing_receiver_raises_value_error` — 'receiver' in message
- `test_missing_sender_raises_value_error_deposit` — deposit schema: 'sender' in message
- `test_multiple_missing_columns_listed_in_error` — all missing columns in message
- `test_fetch_latest_schema_error_not_retried` — exactly 1 API call (no backoff)
- `test_fetch_latest_zero_rows_returns_empty_df` — empty DF returned normally
- `test_fetch_deposits_schema_error_not_retried` — exactly 1 API call
- `test_fetch_deposits_zero_rows_returns_empty_df` — empty DF returned normally

---

## Fix 2 — N-7 (MEDIUM): Per-event try/except in run_pipeline()

**Commit:** `a0be9c2`  
**Files:** `main.py`

### Problem
`run_pipeline()`'s event loop called `engine.process_flow_event(event)` with no
per-event error handling. A DB error during one `signal_events` INSERT propagated
to `run_pipeline()`'s outer `except Exception`, returning `{}` and skipping all
remaining events in the batch. With 748 flow events per run, a transient DB error
on event #1 would silently drop events #2–748.

### Fix
Wrapped each `engine.process_flow_event(event)` call in `try/except Exception`:
- On failure: logs warning with `tx_hash`, increments `signals_failed` counter
- Loop continues to next event
- `signals_failed` key added to the pipeline summary dict (visible in dry-run output)

### Verification (3 tests, BEGIN/ROLLBACK equiv via mocked engine)
- `test_one_failing_event_does_not_abort_others` — 3 events, 2nd raises: call_count=3, signals_failed=1
- `test_signals_failed_zero_when_all_succeed` — all events succeed: signals_failed=0 in summary
- `test_dry_run_skips_engine_entirely` — dry_run=True: process_flow_event never called

---

## Fix 3 — N-8 (LOW): Safe Arkham label parsing

**Commit:** `a45ff47`  
**Files:** `enrichment.py`, `tests/test_stress_round4.py`

### Problem
`enrichment.py` line 220:
```python
label = arkham_label['name'] if arkham_label else arkham_entity['name']
```
If Arkham returns `{"arkhamLabel": {"type": "exchange"}}` (entity identified but no
`name` key), `arkham_label['name']` raises `KeyError` inside the `try` block. The
outer `except Exception` catches it and returns `None` — silently discarding the
`arkhamEntity` fallback, which may have had a valid `name`.

### Fix
```python
label = (
    (arkham_label.get('name') if arkham_label else None)
    or (arkham_entity.get('name') if arkham_entity else None)
)
if not label:
    return None
```
Now falls through to `arkhamEntity.name` when `arkhamLabel` has no name key.
Explicit `return None` when both are missing.

Also updated `tests/test_stress_round4.py::test_arkham_label_missing_name_key_returns_none_silently`
to reflect the now-correct behavior (was confirming the bug; now confirms the fix).

### Verification (4 tests)
- `test_arkham_label_missing_name_falls_through_to_entity` — label without name → uses entity name
- `test_arkham_entity_missing_name_returns_none` — entity without name → None
- `test_both_label_and_entity_missing_name_returns_none` — both missing → None, no crash
- `test_valid_label_with_name_still_returns_label_name` — regression: label.name still preferred

---

## Fix 4 — P3-A (LOW): /api/signals pagination

**Commit:** `d2e667a`  
**Files:** `dashboard/app.py`, `dashboard/frontend/src/App.jsx`,
           `dashboard/frontend/src/components/SignalsTab.jsx`,
           `tests/test_api_endpoints.py`

### Problem
`/api/signals` returned a bare array capped at `LIMIT 200` with no indication that
additional signals exist. Signals ranked 201+ were invisible to analysts — in the
test DB with 300 pending signals, the bottom 100 (score 40–64) were unreachable.

### Fix
**Backend (`dashboard/app.py`):**
- Accept `limit` and `offset` query params (default `limit=200, offset=0` — backward compat)
- Run `SELECT COUNT(*) AS total_count FROM signal_events WHERE ...` before the data query
- Return envelope `{results: [...], total_count: N, limit: N, offset: N}` instead of bare array

**Frontend (`SignalsTab.jsx`):**
- Added `totalCount` state
- `fetchSignals()` extracts `data.results` for signals, stores `data.total_count`
- Count display shows `"Showing X of Y signals"` when `total_count > signals.length`,
  otherwise the original `"N signals"` format

**Frontend (`App.jsx`):**
- Ticker signals fetch gracefully handles both envelope and bare-array response

**Tests (`test_api_endpoints.py`):** Updated 4 existing tests to assert envelope shape.

### Verification (3 tests)
- `test_total_count_field_present` — response has `total_count` key
- `test_default_limit_200_backward_compatible` — no-param request passes `limit=200, offset=0` to DB
- `test_limit_offset_params_respected` — `?limit=50&offset=100` forwarded to DB query

---

## Test Counts

| Scope | Count |
|-------|-------|
| Pre-existing tests (Rounds 1–3) | 191 |
| Round 4 tests (added this branch from test_stress_round4.py) | 31 |
| Round 5 new tests (test_stress_round5.py) | 20 |
| **Total** | **242** |
| Round 5 failures | **0** |

---

## Dry-Run Output

```
PIPELINE RUN SUMMARY
+---------------------------+-----+
| dune_rows                 | 748 |
| withdrawals_processed     |   0 |
| deposits_processed        | 748 |
| flow_events               | 748 |
| signals_created           |   0 |
| signals_skipped_duplicate |   0 |
| signals_pending           | 300 |
| signals_failed            |   0 |
+---------------------------+-----+
```

`signals_failed: 0` key present in summary (Fix 2 verified).

---

## git diff main --stat

```
 dashboard/app.py                                 |  27 +-
 dashboard/frontend/src/App.jsx                   |   3 +-
 dashboard/frontend/src/components/SignalsTab.jsx |  15 +-
 dune_connector.py                                |  68 ++
 enrichment.py                                    |   9 +-
 main.py                                          |  16 +-
 tests/test_api_endpoints.py                      |  25 +-
 tests/test_stress_round4.py                      | 978 +++
 tests/test_stress_round5.py                      | 489 +++
 9 files changed, 1610 insertions(+), 20 deletions(-)
```

---

## Ground-Rule Compliance

- `BEGIN...ROLLBACK`: Fix 2 write-path tests use mocked engine/DB — no live writes
- No live tweet generation: `/api/signals/{id}/generate` not called
- No non-dry-run `main.py run`: dry-run only
- No long-running `chain_monitor.py`: not started
- Branch unmerged: `stress-fixes-round5` NOT merged to main
- No remote push: confirmed
- One fix per commit: 4 commits, one per fix, verified independently

---

## Prior Findings Status

| ID | Description | Status |
|----|-------------|--------|
| N-5 | `_check_cex_dex_cex` always returns False | Open (documented R3) |
| N-6 | activity_log write unreachable from main.py | **Fixed R3** |
| N-7 | signal_events INSERT aborts entire batch on failure | **Fixed R5** |
| N-8 | arkham_label['name'] drops entity fallback on KeyError | **Fixed R5** |
| N-9 | Column drift in fetch_latest/fetch_deposits crashes pipeline | **Fixed R5** |
| P3-A | /api/signals LIMIT 200, no pagination | **Fixed R5** |
