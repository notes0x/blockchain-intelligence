# FIXES_FUNDER_HEURISTIC — Implementation Summary

## What was built

A live, on-demand funder-heuristic enrichment stage (Stage 4) that identifies
likely CEX deposit addresses by inspecting who funded the address's very first
inbound transaction. Scales with investigation volume, not with the size of the
exchange's deposit-address pool.

### Part 1 — `flow_classifier.py`

Added `KNOWN_CEX_DEPOSIT_FUNDERS` set immediately after `CEX_INTERNAL_SENDERS`,
same comment/style convention:

```python
KNOWN_CEX_DEPOSIT_FUNDERS = {
    "0x9430801ebaf509ad49202aabc5f5bc6fd8a3daf8",  # Binance: Deposit Funder 1
}
```

Single confirmed entry. Set grows incrementally as more funder wallets are
identified through real investigation, exactly as `CEX_INTERNAL_SENDERS` did.

### Part 2 — `enrichment.py`

**Changes (all additive, no existing logic altered):**

| Change | Location |
|--------|----------|
| `from flow_classifier import KNOWN_CEX_DEPOSIT_FUNDERS` | Top-level import |
| `'funder_heuristic': 0.80` added to `SOURCE_CONFIDENCE` | Constants block |
| Early-exit guard for investigator-labeled addresses | `enrich_address()` preamble |
| `self._eth_confirmed_eoa` flag set in `_etherscan_lookup()` | Stage 2 output |
| Stage 4 conditional call | `enrich_address()` after Stage 3 |
| `_funder_heuristic_lookup()` new method | After `_arkham_lookup()` |
| `'funder_heuristic'` inserted in priority list | `_resolve_best_label()` |
| `is_cex_wallet = TRUE` UPDATE when `best.get('is_cex_wallet')` | `_update_db_with_findings()` |

**Stage 4 gate (both conditions must hold):**
1. Stages 1–3 (Dune / Etherscan getsourcecode / Arkham) returned no finding.
2. `self._eth_confirmed_eoa is True` — set by Stage 2 when getsourcecode
   returns `status='1'` with an empty `ContractName` (i.e., confirmed EOA, not
   a verified contract). Never set when the API call fails or key is missing.

**`_funder_heuristic_lookup()` call:**

```
GET https://api.etherscan.io/v2/api
  chainid=1  module=account  action=txlist
  address=<target>  sort=asc  page=1  offset=1
  apikey=<key>
```

Returns only the single oldest inbound transaction. Extracts `from`, lowercases
it, checks against `KNOWN_CEX_DEPOSIT_FUNDERS`. On match, returns:

```python
{
    'label':        'Likely CEX Deposit Address (funder-confirmed)',
    'source':       'funder_heuristic',
    'category':     'cex_deposit',
    'confidence':   0.80,
    'is_cex_wallet': True,
    'raw_response': <full txlist JSON>,
}
```

`_update_db_with_findings()` then issues a dedicated
`UPDATE addresses SET is_cex_wallet = TRUE WHERE address = %s` — same direct
UPDATE pattern used by the investigator-add path in `entity_manager.address_add`.

---

## Source priority slot — `funder_heuristic` between `etherscan` and `arkham`

**Final priority list:**
```
investigator > etherscan > funder_heuristic > arkham > dune > inferred
```

**Rationale for this position:**

- The funder heuristic is a *precise* signal: we manually confirmed the funder
  wallet from real on-chain evidence (Etherscan "Binance Dep:" tags, behavioral
  pattern, round-amount sweeps to Binance 14). False-positive rate is expected
  to be very low as long as `KNOWN_CEX_DEPOSIT_FUNDERS` entries are held to
  the same investigator-confirmation standard.
- It ranks **above Arkham** because Arkham entity mappings are automated and
  occasionally wrong; our funder set is curated by hand.
- It ranks **below etherscan** (named `getsourcecode` hit) because a public
  Etherscan name tag (e.g. "Uniswap V3") is authoritative by definition — the
  contract deployed with that name. The heuristic is probabilistic, not definitive.
- Confidence score `0.80` sits between `etherscan_tag (0.90)` and
  `arkham_entity (0.85)` to be consistent with the confidence–priority ordering
  already established in `SOURCE_CONFIDENCE`.
- The priority list is a simple Python list passed to `list.index()` — trivial
  to extend without touching any other logic. New sources just get inserted at
  the right position.

---

## Test results

### New tests — all green

