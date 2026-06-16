# FIXES_ROUND1.md — Stress-Test Remediation Round 1
**Branch:** `stress-fixes-round1`  
**Date:** 2026-06-15  
**Scope:** 7 fixes from STRESS_REPORT.md (excluding MISMATCH-1 / entity_activity_log)

---

## Commit List

| # | SHA | Finding | Description |
|---|-----|---------|-------------|
| 1 | `99abb1d` | MISMATCH-2 | enrichment_jobs priority DESC so high-priority jobs run first |
| 2 | `8259185` | Phase C C-3 | classify() try/except: batch survives malformed/missing-key rows |
| 3 | `94e7e3c` | Phase C C-2 | classify(): skip tx_hash=None before FlowEvent is built |
| 4 | `341b25a` | MISMATCH-4 | dune_connector stats rename signals_created → flow_events_classified |
| 5 | `4993677` | MISMATCH-5 (DB) | _check_cex_dex_cex: self.db.get_connection() not global db |
| 6 | `e01a696` | MISMATCH-5 (labels) | KNOWN_LABELS: remove 6-entry duplicate block, 0 dupes confirmed |
| 7 | `29355e4` | MISMATCH-6 | enrichment._etherscan_lookup: V1 URL → V2 with chainid=1 |

---

## Verification Results Per Fix

### Fix 1 — MISMATCH-2: Priority inversion (enrichment.py)
**Result: PASS**

BEGIN...ROLLBACK query confirmed priority-10 rows return first:
```
priority | status | cnt
---------|--------+----
      10 | queued |  87   ← now first
       5 | queued |  20
```
Scanned `process_queue()` for "warm-up" or ordered-slice logic — none found.
The loop processes jobs in fetch order only. One-line change, zero side effects.

### Fix 2 — Phase C C-3: Missing receiver key crashes classify pass
**Result: PASS**

- try/except wraps the entire per-transaction block (block_time normalisation +
  `_classify_single_withdrawal` call). All required-key accesses caught uniformly:
  `receiver`, `exchange_wallet`, `symbol`, `amount`, `amount_usd`, `block_time`, `tx_hash`
- New test `test_malformed_tx_skipped_batch_continues`: one tx missing `receiver` + one
  well-formed tx. Confirmed: well-formed tx still classified, malformed logged and skipped.
- 27 tests pass (was 25; +2 from Fixes 2 and 3)

### Fix 3 — Phase C C-2: tx_hash=None bypasses idempotency
**Result: PASS**

- Null-hash check fires before `_classify_single_withdrawal` — no FlowEvent produced.
- New test `test_null_tx_hash_skipped_no_flow_event`: tx_hash=None, otherwise
  well-formed. Confirmed: no events returned, warning logged, `fetch_one` never called.
- No BEGIN...ROLLBACK needed — classify() does not touch the DB.
- 27 tests pass.

### Fix 4 — MISMATCH-4: Rename signals_created → flow_events_classified
**Result: PASS**

- All 4 occurrences in `dune_connector.py` renamed (lines 259, 261, 307, 318).
- `tests/test_dune_connector.py:187` updated to match.
- `main.py:183` uses its own `signals_created` stat sourced from SignalEngine — untouched
  and correctly describes persisted signal_events rows.
- grep confirms zero remaining `signals_created` references in dune_connector.py.
- 17 dune_connector tests pass.

### Fix 5 — _check_cex_dex_cex uses global db singleton
**Result: PASS**

- Changed `with db.get_connection()` → `with self.db.get_connection()` (line 263).
- Grep confirms zero remaining bare `db.` references in flow_classifier.py — all five
  DB accesses now use `self.db`.
- Test updates: `_make_classifier()` now configures `mock_db.get_connection` to return
  count=0 by default; `TestPatternD` tests patched `mock_db.get_connection` directly
  instead of the global; `TestFlowClassifierLegacy.setUp` replaced the now-dead
  `_db_patcher` with equivalent `self.mock_db.get_connection` setup.
- 27 tests pass.

### Fix 6 — MISMATCH-5: Deduplicate KNOWN_LABELS
**Result: PASS**

- Removed the entire `# Privacy Protocols (Task 1)` block (6 duplicate entries).
- Updated line 310: `Privacy Pools ETH` → `Privacy Pools: deposit contract` (more descriptive).
- Four non-identical pairs resolved:
  - `0xfa7093`: kept **Railgun Smart Wallet** (over Railgun Proxy)
  - `0x0355b7`: kept **Railgun RelayAdapt** (over Railgun Relay Adapt)
  - `0xfb2dc5`: kept **Umbra Stealth Payment** (over Umbra Router)
  - `0xf241d5`: kept **Privacy Pools: deposit contract** (over Privacy Pools ETH)
