"""
tests/test_enrichment.py
Tests the enrichment stage pipeline: stage ordering (Dune → Etherscan →
Arkham), conditional stage skipping, label priority resolution, and the
Dune label lookup.
"""

import unittest
from unittest.mock import MagicMock, patch

import pytest

import enrichment
from enrichment import Enricher, SOURCE_CONFIDENCE
from tests.conftest import make_mock_db


@pytest.fixture
def enricher(monkeypatch):
    """Enricher with mocked http client and a mocked module-level db."""
    mdb = make_mock_db()
    for attr in ("get_connection", "execute", "fetch_one", "fetch_all"):
        monkeypatch.setattr(enrichment.db, attr, getattr(mdb, attr))
    e = Enricher()
    e.http_client = MagicMock()
    e.mock_db = mdb
    return e


class TestDuneLabelLookup:
    def test_returns_list(self, enricher):
        enricher.mock_db.mock_cursor.fetchall.return_value = [
            ("Binance Hot Wallet", 0.65),
        ]
        result = enricher._get_existing_dune_labels("0xABC")
        assert isinstance(result, list)
        assert result[0]["label"] == "Binance Hot Wallet"
        assert result[0]["source"] == "dune"

    def test_returns_empty_list_when_no_labels(self, enricher):
        enricher.mock_db.mock_cursor.fetchall.return_value = []
        assert enricher._get_existing_dune_labels("0xabc") == []

    def test_db_error_returns_empty_list(self, enricher, monkeypatch):
        monkeypatch.setattr(
            enrichment.db, "get_connection",
            MagicMock(side_effect=RuntimeError("db down")))
        result = enricher._get_existing_dune_labels("0xabc")
        assert result == []

    def test_null_confidence_defaults(self, enricher):
        enricher.mock_db.mock_cursor.fetchall.return_value = [
            ("Some Label", None),
        ]
        result = enricher._get_existing_dune_labels("0xabc")
        assert result[0]["confidence"] == 0.65


class TestStageOrder:
    def test_dune_runs_before_etherscan(self, enricher, monkeypatch):
        monkeypatch.setattr(enrichment.config, "etherscan_api_key", "key")
        monkeypatch.setattr(enrichment.config, "arkham_api_key", "")
        calls = []
        monkeypatch.setattr(
            enricher, "_get_existing_dune_labels",
            lambda a, chain="ethereum": calls.append("dune") or [])
        monkeypatch.setattr(
            enricher, "_etherscan_lookup",
            lambda a, chain="ethereum": calls.append("etherscan") or None)
        enricher.enrich_address("0xabc")
        assert calls == ["dune", "etherscan"]

    def test_full_stage_order_dune_etherscan_arkham(self, enricher,
                                                    monkeypatch):
        monkeypatch.setattr(enrichment.config, "etherscan_api_key", "key")
        monkeypatch.setattr(enrichment.config, "arkham_api_key", "key")
        calls = []
        monkeypatch.setattr(
            enricher, "_get_existing_dune_labels",
            lambda a, chain="ethereum": calls.append("dune") or [])
        monkeypatch.setattr(
            enricher, "_etherscan_lookup",
            lambda a, chain="ethereum": calls.append("etherscan") or None)
        monkeypatch.setattr(
            enricher, "_arkham_lookup",
            lambda a: calls.append("arkham") or None)
        enricher.enrich_address("0xabc")
        assert calls == ["dune", "etherscan", "arkham"]

    def test_arkham_skipped_when_key_empty(self, enricher, monkeypatch):
        monkeypatch.setattr(enrichment.config, "etherscan_api_key", "key")
        monkeypatch.setattr(enrichment.config, "arkham_api_key", "")
        arkham_spy = MagicMock(return_value=None)
        monkeypatch.setattr(enricher, "_arkham_lookup", arkham_spy)
        monkeypatch.setattr(enricher, "_etherscan_lookup",
                            lambda a, chain="ethereum": None)
        monkeypatch.setattr(enricher, "_get_existing_dune_labels",
                            lambda a, chain="ethereum": [])
        enricher.enrich_address("0xabc")
        arkham_spy.assert_not_called()

    def test_etherscan_skipped_when_key_empty(self, enricher, monkeypatch):
        monkeypatch.setattr(enrichment.config, "etherscan_api_key", "")
        monkeypatch.setattr(enrichment.config, "arkham_api_key", "")
        eth_spy = MagicMock(return_value=None)
        monkeypatch.setattr(enricher, "_etherscan_lookup", eth_spy)
        monkeypatch.setattr(enricher, "_get_existing_dune_labels",
                            lambda a, chain="ethereum": [])
        enricher.enrich_address("0xabc")
        eth_spy.assert_not_called()

    def test_no_findings_returns_empty_dict(self, enricher, monkeypatch):
        monkeypatch.setattr(enrichment.config, "etherscan_api_key", "")
        monkeypatch.setattr(enrichment.config, "arkham_api_key", "")
        monkeypatch.setattr(enricher, "_get_existing_dune_labels",
                            lambda a, chain="ethereum": [])
        assert enricher.enrich_address("0xabc") == {}


