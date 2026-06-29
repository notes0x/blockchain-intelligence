"""
tests/test_api_endpoints.py
Tests the Flask dashboard API (dashboard/app.py) with the Flask test
client. The Layer-2 db singleton is monkeypatched per test so no route
ever touches PostgreSQL, and tmux/psutil probes are stubbed out.
"""

import importlib.util
import json
import os
import sys
from datetime import datetime, timezone
from unittest.mock import MagicMock

import psycopg2
import pytest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP_PATH = os.path.join(PROJECT_ROOT, "dashboard", "app.py")

# dashboard/ is not a package — load app.py by file path, once.
_spec = importlib.util.spec_from_file_location("dashboard_app", APP_PATH)
app_module = importlib.util.module_from_spec(_spec)
sys.modules["dashboard_app"] = app_module
_spec.loader.exec_module(app_module)


@pytest.fixture
def client(monkeypatch):
    # Never touch the real tmux session / process table from tests
    monkeypatch.setattr(app_module, "_ensure_monitor_pipe", lambda: None)
    monkeypatch.setattr(app_module, "_monitor_process_info",
                        lambda: (None, None, None))
    monkeypatch.setattr(app_module, "_monitor_window_exists",
                        lambda: False)
    app_module.app.config["TESTING"] = True
    return app_module.app.test_client()


def _patch_l2(monkeypatch, fetch_all=None, fetch_one=None,
              execute_result=1):
    """Stub the Layer-2 db methods used by the signal endpoints."""
    monkeypatch.setattr(app_module.l2_db, "fetch_all",
                        lambda sql, params=None: fetch_all or [])
    monkeypatch.setattr(app_module.l2_db, "fetch_one",
                        lambda sql, params=None: fetch_one)
    ex = MagicMock(return_value=execute_result)
    monkeypatch.setattr(app_module.l2_db, "execute", ex)
    return ex


def _signal_row(**overrides):
    row = {
        "id": 1,
        "pattern_type": "cex_withdrawal_hold",
        "severity": "medium",
        "score": 75,
        "tx_hash": "0xabc",
        "block_time": datetime(2026, 6, 10, 12, 0, tzinfo=timezone.utc),
        "from_address": "0x28c6c06298d514db089934071355eeb8cc69ddf8",
        "to_address": "0x1234567890123456789012345678901234567890",
        "token_symbol": "ETH",
        "amount": 1000.0,
        "amount_usd": 2_500_000.456,
        "from_entity_name": "Binance",
        "to_entity_name": "0x1234",
        "tweet_status": "pending",
        "tweet_draft": None,
        "created_at": datetime(2026, 6, 10, 12, 5, tzinfo=timezone.utc),
        "context_json": json.dumps({"score": 75}),
        "flow_direction": "withdrawal",
        "receiver_label": "0x1234",
        "is_cex_wallet": False,
        "from_entity_name_full": "Binance",
        "from_entity_confidence": 0.95,
    }
    row.update(overrides)
    return row


class TestLayer2Availability:
    def test_l2_imports_succeeded(self):
        """If this fails, every signal endpoint 503s — fix imports first."""
        assert app_module.L2_AVAILABLE is True


class TestSignalsEndpoint:
    def test_returns_200_with_json_array(self, client, monkeypatch):
        # NEW: SignalsPagination — response is now envelope {results, total_count}
        _patch_l2(monkeypatch, fetch_all=[_signal_row()], fetch_one={"total_count": 1})
        resp = client.get("/api/signals")
        assert resp.status_code == 200
        data = resp.get_json()
        assert isinstance(data, dict)
        assert "results" in data
        assert data["results"][0]["id"] == 1

    def test_empty_db_returns_empty_array(self, client, monkeypatch):
        # NEW: SignalsPagination — empty results in envelope
        _patch_l2(monkeypatch, fetch_all=[], fetch_one={"total_count": 0})
        resp = client.get("/api/signals")
        assert resp.status_code == 200
        data = resp.get_json()
        assert data["results"] == []
        assert data["total_count"] == 0

    def test_datetimes_serialized_and_context_parsed(self, client,
                                                     monkeypatch):
        # NEW: SignalsPagination — extract from envelope
        _patch_l2(monkeypatch, fetch_all=[_signal_row()], fetch_one={"total_count": 1})
        row = client.get("/api/signals").get_json()["results"][0]
        assert isinstance(row["block_time"], str)
        assert row["block_time"].startswith("2026-06-10T12:00")
        assert isinstance(row["context_json"], dict)
        assert row["amount_usd"] == 2_500_000.46  # rounded to 2dp

    def test_min_score_filter(self, client, monkeypatch):
        # NEW: SignalsPagination — extract results from envelope
        _patch_l2(monkeypatch, fetch_all=[
            _signal_row(id=1, score=80),
            _signal_row(id=2, score=30),
        ], fetch_one={"total_count": 2})
        data = client.get("/api/signals?min_score=50").get_json()["results"]
        assert [r["id"] for r in data] == [1]

    def test_db_error_returns_json_500(self, client, monkeypatch):
        def boom(sql, params=None):
            raise RuntimeError("connection refused")
        monkeypatch.setattr(app_module.l2_db, "fetch_all", boom)
        resp = client.get("/api/signals")
        assert resp.status_code == 500
        assert resp.is_json
        assert "error" in resp.get_json()


