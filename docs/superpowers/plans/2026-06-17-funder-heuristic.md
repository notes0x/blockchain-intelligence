# Funder Heuristic Enrichment Stage Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a Stage 4 funder-heuristic enrichment check that identifies likely CEX deposit addresses by looking up who funded the address's very first transaction.

**Architecture:** `KNOWN_CEX_DEPOSIT_FUNDERS` set lives in `flow_classifier.py` (same pattern as `CEX_INTERNAL_SENDERS`). `enrichment.py` imports it and adds Stage 4 to `enrich_address()`: only fires when prior 3 stages found nothing AND `_etherscan_lookup()` confirmed the address is an EOA (via a new `_eth_confirmed_eoa` instance flag). One Etherscan `txlist` call (offset=1, sort=asc) fetches only the first tx. A match sets `is_cex_wallet=TRUE` directly on `addresses`.

**Tech Stack:** Python, psycopg2, httpx, pytest/unittest.mock. Etherscan V2 API (chainid=1 only).

---

## File Map

| File | Action | What changes |
|------|--------|-------------|
| `flow_classifier.py` | Modify | Add `KNOWN_CEX_DEPOSIT_FUNDERS` constant after `CEX_INTERNAL_SENDERS` |
| `enrichment.py` | Modify | Import constant; add `funder_heuristic` to SOURCE_CONFIDENCE; add `_eth_confirmed_eoa` flag in `_etherscan_lookup`; add Stage 4 + early-exit guard in `enrich_address()`; add `_funder_heuristic_lookup()` method; extend priority list; extend `_update_db_with_findings()` to set `is_cex_wallet` |
| `tests/test_flow_classifier.py` | Modify | Add `TestKnownCexDepositFunders` class |
| `tests/test_enrichment.py` | Modify | Add 6 new test classes covering funder lookup, EOA tracking, Stage 4 gating, DB write, priority ranking |
| `FIXES_FUNDER_HEURISTIC.md` | Create | Summary doc per spec |

---

## Task 1: Add `KNOWN_CEX_DEPOSIT_FUNDERS` to flow_classifier.py

**Files:** Modify `flow_classifier.py:38-40`

- [ ] **Step 1: Write failing test**

```python
# In tests/test_flow_classifier.py — add to imports:
from flow_classifier import FlowClassifier, CEX_INTERNAL_SENDERS, KNOWN_CEX_DEPOSIT_FUNDERS

class TestKnownCexDepositFunders:
    def test_constant_defined(self):
        assert isinstance(KNOWN_CEX_DEPOSIT_FUNDERS, set)

    def test_contains_binance_funder(self):
        assert "0x9430801ebaf509ad49202aabc5f5bc6fd8a3daf8" in KNOWN_CEX_DEPOSIT_FUNDERS

    def test_all_lowercase(self):
        for addr in KNOWN_CEX_DEPOSIT_FUNDERS:
            assert addr == addr.lower(), f"Non-lowercase entry: {addr}"
```

- [ ] **Step 2: Run test to verify it fails**

```
pytest tests/test_flow_classifier.py::TestKnownCexDepositFunders -v
# Expected: ImportError or NameError — KNOWN_CEX_DEPOSIT_FUNDERS not defined
```

- [ ] **Step 3: Add constant to flow_classifier.py after `CEX_INTERNAL_SENDERS` block**

Insert after line 40 (the closing `}` of `CEX_INTERNAL_SENDERS`):

```python
# NEW: FunderHeuristic — known CEX deposit-address funder wallets. These fund
# newly-generated per-customer deposit addresses with small ETH amounts for gas.
# An address whose FIRST inbound transaction came from one of these is very
# likely an exchange-generated deposit address, even if Dune/Etherscan haven't
# tagged it yet. Lesson from manual investigation, 2026-06-17.
KNOWN_CEX_DEPOSIT_FUNDERS = {
    "0x9430801ebaf509ad49202aabc5f5bc6fd8a3daf8",  # Binance: Deposit Funder 1
}
```

- [ ] **Step 4: Run test to verify it passes**

```
pytest tests/test_flow_classifier.py::TestKnownCexDepositFunders -v
# Expected: 3 PASSED
```

- [ ] **Step 5: Commit**

```bash
git add flow_classifier.py tests/test_flow_classifier.py
git commit -m "feat(flow-classifier): add KNOWN_CEX_DEPOSIT_FUNDERS constant"
```