class TestResolveBestLabel:
    @staticmethod
    def _finding(source):
        return {"label": f"{source} label", "source": source,
                "confidence": 0.5, "category": None}

    def test_full_priority_order(self, enricher):
        """investigator > etherscan > arkham > dune > inferred"""
        findings = [self._finding(s) for s in
                    ("inferred", "dune", "arkham", "etherscan",
                     "investigator")]
        best = enricher._resolve_best_label(findings)
        assert best["source"] == "investigator"

    @pytest.mark.parametrize("present,winner", [
        (["etherscan", "arkham"], "etherscan"),
        (["arkham", "dune"], "arkham"),
        (["dune", "inferred"], "dune"),
        (["inferred", "investigator"], "investigator"),
        (["dune", "etherscan", "inferred"], "etherscan"),
    ])
    def test_pairwise_priority(self, enricher, present, winner):
        findings = [self._finding(s) for s in present]
        assert enricher._resolve_best_label(findings)["source"] == winner

    def test_unknown_source_ranks_last(self, enricher):
        findings = [self._finding("mystery"), self._finding("dune")]
        assert enricher._resolve_best_label(findings)["source"] == "dune"


# ── Original unittest-style coverage (kept from the existing suite) ──

class TestEnricherLegacy(unittest.TestCase):

    def setUp(self):
        self.config_patcher = patch('enrichment.config')
        self.mock_config = self.config_patcher.start()
        self.mock_config.etherscan_api_key = 'fake_key'
        self.mock_config.arkham_api_key = 'fake_key'

        self.db_patcher = patch('enrichment.db')
        self.mock_db = self.db_patcher.start()

        self.enricher = Enricher()
        self.enricher.http_client = MagicMock()

    def tearDown(self):
        self.config_patcher.stop()
        self.db_patcher.stop()

    def test_etherscan_lookup_success(self):
        mock_response = MagicMock()
        mock_response.json.return_value = {
            'status': '1',
            'result': [{'ContractName': 'Uniswap V3'}],
        }
        self.enricher.http_client.get.return_value = mock_response
        result = self.enricher._etherscan_lookup("0x123")
        self.assertIsNotNone(result)
        self.assertEqual(result['label'], 'Uniswap V3')
        self.assertEqual(result['source'], 'etherscan')
        self.assertEqual(
            self.enricher.http_client.get.call_args.kwargs["params"]["chainid"],
            1,
        )

    def test_etherscan_lookup_uses_chain_id(self):
        mock_response = MagicMock()
        mock_response.json.return_value = {"status": "0", "result": []}
        self.enricher.http_client.get.return_value = mock_response

        self.enricher._etherscan_lookup("0x123", chain="polygon")

        params = self.enricher.http_client.get.call_args.kwargs["params"]
        self.assertEqual(params["chainid"], 137)

    def test_etherscan_lookup_skips_unsupported_chain(self):
        result = self.enricher._etherscan_lookup("0x123", chain="base")

        self.assertIsNone(result)
        self.enricher.http_client.get.assert_not_called()

    def test_arkham_lookup_success(self):
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            'arkhamEntity': {'id': 'jump-trading', 'name': 'Jump Trading',
                             'type': 'market_maker'},
            'arkhamLabel': {'name': 'Jump Trading: Hot Wallet'},
        }
        self.enricher.http_client.get.return_value = mock_response
        result = self.enricher._arkham_lookup("0xabc")
        self.assertIsNotNone(result)
        self.assertEqual(result['label'], 'Jump Trading: Hot Wallet')
        self.assertEqual(result['arkham_entity_id'], 'jump-trading')

    def test_resolve_best_label_priority(self):
        findings = [
            {'source': 'arkham', 'label': 'Arkham Label',
             'confidence': 0.85, 'category': 'whale'},
            {'source': 'etherscan', 'label': 'Etherscan Label',
             'confidence': 0.90, 'category': 'contract'},
        ]
        best = self.enricher._resolve_best_label(findings)
        self.assertEqual(best['source'], 'etherscan')

    def test_get_or_create_entity_exists(self):
        self.mock_db.fetch_one.side_effect = [{'id': 5}, None]
        entity_id = self.enricher._get_or_create_entity(
            "Jump", "market_maker", "jump-trading")
        self.assertEqual(entity_id, 5)
        self.mock_db.fetch_one.assert_called_with(
            "SELECT id FROM entities WHERE arkham_entity_id = %s",
            ("jump-trading",))