class TestSystemStatusEndpoint:
    def test_returns_200_with_correct_structure(self, client, monkeypatch):
        _patch_l2(monkeypatch, fetch_one={"c": 3})
        resp = client.get("/api/system/status")
        assert resp.status_code == 200
        data = resp.get_json()
        for section in ("monitor", "pipeline", "enrichment", "triage"):
            assert section in data, f"missing section: {section}"
        assert set(data["monitor"]) >= {
            "running", "pid", "started_at", "uptime_seconds",
            "last_alert_count", "job_id", "managed"}
        assert set(data["pipeline"]) >= {
            "running", "job_id", "last_run_at", "last_run_summary"}
        assert set(data["enrichment"]) >= {
            "running", "job_id", "queue_depth"}
        assert set(data["triage"]) >= {
            "running", "job_id", "pending_count"}

    def test_queue_depth_from_db(self, client, monkeypatch):
        _patch_l2(monkeypatch, fetch_one={"c": 7})
        data = client.get("/api/system/status").get_json()
        assert data["enrichment"]["queue_depth"] == 7

    def test_db_down_still_returns_200(self, client, monkeypatch):
        def boom(sql, params=None):
            raise RuntimeError("connection refused")
        monkeypatch.setattr(app_module.l2_db, "fetch_one", boom)
        resp = client.get("/api/system/status")
        assert resp.status_code == 200
        assert resp.get_json()["enrichment"]["queue_depth"] == 0


class TestSignalIgnoreEndpoint:
    def test_ignore_returns_200(self, client, monkeypatch):
        ex = _patch_l2(monkeypatch)
        resp = client.post("/api/signals/123/ignore")
        assert resp.status_code == 200
        data = resp.get_json()
        assert data["signal_id"] == 123
        assert data["status"] == "ignored"
        ex.assert_called_once()

    def test_ignore_db_error_returns_json_500(self, client, monkeypatch):
        _patch_l2(monkeypatch)
        monkeypatch.setattr(
            app_module.l2_db, "execute",
            MagicMock(side_effect=RuntimeError("db down")))
        resp = client.post("/api/signals/123/ignore")
        assert resp.status_code == 500
        assert resp.is_json


class TestWalletSignalsEndpoint:
    ADDR = "0x1234567890123456789012345678901234567890"

    def test_returns_200_with_json_array(self, client, monkeypatch):
        _patch_l2(monkeypatch, fetch_all=[])
        resp = client.get(f"/api/signals/wallet/{self.ADDR}")
        assert resp.status_code == 200
        assert isinstance(resp.get_json(), list)

    def test_rows_serialized(self, client, monkeypatch):
        row = {
            "id": 9, "pattern_type": "cex_deposit", "score": 60,
            "block_time": datetime(2026, 6, 9, tzinfo=timezone.utc),
            "from_address": self.ADDR, "to_address": "0xex",
            "from_entity_name": None, "token_symbol": "ETH",
            "amount_usd": 1_000_000.0, "tweet_status": "pending",
            "tx_hash": "0xd", "created_at":
                datetime(2026, 6, 9, tzinfo=timezone.utc),
            "receiver_label": "0xex", "address_type": "unknown",
        }
        _patch_l2(monkeypatch, fetch_all=[row])
        data = client.get(f"/api/signals/wallet/{self.ADDR}").get_json()
        assert data[0]["id"] == 9
        assert isinstance(data[0]["block_time"], str)

    def test_db_error_returns_json_500(self, client, monkeypatch):
        def boom(sql, params=None):
            raise RuntimeError("db down")
        monkeypatch.setattr(app_module.l2_db, "fetch_all", boom)
        resp = client.get(f"/api/signals/wallet/{self.ADDR}")
        assert resp.status_code == 500
        assert resp.is_json


class TestErrorsAreJsonNotHtml:
    def test_unknown_trace_job_404_json(self, client):
        resp = client.get("/api/trace/result/no-such-job")
        assert resp.status_code == 404
        assert resp.is_json
        assert "error" in resp.get_json()

    def test_investigate_without_address_400_json(self, client):
        resp = client.post("/api/investigate", json={})
        assert resp.status_code == 400
        assert resp.is_json

    def test_trace_without_address_400_json(self, client):
        resp = client.post("/api/trace", json={})
        assert resp.status_code == 400
        assert resp.is_json

    def test_missing_file_404_json(self, client):
        resp = client.get("/api/files/definitely/not/a/file.csv")
        assert resp.status_code in (403, 404)
        assert resp.is_json

    def test_unknown_investigate_stream_404_json(self, client):
        resp = client.get("/api/investigate/stream/no-such-job")
        assert resp.status_code == 404
        assert resp.is_json