---

## Task 2: Add `funder_heuristic` source to `enrichment.py` constants

**Files:** Modify `enrichment.py:1-18`

- [ ] **Step 1: Add import and SOURCE_CONFIDENCE entry**

At top of `enrichment.py`, add to imports (after existing imports):
```python
from flow_classifier import KNOWN_CEX_DEPOSIT_FUNDERS  # NEW: FunderHeuristic
```

Add `'funder_heuristic': 0.80` to SOURCE_CONFIDENCE (between etherscan_tag and arkham_entity):
```python
SOURCE_CONFIDENCE = {
    'etherscan_tag':    0.90,
    'funder_heuristic': 0.80,   # NEW: FunderHeuristic — precise heuristic, low false-positive
    'arkham_entity':    0.85,
    'dune_label':       0.65,
    'investigator':     0.95,
    'inferred':         0.40,
}
```

- [ ] **Step 2: No standalone test needed — covered by Task 6 priority tests. Run full suite to confirm no import errors.**

```
pytest tests/test_enrichment.py -v
# Expected: all existing tests PASS
```

---

## Task 3: Track EOA confirmation in `_etherscan_lookup()`

**Files:** Modify `enrichment.py:169-201`

- [ ] **Step 1: Write failing tests**

```python
# In tests/test_enrichment.py — new class:
class TestEoaTracking:
    def _make_eoa_response(self):
        mock_resp = MagicMock()
        mock_resp.json.return_value = {
            'status': '1',
            'result': [{'ContractName': '', 'ABI': '[]'}],
        }
        return mock_resp

    def _make_contract_response(self, name='Uniswap V3'):
        mock_resp = MagicMock()
        mock_resp.json.return_value = {
            'status': '1',
            'result': [{'ContractName': name}],
        }
        return mock_resp

    def test_eoa_sets_confirmed_eoa_true(self, enricher):
        enricher.http_client.get.return_value = self._make_eoa_response()
        enricher._etherscan_lookup("0x1234")
        assert getattr(enricher, '_eth_confirmed_eoa', False) is True

    def test_contract_does_not_set_confirmed_eoa(self, enricher):
        enricher.http_client.get.return_value = self._make_contract_response()
        enricher._etherscan_lookup("0x1234")
        assert getattr(enricher, '_eth_confirmed_eoa', False) is False

    def test_api_error_does_not_set_confirmed_eoa(self, enricher):
        enricher.http_client.get.side_effect = Exception("timeout")
        enricher._etherscan_lookup("0x1234")
        assert getattr(enricher, '_eth_confirmed_eoa', False) is False
```

- [ ] **Step 2: Run tests to verify they fail**

```
pytest tests/test_enrichment.py::TestEoaTracking -v
# Expected: FAIL — _eth_confirmed_eoa attribute not set
```

- [ ] **Step 3: Modify `_etherscan_lookup()` to track EOA state**

At the very start of `_etherscan_lookup()`, add:
```python
self._eth_confirmed_eoa = False  # NEW: FunderHeuristic — reset each call
```

After the existing `if data['status'] == '1' and data['result'] and data['result'][0]['ContractName']:` block, add an elif branch (still inside the try block):
```python
elif data['status'] == '1' and data['result']:
    # getsourcecode returned status=1 but no ContractName → confirmed EOA
    self._eth_confirmed_eoa = True  # NEW: FunderHeuristic
```

- [ ] **Step 4: Run tests to verify they pass**

```
pytest tests/test_enrichment.py::TestEoaTracking -v
# Expected: 3 PASSED
```

---

## Task 4: Add `_funder_heuristic_lookup()` method

**Files:** Modify `enrichment.py` — new method after `_arkham_lookup()`

- [ ] **Step 1: Write failing tests**