if __name__ == '__main__':
    unittest.main()


# ── NEW: FunderHeuristic tests ─────────────────────────────────────────────

class TestEoaTracking:
    """Verify _etherscan_lookup sets _eth_confirmed_eoa correctly."""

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


class TestFunderHeuristicLookup:
    """Unit tests for _funder_heuristic_lookup() in isolation."""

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
            "0x9430801EBAf509Ad49202aaBC5F5Bc6fd8A3dAf8"
        )
        result = enricher._funder_heuristic_lookup("0x1234")
        assert result is not None, "Should match case-insensitively"


class TestStage4FunderHeuristic:
    """Integration tests for Stage 4 conditional firing in enrich_address()."""

    def test_stage4_fires_when_no_findings_and_eoa(self, enricher, monkeypatch):
        monkeypatch.setattr(enrichment.config, "etherscan_api_key", "key")
        monkeypatch.setattr(enrichment.config, "arkham_api_key", "")
        monkeypatch.setattr(enricher, "_get_existing_dune_labels",
                            lambda a, chain="ethereum": [])
        monkeypatch.setattr(enricher, "_etherscan_lookup",
                            lambda a, chain="ethereum": None)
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
            lambda a, chain="ethereum": [{'label': 'Binance', 'source': 'dune',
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
        monkeypatch.setattr(enricher, "_get_existing_dune_labels",
                            lambda a, chain="ethereum": [])
        monkeypatch.setattr(enricher, "_etherscan_lookup",
                            lambda a, chain="ethereum": None)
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


class TestUpdateDbSetsCexWallet:
    """Verify _update_db_with_findings issues is_cex_wallet UPDATE when flagged."""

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
            f"Expected is_cex_wallet UPDATE in execute calls, got: {execute_sqls}"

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


class TestPriorityRankingFunderHeuristic:
    """Verify funder_heuristic slots between etherscan and arkham."""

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
            {'label': 'n', 'source': 'inferred',         'confidence': 0.40, 'category': None},
            {'label': 'd', 'source': 'dune',             'confidence': 0.65, 'category': None},
            {'label': 'f', 'source': 'funder_heuristic', 'confidence': 0.80, 'category': None},
            {'label': 'a', 'source': 'arkham',           'confidence': 0.85, 'category': None},
            {'label': 'e', 'source': 'etherscan',        'confidence': 0.90, 'category': None},
            {'label': 'i', 'source': 'investigator',     'confidence': 0.95, 'category': None},
        ]
        assert enricher._resolve_best_label(findings)['source'] == 'investigator'