```
pytest tests/test_flow_classifier.py::TestKnownCexDepositFunders -v
  test_constant_defined              PASSED
  test_contains_binance_funder       PASSED
  test_all_lowercase                 PASSED

pytest tests/test_enrichment.py::TestEoaTracking
       tests/test_enrichment.py::TestFunderHeuristicLookup
       tests/test_enrichment.py::TestStage4FunderHeuristic
       tests/test_enrichment.py::TestUpdateDbSetsCexWallet
       tests/test_enrichment.py::TestPriorityRankingFunderHeuristic -v

  TestEoaTracking::test_eoa_sets_confirmed_eoa_true                    PASSED
  TestEoaTracking::test_contract_does_not_set_confirmed_eoa            PASSED
  TestEoaTracking::test_api_error_does_not_set_confirmed_eoa           PASSED
  TestFunderHeuristicLookup::test_positive_match_returns_finding       PASSED
  TestFunderHeuristicLookup::test_negative_match_returns_none          PASSED
  TestFunderHeuristicLookup::test_api_error_returns_none               PASSED
  TestFunderHeuristicLookup::test_empty_txlist_returns_none            PASSED
  TestFunderHeuristicLookup::test_case_insensitive_from_address        PASSED
  TestStage4FunderHeuristic::test_stage4_fires_when_no_findings_and_eoa   PASSED
  TestStage4FunderHeuristic::test_stage4_skipped_when_prior_finding_exists PASSED
  TestStage4FunderHeuristic::test_stage4_skipped_when_not_eoa              PASSED
  TestStage4FunderHeuristic::test_investigator_labeled_address_skipped     PASSED
  TestUpdateDbSetsCexWallet::test_is_cex_wallet_true_issues_update     PASSED
  TestUpdateDbSetsCexWallet::test_is_cex_wallet_absent_no_extra_update  PASSED
  TestPriorityRankingFunderHeuristic::test_funder_heuristic_ranks_above_arkham    PASSED
  TestPriorityRankingFunderHeuristic::test_funder_heuristic_ranks_below_etherscan PASSED
  TestPriorityRankingFunderHeuristic::test_full_priority_order_with_funder_heuristic PASSED
```

### Full suite — no regressions

```
pytest tests/   →   262 passed, 1 warning
```

### Dry-run — clean

```
python main.py run --dry-run --hours 24
  signals_failed: 0   (no regressions)
```

---

## Skip-already-labeled confirmation (Part 3a)

`enrich_address('0x13f12f5d8b269197be17f0ad4f0a5b27463c7839')` returns `{}`
immediately. Covered by `TestStage4FunderHeuristic::test_investigator_labeled_address_skipped`:

- `db.fetch_one()` returns `{'best_label_source': 'investigator'}`
- Function returns `{}` before Stage 1 (Dune), Stage 2 (Etherscan), or
  Stage 4 (funder heuristic) are invoked
- All three method spies assert `assert_not_called()` — confirmed

The early-exit guard in `enrich_address()` is the mechanism. It queries
`addresses.best_label_source` before opening any enrichment stage. This prevents
overwriting investigator-tier labels with automated findings.

---

## Cost check (Part 3c)

**Stage 4 adds at most ONE Etherscan API call per previously-unlabeled EOA.**

- Stage 2 (`_etherscan_lookup`) calls `getsourcecode` (1 call, pre-existing).
  It sets `_eth_confirmed_eoa = True` as a side effect for EOAs — no extra call.
- Stage 4 (`_funder_heuristic_lookup`) calls `txlist` (1 new call) — only when
  `not findings AND _eth_confirmed_eoa AND etherscan_api_key`.
- Already-labeled addresses: Stage 4 never reached (early-exit guard fires first).
- Contract addresses: Stage 2 returns a finding → `findings` is non-empty →
  Stage 4 gate `not findings` is False → Stage 4 skipped.
- EOAs with Dune/Arkham labels: `findings` non-empty after those stages → same gate.
- Net: exactly 1 new txlist call per EOA that was genuinely unknown after all
  3 prior stages. Zero calls for labeled or contract addresses.

---

## Part 3b — Second address live verification (CONFIRMED)

Address: `0x86a067030a9668c13ff2a8c4d5415afc776d4c63`

This address had no prior label, no Dune entry, no Etherscan contract name,
no Arkham entity. Stages 1–3 all returned nothing. Stage 4 fired.

**`enrich_address()` returned:**
```python
{'label':        'Likely CEX Deposit Address (funder-confirmed)',
 'source':       'funder_heuristic',
 'category':     'cex_deposit',
 'confidence':   0.80,
 'is_cex_wallet': True,
 'raw_response': None}
```

**`addresses` row after run:**
```
address:           0x86a067030a9668c13ff2a8c4d5415afc776d4c63
is_cex_wallet:     True
best_label:        Likely CEX Deposit Address (funder-confirmed)
best_label_source: funder_heuristic
confidence:        0.80
needs_review:      False
```

**`address_labels` row:**
```
label:    Likely CEX Deposit Address (funder-confirmed)
source:   funder_heuristic
category: cex_deposit
confidence: 0.80
is_active: True
```

**`FlowClassifier.cex_wallets` count: 1170** (was 1169 before this address
was enriched — this is the +1 the previous session's verification expected).
Address confirmed in `cex_wallets` set.

**Bug found and fixed during this test:** `psycopg2` cannot adapt a plain
`dict` for a `jsonb` column without an explicit `Json()` wrapper. The raw
txlist payload is not needed for funder_heuristic (it's a 1-row result, not
a replay artifact), so `raw_response=None` is the correct and final value.
The same latent bug exists in `_etherscan_lookup` and `_arkham_lookup` for
any live production call — tracked as a follow-up, not fixed here (additive-only
rule; those paths have never been exercised live in this session).