```python
# In tests/test_enrichment.py — new class:
class TestFunderHeuristicLookup:
    def _mock_txlist_response(self, from_address: str):
        mock_resp = MagicMock()
        mock_resp.json.return_value = {
            'status': '1',
            'result': [{'from': from_address, 'hash': '0xabc',
                        'value': '15000000000000000'}],
        }
        return mock_resp

    def test_positive_match_returns_finding(self, enricher):
        enricher.http_client.get.return_value = self._mock_txlist_response(
            "0x9430801ebaf509ad49202aabc5f5bc6fd8a3daf8"
        )
        result = enricher._funder_heuristic_lookup("0x1234")
        assert result is not None
        assert result['label'] == 'Likely CEX Deposit Address (funder-confirmed)'
        assert result['source'] == 'funder_heuristic'
        assert result['is_cex_wallet'] is True
        assert result['category'] == 'cex_deposit'
        assert result['confidence'] == SOURCE_CONFIDENCE['funder_heuristic']

    def test_negative_match_returns_none(self, enricher):
        enricher.http_client.get.return_value = self._mock_txlist_response(
            "0xdeadbeefdeadbeefdeadbeefdeadbeefdeadbeef"
        )
        result = enricher._funder_heuristic_lookup("0x1234")
        assert result is None

    def test_api_error_returns_none(self, enricher):
        enricher.http_client.get.side_effect = Exception("network error")
        result = enricher._funder_heuristic_lookup("0x1234")
        assert result is None

    def test_empty_txlist_returns_none(self, enricher):
        mock_resp = MagicMock()
        mock_resp.json.return_value = {
            'status': '0', 'result': [],
            'message': 'No transactions found',
        }
        enricher.http_client.get.return_value = mock_resp
        result = enricher._funder_heuristic_lookup("0x1234")
        assert result is None

    def test_case_insensitive_from_address(self, enricher):
        # Etherscan may return mixed-case checksum addresses
        enricher.http_client.get.return_value = self._mock_txlist_response(
            "0x9430801EBAf509Ad49202aaBC5F5Bc6fd8A3dAf8"  # checksum form
        )
        result = enricher._funder_heuristic_lookup("0x1234")
        assert result is not None, "Should match case-insensitively"
```

- [ ] **Step 2: Run tests to verify they fail**

```
pytest tests/test_enrichment.py::TestFunderHeuristicLookup -v
# Expected: AttributeError — _funder_heuristic_lookup not defined
```

- [ ] **Step 3: Add `_funder_heuristic_lookup()` after `_arkham_lookup()`**

```python
def _funder_heuristic_lookup(self, address: str) -> Optional[dict]:  # NEW: FunderHeuristic
    """
    Stage 4: checks whether the address's first-ever inbound tx came from a
    known CEX deposit-address funder (KNOWN_CEX_DEPOSIT_FUNDERS). One cheap
    Etherscan txlist call — offset=1, sort=asc — returns only the first tx.
    chainid=1 (Ethereum mainnet) only; same N-2 limitation as _etherscan_lookup.
    """
    self._wait_for_etherscan()
    try:
        params = {
            "chainid": 1,
            "module": "account",
            "action": "txlist",
            "address": address,
            "sort": "asc",
            "page": 1,
            "offset": 1,
            "apikey": config.etherscan_api_key,
        }
        resp = self.http_client.get("https://api.etherscan.io/v2/api", params=params)
        data = resp.json()
        if data.get('status') == '1' and data.get('result'):
            first_tx_from = data['result'][0].get('from', '').lower()
            if first_tx_from in KNOWN_CEX_DEPOSIT_FUNDERS:
                return {
                    'label': 'Likely CEX Deposit Address (funder-confirmed)',
                    'source': 'funder_heuristic',
                    'category': 'cex_deposit',
                    'confidence': SOURCE_CONFIDENCE['funder_heuristic'],
                    'is_cex_wallet': True,
                    'raw_response': data,
                }
    except Exception as e:
        logger.warning(f"Funder heuristic lookup error for {address}: {e}")
    return None
```

- [ ] **Step 4: Run tests to verify they pass**

```
pytest tests/test_enrichment.py::TestFunderHeuristicLookup -v
# Expected: 5 PASSED
```

---

## Task 5: Wire Stage 4 into `enrich_address()` + add early-exit guard

**Files:** Modify `enrichment.py:58-93`

- [ ] **Step 1: Write failing tests**

