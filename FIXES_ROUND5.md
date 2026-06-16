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

### Column Enumeration — Every column accessed between Dune fetch and classify()

AST scan of `fetch_latest()`, `fetch_deposits()`, and `_classify_single_withdrawal()`:

**`fetch_latest()` column accesses (all direct `df[col]` or guarded):**
```
df['block_time']       — guarded: if not df.empty and 'block_time' in df.columns  (pre-existing)
df['amount_usd']       — guarded: if not df.empty and 'amount_usd' in df.columns  (pre-existing)
df['receiver']         — UNGUARDED before Fix 1 — actual crash point #1
df['exchange_wallet']  — UNGUARDED before Fix 1 — actual crash point #2
df['flow_direction']   — set by the code itself (df['flow_direction'] = 'withdrawal')
df['from_address']     — set by the code itself
df['to_address']       — set by the code itself
```

**`fetch_deposits()` column accesses:**
```
df['block_time']       — guarded (pre-existing)
df['amount_usd']       — guarded (pre-existing)
df['sender']           — UNGUARDED before Fix 1 — actual crash point #3
df['exchange_wallet']  — UNGUARDED before Fix 1 — actual crash point #4
df['flow_direction']   — set by the code itself
df['from_address']     — set by the code itself
df['to_address']       — set by the code itself
```

**`_classify_single_withdrawal()` accesses (the classify gate):**
```
row['exchange_wallet']  — protected by Fix 2 classify try/except (Round 1)
row['receiver']         — protected by Fix 2 classify try/except (Round 1)
row['block_time']       — protected by Fix 2 classify try/except (Round 1)
```

**Coverage summary:**  
The Round 4 report (N-9) named `block_time` and `amount_usd` as crash columns. That was
partially wrong: both already had `'in df.columns'` guards. The actual unprotected crash
columns were `exchange_wallet` and `receiver` in `fetch_latest()`, and `sender` and
`exchange_wallet` in `fetch_deposits()`. Fix 1 validates all 7 required columns before
any access: `amount`, `amount_usd`, `block_time`, `exchange_wallet`, `receiver`/`sender`,
`symbol`, `tx_hash`. The check covers 5 columns beyond the 2 the original finding named.

### Second column tested — `symbol` (not named in the original finding)

The tests explicitly prove `exchange_wallet` and `receiver` individually. To confirm the
check isn't hardcoded to those two, `symbol` was also verified:

```python
# symbol not named in N-9 finding or Fix 1 spec — confirmed it's covered
cols = WITHDRAWAL_REQUIRED_COLUMNS - {'symbol'}
df = pd.DataFrame({col: ['val'] for col in cols})
DuneConnector._validate_schema(df, WITHDRAWAL_REQUIRED_COLUMNS, 'fetch_latest')
# → ValueError raised
```

**Actual output:**
```
[DuneSchemaError] fetch_latest returned unexpected schema — missing column(s): ['symbol'].
This looks like a Dune query schema change, not a transient API error. Aborting this
pipeline run. Expected: ['amount', 'amount_usd', 'block_time', 'exchange_wallet',
'receiver', 'symbol', 'tx_hash'], got: ['amount', 'amount_usd', 'block_time',
'exchange_wallet', 'receiver', 'tx_hash']
```

### Exact error message text — verbatim

For missing `exchange_wallet`:
```
[DuneSchemaError] fetch_latest returned unexpected schema — missing column(s): ['exchange_wallet']. This looks like a Dune query schema change, not a transient API error. Aborting this pipeline run. Expected: ['amount', 'amount_usd', 'block_time', 'exchange_wallet', 'receiver', 'symbol', 'tx_hash'], got: ['amount', 'amount_usd', 'block_time', 'receiver', 'symbol', 'tx_hash']
```

For missing `receiver`:
```
[DuneSchemaError] fetch_latest returned unexpected schema — missing column(s): ['receiver']. This looks like a Dune query schema change, not a transient API error. Aborting this pipeline run. Expected: ['amount', 'amount_usd', 'block_time', 'exchange_wallet', 'receiver', 'symbol', 'tx_hash'], got: ['amount', 'amount_usd', 'block_time', 'exchange_wallet', 'symbol', 'tx_hash']
```