- Two identical pairs (Aztec Connect RollupProcessor, Umbra Stealth Key Registry):
  redundant duplicate removed.
- `Railgun RelayAdapt` (`0x0355b7`) was NOT handled in the earlier `audit-fixes` branch
  pass — only privacy-protocol entries for Aztec/Umbra/Privacy Pools were addressed there.
  All 6 are fixed here.
- AST scan: **121 unique keys, 0 duplicates**.
- 186 tests pass.

### Fix 7 — MISMATCH-6: Etherscan V1 → V2 API in enrichment.py
**Result: PASS (syntactic verification)**

URL construction confirmed correct:
```
https://api.etherscan.io/v2/api?chainid=1&module=contract&action=getsourcecode&address=<addr>&apikey=<key>
```
Matches V2 format used by `EtherscanClient` in `wallet_investigator.py`. No live API
call made (would consume quota). Defaults to `chainid=1` (Ethereum mainnet) — documented
limitation: `Enricher.enrich_address()` does not receive a chain argument, so Arbitrum/
Polygon addresses in the enrichment queue will still be looked up against mainnet contract
data. Full fix requires threading chain context through from `enrichment_jobs` (P2 follow-up).
- 186 tests pass.

---

## Final Test Count
```
pytest tests/ → 186 passed, 1 warning (baseline was 184; +2 from Fixes 2/3)
```

## Dry-Run Result
```
python main.py run --dry-run --hours 24
Pipeline complete: {dune_rows: 798, flow_events: 798, signals_created: 0, ...}
```
Clean run. `flow_events_classified` rename in DuneConnector's internal stats is
invisible to main.py (which sources `signals_created` from SignalEngine).
No errors or unexpected warnings.

---

## Diff Stat (vs main)
```
dune_connector.py              |  8 +++---
enrichment.py                  | 14 +++++-----
flow_classifier.py             | 36 ++++++++++++++++++------
tests/test_dune_connector.py   |  2 +-
tests/test_flow_classifier.py  | 64 ++++++++++++++++++++++++++++++++-----------
wallet_investigator.py         |  9 +-----
6 files changed, 88 insertions(+), 45 deletions(-)
```

---

## New Findings Noticed But Not Fixed

### N-1 — Other classify-path KeyErrors beyond `receiver` (C-3 extension)
During Fix 2, inspected all required-key accesses in `_classify_single_withdrawal` and
`_build_deposit_event`. Additional fields accessed without `.get()`:
- `tx['exchange_wallet']` (line 72) — would KeyError if Dune renames this column
- `tx['block_time']` (line 57) — would KeyError if absent
- `tx['symbol']`, `tx['amount']`, `tx['amount_usd']` — in `_build_event` / `_build_deposit_event`

All are now caught by the try/except wrapper from Fix 2, so no crash — but the warning
message will be generic (not field-specific). A follow-up could add explicit field
validation with per-field warnings before calling `_classify_single_withdrawal`.

### N-2 — enrichment_jobs has no `chain` column; Fix 7 is incomplete for non-ETH addresses
Documented in the Fix 7 limitation note. The enrichment queue does not store which chain
the address was seen on, so `_etherscan_lookup` cannot select the correct chainid even
with the V2 URL. Addresses enriched from Arbitrum/Polygon Dune data will still receive
Ethereum mainnet lookup results. Fix requires a DB migration to add `chain` to
`enrichment_jobs` and thread it through the enqueue → process path.

### N-3 — `ingest_results()` line 307 contains a no-op stat update
`stats['flow_events_classified'] = stats.get('flow_events_classified', 0)` inside the
entity_activity_log write block (now renamed from `signals_created` in Fix 4) is a
read-write no-op — it reads the current value and writes it back unchanged. This was
harmless in the original code and remains harmless; line 318 overwrites the stat with
`len(flow_events)` regardless. No functional impact; could be deleted in a cleanup pass.

### N-4 — `global_db_no_cycle` fixture in test_flow_classifier.py is now a dead patcher
After Fix 5, `_check_cex_dex_cex` no longer calls the module-level `db`. The fixture
still patches `flow_classifier.db.get_connection` (a harmless no-op since nothing calls
it). Tests that use `global_db_no_cycle` are correct because `_make_classifier` now
configures `mock_db.get_connection` directly. The fixture can be removed in a cleanup
pass, but leaving it in place causes no harm.

---

*Not started: MISMATCH-1 (entity_activity_log write gate), Phase D/E/F findings.*