```python
# In tests/test_enrichment.py — new class:
class TestStage4FunderHeuristic:

    def test_stage4_fires_when_no_findings_and_eoa(self, enricher, monkeypatch):
        monkeypatch.setattr(enrichment.config, "etherscan_api_key", "key")
        monkeypatch.setattr(enrichment.config, "arkham_api_key", "")
        monkeypatch.setattr(enricher, "_get_existing_dune_labels", lambda a: [])
        monkeypatch.setattr(enricher, "_etherscan_lookup", lambda a: None)
        enricher._eth_confirmed_eoa = True
        enricher.mock_db.fetch_one.return_value = {'best_label_source': None}

        funder_spy = MagicMock(return_value={
            'label': 'Likely CEX Deposit Address (funder-confirmed)',
            'source': 'funder_heuristic',
            'category': 'cex_deposit',
            'confidence': 0.80,
            'is_cex_wallet': True,
            'raw_response': None,
        })
        monkeypatch.setattr(enricher, "_funder_heuristic_lookup", funder_spy)

        result = enricher.enrich_address("0xabc")
        funder_spy.assert_called_once_with("0xabc")
        assert result['source'] == 'funder_heuristic'

    def test_stage4_skipped_when_prior_finding_exists(self, enricher, monkeypatch):
        monkeypatch.setattr(enrichment.config, "etherscan_api_key", "key")
        monkeypatch.setattr(enrichment.config, "arkham_api_key", "")
        monkeypatch.setattr(enricher, "_get_existing_dune_labels",
            lambda a: [{'label': 'Binance', 'source': 'dune',
                        'confidence': 0.65, 'category': None, 'raw_response': None}])
        enricher._eth_confirmed_eoa = True
        enricher.mock_db.fetch_one.return_value = {'best_label_source': None}

        funder_spy = MagicMock(return_value=None)
        monkeypatch.setattr(enricher, "_funder_heuristic_lookup", funder_spy)
        enricher.enrich_address("0xabc")
        funder_spy.assert_not_called()

    def test_stage4_skipped_when_not_eoa(self, enricher, monkeypatch):
        monkeypatch.setattr(enrichment.config, "etherscan_api_key", "key")
        monkeypatch.setattr(enrichment.config, "arkham_api_key", "")
        monkeypatch.setattr(enricher, "_get_existing_dune_labels", lambda a: [])
        monkeypatch.setattr(enricher, "_etherscan_lookup", lambda a: None)
        enricher._eth_confirmed_eoa = False
        enricher.mock_db.fetch_one.return_value = {'best_label_source': None}

        funder_spy = MagicMock(return_value=None)
        monkeypatch.setattr(enricher, "_funder_heuristic_lookup", funder_spy)
        enricher.enrich_address("0xabc")
        funder_spy.assert_not_called()

    def test_investigator_labeled_address_skipped(self, enricher, monkeypatch):
        monkeypatch.setattr(enrichment.config, "etherscan_api_key", "key")
        monkeypatch.setattr(enrichment.config, "arkham_api_key", "")
        enricher.mock_db.fetch_one.return_value = {'best_label_source': 'investigator'}

        dune_spy = MagicMock(return_value=[])
        eth_spy = MagicMock(return_value=None)
        funder_spy = MagicMock(return_value=None)
        monkeypatch.setattr(enricher, "_get_existing_dune_labels", dune_spy)
        monkeypatch.setattr(enricher, "_etherscan_lookup", eth_spy)
        monkeypatch.setattr(enricher, "_funder_heuristic_lookup", funder_spy)

        result = enricher.enrich_address("0x13f12f5d8b269197be17f0ad4f0a5b27463c7839")
        assert result == {}
        funder_spy.assert_not_called()
        eth_spy.assert_not_called()
        dune_spy.assert_not_called()
```

- [ ] **Step 2: Run tests to verify they fail**

```
pytest tests/test_enrichment.py::TestStage4FunderHeuristic -v
# Expected: FAIL
```

- [ ] **Step 3: Add early-exit guard and Stage 4 to `enrich_address()`**

At the start of `enrich_address()`, before `findings = []`, add:

```python
        # NEW: FunderHeuristic — skip addresses already confirmed by investigator.
        # Investigator labels are highest-priority; automated enrichment must not
        # overwrite them and must not spend API calls on them.
        _existing = db.fetch_one(
            "SELECT best_label_source FROM addresses WHERE address = %s",
            (address,)
        )
        if _existing and _existing.get('best_label_source') == 'investigator':
            logger.debug(f"Skipping enrichment for {address}: investigator label present")
            return {}
```

After Stage 3 (Arkham) and before `if findings:`, add:

```python
        # Stage 4: Funder heuristic  # NEW: FunderHeuristic
        # Only runs when stages 1-3 produced no finding AND Etherscan confirmed
        # the address is an EOA (not a contract). Adds exactly ONE txlist call.
        if (not findings
                and getattr(self, '_eth_confirmed_eoa', False)
                and config.etherscan_api_key):
            funder_label = self._funder_heuristic_lookup(address)
            if funder_label:
                findings.append(funder_label)
```