For two missing columns (`exchange_wallet` + `receiver`):
```
[DuneSchemaError] fetch_latest returned unexpected schema — missing column(s): ['exchange_wallet', 'receiver']. This looks like a Dune query schema change, not a transient API error. Aborting this pipeline run. Expected: ['amount', 'amount_usd', 'block_time', 'exchange_wallet', 'receiver', 'symbol', 'tx_hash'], got: ['amount', 'amount_usd', 'block_time', 'symbol', 'tx_hash']
```

Message clearly identifies: which column(s) are missing, names the query type (`fetch_latest`
or `fetch_deposits`), diagnoses the cause ("Dune query schema change"), and shows both
expected and actual column lists. No raw KeyError traceback.

### 0-row edge case — explicit proof

```
Empty DataFrame columns: []
df_empty.empty: True
Result: PASSED (no exception raised)
If guard were absent, missing columns on empty DF: ['amount', 'amount_usd', 'block_time',
'exchange_wallet', 'receiver', 'symbol', 'tx_hash']
(would incorrectly raise — guard is essential)
```

An empty Dune result has no columns at all. Without the `if df.empty: return` guard,
`_validate_schema()` would raise on every quiet-day run. The guard fires first and returns
immediately. Test `test_empty_df_passes_unconditionally` and
`test_fetch_latest_zero_rows_returns_empty_df` both pass.

### Test run output (10 tests, all pass)

```
tests/test_stress_round5.py::TestSchemaValidationFix1::test_complete_schema_passes PASSED
tests/test_stress_round5.py::TestSchemaValidationFix1::test_empty_df_passes_unconditionally PASSED
tests/test_stress_round5.py::TestSchemaValidationFix1::test_fetch_deposits_schema_error_not_retried PASSED
tests/test_stress_round5.py::TestSchemaValidationFix1::test_fetch_deposits_zero_rows_returns_empty_df PASSED
tests/test_stress_round5.py::TestSchemaValidationFix1::test_fetch_latest_schema_error_not_retried PASSED
tests/test_stress_round5.py::TestSchemaValidationFix1::test_fetch_latest_zero_rows_returns_empty_df PASSED
tests/test_stress_round5.py::TestSchemaValidationFix1::test_missing_exchange_wallet_raises_value_error PASSED
tests/test_stress_round5.py::TestSchemaValidationFix1::test_missing_receiver_raises_value_error PASSED
tests/test_stress_round5.py::TestSchemaValidationFix1::test_missing_sender_raises_value_error_deposit PASSED
tests/test_stress_round5.py::TestSchemaValidationFix1::test_multiple_missing_columns_listed_in_error PASSED
10 passed in 0.52s
```

---

## Fix 2 — N-7 (MEDIUM): Per-event try/except in run_pipeline()

**Commit:** `a0be9c2`  
**Files:** `main.py`

### Test scenario — exactly how the failure was forced

Batch of 3 events: `0xaaa`, `0xbbb`, `0xccc`. The second event (`0xbbb`) has
`process_flow_event()` mocked to raise `RuntimeError("Simulated DB error on 2nd event")`.
Events 1 and 3 succeed and return `"sig_0xaaa"` / `"sig_0xccc"`.

The `side_effect` function:
```python
def side_effect(event):
    call_count[0] += 1
    if event.tx_hash == '0xbbb':
        raise RuntimeError("Simulated DB error on 2nd event")
    return f"sig_{event.tx_hash}"
```

### Actual test run output (with `-s` to show live log)

```
INFO     main | Starting pipeline run | hours=1 | min_usd=0 | dry_run=False
INFO     main | Dune returned 1 rows
INFO     main | Dune returned 0 deposit rows
INFO     main | Classifier found 3 flow events
WARNING  main | [run_pipeline] Failed to process event tx=0xbbb: Simulated DB error on 2nd event
INFO     main | Pipeline complete: {'dune_rows': 1, 'withdrawals_processed': 1,
                'deposits_processed': 0, 'flow_events': 3, 'signals_created': 2,
                'signals_skipped_duplicate': 0, 'signals_pending': 0, 'signals_failed': 1}

PIPELINE RUN SUMMARY
+---------------------------+---+
| dune_rows                 | 1 |
| withdrawals_processed     | 1 |
| deposits_processed        | 0 |
| flow_events               | 3 |
| signals_created           | 2 |
| signals_skipped_duplicate | 0 |
| signals_pending           | 0 |
| signals_failed            | 1 |
+---------------------------+---+
PASSED
```