class TestStatusEndpoint:
    def test_legacy_status_route(self, client):
        resp = client.get("/api/status")
        assert resp.status_code == 200
        data = resp.get_json()
        for key in ("monitor_running", "active_jobs",
                    "alerts_exists", "triage_exists"):
            assert key in data


class TestLabelEndpoint:
    """POST /api/addresses/label — NEW: ManualLabelling."""

    VALID = {
        "address": "0xfeaeb8ddf11adf7c5209ae09cd42dff290cd8911",
        "label": "Test Whale",
        "category": "whale",
        "source": "lookonchain",
        "confidence": 0.75,
    }

    def _setup(self, monkeypatch, fetch_one=None):
        """Stub the L2 db and pin the source_url-column probe to True so the
        single stubbed fetch_one only feeds the existing-row lookup."""
        ex = _patch_l2(monkeypatch, fetch_one=fetch_one)
        monkeypatch.setattr(app_module, "_address_labels_has_source_url",
                            lambda: True)
        return ex

    def test_valid_save_returns_200(self, client, monkeypatch):
        self._setup(monkeypatch)
        resp = client.post("/api/addresses/label", json=self.VALID)
        assert resp.status_code == 200
        assert resp.get_json()["status"] == "saved"

    def test_address_lowercased(self, client, monkeypatch):
        self._setup(monkeypatch)
        payload = {**self.VALID,
                   "address": "0xABCDEF1234567890ABCDEF1234567890ABCDEF12"}
        resp = client.post("/api/addresses/label", json=payload)
        assert resp.status_code == 200
        addr = resp.get_json()["address"]
        assert addr == addr.lower()
        assert addr == "0xabcdef1234567890abcdef1234567890abcdef12"

    def test_short_address_returns_400(self, client, monkeypatch):
        self._setup(monkeypatch)
        payload = {**self.VALID, "address": "0x1234"}
        resp = client.post("/api/addresses/label", json=payload)
        assert resp.status_code == 400
        assert "error" in resp.get_json()

    def test_missing_0x_prefix_returns_400(self, client, monkeypatch):
        self._setup(monkeypatch)
        payload = {**self.VALID,
                   "address": "abcdef1234567890abcdef1234567890abcdef12"}
        resp = client.post("/api/addresses/label", json=payload)
        assert resp.status_code == 400

    def test_invalid_category_returns_400(self, client, monkeypatch):
        # Free-text ("other") categories are accepted if they are safe lowercase
        # slugs, so an invalid category is now one that violates the slug rule
        # (spaces / uppercase / leading digit / >50 chars).
        self._setup(monkeypatch)
        payload = {**self.VALID, "category": "Not A Category!"}
        resp = client.post("/api/addresses/label", json=payload)
        assert resp.status_code == 400

    def test_custom_freetext_category_accepted(self, client, monkeypatch):
        # A lowercase slug not in LABEL_CATEGORIES is accepted via the "other" path.
        self._setup(monkeypatch)
        payload = {**self.VALID, "category": "custom_entity_type"}
        resp = client.post("/api/addresses/label", json=payload)
        assert resp.status_code == 200

    def test_invalid_source_returns_400(self, client, monkeypatch):
        self._setup(monkeypatch)
        payload = {**self.VALID, "source": "twitter"}
        resp = client.post("/api/addresses/label", json=payload)
        assert resp.status_code == 400

    def test_empty_label_returns_400(self, client, monkeypatch):
        self._setup(monkeypatch)
        payload = {**self.VALID, "label": ""}
        resp = client.post("/api/addresses/label", json=payload)
        assert resp.status_code == 400

    def test_confidence_out_of_range_returns_400(self, client, monkeypatch):
        self._setup(monkeypatch)
        payload = {**self.VALID, "confidence": 1.5}
        resp = client.post("/api/addresses/label", json=payload)
        assert resp.status_code == 400

    def test_default_confidence_is_0_75(self, client, monkeypatch):
        ex = self._setup(monkeypatch)
        payload = {k: v for k, v in self.VALID.items() if k != "confidence"}
        resp = client.post("/api/addresses/label", json=payload)
        assert resp.status_code == 200
        # First execute call = Write 1 (addresses); params dict is positional arg[1]
        first_params = ex.call_args_list[0].args[1]
        assert first_params["confidence"] == 0.75

    def test_db_error_returns_500(self, client, monkeypatch):
        self._setup(monkeypatch)
        monkeypatch.setattr(
            app_module.l2_db, "execute",
            MagicMock(side_effect=psycopg2.Error("db down")))
        resp = client.post("/api/addresses/label", json=self.VALID)
        assert resp.status_code == 500
        assert "error" in resp.get_json()