- [ ] **Step 4: Run tests to verify they pass**

```
pytest tests/test_enrichment.py::TestStage4FunderHeuristic -v
# Expected: 4 PASSED
```

---

## Task 6: Update `_resolve_best_label()` priority + add priority tests

**Files:** Modify `enrichment.py:246-254`

- [ ] **Step 1: Write failing tests**

```python
# In tests/test_enrichment.py — new class:
class TestPriorityRankingFunderHeuristic:
    def test_funder_heuristic_ranks_above_arkham(self, enricher):
        findings = [
            {'label': 'Arkham label', 'source': 'arkham',
             'confidence': 0.85, 'category': None},
            {'label': 'Funder label', 'source': 'funder_heuristic',
             'confidence': 0.80, 'category': 'cex_deposit'},
        ]
        assert enricher._resolve_best_label(findings)['source'] == 'funder_heuristic'

    def test_funder_heuristic_ranks_below_etherscan(self, enricher):
        findings = [
            {'label': 'Etherscan label', 'source': 'etherscan',
             'confidence': 0.90, 'category': 'contract'},
            {'label': 'Funder label', 'source': 'funder_heuristic',
             'confidence': 0.80, 'category': 'cex_deposit'},
        ]
        assert enricher._resolve_best_label(findings)['source'] == 'etherscan'

    def test_full_priority_order_with_funder_heuristic(self, enricher):
        findings = [
            {'label': 'n', 'source': 'inferred',          'confidence': 0.40, 'category': None},
            {'label': 'd', 'source': 'dune',              'confidence': 0.65, 'category': None},
            {'label': 'f', 'source': 'funder_heuristic',  'confidence': 0.80, 'category': None},
            {'label': 'a', 'source': 'arkham',            'confidence': 0.85, 'category': None},
            {'label': 'e', 'source': 'etherscan',         'confidence': 0.90, 'category': None},
            {'label': 'i', 'source': 'investigator',      'confidence': 0.95, 'category': None},
        ]
        assert enricher._resolve_best_label(findings)['source'] == 'investigator'
```

- [ ] **Step 2: Run tests to verify they fail**

```
pytest tests/test_enrichment.py::TestPriorityRankingFunderHeuristic -v
# Expected: FAIL — funder_heuristic not in priority list
```

- [ ] **Step 3: Add `funder_heuristic` to priority list in `_resolve_best_label()`**

```python
    def _resolve_best_label(self, findings: List[dict]) -> dict:
        """
        Prioritize: investigator > etherscan > funder_heuristic > arkham > dune > inferred
        funder_heuristic slots between etherscan and arkham: it's a precise,
        low-false-positive signal but not as authoritative as a named Etherscan tag.
        """
        priority = ['investigator', 'etherscan', 'funder_heuristic', 'arkham', 'dune', 'inferred']
        findings.sort(key=lambda x: priority.index(x['source']) if x['source'] in priority else 99)
        return findings[0]
```

- [ ] **Step 4: Run tests to verify they pass**

```
pytest tests/test_enrichment.py::TestPriorityRankingFunderHeuristic -v
# Expected: 3 PASSED
```

---

## Task 7: Extend `_update_db_with_findings()` to set `is_cex_wallet`

**Files:** Modify `enrichment.py:256-297`

- [ ] **Step 1: Write failing tests**

```python
# In tests/test_enrichment.py — new class:
class TestUpdateDbSetsCexWallet:
    def test_is_cex_wallet_true_issues_update(self, enricher):
        best = {
            'label': 'Likely CEX Deposit Address (funder-confirmed)',
            'source': 'funder_heuristic',
            'confidence': 0.80,
            'is_cex_wallet': True,
            'raw_response': None,
        }
        enricher._update_db_with_findings("0xabc", best, [best])

        execute_sqls = [c[0][0] for c in enricher.mock_db.execute.call_args_list]
        assert any("is_cex_wallet" in sql for sql in execute_sqls), \
            f"Expected is_cex_wallet UPDATE, got: {execute_sqls}"

    def test_is_cex_wallet_absent_no_extra_update(self, enricher):
        best = {
            'label': 'Arkham label',
            'source': 'arkham',
            'confidence': 0.85,
            'raw_response': None,
        }
        enricher._update_db_with_findings("0xabc", best, [best])

        execute_sqls = [c[0][0] for c in enricher.mock_db.execute.call_args_list]
        assert not any("is_cex_wallet" in sql for sql in execute_sqls), \
            "Unexpected is_cex_wallet UPDATE for non-funder finding"
```