**Confirmed:**
- `call_count[0] == 3` — all 3 events were attempted (loop did not abort after the failure)
- `signals_created: 2` — events 1 and 3 were saved
- `signals_failed: 1` — counter incremented exactly once for the failed event
- Warning log includes `tx=0xbbb` — the failing event is identified by tx_hash
- Pipeline returned a summary dict (not `{}`) — the outer try/except did NOT fire

### All 3 Fix 2 tests pass

```
tests/test_stress_round5.py::TestEventResilienceFix2::test_dry_run_skips_engine_entirely PASSED
tests/test_stress_round5.py::TestEventResilienceFix2::test_one_failing_event_does_not_abort_others PASSED
tests/test_stress_round5.py::TestEventResilienceFix2::test_signals_failed_zero_when_all_succeed PASSED
3 passed in 0.45s
```

---

## Fix 3 — N-8 (LOW): Safe Arkham label parsing

**Commit:** `a45ff47`  
**Files:** `enrichment.py`, `tests/test_stress_round4.py`

### Mock payload, actual return value, and caller handling

**Scenario: `arkhamLabel` present but has no `name` key:**

```python
# Mock response payload:
{
    'arkhamLabel':  {'type': 'exchange'},                          # 'name' key MISSING
    'arkhamEntity': {'name': 'Coinbase', 'id': 'cb', 'type': 'cex'},
}

# Return value from _arkham_lookup():
{
    'label': 'Coinbase',
    'source': 'arkham',
    'category': 'cex',
    'confidence': 0.85,
    'arkham_entity_id': 'cb',
    'raw_response': { ...full payload... }
}
```

Before Fix 3: returned `None` (KeyError → caught → entity fallback silently lost).  
After Fix 3: returns a complete finding with `label='Coinbase'` from the entity fallback.

**Scenario: both label and entity have no `name` key:**

```python
# Mock response payload:
{'arkhamLabel': {'type': 'exchange'}, 'arkhamEntity': {'type': 'cex'}}

# Return value: None (is None? True)
```

No crash. Explicit `if not label: return None` fires.

**Caller handling (enrichment.py line 82-84):**
```python
ark_label = self._arkham_lookup(address)
if ark_label:          # None is falsy — not appended
    findings.append(ark_label)
```
A `None` return is never appended to `findings`, so no finding with a `None` label
is ever constructed. The caller was already safe; the fix stops data loss, not crashes.

### Audit of other unguarded dict-key accesses in the same block

After reading `_arkham_lookup()` in full (lines 203–244):

| Access | Safe? | Note |
|--------|-------|------|
| `data.get('arkhamEntity')` | Yes | uses `.get()` |
| `data.get('arkhamLabel')` | Yes | uses `.get()` |
| `arkham_label.get('name')` | Yes | fixed by N-8 |
| `arkham_entity.get('name')` | Yes | uses `.get()` |
| `arkham_entity.get('type')` | Yes | uses `.get()` |
| `arkham_entity.get('id')` | Yes | uses `.get()` |

No remaining unguarded direct `['key']` accesses within `_arkham_lookup()`. The outer
`except Exception` on line 241 backstops any unexpected errors.

The adjacent `_etherscan_lookup()` (line 189) has `data['status']`,
`data['result'][0]['ContractName']` — direct access, not `.get()`. These were
confirmed safe in Round 4 (TestEtherscanResponseShapes): the rate-limit path delivers
`result` as a string, but the `data['status'] == '1'` guard fires first; missing keys
fall to the outer `except Exception`. Not a fix target in this round — noted as a known
pattern in the same file but at lower risk because the `except Exception` is correctly
positioned.

### All 4 Fix 3 tests pass

