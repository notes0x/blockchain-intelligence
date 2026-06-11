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
            lambda a: calls.append("dune") or [])
        monkeypatch.setattr(
            enricher, "_etherscan_lookup",
            lambda a: calls.append("etherscan") or None)
        enricher.enrich_address("0xabc")
        assert calls == ["dune", "etherscan"]

    def test_full_stage_order_dune_etherscan_arkham(self, enricher,
                                                    monkeypatch):
        monkeypatch.setattr(enrichment.config, "etherscan_api_key", "key")
        monkeypatch.setattr(enrichment.config, "arkham_api_key", "key")
        calls = []
        monkeypatch.setattr(
            enricher, "_get_existing_dune_labels",
            lambda a: calls.append("dune") or [])
        monkeypatch.setattr(
            enricher, "_etherscan_lookup",
            lambda a: calls.append("etherscan") or None)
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
                            lambda a: None)
        monkeypatch.setattr(enricher, "_get_existing_dune_labels",
                            lambda a: [])
        enricher.enrich_address("0xabc")
        arkham_spy.assert_not_called()

    def test_etherscan_skipped_when_key_empty(self, enricher, monkeypatch):
        monkeypatch.setattr(enrichment.config, "etherscan_api_key", "")
        monkeypatch.setattr(enrichment.config, "arkham_api_key", "")
        eth_spy = MagicMock(return_value=None)
        monkeypatch.setattr(enricher, "_etherscan_lookup", eth_spy)
        monkeypatch.setattr(enricher, "_get_existing_dune_labels",
                            lambda a: [])
        enricher.enrich_address("0xabc")
        eth_spy.assert_not_called()

    def test_no_findings_returns_empty_dict(self, enricher, monkeypatch):
        monkeypatch.setattr(enrichment.config, "etherscan_api_key", "")
        monkeypatch.setattr(enrichment.config, "arkham_api_key", "")
        monkeypatch.setattr(enricher, "_get_existing_dune_labels",
                            lambda a: [])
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