- [ ] **Step 2: Run tests to verify they fail**

```
pytest tests/test_enrichment.py::TestUpdateDbSetsCexWallet -v
# Expected: FAIL — no is_cex_wallet UPDATE issued
```

- [ ] **Step 3: Add `is_cex_wallet` UPDATE to `_update_db_with_findings()`**

After the existing `UPDATE addresses SET best_label = ...` block, add:

```python
        # NEW: FunderHeuristic — set is_cex_wallet when the best finding asserts it.
        # Direct UPDATE mirrors the investigator-add path (entity_manager address_add).
        if best.get('is_cex_wallet'):
            db.execute(
                "UPDATE addresses SET is_cex_wallet = TRUE WHERE address = %s",
                (address,)
            )
```

- [ ] **Step 4: Run tests to verify they pass**

```
pytest tests/test_enrichment.py::TestUpdateDbSetsCexWallet -v
# Expected: 2 PASSED
```

---

## Task 8: Add change-log entry to enrichment.py + run full suite

- [ ] **Step 1: Add CHANGE LOG entry at top of enrichment.py**

```python
# CHANGE LOG
# 2026-06-17  NEW: FunderHeuristic — Stage 4 in enrich_address(): checks first
#             inbound tx against KNOWN_CEX_DEPOSIT_FUNDERS when stages 1-3 find
#             nothing and getsourcecode confirmed EOA. Sets is_cex_wallet=TRUE
#             on match. Source 'funder_heuristic' slots between 'etherscan' and
#             'arkham' in _resolve_best_label priority: precise, low false-positive,
#             but not as authoritative as a named Etherscan tag. chainid=1 only
#             (same N-2 limitation as existing _etherscan_lookup). Early-exit
#             guard skips investigator-labeled addresses before any API call.
```

- [ ] **Step 2: Run full test suite**

```
pytest tests/ -v
# Expected: all tests PASS, no regressions
```

- [ ] **Step 3: Run dry-run pipeline**

```
python main.py run --dry-run --hours 24
# Expected: clean run, signals_failed: 0
```

- [ ] **Step 4: Commit**

```bash
git add enrichment.py tests/test_enrichment.py
git commit -m "feat(enrichment): add Stage 4 funder-heuristic CEX deposit detection"
```

---

## Task 9: Write FIXES_FUNDER_HEURISTIC.md

- [ ] **Step 1: Write summary document at project root**

Document must include: implementation summary, priority slot rationale, both test results, skip-already-labeled confirmation, cost-check confirmation.

- [ ] **Step 2: Commit**

```bash
git add FIXES_FUNDER_HEURISTIC.md
git commit -m "docs: add FIXES_FUNDER_HEURISTIC.md implementation summary"
```

---

## Self-Review Checklist

- [x] Spec Part 1 (constant in flow_classifier) → Task 1
- [x] Spec Part 2 (Stage 4 in enrichment) → Tasks 2-8
- [x] Part 2: only fires when no prior findings AND EOA → Task 5 Step 3 condition
- [x] Part 2: txlist sort=asc page=1 offset=1 → Task 4 Step 3
- [x] Part 2: chainid=1 noted as N-2 limitation → Task 4 Step 3 docstring
- [x] Part 2: `is_cex_wallet=TRUE` set on match → Tasks 4 + 7
- [x] Part 2: source priority slot stated and justified → Task 6
- [x] Spec Part 3a (Address 1 skip confirmation) → Task 5 test `test_investigator_labeled_address_skipped`
- [x] Spec Part 3c (cost check — at most 1 Etherscan call) → Task 5 tests confirm Stage 4 gating
- [x] Spec Part 3d (pytest positive + negative cases) → Tasks 4 + 5 tests
- [x] Spec Part 3e (dry-run regression) → Task 8 Step 3
- [x] FIXES_FUNDER_HEURISTIC.md → Task 9
- [x] Part 3b (second address pending) → NOT implemented — waiting for full address from user ✓
- [x] No placeholder text in any step
- [x] All method names consistent across tasks