```
tests/test_stress_round5.py::TestArkhamLabelSafeFix3::test_arkham_entity_missing_name_returns_none PASSED
tests/test_stress_round5.py::TestArkhamLabelSafeFix3::test_arkham_label_missing_name_falls_through_to_entity PASSED
tests/test_stress_round5.py::TestArkhamLabelSafeFix3::test_both_label_and_entity_missing_name_returns_none PASSED
tests/test_stress_round5.py::TestArkhamLabelSafeFix3::test_valid_label_with_name_still_returns_label_name PASSED
4 passed in 0.50s
```

---

## Fix 4 — P3-A (LOW): /api/signals pagination/visibility

**Commit:** `d2e667a`  
**Files:** `dashboard/app.py`, `dashboard/frontend/src/App.jsx`,
           `dashboard/frontend/src/components/SignalsTab.jsx`,
           `tests/test_api_endpoints.py`

### Live endpoint output — curl against running dashboard

```bash
$ curl -s http://localhost:5000/api/signals | python3 -c "
import sys, json; d = json.loads(sys.stdin.read())
print('total_count:', d['total_count'])
print('limit:', d['limit'])
print('offset:', d['offset'])
print('results count (returned):', len(d['results']))
print('Top result score:', d['results'][0].get('score'))
print('Bottom result score:', d['results'][-1].get('score'))
"
```

**Output:**
```
total_count: 394
limit: 200
offset: 0
results count (returned): 200
Top result score: 100
Bottom result score: 65
```

### Raw DB COUNT(*) — same filter as the endpoint

```python
db.fetch_one("SELECT COUNT(*) AS c FROM signal_events WHERE tweet_status NOT IN ('ignored', 'published')")
# → {'c': 394}
```

**`total_count` (394) matches `COUNT(*)` (394). Confirmed.**

Score distribution in DB (top bands):
```
score=100:  2 signals
score=90:   8 signals
score=85:   6 signals
score=75:  93 signals
score=70:   9 signals
score=65:  88 signals   ← bottom of page 1 (score 65, 200th result)
score=60:  17 signals   ← previously invisible
score=55:  50 signals   ← previously invisible
score=50:  17 signals   ← previously invisible
score=45:  18 signals   ← previously invisible
```

### Pagination works — page 2 retrieves the 194 previously-invisible signals

```bash
$ curl -s "http://localhost:5000/api/signals?limit=200&offset=200" | python3 -c "..."
```

**Output:**
```
Page 2 (offset=200):
total_count: 394
results count: 194
Top score on page 2: 65
Bottom score on page 2: 40
```

194 signals (scores 40–65) were previously unreachable. Page 2 confirms they are now
accessible via `offset=200`.

### Signals tab "Showing X of Y" indicator

The React `SignalsTab` component now shows:
- `"Showing 200 of 394 signals"` when `total_count (394) > signals.length (200)`
- `"N signals"` (original format) when all results fit on one page

Implementation: `totalCount` state is set from `data.total_count` in the fetch handler.
The display string in the count chip uses:
```jsx
totalCount !== null && totalCount > signals.length
  ? `Showing ${signals.length} of ${totalCount} signals`
  : `${signals.length} signal${signals.length !== 1 ? "s" : ""}`
```

### All 3 Fix 4 tests pass

```
tests/test_stress_round5.py::TestSignalsPaginationFix4::test_default_limit_200_backward_compatible PASSED
tests/test_stress_round5.py::TestSignalsPaginationFix4::test_limit_offset_params_respected PASSED
tests/test_stress_round5.py::TestSignalsPaginationFix4::test_total_count_field_present PASSED
3 passed in 1.68s
```

---

## Full test suite

```
242 passed, 1 warning in 4.79s
```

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

## Commits (5 total, branch unmerged)

```
802f4a3 docs: add FIXES_ROUND5.md
d2e667a fix(P3-A): add limit/offset pagination and total_count to /api/signals
a45ff47 fix(N-8): use .get() for arkhamLabel name access to preserve entity fallback
a0be9c2 fix(N-7): wrap per-event process_flow_event() call in try/except in run_pipeline()
2a84789 fix(N-9): add schema validation to DuneConnector to catch column drift immediately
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
