"""
tests/test_api_endpoints.py
Tests the Flask dashboard API (dashboard/app.py) with the Flask test
client. The Layer-2 db singleton is monkeypatched per test so no route
ever touches PostgreSQL, and tmux/psutil probes are stubbed out.
"""

import csv
import importlib.util
import json
import os
import sys
from contextlib import contextmanager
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


def _patch_l2_insert(
    monkeypatch, fetch_one=None, fetch_all=None, new_id=101,
    fetchone_side_effect=None,
):
    """Stub l2_db for endpoints that INSERT ... RETURNING id via
    get_connection()/cursor()/commit() (POST /api/cases,
    POST /api/cases/<id>/artifacts) and ALSO call fetch_one/fetch_all
    directly (existence checks, the re-fetch of the row just inserted).
    Mirrors conftest.py's make_mock_db shape for get_connection."""
    monkeypatch.setattr(app_module.l2_db, "fetch_all",
                        lambda sql, params=None: fetch_all or [])
    monkeypatch.setattr(app_module.l2_db, "fetch_one",
                        lambda sql, params=None: fetch_one)

    cur = MagicMock()
    cur.__enter__ = MagicMock(return_value=cur)
    cur.__exit__ = MagicMock(return_value=False)
    if fetchone_side_effect is not None:
        cur.fetchone.side_effect = fetchone_side_effect
    else:
        cur.fetchone.return_value = (new_id,)

    conn = MagicMock()
    conn.cursor.return_value = cur
    conn.commit = MagicMock()

    @contextmanager
    def fake_get_connection():
        yield conn

    monkeypatch.setattr(app_module.l2_db, "get_connection", fake_get_connection)
    return cur, conn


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

    def test_latest_analyst_feedback_is_returned(self, client, monkeypatch):
        fetch_all = MagicMock(return_value=[_signal_row(analyst_feedback="noisy")])
        monkeypatch.setattr(app_module.l2_db, "fetch_all", fetch_all)
        monkeypatch.setattr(
            app_module.l2_db,
            "fetch_one",
            MagicMock(return_value={"total_count": 1}),
        )
        response = client.get("/api/signals")
        assert response.status_code == 200
        assert response.get_json()["results"][0]["analyst_feedback"] == "noisy"
        assert "LEFT JOIN LATERAL" in fetch_all.call_args.args[0]
        assert "FROM signal_reviews" in fetch_all.call_args.args[0]

    def test_existing_draft_reports_numeric_grounding_result(self, client, monkeypatch):
        context = {
            "token_symbol": "ETH",
            "formatted_amount": "15,000 $ETH",
            "formatted_usd": "$28.5M",
        }
        _patch_l2(
            monkeypatch,
            fetch_all=[_signal_row(
                tweet_status="drafted",
                tweet_draft="Jump moved 15,000 $ETH ($29M).",
                context_json=json.dumps(context),
            )],
            fetch_one={"total_count": 1},
        )

        response = client.get("/api/signals")

        assert response.status_code == 200
        validation = response.get_json()["results"][0]["draft_validation"]
        assert validation["status"] == "failed"
        assert "$29M" in validation["reason"]
        assert "semantic claims require analyst review" in validation["scope"]

    def test_existing_draft_without_context_is_unverified(self, client, monkeypatch):
        _patch_l2(
            monkeypatch,
            fetch_all=[_signal_row(
                tweet_status="drafted",
                tweet_draft="An unsupported narrative.",
                context_json=None,
            )],
            fetch_one={"total_count": 1},
        )

        response = client.get("/api/signals")

        assert response.status_code == 200
        validation = response.get_json()["results"][0]["draft_validation"]
        assert validation["status"] == "unverified"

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

    def test_l2_unavailable_returns_200_empty_envelope_not_503(self, client, monkeypatch):
        # L2 down is an expected, common condition (dev machine with no
        # Postgres, DB restart mid-session, etc.), not a client error. This
        # endpoint is polled automatically on every page load (header
        # PENDING SIGNALS widget) — a 503 here made the browser log a
        # console error on every DB-down session, since Chrome logs
        # "Failed to load resource" for any fetch() to a non-2xx status
        # regardless of how the caller handles the response.
        monkeypatch.setattr(app_module, "L2_AVAILABLE", False)
        fetch_all = MagicMock(return_value=[_signal_row()])
        monkeypatch.setattr(app_module.l2_db, "fetch_all", fetch_all)
        resp = client.get("/api/signals?status=pending&min_score=65")
        assert resp.status_code == 200
        assert resp.get_json() == {"results": [], "total_count": 0, "limit": 200, "offset": 0}
        fetch_all.assert_not_called()

    def test_l2_unavailable_preserves_requested_limit_and_offset(self, client, monkeypatch):
        monkeypatch.setattr(app_module, "L2_AVAILABLE", False)
        resp = client.get("/api/signals?limit=10&offset=20")
        assert resp.status_code == 200
        data = resp.get_json()
        assert data["limit"] == 10
        assert data["offset"] == 20


class TestSignalDraftGenerationValidation:
    def test_invalid_generated_draft_returns_422_without_saving(self, client, monkeypatch):
        signal = _signal_row(
            tweet_status="pending",
            tweet_draft=None,
            context_json={
                "token_symbol": "ETH",
                "formatted_amount": "15 $ETH",
                "formatted_usd": "$100",
            },
        )
        fetch_one = MagicMock(return_value=signal)
        execute = MagicMock()
        monkeypatch.setattr(app_module.l2_db, "fetch_one", fetch_one)
        monkeypatch.setattr(app_module.l2_db, "execute", execute)

        class InvalidGenerator:
            prompts = {"cex_withdrawal_hold": "loaded"}

            def generate(self, _signal_event):
                raise app_module.DraftValidationError("Unsupported numeric claim(s): 999")

        monkeypatch.setattr(app_module, "TweetGenerator", InvalidGenerator)

        response = client.post("/api/signals/123/generate", json={})

        assert response.status_code == 422
        assert "999" in response.get_json()["error"]
        execute.assert_not_called()

    def test_valid_cached_draft_is_reused_with_validation_status(self, client, monkeypatch):
        signal = _signal_row(
            tweet_status="drafted",
            tweet_draft="Jump moved 15 $ETH ($100).",
            context_json={
                "token_symbol": "ETH",
                "formatted_amount": "15 $ETH",
                "formatted_usd": "$100",
            },
        )
        fetch_one = MagicMock(return_value=signal)
        execute = MagicMock()
        monkeypatch.setattr(app_module.l2_db, "fetch_one", fetch_one)
        monkeypatch.setattr(app_module.l2_db, "execute", execute)

        response = client.post("/api/signals/123/generate", json={})

        assert response.status_code == 200
        assert response.get_json()["draft_validation"]["status"] == "passed"
        fetch_one.assert_called_once()
        execute.assert_not_called()

    def test_invalid_cached_draft_is_regenerated_instead_of_reused(
        self, client, monkeypatch
    ):
        signal = _signal_row(
            tweet_status="drafted",
            tweet_draft="Jump moved 999 $ETH.",
            context_json={
                "token_symbol": "ETH",
                "formatted_amount": "15 $ETH",
                "formatted_usd": "$100",
            },
        )
        monkeypatch.setattr(
            app_module.l2_db, "fetch_one",
            MagicMock(side_effect=[signal, {"tweet_draft": "Jump moved 15 $ETH."}]),
        )
        execute = MagicMock()
        monkeypatch.setattr(app_module.l2_db, "execute", execute)
        validate_draft = app_module.TweetGenerator._validate_draft

        class RegeneratingGenerator:
            prompts = {"cex_withdrawal_hold": "loaded"}
            _validate_draft = staticmethod(validate_draft)

            def generate(self, _signal_event):
                return "Jump moved 15 $ETH."

        monkeypatch.setattr(app_module, "TweetGenerator", RegeneratingGenerator)

        response = client.post("/api/signals/123/generate", json={})

        assert response.status_code == 200
        assert response.get_json()["tweet_draft"] == "Jump moved 15 $ETH."
        assert response.get_json()["draft_validation"]["status"] == "passed"
        assert execute.call_count == 1
        assert execute.call_args.args[1][2] == "draft_generated"


class TestSignalDraftWorkflow:
    def _reviewed_draft_payload(self):
        draft = "Binance sent 1,000 $ETH."
        return {
            "tweet_draft": draft,
            "claim_evidence": [{
                "text": draft,
                "evidence_ids": ["E-FROM-LABEL", "E-AMOUNT"],
            }],
            "analyst_reviewed": True,
        }

    def test_structured_report_returns_evidence_and_workflow_history(self, client, monkeypatch):
        signal = _signal_row(context_json={"score_factors": ["large transfer"]})
        monkeypatch.setattr(app_module.l2_db, "fetch_one", lambda sql, params=None: signal)
        monkeypatch.setattr(app_module.l2_db, "fetch_all", lambda sql, params=None: [])

        response = client.get("/api/signals/1/report")

        assert response.status_code == 200
        payload = response.get_json()
        assert payload["report"]["chain"] == "ethereum"
        assert payload["report"]["evidence"][0]["id"] == "E-TX"
        assert payload["workflow_events"] == []

    def test_report_marks_review_stale_when_signal_evidence_changed(self, client, monkeypatch):
        signal = _signal_row(
            tweet_status="drafted",
            tweet_draft="Binance sent 1,000 $ETH.",
            context_json={"token_symbol": "ETH", "amount": 1000},
        )
        event = {
            "id": 9,
            "event_type": "draft_saved",
            "draft_snapshot": signal["tweet_draft"],
            "evidence_json": [],
            "details_json": {
                "validation_status": "passed",
                "evidence_sha256": "outdated",
                "claim_validation": {"reason": "previously reviewed"},
            },
            "created_at": datetime(2026, 10, 16, 12, 0, tzinfo=timezone.utc),
        }
        monkeypatch.setattr(app_module.l2_db, "fetch_one", lambda sql, params=None: signal)
        monkeypatch.setattr(app_module.l2_db, "fetch_all", lambda sql, params=None: [event])

        response = client.get("/api/signals/1/report")

        assert response.status_code == 200
        payload = response.get_json()
        assert payload["draft_review"]["evidence_stale"] is True
        assert payload["draft_validation"]["status"] == "unverified"
        assert "changed after the draft was reviewed" in payload["draft_validation"]["reason"]

    def test_save_draft_records_citations_without_marking_it_approved(self, client, monkeypatch):
        signal = _signal_row(
            context_json={"token_symbol": "ETH", "amount": 1000, "amount_usd": 2_500_000}
        )
        monkeypatch.setattr(app_module.l2_db, "fetch_one", lambda sql, params=None: signal)
        execute = MagicMock()
        monkeypatch.setattr(app_module.l2_db, "execute", execute)

        response = client.put("/api/signals/1/draft", json=self._reviewed_draft_payload())

        assert response.status_code == 200
        payload = response.get_json()
        assert payload["status"] == "drafted"
        assert payload["draft_validation"]["status"] == "passed"
        assert payload["claim_validation"]["claims"][0]["evidence_ids"] == [
            "E-AMOUNT", "E-FROM-LABEL",
        ]
        assert "tweet_status = 'drafted'" in execute.call_args_list[0].args[0]
        assert "INSERT INTO signal_workflow_events" in execute.call_args_list[0].args[0]
        assert execute.call_args_list[0].args[1][2] == "draft_saved"

    def test_save_fails_closed_when_structured_context_is_missing(self, client, monkeypatch):
        signal = _signal_row(context_json=None)
        monkeypatch.setattr(app_module.l2_db, "fetch_one", lambda sql, params=None: signal)
        execute = MagicMock()
        monkeypatch.setattr(app_module.l2_db, "execute", execute)

        response = client.put("/api/signals/1/draft", json=self._reviewed_draft_payload())

        assert response.status_code == 422
        assert "unavailable" in response.get_json()["error"]
        execute.assert_not_called()

    def test_approval_requires_source_review_and_does_not_record_publication(self, client, monkeypatch):
        signal = _signal_row(
            tweet_status="drafted",
            tweet_draft="Binance sent 1,000 $ETH.",
            context_json={"token_symbol": "ETH", "amount": 1000, "amount_usd": 2_500_000},
        )
        latest = {
            "draft_snapshot": signal["tweet_draft"],
            "details_json": {
                "analyst_reviewed": True,
                "evidence_sha256": app_module.signal_evidence_digest(
                    app_module.build_signal_report(signal)["evidence"]
                ),
                "claim_evidence": [{
                    "text": signal["tweet_draft"],
                    "evidence_ids": ["E-AMOUNT", "E-FROM-LABEL"],
                }],
            },
        }
        monkeypatch.setattr(app_module.l2_db, "fetch_one", MagicMock(side_effect=[signal, latest]))
        execute = MagicMock()
        monkeypatch.setattr(app_module.l2_db, "execute", execute)

        response = client.post("/api/signals/1/approve", json={})

        assert response.status_code == 200
        assert response.get_json()["status"] == "approved"
        approval_sql = execute.call_args_list[0].args[0]
        assert "tweet_status = 'approved'" in approval_sql
        assert "published_at" not in approval_sql
        assert execute.call_args_list[0].args[1][2] == "approved"

    def test_approval_rejects_a_stale_or_uncited_draft(self, client, monkeypatch):
        signal = _signal_row(
            tweet_status="drafted",
            tweet_draft="Binance sent 999 $ETH.",
            context_json={"token_symbol": "ETH", "amount": 1000},
        )
        latest = {
            "draft_snapshot": signal["tweet_draft"],
            "details_json": {
                "analyst_reviewed": True,
                "evidence_sha256": app_module.signal_evidence_digest(
                    app_module.build_signal_report(signal)["evidence"]
                ),
                "claim_evidence": [{
                    "text": signal["tweet_draft"],
                    "evidence_ids": ["E-AMOUNT"],
                }],
            },
        }
        monkeypatch.setattr(app_module.l2_db, "fetch_one", MagicMock(side_effect=[signal, latest]))
        execute = MagicMock()
        monkeypatch.setattr(app_module.l2_db, "execute", execute)

        response = client.post("/api/signals/1/approve", json={})

        assert response.status_code == 422
        assert "not ready" in response.get_json()["error"]
        execute.assert_not_called()

    def test_rejection_requires_reason_and_publication_only_records_external_url(
        self, client, monkeypatch
    ):
        signal = _signal_row(tweet_status="approved")
        execute = MagicMock()
        monkeypatch.setattr(app_module.l2_db, "fetch_one", lambda sql, params=None: signal)
        monkeypatch.setattr(app_module.l2_db, "execute", execute)

        missing_reason = client.post("/api/signals/1/reject", json={"reason": " "})
        assert missing_reason.status_code == 400

        rejected = client.post("/api/signals/1/reject", json={"reason": "Unsupported interpretation"})
        assert rejected.status_code == 200
        assert rejected.get_json()["status"] == "rejected"
        assert execute.call_args_list[0].args[1][2] == "rejected"

        published = client.post(
            "/api/signals/1/publication",
            json={"published_url": "https://x.com/analyst/status/123"},
        )
        assert published.status_code == 200
        assert published.get_json()["publication_recorded_only"] is True
        publish_sql = execute.call_args_list[-1].args[0]
        assert "published_at = NOW()" in publish_sql
        assert execute.call_args_list[-1].args[1][2] == "publication_recorded"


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


def _write_monitor_alerts(path, alert_ids):
    with open(path, "w", newline="", encoding="utf-8") as alerts_file:
        writer = csv.DictWriter(alerts_file, fieldnames=["alert_id", "alert_type", "notes"])
        writer.writeheader()
        writer.writerows(
            {"alert_id": alert_id, "alert_type": "KNOWN_ADDRESS_TRANSACTION", "notes": alert_id}
            for alert_id in alert_ids
        )


class TestMonitorAlertDeleteEndpoints:
    def test_delete_one_alert(self, client, monkeypatch, tmp_path):
        alerts_path = tmp_path / "chain_monitor_alerts.csv"
        _write_monitor_alerts(alerts_path, ["ALERT-000001", "ALERT-000002"])
        monkeypatch.setattr(app_module, "ALERTS_CSV", str(alerts_path))

        response = client.delete("/api/alerts/ALERT-000001")

        assert response.status_code == 200
        assert response.get_json() == {
            "alert_id": "ALERT-000001",
            "deleted_count": 1,
        }
        assert [row["alert_id"] for row in app_module.read_alerts_csv()] == ["ALERT-000002"]

    def test_delete_selected_alerts(self, client, monkeypatch, tmp_path):
        alerts_path = tmp_path / "chain_monitor_alerts.csv"
        _write_monitor_alerts(
            alerts_path, ["ALERT-000001", "ALERT-000002", "ALERT-000003"]
        )
        monkeypatch.setattr(app_module, "ALERTS_CSV", str(alerts_path))

        response = client.post(
            "/api/alerts/delete",
            json={"ids": ["ALERT-000003", "ALERT-000001", "ALERT-000003"]},
        )

        assert response.status_code == 200
        assert response.get_json() == {"all": False, "deleted_count": 2}
        assert [row["alert_id"] for row in app_module.read_alerts_csv()] == ["ALERT-000002"]

    def test_clear_all_keeps_archive_monitor_state_and_sequence(self, client, monkeypatch, tmp_path):
        alerts_path = tmp_path / "chain_monitor_alerts.csv"
        archive_dir = tmp_path / "archive"
        archive_dir.mkdir()
        archive_path = archive_dir / "chain_monitor_alerts_2026-10-15.csv"
        state_path = tmp_path / "chain_monitor_state.json"
        sequence_path = tmp_path / "chain_monitor_alerts.csv.sequence"
        _write_monitor_alerts(alerts_path, ["ALERT-000001", "ALERT-000002"])
        _write_monitor_alerts(archive_path, ["ALERT-000003"])
        state_path.write_text('{"last_block": 123}', encoding="utf-8")
        sequence_path.write_text("3\n", encoding="ascii")
        monkeypatch.setattr(app_module, "ALERTS_CSV", str(alerts_path))

        response = client.post(
            "/api/alerts/delete",
            json={"all": True, "confirm": "DELETE ALL MONITOR ALERTS"},
        )

        assert response.status_code == 200
        assert response.get_json() == {"all": True, "deleted_count": 2}
        assert app_module.read_alerts_csv() == []
        assert archive_path.exists()
        assert state_path.read_text(encoding="utf-8") == '{"last_block": 123}'
        assert sequence_path.read_text(encoding="ascii") == "3\n"
        with open(alerts_path, newline="", encoding="utf-8") as alerts_file:
            assert next(csv.reader(alerts_file)) == ["alert_id", "alert_type", "notes"]

    @pytest.mark.parametrize(
        "payload",
        [
            {},
            {"ids": []},
            {"ids": ["bad-id"]},
            {"ids": [1]},
            {"all": True},
            {"all": True, "confirm": "delete all monitor alerts"},
        ],
    )
    def test_invalid_delete_payload_is_rejected_without_changing_csv(
        self, client, monkeypatch, tmp_path, payload
    ):
        alerts_path = tmp_path / "chain_monitor_alerts.csv"
        _write_monitor_alerts(alerts_path, ["ALERT-000001"])
        original = alerts_path.read_bytes()
        monkeypatch.setattr(app_module, "ALERTS_CSV", str(alerts_path))

        response = client.post("/api/alerts/delete", json=payload)

        assert response.status_code == 400
        assert alerts_path.read_bytes() == original

    def test_duplicate_ids_reject_selected_delete_without_changing_csv(
        self, client, monkeypatch, tmp_path
    ):
        alerts_path = tmp_path / "chain_monitor_alerts.csv"
        _write_monitor_alerts(alerts_path, ["ALERT-000001", "ALERT-000001"])
        original = alerts_path.read_bytes()
        monkeypatch.setattr(app_module, "ALERTS_CSV", str(alerts_path))

        response = client.delete("/api/alerts/ALERT-000001")

        assert response.status_code == 409
        assert alerts_path.read_bytes() == original

    def test_missing_alert_returns_404(self, client, monkeypatch, tmp_path):
        alerts_path = tmp_path / "chain_monitor_alerts.csv"
        _write_monitor_alerts(alerts_path, ["ALERT-000001"])
        monkeypatch.setattr(app_module, "ALERTS_CSV", str(alerts_path))

        response = client.delete("/api/alerts/ALERT-000002")

        assert response.status_code == 404


TRIAGE_TEST_ADDRESS_A = "0x1234567890123456789012345678901234567890"
TRIAGE_TEST_ADDRESS_B = "0xabcdefabcdefabcdefabcdefabcdefabcdefabcd"


def _write_triage_rows(path, rows):
    with open(path, "w", newline="", encoding="utf-8") as triage_file:
        writer = csv.DictWriter(
            triage_file,
            fieldnames=["address", "score", "source", "flag_rules"],
        )
        writer.writeheader()
        writer.writerows(rows)


class TestTriageDeleteEndpoints:
    def test_triage_keeps_same_address_separate_by_chain(
        self, client, monkeypatch, tmp_path,
    ):
        triage_dir = tmp_path / "triage"
        triage_dir.mkdir()
        manual_path = triage_dir / "triage_log.csv"
        auto_path = triage_dir / "auto_triage_results.csv"
        address = "0x1234567890123456789012345678901234567890"
        fields = ["address", "chain", "score", "completed_at", "priority", "alert_type"]
        rows = [
            {"address": address, "chain": "ethereum", "score": "80", "completed_at": "2026-10-16 10:00:00 UTC"},
            {"address": address, "chain": "polygon", "score": "90", "completed_at": "2026-10-16 11:00:00 UTC"},
        ]
        for path, source_rows in ((manual_path, rows[:1]), (auto_path, rows)):
            with open(path, "w", newline="", encoding="utf-8") as triage_file:
                writer = csv.DictWriter(triage_file, fieldnames=fields)
                writer.writeheader()
                writer.writerows(source_rows)
        monkeypatch.setattr(app_module, "TRIAGE_LOG", str(manual_path))
        monkeypatch.setattr(app_module, "AUTO_TRIAGE", str(auto_path))

        response = client.get("/api/triage")

        assert response.status_code == 200
        result = response.get_json()
        assert {(row["chain"], row["address"]) for row in result} == {
            ("ethereum", address), ("polygon", address),
        }
        assert next(row for row in result if row["chain"] == "ethereum")["source"] == "both"

    def test_delete_address_removes_manual_and_auto_rows_case_insensitively(
        self, client, monkeypatch, tmp_path
    ):
        triage_dir = tmp_path / "triage"
        triage_dir.mkdir()
        manual_path = triage_dir / "triage_log.csv"
        auto_path = triage_dir / "auto_triage_results.csv"
        _write_triage_rows(
            manual_path,
            [
                {"address": TRIAGE_TEST_ADDRESS_A.upper().replace("0X", "0x"), "score": 50, "source": "manual"},
                {"address": TRIAGE_TEST_ADDRESS_B, "score": 20, "source": "manual"},
            ],
        )
        _write_triage_rows(
            auto_path,
            [{"address": TRIAGE_TEST_ADDRESS_A, "score": 70, "source": "auto"}],
        )
        monkeypatch.setattr(app_module, "TRIAGE_LOG", str(manual_path))
        monkeypatch.setattr(app_module, "AUTO_TRIAGE", str(auto_path))

        response = client.delete(f"/api/triage/{TRIAGE_TEST_ADDRESS_A}")

        assert response.status_code == 200
        assert response.get_json() == {
            "address": TRIAGE_TEST_ADDRESS_A,
            "deleted_count": 2,
        }
        assert [row["address"] for row in app_module._read_triage_file(str(manual_path), "manual")] == [
            TRIAGE_TEST_ADDRESS_B
        ]
        assert app_module._read_triage_file(str(auto_path), "auto") == []

    def test_delete_selected_addresses_clears_both_logs_and_preserves_unselected(
        self, client, monkeypatch, tmp_path
    ):
        triage_dir = tmp_path / "triage"
        triage_dir.mkdir()
        manual_path = triage_dir / "triage_log.csv"
        auto_path = triage_dir / "auto_triage_results.csv"
        _write_triage_rows(
            manual_path,
            [
                {"address": TRIAGE_TEST_ADDRESS_A, "score": 50, "source": "manual"},
                {"address": TRIAGE_TEST_ADDRESS_B, "score": 20, "source": "manual"},
            ],
        )
        _write_triage_rows(
            auto_path,
            [
                {"address": TRIAGE_TEST_ADDRESS_A, "score": 70, "source": "auto"},
                {"address": TRIAGE_TEST_ADDRESS_B, "score": 40, "source": "auto"},
            ],
        )
        monkeypatch.setattr(app_module, "TRIAGE_LOG", str(manual_path))
        monkeypatch.setattr(app_module, "AUTO_TRIAGE", str(auto_path))

        response = client.post(
            "/api/triage/delete",
            json={"addresses": [TRIAGE_TEST_ADDRESS_A, TRIAGE_TEST_ADDRESS_A.upper().replace("0X", "0x")]},
        )

        assert response.status_code == 200
        assert response.get_json() == {"all": False, "deleted_count": 2}
        assert [row["address"] for row in app_module._read_triage_file(str(manual_path), "manual")] == [
            TRIAGE_TEST_ADDRESS_B
        ]
        assert [row["address"] for row in app_module._read_triage_file(str(auto_path), "auto")] == [
            TRIAGE_TEST_ADDRESS_B
        ]

    def test_clear_all_preserves_headers_and_other_evidence(self, client, monkeypatch, tmp_path):
        triage_dir = tmp_path / "triage"
        triage_dir.mkdir()
        manual_path = triage_dir / "triage_log.csv"
        auto_path = triage_dir / "auto_triage_results.csv"
        alerts_path = tmp_path / "chain_monitor_alerts.csv"
        output_path = tmp_path / "investigation.csv"
        _write_triage_rows(manual_path, [
            {"address": TRIAGE_TEST_ADDRESS_A, "score": 50, "source": "manual"}
        ])
        _write_triage_rows(auto_path, [
            {"address": TRIAGE_TEST_ADDRESS_B, "score": 40, "source": "auto"}
        ])
        alerts_path.write_text("alert_id\nALERT-000001\n", encoding="utf-8")
        output_path.write_text("evidence", encoding="utf-8")
        monkeypatch.setattr(app_module, "TRIAGE_LOG", str(manual_path))
        monkeypatch.setattr(app_module, "AUTO_TRIAGE", str(auto_path))

        response = client.post(
            "/api/triage/delete",
            json={"all": True, "confirm": "DELETE ALL TRIAGE RESULTS"},
        )

        assert response.status_code == 200
        assert response.get_json() == {"all": True, "deleted_count": 2}
        assert app_module._read_triage_file(str(manual_path), "manual") == []
        assert app_module._read_triage_file(str(auto_path), "auto") == []
        assert alerts_path.read_text(encoding="utf-8") == "alert_id\nALERT-000001\n"
        assert output_path.read_text(encoding="utf-8") == "evidence"

    @pytest.mark.parametrize(
        "payload",
        [
            {},
            {"addresses": []},
            {"addresses": ["not-an-address"]},
            {"all": True},
            {"all": True, "confirm": "delete all triage results"},
        ],
    )
    def test_invalid_delete_payload_is_rejected_without_changing_logs(
        self, client, monkeypatch, tmp_path, payload
    ):
        triage_dir = tmp_path / "triage"
        triage_dir.mkdir()
        manual_path = triage_dir / "triage_log.csv"
        auto_path = triage_dir / "auto_triage_results.csv"
        _write_triage_rows(manual_path, [
            {"address": TRIAGE_TEST_ADDRESS_A, "score": 50, "source": "manual"}
        ])
        original = manual_path.read_bytes()
        monkeypatch.setattr(app_module, "TRIAGE_LOG", str(manual_path))
        monkeypatch.setattr(app_module, "AUTO_TRIAGE", str(auto_path))

        response = client.post("/api/triage/delete", json=payload)

        assert response.status_code == 400
        assert manual_path.read_bytes() == original

    def test_malformed_second_log_aborts_without_modifying_first(
        self, client, monkeypatch, tmp_path
    ):
        triage_dir = tmp_path / "triage"
        triage_dir.mkdir()
        manual_path = triage_dir / "triage_log.csv"
        auto_path = triage_dir / "auto_triage_results.csv"
        _write_triage_rows(manual_path, [
            {"address": TRIAGE_TEST_ADDRESS_A, "score": 50, "source": "manual"}
        ])
        auto_path.write_text("score,source\n20,auto\n", encoding="utf-8")
        original = manual_path.read_bytes()
        monkeypatch.setattr(app_module, "TRIAGE_LOG", str(manual_path))
        monkeypatch.setattr(app_module, "AUTO_TRIAGE", str(auto_path))

        response = client.delete(f"/api/triage/{TRIAGE_TEST_ADDRESS_A}")

        assert response.status_code == 409
        assert manual_path.read_bytes() == original

    def test_missing_address_returns_404_and_invalid_address_returns_400(
        self, client, monkeypatch, tmp_path
    ):
        triage_dir = tmp_path / "triage"
        triage_dir.mkdir()
        manual_path = triage_dir / "triage_log.csv"
        auto_path = triage_dir / "auto_triage_results.csv"
        _write_triage_rows(manual_path, [
            {"address": TRIAGE_TEST_ADDRESS_A, "score": 50, "source": "manual"}
        ])
        monkeypatch.setattr(app_module, "TRIAGE_LOG", str(manual_path))
        monkeypatch.setattr(app_module, "AUTO_TRIAGE", str(auto_path))

        missing = client.delete(f"/api/triage/{TRIAGE_TEST_ADDRESS_B}")
        invalid = client.delete("/api/triage/not-an-address")

        assert missing.status_code == 404
        assert invalid.status_code == 400


def _patch_signal_delete_db(
    monkeypatch,
    existing_ids=(123,),
    review_count=2,
    activity_count=1,
    fail_on=None,
):
    cursor = MagicMock()
    connection = MagicMock()
    state = {"fetchall_calls": 0}
    deleted_ids = list(existing_ids)

    def execute(sql, params=None):
        if fail_on and fail_on in sql:
            raise RuntimeError("delete transaction failed")
        if sql.startswith("DELETE FROM signal_workflow_events"):
            cursor.rowcount = 5
        elif sql.startswith("DELETE FROM signal_reviews"):
            cursor.rowcount = review_count
        elif sql.startswith("UPDATE entity_activity_log"):
            cursor.rowcount = activity_count
        elif sql.startswith("DELETE FROM signal_events"):
            cursor._fetchall_results = [(signal_id,) for signal_id in deleted_ids]
            cursor.rowcount = len(deleted_ids)

    def fetchall():
        if state["fetchall_calls"] == 0:
            results = [(signal_id,) for signal_id in existing_ids]
        else:
            results = getattr(cursor, "_fetchall_results", [])
        state["fetchall_calls"] += 1
        return results

    cursor.execute.side_effect = execute
    cursor.fetchall.side_effect = fetchall
    cursor.__enter__ = MagicMock(return_value=cursor)
    cursor.__exit__ = MagicMock(return_value=False)
    connection.cursor.return_value = cursor
    connection.__enter__ = MagicMock(return_value=connection)
    connection.__exit__ = MagicMock(return_value=False)

    @contextmanager
    def fake_get_connection():
        yield connection

    monkeypatch.setattr(app_module.l2_db, "get_connection", fake_get_connection)
    return cursor, connection


class TestSignalDeleteEndpoints:
    def test_delete_one_signal_cleans_reviews_and_detaches_activity(self, client, monkeypatch):
        cursor, connection = _patch_signal_delete_db(monkeypatch)

        response = client.delete("/api/signals/123")

        assert response.status_code == 200
        assert response.get_json() == {
            "signal_id": 123,
            "deleted_count": 1,
            "deleted_review_count": 2,
            "deleted_workflow_event_count": 5,
            "detached_activity_count": 1,
        }
        statements = [call.args[0] for call in cursor.execute.call_args_list]
        assert any("DELETE FROM signal_workflow_events" in sql for sql in statements)
        assert any("DELETE FROM signal_reviews" in sql for sql in statements)
        assert any("UPDATE entity_activity_log SET signal_event_id = NULL" in sql for sql in statements)
        assert any("DELETE FROM signal_events" in sql for sql in statements)
        connection.commit.assert_called_once()

    def test_delete_missing_signal_returns_404(self, client, monkeypatch):
        _patch_signal_delete_db(monkeypatch, existing_ids=())

        response = client.delete("/api/signals/999")

        assert response.status_code == 404
        assert response.get_json()["error"] == "Signal 999 not found"

    @pytest.mark.parametrize(
        "payload",
        [
            {},
            {"ids": []},
            {"ids": [1, 0]},
            {"ids": [True]},
            {"ids": ["12"]},
            {"all": True},
            {"all": True, "confirm": "delete all signals"},
        ],
    )
    def test_invalid_bulk_delete_payload_is_rejected(self, client, monkeypatch, payload):
        get_connection = MagicMock()
        monkeypatch.setattr(app_module.l2_db, "get_connection", get_connection)

        response = client.post("/api/signals/delete", json=payload)

        assert response.status_code == 400
        get_connection.assert_not_called()

    def test_delete_selected_signals(self, client, monkeypatch):
        cursor, connection = _patch_signal_delete_db(
            monkeypatch, existing_ids=(12, 34), review_count=3, activity_count=0
        )

        response = client.post("/api/signals/delete", json={"ids": [34, 12, 34]})

        assert response.status_code == 200
        assert response.get_json() == {
            "all": False,
            "deleted_count": 2,
            "deleted_review_count": 3,
            "deleted_workflow_event_count": 5,
            "detached_activity_count": 0,
        }
        assert cursor.execute.call_args_list[0].args[1] == ([12, 34],)
        connection.commit.assert_called_once()

    def test_delete_all_requires_confirmation_and_clears_all_signal_rows(
        self, client, monkeypatch
    ):
        cursor, connection = _patch_signal_delete_db(
            monkeypatch, existing_ids=(1, 2, 3), review_count=4, activity_count=1
        )

        response = client.post(
            "/api/signals/delete",
            json={"all": True, "confirm": "DELETE ALL SIGNALS"},
        )

        assert response.status_code == 200
        assert response.get_json() == {
            "all": True,
            "deleted_count": 3,
            "deleted_review_count": 4,
            "deleted_workflow_event_count": 5,
            "detached_activity_count": 1,
        }
        assert cursor.execute.call_args_list[0].args[0].startswith("LOCK TABLE signal_events")
        assert "FOR UPDATE" in cursor.execute.call_args_list[1].args[0]
        connection.commit.assert_called_once()

    def test_delete_rolls_back_and_returns_error_when_database_fails(
        self, client, monkeypatch
    ):
        _cursor, connection = _patch_signal_delete_db(
            monkeypatch, fail_on="DELETE FROM signal_events"
        )

        response = client.delete("/api/signals/123")

        assert response.status_code == 500
        assert response.get_json()["error"] == "delete transaction failed"
        connection.rollback.assert_called_once()
        connection.commit.assert_not_called()

    def test_layer2_unavailable_rejects_delete_requests(self, client, monkeypatch):
        monkeypatch.setattr(app_module, "L2_AVAILABLE", False)
        get_connection = MagicMock()
        monkeypatch.setattr(app_module.l2_db, "get_connection", get_connection)

        response = client.post(
            "/api/signals/delete",
            json={"all": True, "confirm": "DELETE ALL SIGNALS"},
        )

        assert response.status_code == 503
        get_connection.assert_not_called()


class TestSignalReviewEndpoint:
    def test_useful_feedback_is_appended(self, client, monkeypatch):
        execute = _patch_l2(monkeypatch, fetch_one={"id": 123})
        resp = client.post("/api/signals/123/review", json={"disposition": "useful"})
        assert resp.status_code == 200
        assert resp.get_json() == {"signal_id": 123, "disposition": "useful"}
        execute.assert_called_once()
        assert "INSERT INTO signal_reviews" in execute.call_args.args[0]
        assert execute.call_args.args[1] == (123, "useful")

    def test_noisy_feedback_is_appended(self, client, monkeypatch):
        execute = _patch_l2(monkeypatch, fetch_one={"id": 123})
        resp = client.post("/api/signals/123/review", json={"disposition": "noisy"})
        assert resp.status_code == 200
        assert resp.get_json()["disposition"] == "noisy"
        execute.assert_called_once()

    @pytest.mark.parametrize(
        "payload",
        [
            {},
            {"disposition": "ignore"},
            {"disposition": []},
            {"disposition": {}},
            None,
            [],
        ],
    )
    def test_invalid_disposition_returns_400_without_database_write(
        self, client, monkeypatch, payload
    ):
        execute = _patch_l2(monkeypatch, fetch_one={"id": 123})
        resp = client.post("/api/signals/123/review", json=payload)
        assert resp.status_code == 400
        assert "disposition" in resp.get_json()["error"]
        execute.assert_not_called()

    def test_missing_signal_returns_404(self, client, monkeypatch):
        execute = _patch_l2(monkeypatch, fetch_one=None)
        resp = client.post("/api/signals/999/review", json={"disposition": "useful"})
        assert resp.status_code == 404
        execute.assert_not_called()

    def test_layer2_unavailable_returns_503_without_database_access(
        self, client, monkeypatch
    ):
        monkeypatch.setattr(app_module, "L2_AVAILABLE", False)
        fetch_one = MagicMock()
        monkeypatch.setattr(app_module.l2_db, "fetch_one", fetch_one)
        resp = client.post("/api/signals/123/review", json={"disposition": "useful"})
        assert resp.status_code == 503
        fetch_one.assert_not_called()

    def test_database_error_returns_json_500(self, client, monkeypatch):
        _patch_l2(monkeypatch, fetch_one={"id": 123})
        monkeypatch.setattr(
            app_module.l2_db, "execute",
            MagicMock(side_effect=RuntimeError("database unavailable")),
        )
        resp = client.post("/api/signals/123/review", json={"disposition": "noisy"})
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


class TestWalletLifecycleEndpoint:
    ADDR = "0x1234567890123456789012345678901234567890"

    def test_aggregates_activity_for_requested_wallet_and_chain(self, client, monkeypatch):
        rows = [
            {
                "pattern_type": "cex_withdrawal_hold",
                "from_address": "0xexchange",
                "to_address": self.ADDR,
                "from_entity_name": "Exchange A",
                "to_entity_name": None,
                "amount_usd": 500.0,
                "block_time": None,
                "created_at": datetime(2026, 6, 9, tzinfo=timezone.utc),
            },
            {
                "pattern_type": "cex_deposit",
                "from_address": self.ADDR,
                "to_address": "0xexchange",
                "from_entity_name": None,
                "to_entity_name": "Exchange B",
                "amount_usd": 120.0,
                "block_time": None,
                "created_at": datetime(2026, 6, 10, tzinfo=timezone.utc),
            },
        ]
        fetch_all = MagicMock(return_value=rows)
        monkeypatch.setattr(app_module.l2_db, "fetch_all", fetch_all)
        reference_at = "2026-06-10T10:21:11+01:00"

        response = client.get(
            f"/api/signals/wallet/{self.ADDR}/lifecycle",
            query_string={"chain": "polygon", "at": reference_at},
        )

        assert response.status_code == 200
        data = response.get_json()
        assert data["address"] == self.ADDR.lower()
        assert data["chain"] == "polygon"
        assert data["reference_at"] == "2026-06-10T10:21:11+01:00"
        assert data["event_count"] == 2
        assert data["withdrawal_count"] == 1
        assert data["deposit_count"] == 1
        assert data["total_withdrawn_usd"] == 500.0
        assert data["total_deposited_usd"] == 120.0
        assert data["net_flow_usd"] == 380.0
        assert fetch_all.call_args.args[1][:3] == (self.ADDR, self.ADDR, "polygon")
        assert fetch_all.call_args.args[1][3:] == (
            datetime.fromisoformat(reference_at),
            datetime.fromisoformat(reference_at),
        )

    def test_invalid_reference_timestamp_is_rejected(self, client):
        response = client.get(
            f"/api/signals/wallet/{self.ADDR}/lifecycle?at=not-a-timestamp"
        )

        assert response.status_code == 400
        assert response.get_json()["error"] == "invalid reference timestamp"

    def test_empty_activity_is_reported_as_zero_events(self, client, monkeypatch):
        _patch_l2(monkeypatch, fetch_all=[])

        response = client.get(f"/api/signals/wallet/{self.ADDR}/lifecycle")

        assert response.status_code == 200
        data = response.get_json()
        assert data["event_count"] == 0
        assert data["withdrawal_count"] == 0
        assert data["deposit_count"] == 0
        assert data["total_withdrawn_usd"] == 0
        assert data["total_deposited_usd"] == 0


class TestInvestigateEnrichUsd:
    """/api/investigate — --enrich-usd threading (Deliverable 1)."""

    def _capture_cmd(self, monkeypatch):
        captured = {}
        def fake_spawn_job(cmd, meta):
            captured["cmd"] = cmd
            captured["meta"] = meta
            return "job-123"
        monkeypatch.setattr(app_module, "spawn_job", fake_spawn_job)
        return captured

    def test_enrich_usd_flag_included_by_default(self, client, monkeypatch):
        captured = self._capture_cmd(monkeypatch)
        resp = client.post("/api/investigate",
                            json={"address": "0x1234567890123456789012345678901234567890"})
        assert resp.status_code == 200
        assert "--enrich-usd" in captured["cmd"]

    def test_enrich_usd_flag_omitted_when_explicitly_disabled(self, client, monkeypatch):
        captured = self._capture_cmd(monkeypatch)
        resp = client.post("/api/investigate",
                            json={"address": "0x1234567890123456789012345678901234567890",
                                  "enrich_usd": False})
        assert resp.status_code == 200
        assert "--enrich-usd" not in captured["cmd"]


class TestReportGeneration:
    """POST /api/report — sealed, timestamped HTML investigation report."""

    SEED = "0xfeaeb8ddf11adf7c5209ae09cd42dff290cd8911"

    def _payload(self, **overrides):
        payload = {
            "seed": self.SEED,
            "chain": "ethereum",
            "direction": "forward",
            "depth": 2,
            "graph_png": "data:image/png;base64,iVBORw0KGgoAAAANSUhEUg==",
            "edges": [
                {"from": self.SEED, "to": "0xaaa", "token": "ETH",
                 "weight": 1.5, "usd_value": 3000.0,
                 "tx_hash": "0xdeadbeef", "block_time": "2026-01-01T00:00:00+00:00"},
                {"from": "0xaaa", "to": "0xbbb", "token": "ETH",
                 "weight": 0.75, "usd_value": 1500.0,
                 "tx_hash": "0xcafebabe", "block_time": "2026-01-02T00:00:00+00:00"},
            ],
            "exposure": {
                "valueMode": "usd",
                "outbound": {
                    "total": 4500.0,
                    "direct": {
                        "sanctioned": {"pct": 10.0, "amount": 450.0},
                        "mixer": {"pct": 0.0, "amount": 0.0},
                        "high_risk": {"pct": 0.0, "amount": 0.0},
                        "aggregate": {"pct": 10.0, "amount": 450.0},
                    },
                    "indirect": {
                        "sanctioned": {"pct": 0.0, "amount": 0.0},
                        "mixer": {"pct": 0.0, "amount": 0.0},
                        "high_risk": {"pct": 0.0, "amount": 0.0},
                        "aggregate": {"pct": 0.0, "amount": 0.0},
                    },
                },
                "inbound": {
                    "total": 0.0,
                    "direct": {
                        "sanctioned": {"pct": 0.0, "amount": 0.0},
                        "mixer": {"pct": 0.0, "amount": 0.0},
                        "high_risk": {"pct": 0.0, "amount": 0.0},
                        "aggregate": {"pct": 0.0, "amount": 0.0},
                    },
                    "indirect": {
                        "sanctioned": {"pct": 0.0, "amount": 0.0},
                        "mixer": {"pct": 0.0, "amount": 0.0},
                        "high_risk": {"pct": 0.0, "amount": 0.0},
                        "aggregate": {"pct": 0.0, "amount": 0.0},
                    },
                },
            },
            "notes": "Case #42 — suspected layering via intermediary 0xaaa.",
        }
        payload.update(overrides)
        return payload

    def test_report_contains_all_sections(self, client, monkeypatch, tmp_path):
        monkeypatch.setattr(app_module, "REPORTS_DIR", tmp_path)
        resp = client.post("/api/report", json=self._payload())
        assert resp.status_code == 200
        html_doc = resp.get_data(as_text=True)

        assert self.SEED in html_doc                     # header
        assert "Investigation Report" in html_doc
        assert "<img class=\"graph\"" in html_doc         # embedded image tag
        assert "Exposure summary" in html_doc
        assert "10.0%" in html_doc                        # exposure figure surfaced
        assert "0xdeadbeef" in html_doc and "0xcafebabe" in html_doc  # tx table
        assert "<table class=\"txtable\"" in html_doc
        assert "suspected layering" in html_doc           # notes
        assert "SHA-256" in html_doc

        # Persisted to REPORTS_DIR (patched to tmp_path) as a retained exhibit.
        persisted = list(tmp_path.glob("report_*.html"))
        assert len(persisted) == 1
        assert persisted[0].read_text(encoding="utf-8") == html_doc

    def test_identical_input_yields_identical_hash(self, client, monkeypatch, tmp_path):
        monkeypatch.setattr(app_module, "REPORTS_DIR", tmp_path)
        payload = self._payload()
        r1 = client.post("/api/report", json=payload)
        r2 = client.post("/api/report", json=payload)
        assert r1.headers["X-Report-Hash"] == r2.headers["X-Report-Hash"]
        # Same hash must appear in both generated documents too.
        assert r1.headers["X-Report-Hash"] in r1.get_data(as_text=True)
        assert r2.headers["X-Report-Hash"] in r2.get_data(as_text=True)

    def test_different_edges_yield_different_hash(self, client, monkeypatch, tmp_path):
        monkeypatch.setattr(app_module, "REPORTS_DIR", tmp_path)
        r1 = client.post("/api/report", json=self._payload())
        r2 = client.post("/api/report", json=self._payload(notes="different case notes"))
        assert r1.headers["X-Report-Hash"] != r2.headers["X-Report-Hash"]

    def test_hash_recorded_in_manifest_and_sidecar(self, client, monkeypatch, tmp_path):
        # Independent record of the content hash, so the seal is verifiable
        # chain-of-custody rather than only self-referential inside the HTML.
        monkeypatch.setattr(app_module, "REPORTS_DIR", tmp_path)
        resp = client.post("/api/report", json=self._payload())
        assert resp.status_code == 200
        content_hash = resp.headers["X-Report-Hash"]
        filename = resp.headers["X-Report-Path"].split("/", 1)[1]

        manifest = tmp_path / "manifest.jsonl"
        assert manifest.exists()
        lines = manifest.read_text(encoding="utf-8").splitlines()
        assert len(lines) == 1
        entry = json.loads(lines[0])
        assert entry["file"] == filename
        assert entry["hash"] == content_hash          # matches the header/embedded hash
        assert entry["seed"] == self.SEED.lower()

        sidecar = tmp_path / f"{filename}.sha256"
        assert sidecar.exists()
        assert sidecar.read_text(encoding="utf-8").strip() == content_hash

    def test_manifest_is_append_only(self, client, monkeypatch, tmp_path):
        monkeypatch.setattr(app_module, "REPORTS_DIR", tmp_path)
        manifest = tmp_path / "manifest.jsonl"

        client.post("/api/report", json=self._payload())
        first_line = manifest.read_text(encoding="utf-8").splitlines()[0]

        client.post("/api/report", json=self._payload(notes="second case"))
        lines = manifest.read_text(encoding="utf-8").splitlines()
        assert len(lines) == 2                         # appended, not rewritten
        assert lines[0] == first_line                  # original entry untouched

    def test_missing_exposure_and_notes_still_generates(self, client, monkeypatch, tmp_path):
        monkeypatch.setattr(app_module, "REPORTS_DIR", tmp_path)
        payload = self._payload()
        del payload["exposure"]
        del payload["notes"]
        resp = client.post("/api/report", json=payload)
        assert resp.status_code == 200
        html_doc = resp.get_data(as_text=True)
        assert "No exposure data provided." in html_doc
        assert "No notes provided." in html_doc

    def test_missing_seed_400_json(self, client):
        resp = client.post("/api/report", json={"edges": []})
        assert resp.status_code == 400
        assert resp.is_json

    def test_missing_edges_400_json(self, client):
        resp = client.post("/api/report", json={"seed": self.SEED})
        assert resp.status_code == 400
        assert resp.is_json


class TestErrorsAreJsonNotHtml:
    def test_web_evidence_review_validates_disposition(self, client):
        resp = client.post(
            "/api/investigate/web-intelligence/review",
            json={
                "evidence_id": "00000000-0000-0000-0000-000000000001",
                "address": "0xfeaeb8ddf11adf7c5209ae09cd42dff290cd8911",
                "disposition": "confirmed_identity",
            },
        )
        assert resp.status_code == 400
        assert resp.get_json()["error"] == "invalid disposition"

    def test_web_evidence_review_validates_evidence_uuid(self, client):
        resp = client.post(
            "/api/investigate/web-intelligence/review",
            json={
                "evidence_id": "not-a-uuid",
                "address": "0xfeaeb8ddf11adf7c5209ae09cd42dff290cd8911",
                "disposition": "relevant",
            },
        )
        assert resp.status_code == 400
        assert resp.get_json()["error"] == "evidence_id must be a UUID"

    def test_web_evidence_review_requires_a_valid_address(self, client):
        resp = client.post(
            "/api/investigate/web-intelligence/review",
            json={
                "evidence_id": "ev-1",
                "address": "unknown",
                "disposition": "relevant",
            },
        )
        assert resp.status_code == 400

    def test_web_evidence_review_records_review(self, client, monkeypatch):
        class FakeStore:
            def record_web_mention_review(self, **kwargs):
                assert kwargs["address"] == "0xfeaeb8ddf11adf7c5209ae09cd42dff290cd8911"
                assert kwargs["disposition"] == "relevant"
                return {"id": "review-1", "disposition": "relevant"}

        monkeypatch.setattr("core.evidence.EvidenceStore", FakeStore)
        resp = client.post(
            "/api/investigate/web-intelligence/review",
            json={
                "evidence_id": "00000000-0000-0000-0000-000000000001",
                "address": "0xfeaeb8ddf11adf7c5209ae09cd42dff290cd8911",
                "chain": "ethereum",
                "disposition": "relevant",
            },
        )
        assert resp.status_code == 201
        assert resp.get_json()["disposition"] == "relevant"

    def test_web_evidence_review_returns_404_for_unmatched_evidence(self, client, monkeypatch):
        class FakeStore:
            def record_web_mention_review(self, **kwargs):
                return None

        monkeypatch.setattr("core.evidence.EvidenceStore", FakeStore)
        resp = client.post(
            "/api/investigate/web-intelligence/review",
            json={
                "evidence_id": "00000000-0000-0000-0000-000000000001",
                "address": "0xfeaeb8ddf11adf7c5209ae09cd42dff290cd8911",
                "disposition": "not_relevant",
            },
        )
        assert resp.status_code == 404

    def test_web_contradiction_review_validates_distinct_evidence_ids(self, client):
        evidence_id = "00000000-0000-0000-0000-000000000001"
        resp = client.post(
            "/api/investigate/web-intelligence/contradiction-review",
            json={
                "evidence_a_id": evidence_id,
                "evidence_b_id": evidence_id,
                "address": "0xfeaeb8ddf11adf7c5209ae09cd42dff290cd8911",
                "disposition": "not_a_contradiction",
            },
        )
        assert resp.status_code == 400
        assert resp.get_json()["error"] == "two distinct evidence IDs are required"

    def test_web_contradiction_review_records_case_scoped_decision(self, client, monkeypatch):
        class FakeStore:
            def record_web_contradiction_review(self, **kwargs):
                assert kwargs["evidence_a"] == "00000000-0000-0000-0000-000000000001"
                assert kwargs["evidence_b"] == "00000000-0000-0000-0000-000000000002"
                assert kwargs["address"] == "0xfeaeb8ddf11adf7c5209ae09cd42dff290cd8911"
                assert kwargs["disposition"] == "possible_contradiction_confirmed"
                assert kwargs["case_id"] == 12
                return {
                    "id": "review-1",
                    "disposition": "possible_contradiction_confirmed",
                    "case_id": 12,
                }

        monkeypatch.setattr("core.evidence.EvidenceStore", FakeStore)
        monkeypatch.setattr("dashboard.app._case_exists", lambda case_id: case_id == 12)
        resp = client.post(
            "/api/investigate/web-intelligence/contradiction-review",
            json={
                "evidence_a_id": "00000000-0000-0000-0000-000000000001",
                "evidence_b_id": "00000000-0000-0000-0000-000000000002",
                "address": "0xfeaeb8ddf11adf7c5209ae09cd42dff290cd8911",
                "chain": "ethereum",
                "disposition": "possible_contradiction_confirmed",
                "result_id": "investigation:ethereum:0xfeaeb8ddf11adf7c5209ae09cd42dff290cd8911",
                "case_id": 12,
                "notes": "Reviewed source evidence.",
            },
        )
        assert resp.status_code == 201
        assert resp.get_json()["disposition"] == "possible_contradiction_confirmed"

    def test_web_intelligence_rejects_invalid_address(self, client):
        resp = client.post(
            "/api/investigate/web-intelligence",
            json={"address": "not-an-address"},
        )
        assert resp.status_code == 400
        assert resp.get_json()["error"] == "invalid address format"

    def test_web_intelligence_returns_provider_state(self, client, monkeypatch):
        class FakeService:
            def search_address(self, **kwargs):
                assert kwargs["address"].startswith("0x")
                assert kwargs["related_addresses"] == [
                    "0xaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
                ]
                return {"status": "not_configured", "mentions": []}

        monkeypatch.setattr(
            app_module,
            "WebIntelligenceService",
            FakeService,
            raising=False,
        )
        monkeypatch.setattr(
            "core.web_intelligence.WebIntelligenceService",
            FakeService,
        )
        resp = client.post(
            "/api/investigate/web-intelligence",
            json={
                "address": "0xfeaeb8ddf11adf7c5209ae09cd42dff290cd8911",
                "related_addresses": [
                    "0xaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
                ],
            },
        )
        assert resp.status_code == 200
        assert resp.get_json()["status"] == "not_configured"

    def test_web_intelligence_rejects_invalid_related_address(self, client):
        resp = client.post(
            "/api/investigate/web-intelligence",
            json={
                "address": "0xfeaeb8ddf11adf7c5209ae09cd42dff290cd8911",
                "related_addresses": ["bad-address"],
            },
        )
        assert resp.status_code == 400
        assert "related_addresses" in resp.get_json()["error"]

    def test_web_intelligence_comparison_requires_valid_evidence_ids(self, client):
        resp = client.post(
            "/api/investigate/web-intelligence/compare",
            json={
                "address": "0xfeaeb8ddf11adf7c5209ae09cd42dff290cd8911",
                "evidence_ids": ["not-a-uuid", "also-not-a-uuid"],
            },
        )
        assert resp.status_code == 400
        assert resp.get_json()["error"] == "evidence_ids must contain valid UUIDs"

    def test_web_intelligence_comparison_is_explicit_and_passes_persisted_ids(
        self, client, monkeypatch
    ):
        class FakeService:
            def compare_persisted_mentions(self, **kwargs):
                assert kwargs == {
                    "evidence_ids": [
                        "00000000-0000-0000-0000-000000000001",
                        "00000000-0000-0000-0000-000000000002",
                    ],
                    "chain": "ethereum",
                    "address": "0xfeaeb8ddf11adf7c5209ae09cd42dff290cd8911",
                }
                return {"status": "none_found", "candidates": [], "warnings": []}

        monkeypatch.setattr(
            "core.web_intelligence.WebIntelligenceService",
            FakeService,
        )
        resp = client.post(
            "/api/investigate/web-intelligence/compare",
            json={
                "address": "0xfeaeb8ddf11adf7c5209ae09cd42dff290cd8911",
                "evidence_ids": [
                    "00000000-0000-0000-0000-000000000001",
                    "00000000-0000-0000-0000-000000000002",
                ],
            },
        )
        assert resp.status_code == 200
        assert resp.get_json()["status"] == "none_found"

    def test_trace_result_includes_canonical_metadata(self, client, monkeypatch, tmp_path):
        job_id = "trace-contract-1"
        address = "0xfeaeb8ddf11adf7c5209ae09cd42dff290cd8911"
        short = f"{address[:8]}...{address[-4:]}"
        out_dir = tmp_path / short
        out_dir.mkdir(parents=True)
        (out_dir / "trace_deadbeef_forward.csv").write_text(
            "from,to,weight,tx_hash,block\n"
            f"{address},0xaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa,1.5,0xtx,123\n",
            encoding="utf-8",
        )
        (out_dir / f"token_triage_{short}_forward.json").write_text(
            json.dumps({
                "status": "available",
                "coverage_status": "bounded_range_provider_unverified",
                "transfer_event_count": 2,
                "positions": [{
                    "chain": "ethereum",
                    "wallet_address": address,
                    "contract_address": "0xbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
                    "net_units": "1.25",
                    "net_raw": "125",
                    "price_status": "unpriced",
                    "balance_query_status": "deferred_budget",
                }],
                "balance_queries": {"deferred": 1},
                "price_states": {"unpriced": 1},
                "fetch_scope": {"start_block": 100, "end_block": 200},
                "fetches": [{
                    "address": address,
                    "transaction_type": "erc20",
                    "records_returned": 2,
                    "local_limit_reached": False,
                    "status": "returned_below_local_limit_provider_completeness_unverified",
                }],
            }),
            encoding="utf-8",
        )
        monkeypatch.setattr(app_module, "PROJECT_DIR", tmp_path)
        monkeypatch.setitem(app_module.jobs, job_id, {
            "address": address,
            "direction": "forward",
            "status": "done",
            "chain": "ethereum",
            "depth": 2,
            "start_block": 100,
            "end_block": 200,
            "seed_record_cap": 5000,
            "trace_tokens": True,
        })

        resp = client.get(f"/api/trace/result/{job_id}")

        assert resp.status_code == 200
        data = resp.get_json()
        assert data["schema_version"] == "1.0"
        assert data["result_type"] == "multi_hop_trace"
        assert data["result_id"] == f"trace:{job_id}"
        assert data["status"] == "completed"
        assert data["request"]["seed_address"] == address
        assert data["request"]["start_block"] == 100
        assert data["request"]["end_block"] == 200
        assert data["request"]["seed_record_cap_per_type"] == 5000
        assert data["request"]["trace_tokens"] is True
        assert len(data["edges"]) == 1
        assert len(data["nodes"]) == 2
        assert data["token_triage"]["status"] == "available"
        assert data["token_triage"]["coverage_status"] == "bounded_range_provider_unverified"
        assert data["token_triage"]["transfer_event_count"] == 2
        assert data["token_triage"]["positions"][0]["net_raw"] == "125"
        assert data["summary"]["token_transfer_event_count"] == 2
        assert data["summary"]["token_position_count"] == 1

    def test_trace_result_missing_token_artifact_is_not_empty_result(
        self, client, monkeypatch, tmp_path
    ):
        job_id = "trace-token-artifact-missing"
        address = "0xfeaeb8ddf11adf7c5209ae09cd42dff290cd8911"
        short = f"{address[:8]}...{address[-4:]}"
        (tmp_path / short).mkdir()
        monkeypatch.setattr(app_module, "PROJECT_DIR", tmp_path)
        monkeypatch.setitem(app_module.jobs, job_id, {
            "address": address,
            "direction": "forward",
            "status": "done",
            "chain": "ethereum",
            "trace_tokens": True,
        })

        response = client.get(f"/api/trace/result/{job_id}")

        assert response.status_code == 200
        data = response.get_json()
        assert data["token_triage"]["status"] == "unavailable"
        assert data["token_triage"]["reason"] == "artifact_not_found"
        assert data["summary"]["token_transfer_event_count"] is None
        assert data["summary"]["token_position_count"] is None
        assert any("absence of rows is not evidence" in warning for warning in data["warnings"])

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
        first_sql = ex.call_args_list[0].args[0]
        assert "ON CONFLICT (chain, address)" in first_sql

    def test_non_ethereum_label_is_scoped_to_chain(self, client, monkeypatch):
        ex = self._setup(monkeypatch)
        payload = {**self.VALID, "chain": "Polygon"}
        resp = client.post("/api/addresses/label", json=payload)
        assert resp.status_code == 200
        assert ex.call_args_list[0].args[1]["chain"] == "polygon"
        assert ex.call_args_list[0].args[1]["address"] == self.VALID["address"]
        assert ex.call_args_list[1].args[1]["chain"] == "polygon"

    def test_db_error_returns_500(self, client, monkeypatch):
        self._setup(monkeypatch)
        monkeypatch.setattr(
            app_module.l2_db, "execute",
            MagicMock(side_effect=psycopg2.Error("db down")))
        resp = client.post("/api/addresses/label", json=self.VALID)
        assert resp.status_code == 500
        assert "error" in resp.get_json()


class TestTraceEdgesEndpoint:
    """GET /api/trace/edges — served from in-memory _trace_edge_cache."""

    SEED      = "0xdeadbeef00000000000000000000000000000001"
    FROM_ADDR = "0xaaaa000000000000000000000000000000000001"
    TO_ADDR   = "0xbbbb000000000000000000000000000000000002"

    # Minimal valid cache entry; matches the schema written by _to_cache_edge()
    _EDGE = {
        "from":        "0xaaaa000000000000000000000000000000000001",
        "to":          "0xbbbb000000000000000000000000000000000002",
        "amount_eth":  1.5,
        "tx_hash":     "0xabc123def456",
        "block_time":  "2026-06-01T12:00:00",
        "block":       100,
        "is_internal": False,
        "token":       "ETH",
    }

    @pytest.fixture(autouse=True)
    def _default_no_historical_oracle(self, monkeypatch):
        # Keep unit tests network-free: no historical price oracle unless a test
        # substitutes one. USD then resolves to null, exactly as when the spot
        # oracle is unset — no external calls.
        monkeypatch.setattr(app_module, "_get_historical_oracle", lambda: None)

    def _qs(self, seed=None, direction="forward", from_addr=None, to_addr=None):
        s = seed or self.SEED
        f = from_addr or self.FROM_ADDR
        t = to_addr or self.TO_ADDR
        return f"/api/trace/edges?seed={s}&direction={direction}&from_addr={f}&to_addr={t}"

    # ── Required-param validation ────────────────────────────────────

    def test_missing_seed_returns_400(self, client):
        url = f"/api/trace/edges?direction=forward&from_addr={self.FROM_ADDR}&to_addr={self.TO_ADDR}"
        resp = client.get(url)
        assert resp.status_code == 400
        assert "error" in resp.get_json()

    def test_missing_direction_returns_400(self, client):
        url = f"/api/trace/edges?seed={self.SEED}&from_addr={self.FROM_ADDR}&to_addr={self.TO_ADDR}"
        resp = client.get(url)
        assert resp.status_code == 400
        assert "error" in resp.get_json()

    def test_missing_from_addr_returns_400(self, client):
        url = f"/api/trace/edges?seed={self.SEED}&direction=forward&to_addr={self.TO_ADDR}"
        resp = client.get(url)
        assert resp.status_code == 400
        assert "error" in resp.get_json()

    def test_missing_to_addr_returns_400(self, client):
        url = f"/api/trace/edges?seed={self.SEED}&direction=forward&from_addr={self.FROM_ADDR}"
        resp = client.get(url)
        assert resp.status_code == 400
        assert "error" in resp.get_json()

    # ── Cache-miss paths ─────────────────────────────────────────────

    def test_no_cache_entry_returns_404(self, client):
        # No entry in _trace_edge_cache for this seed+direction → 404
        resp = client.get(self._qs())
        assert resp.status_code == 404
        assert "error" in resp.get_json()

    def test_direction_both_no_cache_returns_404(self, client):
        # "both" requires at least one of forward/backward — neither present
        resp = client.get(self._qs(direction="both"))
        assert resp.status_code == 404
        assert "error" in resp.get_json()

    # ── Happy path ───────────────────────────────────────────────────

    def test_happy_path_returns_200_with_all_envelope_keys(self, client, monkeypatch):
        monkeypatch.setitem(app_module._trace_edge_cache, (self.SEED, "forward"), [self._EDGE])
        resp = client.get(self._qs())
        assert resp.status_code == 200
        data = resp.get_json()
        for key in ("total", "page", "per_page", "pages", "seed", "direction",
                    "from", "to", "eth_price_usd", "total_eth", "total_usd",
                    "first_block_time", "last_block_time", "edges"):
            assert key in data, f"envelope missing key: {key}"

    def test_happy_path_edge_contains_all_fields(self, client, monkeypatch):
        monkeypatch.setitem(app_module._trace_edge_cache, (self.SEED, "forward"), [self._EDGE])
        resp = client.get(self._qs())
        edges = resp.get_json()["edges"]
        assert len(edges) == 1
        e = edges[0]
        for key in ("tx_hash", "block_time", "amount_eth", "amount_usd",
                    "from", "to", "is_internal", "token", "etherscan_url"):
            assert key in e, f"edge missing key: {key}"
        assert e["amount_eth"] == 1.5
        assert e["tx_hash"] == "0xabc123def456"

    def test_happy_path_aggregates_correct(self, client, monkeypatch):
        monkeypatch.setitem(app_module._trace_edge_cache, (self.SEED, "forward"), [self._EDGE])
        data = client.get(self._qs()).get_json()
        assert data["total"] == 1
        assert data["total_eth"] == 1.5
        assert data["seed"] == self.SEED
        assert data["page"] == 1
        assert data["pages"] == 1

    # ── Empty match (valid cache, no pair hit) ───────────────────────

    def test_no_pair_match_returns_200_with_empty_edges(self, client, monkeypatch):
        # Cache has an edge for a *different* pair — request pair finds nothing
        unrelated = {**self._EDGE,
                     "from": "0xcccc000000000000000000000000000000000003",
                     "to":   "0xdddd000000000000000000000000000000000004"}
        monkeypatch.setitem(app_module._trace_edge_cache, (self.SEED, "forward"), [unrelated])
        resp = client.get(self._qs())
        assert resp.status_code == 200
        data = resp.get_json()
        assert data["edges"] == []
        assert data["total"] == 0

    # ── cross-seed fallback: expanded / multi-hop edges resolve regardless
    #    of which trace seed produced them ─────────────────────────────

    # Original trace seed, an expanded hub node, and the hub's new hop.
    _ORIG = "0x1111000000000000000000000000000000000001"
    _HUB  = "0x2222000000000000000000000000000000000002"
    _LEAF = "0x3333000000000000000000000000000000000003"

    def test_expanded_edge_resolves_via_other_seeds_cache(self, client, monkeypatch):
        # Repro of the bug: expanding a node runs a *separate* trace with that
        # node's own seed, so HUB->LEAF lives in cache[(HUB,dir)] — but the edge
        # panel always queries with the ORIGINAL trace seed. The pair must still
        # resolve via a cross-seed fallback.
        a_to_hub    = {**self._EDGE, "from": self._ORIG, "to": self._HUB,  "tx_hash": "0xhop1"}
        hub_to_leaf = {**self._EDGE, "from": self._HUB,  "to": self._LEAF, "tx_hash": "0xhop2"}
        monkeypatch.setattr(app_module, "_trace_edge_cache", {
            (self._ORIG, "forward"): [a_to_hub],     # original seed cache exists → no 404
            (self._HUB,  "forward"): [hub_to_leaf],  # expanded node's own cache
        })
        resp = client.get(self._qs(seed=self._ORIG, from_addr=self._HUB, to_addr=self._LEAF))
        assert resp.status_code == 200
        data = resp.get_json()
        assert data["total"] == 1, "expanded-hop edge must resolve via cross-seed fallback"
        assert data["edges"][0]["tx_hash"] == "0xhop2"

    def test_cross_seed_fallback_respects_direction(self, client, monkeypatch):
        # A backward-only cache entry must NOT satisfy a forward query.
        monkeypatch.setattr(app_module, "_trace_edge_cache", {
            (self._ORIG, "forward"):  [{**self._EDGE, "from": self._ORIG, "to": self._HUB}],
            (self._HUB,  "backward"): [{**self._EDGE, "from": self._HUB, "to": self._LEAF,
                                        "tx_hash": "0xbwd"}],
        })
        resp = client.get(self._qs(seed=self._ORIG, direction="forward",
                                   from_addr=self._HUB, to_addr=self._LEAF))
        assert resp.status_code == 200
        assert resp.get_json()["total"] == 0

    def test_cross_seed_fallback_dedupes_by_tx_hash(self, client, monkeypatch):
        # Same tx surfaced by two traces must appear once.
        dup = {**self._EDGE, "from": self._HUB, "to": self._LEAF, "tx_hash": "0xsame"}
        monkeypatch.setattr(app_module, "_trace_edge_cache", {
            (self._ORIG, "forward"): [{**self._EDGE, "from": self._ORIG, "to": self._HUB}],
            (self._HUB,  "forward"): [dup],
            (self._LEAF, "forward"): [dup],
        })
        resp = client.get(self._qs(seed=self._ORIG, from_addr=self._HUB, to_addr=self._LEAF))
        assert resp.get_json()["total"] == 1

    # ── historical USD: value at the time of each transaction ─────────

    def test_amount_usd_priced_at_transaction_time_not_current(self, client, monkeypatch):
        # USD must be the ETH price on the tx's DATE, not the current spot price.
        class _Oracle:
            def get_eth_price(self, _dt): return 1800.0   # historical price on the tx date
        monkeypatch.setattr(app_module, "_get_historical_oracle", lambda: _Oracle())
        monkeypatch.setattr(app_module, "_current_eth_price", lambda: 99999.0)  # must NOT be used
        edge = {**self._EDGE, "amount_eth": 2.0, "token": "ETH",
                "block_time": "2026-06-01T12:00:00"}
        monkeypatch.setattr(app_module, "_trace_edge_cache", {(self.SEED, "forward"): [edge]})
        data = client.get(self._qs()).get_json()
        assert data["edges"][0]["amount_usd"] == 3600.0   # 2.0 * 1800 historical, not spot
        assert data["total_usd"] == 3600.0

    def test_stored_usd_value_is_preferred(self, client, monkeypatch):
        # A usd_value the tracer already priced historically is used directly.
        edge = {**self._EDGE, "amount_eth": 5.0, "token": "ETH", "usd_value": 12345.67}
        monkeypatch.setattr(app_module, "_trace_edge_cache", {(self.SEED, "forward"): [edge]})
        assert client.get(self._qs()).get_json()["edges"][0]["amount_usd"] == 12345.67

    def test_unpriceable_tx_is_null_not_current_estimate(self, client, monkeypatch):
        # No oracle + no stored usd_value -> null ("—"), never a current-price figure.
        monkeypatch.setattr(app_module, "_current_eth_price", lambda: 99999.0)
        edge = {**self._EDGE, "amount_eth": 2.0, "token": "ETH"}
        monkeypatch.setattr(app_module, "_trace_edge_cache", {(self.SEED, "forward"): [edge]})
        assert client.get(self._qs()).get_json()["edges"][0]["amount_usd"] is None

    # ── direction=both merges forward + backward ─────────────────────

    def test_direction_both_merges_forward_and_backward(self, client, monkeypatch):
        fwd = {**self._EDGE, "tx_hash": "0xfwd0001"}
        bwd = {**self._EDGE, "tx_hash": "0xbwd0001"}
        monkeypatch.setitem(app_module._trace_edge_cache, (self.SEED, "forward"),  [fwd])
        monkeypatch.setitem(app_module._trace_edge_cache, (self.SEED, "backward"), [bwd])
        data = client.get(self._qs(direction="both")).get_json()
        assert data["total"] == 2
        tx_hashes = {e["tx_hash"] for e in data["edges"]}
        assert "0xfwd0001" in tx_hashes
        assert "0xbwd0001" in tx_hashes

    def test_direction_both_with_only_forward_cache_returns_200(self, client, monkeypatch):
        # "both" succeeds when at least one side exists
        monkeypatch.setitem(app_module._trace_edge_cache, (self.SEED, "forward"), [self._EDGE])
        data = client.get(self._qs(direction="both")).get_json()
        assert data["total"] == 1

    # ── Malformed optional params default silently ───────────────────

    def test_malformed_page_defaults_to_1(self, client, monkeypatch):
        monkeypatch.setitem(app_module._trace_edge_cache, (self.SEED, "forward"), [self._EDGE])
        resp = client.get(self._qs() + "&page=notanumber")
        assert resp.status_code == 200
        assert resp.get_json()["page"] == 1

    def test_malformed_per_page_defaults_to_25(self, client, monkeypatch):
        monkeypatch.setitem(app_module._trace_edge_cache, (self.SEED, "forward"), [self._EDGE])
        resp = client.get(self._qs() + "&per_page=xyz")
        assert resp.status_code == 200
        assert resp.get_json()["per_page"] == 25

    # ── Repeat request returns same shape (cache is stable) ──────────

    def test_repeat_request_returns_same_shape(self, client, monkeypatch):
        monkeypatch.setitem(app_module._trace_edge_cache, (self.SEED, "forward"), [self._EDGE])
        url = self._qs()
        r1 = client.get(url).get_json()
        r2 = client.get(url).get_json()
        assert r1.keys() == r2.keys()
        assert r1["total"] == r2["total"]
        assert r1["total_eth"] == r2["total_eth"]


class TestNodeIntelligenceEndpoint:
    """GET /api/node/intelligence/<address>"""

    ADDR = "0x1234567890123456789012345678901234567890"

    _ADDR_ROW = {
        "best_label":        "Test Exchange Hot Wallet",
        "best_label_source": "manual",
        "address_type":      "exchange",
        "is_cex_wallet":     True,
        "chain":             "ethereum",
    }

    _SIG_ROW = {
        "id":           42,
        "pattern_type": "cex_withdrawal_hold",
        "severity":     "high",
        "score":        85,
        "tx_hash":      "0xsig001abc",
        "block_time":   datetime(2026, 6, 1, 12, 0, tzinfo=timezone.utc),
        "from_address": "0x1234567890123456789012345678901234567890",
        "to_address":   "0x9999000000000000000000000000000000000001",
        "amount":       10.0,
        "amount_usd":   25000.0,
    }

    _REQUIRED_KEYS = {
        "address", "label", "category", "is_sanctioned", "is_cex_wallet",
        "best_label_source", "risk_score", "risk_flags", "watchlist", "chain", "signals",
    }

    def test_static_ethereum_labels_do_not_leak_to_other_chains(self, monkeypatch):
        monkeypatch.setattr(
            app_module,
            "_KNOWN_LABELS",
            {self.ADDR.lower(): {"category": "mixer"}},
        )

        assert app_module.get_node_type(self.ADDR) != "unknown"
        assert app_module.get_node_type(self.ADDR, "polygon") == "unknown"

    def test_chain_namespaced_supplement_is_used_for_matching_chain(self, monkeypatch):
        monkeypatch.setattr(
            app_module,
            "_KNOWN_LABELS",
            {
                self.ADDR.lower(): {"category": "mixer", "label": "Ethereum Mixer"},
                f"polygon:{self.ADDR.lower()}": {
                    "category": "high_risk",
                    "label": "Polygon Risk",
                },
            },
        )

        assert app_module.get_node_type(self.ADDR, "ethereum") == "mixer"
        assert app_module.get_node_type(self.ADDR, "polygon") == "high_risk"
        assert app_module.get_node_label(self.ADDR, "polygon") == "Polygon Risk"
        assert app_module.get_node_label(self.ADDR) == "Ethereum Mixer"

    def test_known_label_helper_selects_chain_namespaced_supplement(self, monkeypatch):
        import wallet_investigator

        monkeypatch.setattr(
            wallet_investigator,
            "KNOWN_LABELS",
            {
                self.ADDR.lower(): {"label": "Ethereum label", "category": "mixer"},
                f"polygon:{self.ADDR.lower()}": {
                    "label": "Polygon label",
                    "category": "high_risk",
                },
            },
        )

        assert wallet_investigator.get_known_label(self.ADDR, "ethereum")["label"] == "Ethereum label"
        assert wallet_investigator.get_known_label(self.ADDR, "polygon")["label"] == "Polygon label"
        assert wallet_investigator.get_known_label(self.ADDR, "arbitrum") == {}

    # ── Happy path: known address in DB ─────────────────────────────

    def test_known_address_returns_200(self, client, monkeypatch):
        _patch_l2(monkeypatch, fetch_one=self._ADDR_ROW, fetch_all=[])
        resp = client.get(f"/api/node/intelligence/{self.ADDR}")
        assert resp.status_code == 200

    def test_lookup_uses_requested_chain(self, client, monkeypatch):
        _patch_l2(monkeypatch, fetch_one=self._ADDR_ROW, fetch_all=[])
        lookups = []

        def record_lookup(sql, params=None):
            lookups.append((sql, params))
            return self._ADDR_ROW

        monkeypatch.setattr(app_module.l2_db, "fetch_one", record_lookup)
        resp = client.get(f"/api/node/intelligence/{self.ADDR}?chain=polygon")
        assert resp.status_code == 200
        address_lookup = next(
            (sql, params) for sql, params in lookups
            if "FROM   addresses" in sql
        )
        assert "chain = %s" in address_lookup[0]
        assert address_lookup[1] == (self.ADDR.lower(), "polygon")

    def test_missing_address_keeps_requested_chain_for_signal_lookup(
        self, client, monkeypatch
    ):
        _patch_l2(monkeypatch, fetch_one=None, fetch_all=[])
        lookups = []

        def record_lookup(sql, params=None):
            lookups.append((sql, params))
            return []

        monkeypatch.setattr(app_module.l2_db, "fetch_all", record_lookup)
        resp = client.get(f"/api/node/intelligence/{self.ADDR}?chain=polygon")

        assert resp.status_code == 200
        assert resp.get_json()["chain"] == "polygon"
        signal_lookup = next(
            (sql, params) for sql, params in lookups
            if "FROM   signal_events" in sql
        )
        assert signal_lookup[1] == (self.ADDR.lower(), self.ADDR.lower(), "polygon")

    def test_known_address_response_contains_all_required_keys(self, client, monkeypatch):
        _patch_l2(monkeypatch, fetch_one=self._ADDR_ROW, fetch_all=[])
        data = client.get(f"/api/node/intelligence/{self.ADDR}").get_json()
        assert self._REQUIRED_KEYS <= set(data.keys())

    def test_known_address_fields_populated(self, client, monkeypatch):
        _patch_l2(monkeypatch, fetch_one=self._ADDR_ROW, fetch_all=[])
        data = client.get(f"/api/node/intelligence/{self.ADDR}").get_json()
        assert data["label"] == "Test Exchange Hot Wallet"
        assert data["category"] == "exchange"
        assert data["is_cex_wallet"] is True
        assert data["chain"] == "ethereum"
        assert data["best_label_source"] == "manual"

    # ── Unknown address: DB returns no row → graceful defaults ───────

    def test_unknown_address_returns_200_not_404(self, client, monkeypatch):
        # Handler never returns 404 for missing address — falls back to defaults
        _patch_l2(monkeypatch, fetch_one=None, fetch_all=[])
        resp = client.get(f"/api/node/intelligence/{self.ADDR}")
        assert resp.status_code == 200

    def test_unknown_address_defaults(self, client, monkeypatch):
        _patch_l2(monkeypatch, fetch_one=None, fetch_all=[])
        data = client.get(f"/api/node/intelligence/{self.ADDR}").get_json()
        assert data["label"] is None
        assert data["category"] == "unknown"
        assert data["is_cex_wallet"] is False
        assert data["chain"] == "ethereum"
        assert data["signals"] == []
        assert data["is_sanctioned"] is False

    # ── Malformed address: no format validation → still 200 ──────────

    def test_malformed_address_returns_200_not_400(self, client, monkeypatch):
        # The handler has no address-format gate: any non-empty string → 200
        _patch_l2(monkeypatch, fetch_one=None, fetch_all=[])
        resp = client.get("/api/node/intelligence/not-a-valid-hex-address")
        assert resp.status_code == 200

    def test_malformed_address_category_defaults_to_unknown(self, client, monkeypatch):
        _patch_l2(monkeypatch, fetch_one=None, fetch_all=[])
        data = client.get("/api/node/intelligence/not-a-valid-hex-address").get_json()
        assert data["category"] == "unknown"

    # ── DB error path: handler catches and returns defaults ──────────

    def test_db_error_returns_200_not_500(self, client, monkeypatch):
        def boom(sql, params=None):
            raise RuntimeError("connection refused")
        monkeypatch.setattr(app_module.l2_db, "fetch_one", boom)
        monkeypatch.setattr(app_module.l2_db, "fetch_all", boom)
        resp = client.get(f"/api/node/intelligence/{self.ADDR}")
        assert resp.status_code == 200

    def test_db_error_response_uses_defaults(self, client, monkeypatch):
        def boom(sql, params=None):
            raise RuntimeError("connection refused")
        monkeypatch.setattr(app_module.l2_db, "fetch_one", boom)
        monkeypatch.setattr(app_module.l2_db, "fetch_all", boom)
        data = client.get(f"/api/node/intelligence/{self.ADDR}").get_json()
        assert data["category"] == "unknown"
        assert data["label"] is None
        assert data["signals"] == []

    # ── Address lowercased in response ───────────────────────────────

    def test_address_normalized_to_lowercase_in_response(self, client, monkeypatch):
        _patch_l2(monkeypatch, fetch_one=None, fetch_all=[])
        mixed = "0xABCDEF1234567890abcdef1234567890ABCDEF12"
        data = client.get(f"/api/node/intelligence/{mixed}").get_json()
        assert data["address"] == mixed.lower()

    # ── Signals populated from DB ────────────────────────────────────

    def test_signals_returned_when_db_has_rows(self, client, monkeypatch):
        _patch_l2(monkeypatch, fetch_one=self._ADDR_ROW, fetch_all=[self._SIG_ROW])
        signals = client.get(f"/api/node/intelligence/{self.ADDR}").get_json()["signals"]
        assert len(signals) == 1

    def test_signal_fields_present_and_serialized(self, client, monkeypatch):
        _patch_l2(monkeypatch, fetch_one=self._ADDR_ROW, fetch_all=[self._SIG_ROW])
        sig = client.get(f"/api/node/intelligence/{self.ADDR}").get_json()["signals"][0]
        for key in ("id", "pattern_type", "severity", "score", "tx_hash",
                    "block_time", "from_address", "to_address", "amount", "amount_usd"):
            assert key in sig, f"signal missing key: {key}"
        assert sig["id"] == 42
        assert sig["score"] == 85
        # datetime is serialized to ISO string
        assert isinstance(sig["block_time"], str)
        assert "2026-06-01" in sig["block_time"]

    # ── is_sanctioned derived from address_type ──────────────────────

    def test_is_sanctioned_true_when_address_type_sanctioned(self, client, monkeypatch):
        row = {**self._ADDR_ROW, "address_type": "sanctioned"}
        _patch_l2(monkeypatch, fetch_one=row, fetch_all=[])
        data = client.get(f"/api/node/intelligence/{self.ADDR}").get_json()
        assert data["is_sanctioned"] is True
        assert "sanctioned_entity" in data["risk_flags"]

    def test_is_sanctioned_false_for_non_sanctioned_type(self, client, monkeypatch):
        _patch_l2(monkeypatch, fetch_one=self._ADDR_ROW, fetch_all=[])
        data = client.get(f"/api/node/intelligence/{self.ADDR}").get_json()
        assert data["is_sanctioned"] is False

    # ── risk_flags derived correctly ─────────────────────────────────

    def test_cex_wallet_flag_appears_in_risk_flags(self, client, monkeypatch):
        row = {**self._ADDR_ROW, "is_cex_wallet": True, "address_type": "unknown"}
        _patch_l2(monkeypatch, fetch_one=row, fetch_all=[])
        data = client.get(f"/api/node/intelligence/{self.ADDR}").get_json()
        assert "cex_deposit_wallet" in data["risk_flags"]

    def test_high_score_signal_adds_high_risk_signals_flag(self, client, monkeypatch):
        high_sig = {**self._SIG_ROW, "score": 82}
        _patch_l2(monkeypatch, fetch_one=self._ADDR_ROW, fetch_all=[high_sig])
        data = client.get(f"/api/node/intelligence/{self.ADDR}").get_json()
        assert "high_risk_signals" in data["risk_flags"]

    # ── NEW: SurfaceConfidence — 0-1 value, fallback chain address -> entity
    # -> label ────────────────────────────────────────────────────────

    def test_confidence_absent_from_old_row_shape_degrades_to_null(self, client, monkeypatch):
        # _ADDR_ROW predates the confidence/entity_id columns being selected —
        # must not KeyError, must degrade cleanly.
        _patch_l2(monkeypatch, fetch_one=self._ADDR_ROW, fetch_all=[])
        data = client.get(f"/api/node/intelligence/{self.ADDR}").get_json()
        assert data["confidence"] is None
        assert data["confidence_source"] is None

    def test_confidence_present_at_address_level(self, client, monkeypatch):
        row = {**self._ADDR_ROW, "confidence": 0.85, "entity_id": None}
        _patch_l2(monkeypatch, fetch_one=row, fetch_all=[])
        data = client.get(f"/api/node/intelligence/{self.ADDR}").get_json()
        assert data["confidence"] == 0.85
        assert data["confidence_source"] == "address"

    def test_confidence_falls_back_to_entity_when_address_confidence_null(self, client, monkeypatch):
        def fake_fetch_one(sql, params=None):
            if "FROM   addresses" in sql:
                return {**self._ADDR_ROW, "confidence": None, "entity_id": 7}
            if "FROM entities" in sql:
                return {"confidence": 0.65}
            return None
        monkeypatch.setattr(app_module.l2_db, "fetch_one", fake_fetch_one)
        monkeypatch.setattr(app_module.l2_db, "fetch_all", lambda sql, params=None: [])
        data = client.get(f"/api/node/intelligence/{self.ADDR}").get_json()
        assert data["confidence"] == 0.65
        assert data["confidence_source"] == "entity"

    def test_confidence_falls_back_to_label_when_address_and_entity_null(self, client, monkeypatch):
        def fake_fetch_one(sql, params=None):
            if "FROM   addresses" in sql:
                return {**self._ADDR_ROW, "confidence": None, "entity_id": 7}
            if "FROM entities" in sql:
                return {"confidence": None}
            if "FROM   address_labels" in sql:
                return {"confidence": 0.4}
            return None
        monkeypatch.setattr(app_module.l2_db, "fetch_one", fake_fetch_one)
        monkeypatch.setattr(app_module.l2_db, "fetch_all", lambda sql, params=None: [])
        data = client.get(f"/api/node/intelligence/{self.ADDR}").get_json()
        assert data["confidence"] == 0.4
        assert data["confidence_source"] == "label"

    def test_confidence_null_when_no_entity_and_no_label_row(self, client, monkeypatch):
        def fake_fetch_one(sql, params=None):
            if "FROM   addresses" in sql:
                return {**self._ADDR_ROW, "confidence": None, "entity_id": None}
            if "FROM   address_labels" in sql:
                return None
            return None
        monkeypatch.setattr(app_module.l2_db, "fetch_one", fake_fetch_one)
        monkeypatch.setattr(app_module.l2_db, "fetch_all", lambda sql, params=None: [])
        data = client.get(f"/api/node/intelligence/{self.ADDR}").get_json()
        assert data["confidence"] is None
        assert data["confidence_source"] is None

    def test_confidence_null_for_unknown_address(self, client, monkeypatch):
        _patch_l2(monkeypatch, fetch_one=None, fetch_all=[])
        data = client.get(f"/api/node/intelligence/{self.ADDR}").get_json()
        assert data["confidence"] is None
        assert data["confidence_source"] is None

    def test_confidence_null_on_db_error(self, client, monkeypatch):
        def boom(sql, params=None):
            raise RuntimeError("connection refused")
        monkeypatch.setattr(app_module.l2_db, "fetch_one", boom)
        monkeypatch.setattr(app_module.l2_db, "fetch_all", boom)
        data = client.get(f"/api/node/intelligence/{self.ADDR}").get_json()
        assert data["confidence"] is None
        assert data["confidence_source"] is None

    def test_entity_lookup_failure_falls_back_to_label(self, client, monkeypatch):
        # A DB error mid-chain (entity lookup) must not blow up the request —
        # it should fall through to the next tier, same as a null value would.
        def fake_fetch_one(sql, params=None):
            if "FROM   addresses" in sql:
                return {**self._ADDR_ROW, "confidence": None, "entity_id": 7}
            if "FROM entities" in sql:
                raise RuntimeError("entities table unavailable")
            if "FROM   address_labels" in sql:
                return {"confidence": 0.3}
            return None
        monkeypatch.setattr(app_module.l2_db, "fetch_one", fake_fetch_one)
        monkeypatch.setattr(app_module.l2_db, "fetch_all", lambda sql, params=None: [])
        resp = client.get(f"/api/node/intelligence/{self.ADDR}")
        assert resp.status_code == 200
        data = resp.get_json()
        assert data["confidence"] == 0.3
        assert data["confidence_source"] == "label"

    # ── NEW: EntityAliases — distinct other active labels ────────────

    @staticmethod
    def _alias_row(label, source="etherscan", confidence=0.8):
        return {"label": label, "source": source, "confidence": confidence}

    def _fake_fetch_all_aliases(self, alias_rows):
        """Dispatch fetch_all by SQL text so the alias query and the signals
        query (both fetch_all) can return different fixtures in one test —
        _patch_l2's fetch_all mock can't distinguish them (same value for
        every call), so tests that need both use this instead."""
        def fake(sql, params=None):
            if "FROM   address_labels" in sql:
                return alias_rows
            return []  # signals
        return fake

    def test_aliases_excludes_primary_and_dedupes_case_insensitively(self, client, monkeypatch):
        # primary label (via _ADDR_ROW) is "Test Exchange Hot Wallet"
        monkeypatch.setattr(app_module.l2_db, "fetch_one", lambda sql, params=None: self._ADDR_ROW)
        monkeypatch.setattr(app_module.l2_db, "fetch_all", self._fake_fetch_all_aliases([
            self._alias_row("Binance", source="etherscan", confidence=0.95),
            self._alias_row("binance", source="dune", confidence=0.90),               # case-insensitive dup of "Binance"
            self._alias_row("Binance Hot Wallet 14", source="arkham", confidence=0.85),
            self._alias_row("Test Exchange Hot Wallet", source="inferred", confidence=0.99),  # == primary -> excluded
        ]))
        data = client.get(f"/api/node/intelligence/{self.ADDR}").get_json()
        labels = [a["label"] for a in data["aliases"]]
        assert "Test Exchange Hot Wallet" not in labels
        assert labels.count("Binance") == 1
        assert "binance" not in labels  # the case-insensitive dup was collapsed, not kept as a second entry
        assert "Binance Hot Wallet 14" in labels
        assert len(data["aliases"]) == 2  # Binance + Binance Hot Wallet 14 only

    def test_alias_entries_carry_source(self, client, monkeypatch):
        monkeypatch.setattr(app_module.l2_db, "fetch_one", lambda sql, params=None: self._ADDR_ROW)
        monkeypatch.setattr(app_module.l2_db, "fetch_all", self._fake_fetch_all_aliases([
            self._alias_row("Binance", source="etherscan", confidence=0.95),
        ]))
        data = client.get(f"/api/node/intelligence/{self.ADDR}").get_json()
        assert data["aliases"] == [{"label": "Binance", "source": "etherscan"}]

    def test_aliases_preserve_query_order_after_dedup(self, client, monkeypatch):
        # The route trusts the SQL ORDER BY (confidence DESC) for priority;
        # this asserts Python-side dedup doesn't scramble that order.
        monkeypatch.setattr(app_module.l2_db, "fetch_one", lambda sql, params=None: self._ADDR_ROW)
        monkeypatch.setattr(app_module.l2_db, "fetch_all", self._fake_fetch_all_aliases([
            self._alias_row("Highest Confidence", confidence=0.99),
            self._alias_row("Middle Confidence", confidence=0.7),
            self._alias_row("Lowest Confidence", confidence=0.2),
        ]))
        data = client.get(f"/api/node/intelligence/{self.ADDR}").get_json()
        assert [a["label"] for a in data["aliases"]] == \
            ["Highest Confidence", "Middle Confidence", "Lowest Confidence"]

    def test_aliases_empty_for_single_label_address(self, client, monkeypatch):
        monkeypatch.setattr(app_module.l2_db, "fetch_one", lambda sql, params=None: self._ADDR_ROW)
        monkeypatch.setattr(app_module.l2_db, "fetch_all", self._fake_fetch_all_aliases([
            self._alias_row("Test Exchange Hot Wallet"),  # only the primary label is on file
        ]))
        data = client.get(f"/api/node/intelligence/{self.ADDR}").get_json()
        assert data["aliases"] == []

    def test_aliases_empty_when_no_labels_at_all(self, client, monkeypatch):
        _patch_l2(monkeypatch, fetch_one=self._ADDR_ROW, fetch_all=[])
        data = client.get(f"/api/node/intelligence/{self.ADDR}").get_json()
        assert data["aliases"] == []

    def test_aliases_empty_for_unknown_address(self, client, monkeypatch):
        _patch_l2(monkeypatch, fetch_one=None, fetch_all=[])
        data = client.get(f"/api/node/intelligence/{self.ADDR}").get_json()
        assert data["aliases"] == []

    def test_aliases_empty_on_db_error_not_500(self, client, monkeypatch):
        def boom(sql, params=None):
            raise RuntimeError("connection refused")
        monkeypatch.setattr(app_module.l2_db, "fetch_one", boom)
        monkeypatch.setattr(app_module.l2_db, "fetch_all", boom)
        resp = client.get(f"/api/node/intelligence/{self.ADDR}")
        assert resp.status_code == 200
        assert resp.get_json()["aliases"] == []

    def test_aliases_skip_blank_label_rows(self, client, monkeypatch):
        monkeypatch.setattr(app_module.l2_db, "fetch_one", lambda sql, params=None: self._ADDR_ROW)
        monkeypatch.setattr(app_module.l2_db, "fetch_all", self._fake_fetch_all_aliases([
            self._alias_row(""), self._alias_row("   "), self._alias_row(None),
            self._alias_row("Real Alias"),
        ]))
        data = client.get(f"/api/node/intelligence/{self.ADDR}").get_json()
        assert data["aliases"] == [{"label": "Real Alias", "source": "etherscan"}]


class TestTraceMinUsd:
    """/api/trace — min_usd threading (Deliverable 2)."""

    def _capture_cmd(self, monkeypatch):
        captured = {}
        def fake_spawn_job(cmd, meta):
            captured["cmd"] = cmd
            captured["meta"] = meta
            return "job-456"
        monkeypatch.setattr(app_module, "spawn_job", fake_spawn_job)
        return captured

    def test_min_usd_appended_when_provided(self, client, monkeypatch):
        captured = self._capture_cmd(monkeypatch)
        resp = client.post("/api/trace",
                            json={"address": "0x1234567890123456789012345678901234567890",
                                  "min_usd": 50})
        assert resp.status_code == 200
        assert captured["cmd"][7] == "50"

    def test_min_usd_empty_string_when_absent(self, client, monkeypatch):
        captured = self._capture_cmd(monkeypatch)
        resp = client.post("/api/trace",
                            json={"address": "0x1234567890123456789012345678901234567890"})
        assert resp.status_code == 200
        assert captured["cmd"][7] == ""
        assert "--start-block" in captured["cmd"]
        assert "--end-block" in captured["cmd"]
        assert "--seed-record-cap" in captured["cmd"]

    def test_cmd_arg_order_unchanged_ahead_of_min_usd(self, client, monkeypatch):
        captured = self._capture_cmd(monkeypatch)
        resp = client.post("/api/trace",
                            json={"address": "0x1234567890123456789012345678901234567890",
                                  "direction": "backward", "depth": 4, "min_eth": 0.5,
                                  "chain": "arbitrum", "min_usd": 25})
        assert resp.status_code == 200
        cmd = captured["cmd"]
        assert cmd[2:8] == [
            "0x1234567890123456789012345678901234567890",
            "backward", "4", "0.5", "arbitrum", "25",
        ]

    def test_custom_fetch_controls_are_forwarded_and_saved_in_job_metadata(
        self, client, monkeypatch
    ):
        captured = self._capture_cmd(monkeypatch)
        resp = client.post(
            "/api/trace",
            json={
                "address": "0x1234567890123456789012345678901234567890",
                "start_block": 100,
                "end_block": 200,
                "seed_record_cap": 5000,
                "trace_tokens": False,
            },
        )

        assert resp.status_code == 200
        assert captured["cmd"][-7:] == [
            "--start-block", "100",
            "--end-block", "200",
            "--seed-record-cap", "5000",
            "--no-token-tracing",
        ]
        assert captured["meta"]["start_block"] == 100
        assert captured["meta"]["end_block"] == 200
        assert captured["meta"]["seed_record_cap"] == 5000
        assert captured["meta"]["trace_tokens"] is False

    @pytest.mark.parametrize(
        ("payload", "error"),
        [
            ({"start_block": -1}, "start_block"),
            ({"end_block": "latest"}, "end_block"),
            ({"seed_record_cap": 1.5}, "seed_record_cap"),
            ({"start_block": 10, "end_block": 9}, "end_block"),
            ({"trace_tokens": "false"}, "trace_tokens"),
        ],
    )
    def test_invalid_fetch_controls_return_400(self, client, payload, error):
        payload["address"] = "0x1234567890123456789012345678901234567890"
        resp = client.post("/api/trace", json=payload)

        assert resp.status_code == 400
        assert error in resp.get_json()["error"]


class TestStateEndpoint:
    """GET/PUT /api/state/<key> — server-side durable investigation state."""

    def test_get_missing_key_404_json(self, client, monkeypatch, tmp_path):
        monkeypatch.setattr(app_module, "STATE_DIR", tmp_path)
        resp = client.get("/api/state/last_trace")
        assert resp.status_code == 404
        assert resp.is_json

    def test_put_then_get_round_trips(self, client, monkeypatch, tmp_path):
        monkeypatch.setattr(app_module, "STATE_DIR", tmp_path)
        value = {"nodes": [{"id": "0xaaa", "x": 12.5, "y": -3.0, "pinned": True}]}
        put_resp = client.put("/api/state/last_trace", json={"value": value})
        assert put_resp.status_code == 200
        assert put_resp.get_json() == {"ok": True}

        get_resp = client.get("/api/state/last_trace")
        assert get_resp.status_code == 200
        body = get_resp.get_json()
        assert body["key"] == "last_trace"
        assert body["value"] == value

    def test_state_persists_across_simulated_restart(self, client, monkeypatch, tmp_path):
        # "Restart" == a fresh read straight off disk with no in-memory state
        # carried over; the filesystem file is the only thing that survives.
        monkeypatch.setattr(app_module, "STATE_DIR", tmp_path)
        value = {"history": [{"address": "0xaaa", "ts": 1234}]}
        client.put("/api/state/investigate_history", json={"value": value})

        persisted = list(tmp_path.glob("*.json"))
        assert len(persisted) == 1
        assert json.loads(persisted[0].read_text(encoding="utf-8")) == value

        # A brand-new request cycle re-reads from disk, not from any cache.
        get_resp = client.get("/api/state/investigate_history")
        assert get_resp.get_json()["value"] == value

    def test_put_overwrites_previous_value(self, client, monkeypatch, tmp_path):
        monkeypatch.setattr(app_module, "STATE_DIR", tmp_path)
        client.put("/api/state/last_trace", json={"value": {"v": 1}})
        client.put("/api/state/last_trace", json={"value": {"v": 2}})
        resp = client.get("/api/state/last_trace")
        assert resp.get_json()["value"] == {"v": 2}

    @pytest.mark.parametrize("bad_key", [
        "../secrets", "..%2Fsecrets", "a/b", "a.b", "", " ", "a b", "a" * 129,
    ])
    def test_invalid_key_rejected(self, client, monkeypatch, tmp_path, bad_key):
        monkeypatch.setattr(app_module, "STATE_DIR", tmp_path)
        # A key containing "/" never reaches our route at all — it either
        # 404s (no matching rule) or 405s (falls through to the GET-only SPA
        # catch-all route) at the Flask routing layer. Either outcome means
        # the value is never treated as a state key, which is what matters.
        get_resp = client.get(f"/api/state/{bad_key}")
        assert get_resp.status_code in (400, 404, 405)
        put_resp = client.put(f"/api/state/{bad_key}", json={"value": {"x": 1}})
        assert put_resp.status_code in (400, 404, 405)
        # Nothing should have been written to disk for any rejected key.
        assert list(tmp_path.glob("*.json")) == []

    def test_put_missing_value_field_400_json(self, client, monkeypatch, tmp_path):
        monkeypatch.setattr(app_module, "STATE_DIR", tmp_path)
        resp = client.put("/api/state/last_trace", json={"nope": 1})
        assert resp.status_code == 400
        assert resp.is_json

    def test_traversal_key_cannot_escape_state_dir(self, client, monkeypatch, tmp_path):
        monkeypatch.setattr(app_module, "STATE_DIR", tmp_path)
        outside = tmp_path.parent / "escaped.json"
        resp = client.put("/api/state/..%2f..%2fescaped", json={"value": {"x": 1}})
        assert resp.status_code in (400, 404, 405)
        assert not outside.exists()


class TestInvestigateResultEndpoint:
    """GET /api/investigate/result/<job_id> — structured ScoreCard data,
    read from the investigation_summary.json artifact (StructuredReport)."""

    ADDR = "0xfeaeb8ddf11adf7c5209ae09cd42dff290cd8911"
    JOB_ID = "job-summary-1"
    SHORT = f"{ADDR[:8]}...{ADDR[-4:]}"

    def _seed_job(self, monkeypatch):
        monkeypatch.setitem(app_module.jobs, self.JOB_ID, {"address": self.ADDR})

    def test_unknown_job_404_json(self, client):
        resp = client.get("/api/investigate/result/no-such-job")
        assert resp.status_code == 404
        assert resp.is_json
        assert "error" in resp.get_json()

    def test_known_job_no_artifact_yet_404_json(self, client, monkeypatch, tmp_path):
        self._seed_job(monkeypatch)
        monkeypatch.setattr(app_module, "PROJECT_DIR", tmp_path)
        resp = client.get(f"/api/investigate/result/{self.JOB_ID}")
        assert resp.status_code == 404
        assert resp.is_json
        assert "error" in resp.get_json()

    def test_returns_summary_json_when_present(self, client, monkeypatch, tmp_path):
        self._seed_job(monkeypatch)
        monkeypatch.setattr(app_module, "PROJECT_DIR", tmp_path)
        out_dir = tmp_path / self.SHORT
        out_dir.mkdir(parents=True)
        summary = {
            "schema_version": 1, "address": self.ADDR, "chain": "ethereum",
            "native_token": "ETH", "identity": {"balance_eth": 1.5},
            "risk_flags": [{"rule": "LOW_NONCE", "severity": "medium", "evidence": "x"}],
            "sanctioned": False,
        }
        (out_dir / "investigation_summary.json").write_text(json.dumps(summary), encoding="utf-8")

        resp = client.get(f"/api/investigate/result/{self.JOB_ID}")
        assert resp.status_code == 200
        assert resp.is_json
        assert resp.get_json() == summary

    def test_corrupt_artifact_404_json_not_500(self, client, monkeypatch, tmp_path):
        self._seed_job(monkeypatch)
        monkeypatch.setattr(app_module, "PROJECT_DIR", tmp_path)
        out_dir = tmp_path / self.SHORT
        out_dir.mkdir(parents=True)
        (out_dir / "investigation_summary.json").write_text("{not valid json", encoding="utf-8")

        resp = client.get(f"/api/investigate/result/{self.JOB_ID}")
        assert resp.status_code == 404
        assert resp.is_json


class TestInvestigateResultByAddressEndpoint:
    """GET /api/investigate/result/by-address/<address> — regression coverage
    for the restart-survival fix: api_investigate_result() (job_id-keyed)
    depends on the in-memory `jobs` dict, which is empty after a server
    restart, so a job_id from the durable investigate history 404s even
    though investigation_summary.json is still on disk. This route reads
    the artifact straight off disk, independent of `jobs` entirely."""

    ADDR = "0xfeaeb8ddf11adf7c5209ae09cd42dff290cd8911"
    SHORT = f"{ADDR[:8]}...{ADDR[-4:]}"

    def test_invalid_address_400_json(self, client):
        resp = client.get("/api/investigate/result/by-address/not-an-address")
        assert resp.status_code == 400
        assert resp.is_json

    def test_no_summary_on_disk_returns_200_null_not_404(self, client, monkeypatch, tmp_path):
        # Never-investigated is the *expected* common case here (CompareTab
        # calls this for arbitrary addresses) — must not come back as an
        # HTTP error, or the browser logs a console error for every miss.
        monkeypatch.setattr(app_module, "PROJECT_DIR", tmp_path)
        resp = client.get(f"/api/investigate/result/by-address/{self.ADDR}")
        assert resp.status_code == 200
        assert resp.is_json
        assert resp.get_json() is None

    def test_returns_summary_with_no_jobs_dict_entry_at_all(self, client, monkeypatch, tmp_path):
        # The key regression case: simulate a server restart by asserting
        # this address has no entry anywhere in `jobs` (it's empty by
        # default in the fixture) and the summary is still found by address.
        assert self.ADDR not in app_module.jobs
        monkeypatch.setattr(app_module, "PROJECT_DIR", tmp_path)
        out_dir = tmp_path / self.SHORT
        out_dir.mkdir(parents=True)
        summary = {
            "schema_version": 1, "address": self.ADDR, "chain": "ethereum",
            "native_token": "ETH", "identity": {"balance_eth": 1.5},
            "risk_flags": [], "sanctioned": False,
        }
        (out_dir / "investigation_summary.json").write_text(json.dumps(summary), encoding="utf-8")

        resp = client.get(f"/api/investigate/result/by-address/{self.ADDR}")
        assert resp.status_code == 200
        assert resp.is_json
        assert resp.get_json() == summary

    def test_corrupt_artifact_returns_200_null_not_error(self, client, monkeypatch, tmp_path):
        monkeypatch.setattr(app_module, "PROJECT_DIR", tmp_path)
        out_dir = tmp_path / self.SHORT
        out_dir.mkdir(parents=True)
        (out_dir / "investigation_summary.json").write_text("{not valid json", encoding="utf-8")

        resp = client.get(f"/api/investigate/result/by-address/{self.ADDR}")
        assert resp.status_code == 200
        assert resp.get_json() is None


class TestInvestigateStatusEndpoint:
    """GET /api/investigate/status/<job_id> — precise running/done/error
    signal for a job, straight from the in-memory `jobs` dict. Needed
    because polling result/by-address alone can't distinguish "still
    running" from "failed" (both read back as a missing summary file)."""

    ADDR = "0xfeaeb8ddf11adf7c5209ae09cd42dff290cd8911"
    JOB_ID = "job-status-1"

    def _seed_job(self, monkeypatch, status):
        monkeypatch.setitem(app_module.jobs, self.JOB_ID,
                             {"address": self.ADDR, "status": status})

    def test_unknown_job_404_json(self, client):
        resp = client.get("/api/investigate/status/no-such-job")
        assert resp.status_code == 404
        assert resp.is_json
        assert "error" in resp.get_json()

    def test_running_job_reports_running(self, client, monkeypatch):
        self._seed_job(monkeypatch, "running")
        resp = client.get(f"/api/investigate/status/{self.JOB_ID}")
        assert resp.status_code == 200
        data = resp.get_json()
        assert data["status"] == "running"
        assert data["address"] == self.ADDR

    def test_done_job_reports_done(self, client, monkeypatch):
        self._seed_job(monkeypatch, "done")
        resp = client.get(f"/api/investigate/status/{self.JOB_ID}")
        assert resp.status_code == 200
        assert resp.get_json()["status"] == "done"

    def test_error_job_reports_error(self, client, monkeypatch):
        self._seed_job(monkeypatch, "error")
        resp = client.get(f"/api/investigate/status/{self.JOB_ID}")
        assert resp.status_code == 200
        assert resp.get_json()["status"] == "error"

    def test_cancelled_job_reports_cancelled(self, client, monkeypatch):
        self._seed_job(monkeypatch, "cancelled")
        resp = client.get(f"/api/investigate/status/{self.JOB_ID}")
        assert resp.status_code == 200
        assert resp.get_json()["status"] == "cancelled"


class TestActiveCaseStateEndpoint:
    """GET /api/state/active_case — must never surface as an HTTP 404, even
    though it uses the same on-disk mechanism as the generic /api/state/<key>
    route. "No active case yet" is the expected startup state, not an error;
    a real 404 makes the browser log a console error for a normal page load
    that no frontend .catch() can suppress (it happens at the network layer).
    This route intentionally shadows the generic <key> route for this one
    path (Werkzeug prioritizes the static segment) without touching the
    generic route's 404-for-unset contract used by every other state key."""

    def test_unset_returns_200_null_not_404(self, client, monkeypatch, tmp_path):
        monkeypatch.setattr(app_module, "STATE_DIR", tmp_path)
        resp = client.get("/api/state/active_case")
        assert resp.status_code == 200
        assert resp.is_json
        assert resp.get_json() == {"key": "active_case", "value": None}

    def test_put_then_get_round_trips_200(self, client, monkeypatch, tmp_path):
        monkeypatch.setattr(app_module, "STATE_DIR", tmp_path)
        value = {"id": 3, "title": "Functional audit seed case"}
        put_resp = client.put("/api/state/active_case", json={"value": value})
        assert put_resp.status_code == 200

        get_resp = client.get("/api/state/active_case")
        assert get_resp.status_code == 200
        assert get_resp.get_json() == {"key": "active_case", "value": value}

    def test_other_state_keys_still_404_when_unset(self, client, monkeypatch, tmp_path):
        # The active_case special-case must not leak into the generic route.
        monkeypatch.setattr(app_module, "STATE_DIR", tmp_path)
        resp = client.get("/api/state/last_trace")
        assert resp.status_code == 404

    def test_corrupt_active_case_file_returns_200_null_not_error(self, client, monkeypatch, tmp_path):
        monkeypatch.setattr(app_module, "STATE_DIR", tmp_path)
        tmp_path.mkdir(parents=True, exist_ok=True)
        (tmp_path / "active_case.json").write_text("{not valid json", encoding="utf-8")
        resp = client.get("/api/state/active_case")
        assert resp.status_code == 200
        assert resp.get_json() == {"key": "active_case", "value": None}


class TestCasesListEndpoint:
    """GET /api/cases — list all cases, newest first."""

    def test_l2_unavailable_returns_service_unavailable_not_empty_cases(
        self, client, monkeypatch
    ):
        monkeypatch.setattr(app_module, "L2_AVAILABLE", False)
        fetch_all = MagicMock(return_value=[{"id": 1, "title": "should not appear"}])
        monkeypatch.setattr(app_module.l2_db, "fetch_all", fetch_all)
        resp = client.get("/api/cases")
        assert resp.status_code == 503
        assert resp.get_json() == {"error": "Case storage is unavailable"}
        fetch_all.assert_not_called()

    def test_active_cases_are_filtered_from_archived_cases(self, client, monkeypatch):
        fetch_all = MagicMock(return_value=[])
        monkeypatch.setattr(app_module.l2_db, "fetch_all", fetch_all)
        response = client.get("/api/cases")
        assert response.status_code == 200
        assert "archived_at IS NULL" in fetch_all.call_args.args[0]

    def test_archived_filter_returns_only_archived_cases(self, client, monkeypatch):
        fetch_all = MagicMock(return_value=[])
        monkeypatch.setattr(app_module.l2_db, "fetch_all", fetch_all)
        response = client.get("/api/cases?archived=true")
        assert response.status_code == 200
        assert "archived_at IS NOT NULL" in fetch_all.call_args.args[0]

    def test_invalid_archived_filter_is_rejected(self, client):
        response = client.get("/api/cases?archived=maybe")
        assert response.status_code == 400


class TestCaseArchiveEndpoints:
    CASE_ID = 19

    def _case(self, archived_at=None):
        return {
            "id": self.CASE_ID,
            "title": "Investigative case",
            "archived_at": archived_at,
        }

    def test_archive_is_reversible_and_preserves_case_row(self, client, monkeypatch):
        row = self._case(archived_at=datetime(2026, 10, 1, tzinfo=timezone.utc))
        cur, conn = _patch_l2_insert(
            monkeypatch, fetch_one=row, fetchone_side_effect=[(None,)]
        )
        response = client.post(f"/api/cases/{self.CASE_ID}/archive")
        assert response.status_code == 200
        assert response.get_json()["archived_at"] is not None
        sql_calls = [call.args[0] for call in cur.execute.call_args_list]
        assert any("UPDATE cases SET archived_at" in sql for sql in sql_calls)
        assert any("INSERT INTO case_audit_events" in sql for sql in sql_calls)
        conn.commit.assert_called_once()

    def test_restore_clears_archive_marker(self, client, monkeypatch):
        row = self._case(archived_at=None)
        archived_at = datetime(2026, 10, 1, tzinfo=timezone.utc)
        cur, conn = _patch_l2_insert(
            monkeypatch, fetch_one=row, fetchone_side_effect=[(archived_at,)]
        )
        response = client.post(f"/api/cases/{self.CASE_ID}/restore")
        assert response.status_code == 200
        assert response.get_json()["archived_at"] is None
        sql_calls = [call.args[0] for call in cur.execute.call_args_list]
        assert any("SET archived_at = NULL" in sql for sql in sql_calls)
        assert any("INSERT INTO case_audit_events" in sql for sql in sql_calls)
        conn.commit.assert_called_once()

    def test_archive_returns_not_found_for_missing_case(self, client, monkeypatch):
        _patch_l2_insert(monkeypatch, fetchone_side_effect=[None])
        response = client.post(f"/api/cases/{self.CASE_ID}/archive")
        assert response.status_code == 404


class TestCaseCreationEndpoint:
    def test_create_rejects_non_object_json(self, client):
        response = client.post("/api/cases", json=["not", "an", "object"])
        assert response.status_code == 400
        assert response.get_json()["error"] == "request body must be a JSON object"

    def test_create_accepts_complete_case_metadata(self, client, monkeypatch):
        created = {
            "id": 31,
            "title": "Exchange tracing",
            "description": "Follow the funds",
            "seed_address": "0xabcdef1234567890abcdef1234567890abcdef12",
            "seed_chain": "polygon",
            "priority": "HIGH",
            "notes": "Initial lead",
        }
        cur, conn = _patch_l2_insert(monkeypatch, fetch_one=created, new_id=31)
        response = client.post("/api/cases", json={
            "title": "Exchange tracing",
            "description": "Follow the funds",
            "seed_address": "0xABCDEF1234567890abcdef1234567890ABCDEF12",
            "seed_chain": " Polygon ",
            "priority": "HIGH",
            "notes": "Initial lead",
        })
        assert response.status_code == 201
        assert response.get_json()["seed_chain"] == "polygon"
        insert_sql, params = next(
            call.args for call in cur.execute.call_args_list
            if "INSERT INTO cases" in call.args[0]
        )
        assert "seed_chain" in insert_sql
        assert params["seed_address"] == created["seed_address"]
        assert params["seed_chain"] == "polygon"
        audit_call = next(
            call for call in cur.execute.call_args_list
            if "INSERT INTO case_audit_events" in call.args[0]
        )
        assert audit_call.args[1][1] == "case_created"
        assert conn.commit.call_count == 1

    def test_create_rejects_invalid_seed_address(self, client):
        response = client.post("/api/cases", json={
            "title": "Invalid seed",
            "seed_address": "not-an-address",
        })
        assert response.status_code == 400

    def test_create_rejects_unsupported_seed_chain(self, client):
        response = client.post("/api/cases", json={
            "title": "Unsupported chain",
            "seed_chain": "not-a-chain",
        })
        assert response.status_code == 400
        assert "seed_chain" in response.get_json()["error"]

    def test_create_rejects_non_string_title(self, client):
        response = client.post("/api/cases", json={"title": ["bad"]})
        assert response.status_code == 400
        assert response.get_json()["error"] == "title must be a string"


class TestCaseMetadataEndpoint:
    CASE_ID = 12
    ADDRESS = "0xABCDEF1234567890abcdef1234567890ABCDEF12"

    def test_patch_rejects_non_object_json(self, client):
        response = client.patch(f"/api/cases/{self.CASE_ID}", json=["bad"])
        assert response.status_code == 400
        assert response.get_json()["error"] == "request body must be a JSON object"

    def test_seed_chain_and_case_fields_are_patchable(self, client, monkeypatch):
        updated = {
            "id": self.CASE_ID,
            "title": "Updated case",
            "description": "Context",
            "seed_address": self.ADDRESS.lower(),
            "seed_chain": "arbitrum",
            "priority": "HIGH",
            "status": "awaiting_action",
            "archived_at": None,
        }
        current_row = (
            "Old title", "Old context", self.ADDRESS.lower(), "ethereum",
            "open", "REVIEW", None, None,
        )
        cur, _ = _patch_l2_insert(
            monkeypatch,
            fetch_one=updated,
            fetchone_side_effect=[current_row],
        )
        response = client.patch(f"/api/cases/{self.CASE_ID}", json={
            "title": "Updated case",
            "description": " Context ",
            "seed_address": self.ADDRESS,
            "seed_chain": " Arbitrum ",
            "priority": "HIGH",
            "status": "awaiting_action",
        })
        assert response.status_code == 200
        assert response.get_json()["seed_chain"] == "arbitrum"
        update_call = next(
            call for call in cur.execute.call_args_list
            if call.args[0].startswith("UPDATE cases SET")
        )
        params = update_call.args[1]
        assert params["seed_address"] == self.ADDRESS.lower()
        assert params["seed_chain"] == "arbitrum"
        audit_call = next(
            call for call in cur.execute.call_args_list
            if "INSERT INTO case_audit_events" in call.args[0]
        )
        changes = json.loads(audit_call.args[1][2])["changes"]
        assert changes["title"] == {"before": "Old title", "after": "Updated case"}

    def test_invalid_seed_address_is_rejected(self, client):
        response = client.patch(f"/api/cases/{self.CASE_ID}", json={"seed_address": "not-an-address"})
        assert response.status_code == 400

    def test_unsupported_seed_chain_is_rejected(self, client):
        response = client.patch(
            f"/api/cases/{self.CASE_ID}", json={"seed_chain": "not-a-chain"}
        )
        assert response.status_code == 400
        assert "seed_chain" in response.get_json()["error"]

    def test_archived_case_metadata_is_read_only(self, client, monkeypatch):
        archived_at = datetime(2026, 10, 1, tzinfo=timezone.utc)
        cur, conn = _patch_l2_insert(
            monkeypatch,
            fetchone_side_effect=[(
                "Old title", None, None, None, "open", "REVIEW", None, archived_at
            )],
        )
        response = client.patch(f"/api/cases/{self.CASE_ID}", json={"title": "new title"})
        assert response.status_code == 409
        assert cur.execute.call_count == 1
        conn.commit.assert_not_called()


class TestCaseArtifactsEndpoint:
    """POST/GET /api/cases/<id>/artifacts — trace_snapshot, signal,
    address_label, note. The phase-1 gate that rejected everything except
    trace_snapshot is gone; each type now has its own validation
    (see _validate_artifact_payload in dashboard/app.py)."""

    CASE_ID = 5
    ADDR = "0xABCDEF1234567890abcdef1234567890ABCDEF12"

    def _artifact_row(self, **overrides):
        row = {
            "id": 101, "case_id": self.CASE_ID, "artifact_type": "note",
            "ref_id": None, "payload": {"text": "hello"},
            "created_at": datetime(2026, 6, 1, 12, 0, tzinfo=timezone.utc),
        }
        row.update(overrides)
        return row

    def _post(self, client, body):
        return client.post(f"/api/cases/{self.CASE_ID}/artifacts", json=body)

    def test_create_rejects_non_object_json(self, client):
        response = client.post(
            f"/api/cases/{self.CASE_ID}/artifacts",
            json=["not", "an", "object"],
        )
        assert response.status_code == 400
        assert response.get_json()["error"] == "request body must be a JSON object"

    def _web_evidence_payload(self, **overrides):
        payload = {
            "evidence_id": "11111111-1111-4111-8111-111111111111",
            "chain": "ethereum",
            "title": "Wallet incident report",
            "source_url": "https://news.example/report",
            "source_domain": "news.example",
            "source_type": {"code": "established_journalism", "label": "Established journalism"},
            "relevance": {"code": "direct", "label": "Direct mention"},
            "snippet": "The report mentions the investigated address.",
            "claim_status": "reported",
        }
        payload.update(overrides)
        return payload

    # ── case not found / unknown type ────────────────────────────────

    def test_case_not_found_404(self, client, monkeypatch):
        _patch_l2_insert(monkeypatch, fetch_one=None)
        resp = self._post(client, {"artifact_type": "note", "payload": {"text": "hi"}})
        assert resp.status_code == 404

    def test_archived_case_rejects_new_artifacts(self, client, monkeypatch):
        archived_case = {"archived_at": datetime(2026, 10, 1, tzinfo=timezone.utc)}
        _patch_l2_insert(monkeypatch, fetch_one=archived_case)
        resp = self._post(client, {"artifact_type": "note", "payload": {"text": "hi"}})
        assert resp.status_code == 409

    def test_unknown_artifact_type_400(self, client, monkeypatch):
        _patch_l2_insert(monkeypatch, fetch_one={"exists": True})
        resp = self._post(client, {"artifact_type": "bogus", "payload": {}})
        assert resp.status_code == 400
        assert "artifact_type" in resp.get_json()["error"]

    def test_web_evidence_requires_reported_status(self):
        payload = self._web_evidence_payload(claim_status="verified")
        ref_id, error = app_module._validate_artifact_payload(
            "web_evidence", payload, self.ADDR
        )
        assert ref_id == self.ADDR
        assert "reported" in error

    def test_web_evidence_rejects_non_http_source_url(self):
        payload = self._web_evidence_payload(source_url="javascript:alert(1)")
        _, error = app_module._validate_artifact_payload(
            "web_evidence", payload, self.ADDR
        )
        assert "http or https" in error

    def test_workflow_artifact_rejects_unsupported_chain(self):
        _, error = app_module._validate_artifact_payload(
            "investigation_result",
            {"address": self.ADDR, "chain": "not-a-chain"},
            "job-1",
        )
        assert "payload.chain" in error

    def test_web_evidence_attaches_saved_reported_record_and_links_case(
        self, client, monkeypatch
    ):
        artifact = self._artifact_row(
            artifact_type="web_evidence",
            ref_id=self.ADDR.lower(),
            payload=self._web_evidence_payload(),
        )
        cur, conn = _patch_l2_insert(monkeypatch, fetch_one=artifact, new_id=123)
        monkeypatch.setattr(
            app_module.l2_db,
            "fetch_one",
            MagicMock(side_effect=[
                {"exists": True},
                {"available": True},
                artifact,
            ]),
        )
        cur.fetchone.side_effect = [
            (
                "11111111-1111-4111-8111-111111111111",
                "https://news.example/report",
                self._web_evidence_payload(),
            ),
            (123,),
        ]

        response = self._post(client, {
            "artifact_type": "web_evidence",
            "ref_id": self.ADDR,
            "payload": self._web_evidence_payload(title="Client-supplied altered title"),
        })

        assert response.status_code == 201
        assert response.get_json()["artifact_type"] == "web_evidence"
        assert response.get_json()["payload"]["title"] == "Wallet incident report"
        assert response.get_json()["payload"]["claim_status"] == "reported"
        assert cur.execute.call_count == 3
        assert "INSERT INTO evidence_links" in cur.execute.call_args.args[0]
        assert cur.execute.call_args.args[1] == (
            "11111111-1111-4111-8111-111111111111",
            str(self.CASE_ID),
        )
        conn.commit.assert_called_once()

    # ── note ────────────────────────────────────────────────────────

    def test_note_creates_successfully(self, client, monkeypatch):
        row = self._artifact_row(artifact_type="note", ref_id=None,
                                  payload={"text": "Suspicious pattern noticed"})
        _patch_l2_insert(monkeypatch, fetch_one=row)
        resp = self._post(client, {"artifact_type": "note",
                                    "payload": {"text": "Suspicious pattern noticed"}})
        assert resp.status_code == 201
        data = resp.get_json()
        assert data["artifact_type"] == "note"
        assert data["payload"]["text"] == "Suspicious pattern noticed"

    def test_note_missing_text_400(self, client, monkeypatch):
        _patch_l2_insert(monkeypatch, fetch_one={"exists": True})
        resp = self._post(client, {"artifact_type": "note", "payload": {}})
        assert resp.status_code == 400
        assert "text" in resp.get_json()["error"]

    def test_note_blank_text_400(self, client, monkeypatch):
        _patch_l2_insert(monkeypatch, fetch_one={"exists": True})
        resp = self._post(client, {"artifact_type": "note", "payload": {"text": "   "}})
        assert resp.status_code == 400

    def test_note_missing_payload_400(self, client, monkeypatch):
        _patch_l2_insert(monkeypatch, fetch_one={"exists": True})
        resp = self._post(client, {"artifact_type": "note"})
        assert resp.status_code == 400
        assert "payload" in resp.get_json()["error"]

    # ── NEW: NodeTxAnnotations — note with ref_id + tags + target_type ──

    def test_node_annotation_creates_successfully(self, client, monkeypatch):
        row = self._artifact_row(
            artifact_type="note", ref_id=self.ADDR.lower(),
            payload={"text": "Known mixer deposit wallet", "tags": ["mixer", "high-risk"], "target_type": "node"},
        )
        _patch_l2_insert(monkeypatch, fetch_one=row)
        resp = self._post(client, {
            "artifact_type": "note", "ref_id": self.ADDR,
            "payload": {"text": "Known mixer deposit wallet", "tags": ["mixer", "high-risk"], "target_type": "node"},
        })
        assert resp.status_code == 201
        data = resp.get_json()
        assert data["ref_id"] == self.ADDR.lower()
        assert data["payload"]["tags"] == ["mixer", "high-risk"]
        assert data["payload"]["target_type"] == "node"

    def test_transaction_annotation_creates_successfully(self, client, monkeypatch):
        row = self._artifact_row(
            artifact_type="note", ref_id="0xtxhash001",
            payload={"text": "Large withdrawal right before the hack", "tags": ["timing"], "target_type": "transaction"},
        )
        _patch_l2_insert(monkeypatch, fetch_one=row)
        resp = self._post(client, {
            "artifact_type": "note", "ref_id": "0xtxhash001",
            "payload": {"text": "Large withdrawal right before the hack", "tags": ["timing"], "target_type": "transaction"},
        })
        assert resp.status_code == 201
        data = resp.get_json()
        assert data["ref_id"] == "0xtxhash001"
        assert data["payload"]["target_type"] == "transaction"

    def test_note_non_string_tag_400(self, client, monkeypatch):
        _patch_l2_insert(monkeypatch, fetch_one={"exists": True})
        resp = self._post(client, {
            "artifact_type": "note",
            "payload": {"text": "note", "tags": ["mixer", 42]},
        })
        assert resp.status_code == 400
        assert "tags" in resp.get_json()["error"]

    def test_note_tags_not_a_list_400(self, client, monkeypatch):
        _patch_l2_insert(monkeypatch, fetch_one={"exists": True})
        resp = self._post(client, {
            "artifact_type": "note",
            "payload": {"text": "note", "tags": "mixer"},
        })
        assert resp.status_code == 400
        assert "tags" in resp.get_json()["error"]

    def test_note_empty_tags_list_ok(self, client, monkeypatch):
        row = self._artifact_row(artifact_type="note", payload={"text": "note", "tags": []})
        _patch_l2_insert(monkeypatch, fetch_one=row)
        resp = self._post(client, {"artifact_type": "note", "payload": {"text": "note", "tags": []}})
        assert resp.status_code == 201

    def test_note_invalid_target_type_400(self, client, monkeypatch):
        _patch_l2_insert(monkeypatch, fetch_one={"exists": True})
        resp = self._post(client, {
            "artifact_type": "note",
            "payload": {"text": "note", "target_type": "wallet"},
        })
        assert resp.status_code == 400
        assert "target_type" in resp.get_json()["error"]

    def test_note_without_tags_or_target_type_still_works(self, client, monkeypatch):
        # Plain case-level note (existing CasesTab "Add note" affordance) —
        # tags/target_type are optional, must keep working exactly as before.
        row = self._artifact_row(artifact_type="note", ref_id=None, payload={"text": "plain case note"})
        _patch_l2_insert(monkeypatch, fetch_one=row)
        resp = self._post(client, {"artifact_type": "note", "payload": {"text": "plain case note"}})
        assert resp.status_code == 201
        assert "tags" not in resp.get_json()["payload"]

    # ── address_label ───────────────────────────────────────────────

    def test_address_label_creates_successfully(self, client, monkeypatch):
        row = self._artifact_row(
            artifact_type="address_label", ref_id=self.ADDR.lower(),
            payload={"label": "Binance Hot Wallet", "category": "exchange", "confidence": 0.9},
        )
        _patch_l2_insert(monkeypatch, fetch_one=row)
        resp = self._post(client, {
            "artifact_type": "address_label", "ref_id": self.ADDR,
            "payload": {"label": "Binance Hot Wallet", "category": "exchange", "confidence": 0.9},
        })
        assert resp.status_code == 201
        data = resp.get_json()
        assert data["ref_id"] == self.ADDR.lower()  # normalized lowercase
        assert data["payload"]["label"] == "Binance Hot Wallet"

    def test_address_label_invalid_ref_id_400(self, client, monkeypatch):
        _patch_l2_insert(monkeypatch, fetch_one={"exists": True})
        resp = self._post(client, {
            "artifact_type": "address_label", "ref_id": "not-an-address",
            "payload": {"label": "Binance"},
        })
        assert resp.status_code == 400
        assert "ref_id" in resp.get_json()["error"]

    def test_address_label_missing_ref_id_400(self, client, monkeypatch):
        _patch_l2_insert(monkeypatch, fetch_one={"exists": True})
        resp = self._post(client, {"artifact_type": "address_label", "payload": {"label": "Binance"}})
        assert resp.status_code == 400

    def test_address_label_missing_label_400(self, client, monkeypatch):
        _patch_l2_insert(monkeypatch, fetch_one={"exists": True})
        resp = self._post(client, {"artifact_type": "address_label", "ref_id": self.ADDR, "payload": {}})
        assert resp.status_code == 400
        assert "label" in resp.get_json()["error"]

    def test_address_label_bad_confidence_400(self, client, monkeypatch):
        _patch_l2_insert(monkeypatch, fetch_one={"exists": True})
        resp = self._post(client, {
            "artifact_type": "address_label", "ref_id": self.ADDR,
            "payload": {"label": "Binance", "confidence": 1.5},
        })
        assert resp.status_code == 400
        assert "confidence" in resp.get_json()["error"]

    # ── signal ──────────────────────────────────────────────────────

    def test_signal_creates_successfully(self, client, monkeypatch):
        row = self._artifact_row(artifact_type="signal", ref_id="0xsig001",
                                  payload={"pattern_type": "cex_withdrawal_hold", "score": 85})
        _patch_l2_insert(monkeypatch, fetch_one=row)
        resp = self._post(client, {
            "artifact_type": "signal", "ref_id": "0xsig001",
            "payload": {"pattern_type": "cex_withdrawal_hold", "score": 85},
        })
        assert resp.status_code == 201
        data = resp.get_json()
        assert data["ref_id"] == "0xsig001"
        assert data["payload"]["score"] == 85

    def test_signal_missing_ref_id_400(self, client, monkeypatch):
        _patch_l2_insert(monkeypatch, fetch_one={"exists": True})
        resp = self._post(client, {"artifact_type": "signal", "payload": {"score": 85}})
        assert resp.status_code == 400
        assert "ref_id" in resp.get_json()["error"]

    def test_signal_empty_payload_400(self, client, monkeypatch):
        _patch_l2_insert(monkeypatch, fetch_one={"exists": True})
        resp = self._post(client, {"artifact_type": "signal", "ref_id": "0xsig001", "payload": {}})
        assert resp.status_code == 400
        assert "payload" in resp.get_json()["error"]

    # ── trace_snapshot (regression — must still work unchanged) ──────

    def test_trace_snapshot_still_works(self, client, monkeypatch):
        row = self._artifact_row(artifact_type="trace_snapshot", ref_id=None,
                                  payload={"address": self.ADDR, "direction": "forward", "depth": 2})
        _patch_l2_insert(monkeypatch, fetch_one=row)
        resp = self._post(client, {
            "artifact_type": "trace_snapshot",
            "payload": {"address": self.ADDR, "direction": "forward", "depth": 2},
        })
        assert resp.status_code == 201
        assert resp.get_json()["artifact_type"] == "trace_snapshot"

    def test_trace_snapshot_missing_address_400(self, client, monkeypatch):
        _patch_l2_insert(monkeypatch, fetch_one={"exists": True})
        resp = self._post(client, {"artifact_type": "trace_snapshot", "payload": {"direction": "forward"}})
        assert resp.status_code == 400
        assert "address" in resp.get_json()["error"]

    @pytest.mark.parametrize("artifact_type", [
        "monitor_alert", "triage_result", "investigation_result",
    ])
    def test_workflow_artifact_requires_chain_and_address(self, client, monkeypatch, artifact_type):
        payload = {"address": self.ADDR, "chain": "ethereum"}
        for invalid in ({"address": self.ADDR}, {"chain": "ethereum"}):
            _patch_l2_insert(monkeypatch, fetch_one={"exists": True})
            resp = self._post(client, {
                "artifact_type": artifact_type, "ref_id": "source-1", "payload": invalid,
            })
            assert resp.status_code == 400
        normalized_payload = {"address": self.ADDR.lower(), "chain": "ethereum"}
        row = self._artifact_row(
            artifact_type=artifact_type, ref_id="source-1", payload=normalized_payload,
        )
        cur, _ = _patch_l2_insert(monkeypatch, fetch_one=row)
        resp = self._post(client, {
            "artifact_type": artifact_type, "ref_id": "source-1", "payload": payload,
        })
        assert resp.status_code == 201
        assert resp.get_json()["payload"] == normalized_payload
        insert_params = cur.execute.call_args.args[1]
        assert insert_params[1] == artifact_type
        assert insert_params[2] == "source-1"
        assert json.loads(insert_params[3]) == normalized_payload

    @pytest.mark.parametrize("artifact_type", [
        "monitor_alert", "triage_result", "investigation_result",
    ])
    def test_workflow_artifact_normalizes_chain_and_rejects_bad_address(
        self, client, monkeypatch, artifact_type,
    ):
        _patch_l2_insert(monkeypatch, fetch_one={"exists": True})
        bad = self._post(client, {
            "artifact_type": artifact_type,
            "ref_id": "source-1",
            "payload": {"address": "not-an-address", "chain": "Ethereum"},
        })
        assert bad.status_code == 400

    # ── list endpoint: mixed types + filter ───────────────────────────

    def test_list_returns_mixed_types(self, client, monkeypatch):
        rows = [
            self._artifact_row(id=1, artifact_type="trace_snapshot", payload={"address": self.ADDR}),
            self._artifact_row(id=2, artifact_type="note", payload={"text": "hi"}),
            self._artifact_row(id=3, artifact_type="signal", ref_id="0xsig", payload={"score": 90}),
        ]
        _patch_l2(monkeypatch, fetch_one={"exists": True}, fetch_all=rows)
        resp = client.get(f"/api/cases/{self.CASE_ID}/artifacts")
        assert resp.status_code == 200
        data = resp.get_json()
        assert data["count"] == 3
        types = {a["artifact_type"] for a in data["artifacts"]}
        assert types == {"trace_snapshot", "note", "signal"}

    def test_list_filter_by_artifact_type(self, client, monkeypatch):
        rows = [self._artifact_row(id=2, artifact_type="note", payload={"text": "hi"})]
        _patch_l2(monkeypatch, fetch_one={"exists": True}, fetch_all=rows)
        resp = client.get(f"/api/cases/{self.CASE_ID}/artifacts?artifact_type=note")
        assert resp.status_code == 200
        data = resp.get_json()
        assert data["count"] == 1
        assert data["artifacts"][0]["artifact_type"] == "note"

    def test_list_unknown_filter_type_400(self, client, monkeypatch):
        _patch_l2(monkeypatch, fetch_one={"exists": True}, fetch_all=[])
        resp = client.get(f"/api/cases/{self.CASE_ID}/artifacts?artifact_type=bogus")
        assert resp.status_code == 400

    # ── NEW: NodeTxAnnotations — ?ref_id= filter ──────────────────────

    def test_list_ref_id_filter_returns_only_matching(self, client, monkeypatch):
        matching = self._artifact_row(id=7, artifact_type="note", ref_id=self.ADDR.lower(),
                                       payload={"text": "annotated", "target_type": "node"})
        # fetch_all is mocked to return only the "matching" row — the real
        # filtering happens in Postgres; this exercises the endpoint's
        # response shape and confirms the query is actually parameterized
        # with ref_id (asserted separately below).
        _patch_l2(monkeypatch, fetch_one={"exists": True}, fetch_all=[matching])
        resp = client.get(f"/api/cases/{self.CASE_ID}/artifacts?ref_id={self.ADDR.lower()}")
        assert resp.status_code == 200
        data = resp.get_json()
        assert data["count"] == 1
        assert data["artifacts"][0]["ref_id"] == self.ADDR.lower()

    def test_list_ref_id_filter_builds_correct_query(self, client, monkeypatch):
        monkeypatch.setattr(app_module.l2_db, "fetch_one", lambda sql, params=None: {"exists": True})
        fetch_all = MagicMock(return_value=[])
        monkeypatch.setattr(app_module.l2_db, "fetch_all", fetch_all)
        resp = client.get(f"/api/cases/{self.CASE_ID}/artifacts?ref_id=0xsig001&artifact_type=note")
        assert resp.status_code == 200
        sql, params = fetch_all.call_args[0]
        assert "ref_id = %s" in sql
        assert "artifact_type = %s" in sql
        assert params == (self.CASE_ID, "note", "0xsig001")

    def test_list_no_ref_id_filter_omits_it_from_query(self, client, monkeypatch):
        monkeypatch.setattr(app_module.l2_db, "fetch_one", lambda sql, params=None: {"exists": True})
        fetch_all = MagicMock(return_value=[])
        monkeypatch.setattr(app_module.l2_db, "fetch_all", fetch_all)
        resp = client.get(f"/api/cases/{self.CASE_ID}/artifacts")
        assert resp.status_code == 200
        sql, params = fetch_all.call_args[0]
        assert "ref_id" not in sql
        assert params == (self.CASE_ID,)


class TestAddressCasesEndpoint:
    """GET /api/address/<address>/cases — 'this address also appears in
    case #12', for NodeIntelPanel's Connected investigations section."""

    ADDR = "0xABCDEF1234567890abcdef1234567890ABCDEF12"

    def _row(self, case_id=1, title="Investigation Alpha", status="open", artifact_types=None):
        return {
            "case_id": case_id, "title": title, "status": status,
            "artifact_types": artifact_types if artifact_types is not None else ["address_label"],
        }

    def test_address_in_no_case_returns_empty_list(self, client, monkeypatch):
        _patch_l2(monkeypatch, fetch_all=[])
        resp = client.get(f"/api/address/{self.ADDR}/cases")
        assert resp.status_code == 200
        assert resp.get_json() == {"cases": []}

    def test_address_in_one_case(self, client, monkeypatch):
        _patch_l2(monkeypatch, fetch_all=[self._row()])
        data = client.get(f"/api/address/{self.ADDR}/cases").get_json()
        assert data["cases"] == [
            {"case_id": 1, "title": "Investigation Alpha", "status": "open", "artifact_types": ["address_label"]}
        ]

    def test_address_in_multiple_cases_returned_distinct(self, client, monkeypatch):
        rows = [
            self._row(case_id=1, title="Case One", artifact_types=["address_label"]),
            self._row(case_id=2, title="Case Two", artifact_types=["note", "trace_snapshot"]),
        ]
        _patch_l2(monkeypatch, fetch_all=rows)
        data = client.get(f"/api/address/{self.ADDR}/cases").get_json()
        case_ids = [c["case_id"] for c in data["cases"]]
        assert case_ids == [1, 2]
        assert len(case_ids) == len(set(case_ids))  # distinct, not once per artifact row

    def test_artifact_types_sorted(self, client, monkeypatch):
        _patch_l2(monkeypatch, fetch_all=[self._row(artifact_types=["trace_snapshot", "address_label", "note"])])
        data = client.get(f"/api/address/{self.ADDR}/cases").get_json()
        assert data["cases"][0]["artifact_types"] == ["address_label", "note", "trace_snapshot"]

    def test_address_normalized_to_lowercase_for_lookup(self, client, monkeypatch):
        fetch_all = MagicMock(return_value=[])
        monkeypatch.setattr(app_module.l2_db, "fetch_all", fetch_all)
        client.get(f"/api/address/{self.ADDR}/cases")
        sql, params = fetch_all.call_args[0]
        assert params == (self.ADDR.lower(), self.ADDR.lower())

    def test_query_is_parameterized_with_fixed_fragments(self, client, monkeypatch):
        # Mirrors the Phase-12 ?ref_id= filter tests: fixed WHERE fragments,
        # values only ever passed as %s params — never string-interpolated.
        fetch_all = MagicMock(return_value=[])
        monkeypatch.setattr(app_module.l2_db, "fetch_all", fetch_all)
        client.get(f"/api/address/{self.ADDR}/cases")
        sql, params = fetch_all.call_args[0]
        assert "LOWER(ca.ref_id) = %s" in sql
        assert "LOWER(ca.payload->>'address') = %s" in sql
        assert "GROUP  BY c.id, c.title, c.status" in sql or "GROUP BY c.id, c.title, c.status" in sql
        assert self.ADDR.lower() not in sql  # the address never appears in the SQL text itself
        assert params == (self.ADDR.lower(), self.ADDR.lower())

    def test_malformed_address_returns_200_empty_not_400(self, client, monkeypatch):
        # No format gate (matches /api/node/intelligence's convention) — a
        # malformed address just naturally matches zero rows.
        _patch_l2(monkeypatch, fetch_all=[])
        resp = client.get("/api/address/not-a-valid-address/cases")
        assert resp.status_code == 200
        assert resp.get_json() == {"cases": []}

    def test_empty_address_returns_empty_list(self, client, monkeypatch):
        _patch_l2(monkeypatch, fetch_all=[])
        resp = client.get("/api/address/ /cases")
        assert resp.status_code == 200
        assert resp.get_json() == {"cases": []}

    def test_db_error_is_reported_as_unavailable(self, client, monkeypatch):
        def boom(sql, params=None):
            raise RuntimeError("connection refused")
        monkeypatch.setattr(app_module.l2_db, "fetch_all", boom)
        resp = client.get(f"/api/address/{self.ADDR}/cases")
        assert resp.status_code == 503
        assert resp.get_json() == {"error": "Could not load connected cases"}

    def test_l2_unavailable_returns_error_without_querying(self, client, monkeypatch):
        monkeypatch.setattr(app_module, "L2_AVAILABLE", False)
        fetch_all = MagicMock(return_value=[self._row()])
        monkeypatch.setattr(app_module.l2_db, "fetch_all", fetch_all)
        resp = client.get(f"/api/address/{self.ADDR}/cases")
        assert resp.status_code == 503
        assert resp.get_json() == {"error": "Case storage is unavailable"}
        fetch_all.assert_not_called()


class TestCaseTimelineEndpoint:
    """GET /api/cases/<id>/timeline — chronological case activity, distinct
    from the trace graph's transaction scrubber."""

    CASE_ID = 5

    def _case_row(self, **overrides):
        row = {
            "title": "Investigation Alpha",
            "seed_address": "0xseedaddress0000000000000000000000000000",
            "created_at": datetime(2026, 1, 1, 9, 0, tzinfo=timezone.utc),
            "updated_at": datetime(2026, 1, 1, 9, 0, tzinfo=timezone.utc),  # same as created -> no case_updated event
        }
        row.update(overrides)
        return row

    def _artifact_row(self, artifact_type="note", ref_id=None, payload=None, created_at=None):
        return {
            "artifact_type": artifact_type,
            "ref_id": ref_id,
            "payload": payload or {},
            "created_at": created_at or datetime(2026, 1, 1, 10, 0, tzinfo=timezone.utc),
        }

    def _get(self, client):
        return client.get(f"/api/cases/{self.CASE_ID}/timeline")

    # ── ordering + shape ──────────────────────────────────────────────

    def test_case_with_no_artifacts_returns_just_case_opened(self, client, monkeypatch):
        monkeypatch.setattr(app_module.l2_db, "fetch_one", lambda sql, params=None: self._case_row())
        monkeypatch.setattr(app_module.l2_db, "fetch_all", lambda sql, params=None: [])
        data = self._get(client).get_json()
        assert data["case_id"] == self.CASE_ID
        assert len(data["events"]) == 1
        assert data["events"][0]["type"] == "case_opened"
        assert "Investigation Alpha" in data["events"][0]["summary"]
        assert data["events"][0]["title"] == "Investigation Alpha"
        assert data["events"][0]["seed_address"] == self._case_row()["seed_address"]

    def test_case_with_several_artifacts_ordered_chronologically(self, client, monkeypatch):
        artifacts = [
            self._artifact_row("note", payload={"text": "third"}, created_at=datetime(2026, 1, 3, tzinfo=timezone.utc)),
            self._artifact_row("address_label", ref_id="0xabc", payload={"label": "Binance"}, created_at=datetime(2026, 1, 2, tzinfo=timezone.utc)),
            self._artifact_row("trace_snapshot", payload={"address": "0xseedaddress0000000000000000000000000000", "direction": "forward"}, created_at=datetime(2026, 1, 4, tzinfo=timezone.utc)),
        ]
        monkeypatch.setattr(app_module.l2_db, "fetch_one", lambda sql, params=None: self._case_row())
        monkeypatch.setattr(app_module.l2_db, "fetch_all", lambda sql, params=None: artifacts)
        data = self._get(client).get_json()
        types = [(e["type"], e.get("artifact_type")) for e in data["events"]]
        # case_opened (Jan 1) -> label (Jan 2) -> note (Jan 3) -> trace_snapshot (Jan 4)
        assert types == [
            ("case_opened", None),
            ("artifact_added", "address_label"),
            ("artifact_added", "note"),
            ("artifact_added", "trace_snapshot"),
        ]
        # timestamps strictly increasing
        timestamps = [e["timestamp"] for e in data["events"]]
        assert timestamps == sorted(timestamps)

    def test_artifact_events_include_type_ref_id_and_summary(self, client, monkeypatch):
        artifacts = [self._artifact_row("note", ref_id=None, payload={"text": "Suspicious pattern"})]
        monkeypatch.setattr(app_module.l2_db, "fetch_one", lambda sql, params=None: self._case_row())
        monkeypatch.setattr(app_module.l2_db, "fetch_all", lambda sql, params=None: artifacts)
        ev = self._get(client).get_json()["events"][1]
        assert ev["type"] == "artifact_added"
        assert ev["artifact_type"] == "note"
        assert "ref_id" in ev
        assert "Suspicious pattern" in ev["summary"]

    # ── per-type summary derivation ───────────────────────────────────

    def test_note_summary_truncates_long_text(self, client, monkeypatch):
        long_text = "x" * 200
        artifacts = [self._artifact_row("note", payload={"text": long_text})]
        monkeypatch.setattr(app_module.l2_db, "fetch_one", lambda sql, params=None: self._case_row())
        monkeypatch.setattr(app_module.l2_db, "fetch_all", lambda sql, params=None: artifacts)
        summary = self._get(client).get_json()["events"][1]["summary"]
        assert summary.startswith("Note: " + "x" * 80)
        assert summary.endswith("…")

    def test_note_summary_handles_empty_text(self, client, monkeypatch):
        artifacts = [self._artifact_row("note", payload={"text": ""})]
        monkeypatch.setattr(app_module.l2_db, "fetch_one", lambda sql, params=None: self._case_row())
        monkeypatch.setattr(app_module.l2_db, "fetch_all", lambda sql, params=None: artifacts)
        summary = self._get(client).get_json()["events"][1]["summary"]
        assert summary == "Note added"

    def test_address_label_summary_uses_label(self, client, monkeypatch):
        artifacts = [self._artifact_row("address_label", ref_id="0xabc", payload={"label": "Coinbase Hot Wallet"})]
        monkeypatch.setattr(app_module.l2_db, "fetch_one", lambda sql, params=None: self._case_row())
        monkeypatch.setattr(app_module.l2_db, "fetch_all", lambda sql, params=None: artifacts)
        summary = self._get(client).get_json()["events"][1]["summary"]
        assert summary == "Label added: Coinbase Hot Wallet"

    def test_signal_summary_prefers_pattern_type_falls_back_to_ref_id(self, client, monkeypatch):
        with_pattern = [self._artifact_row("signal", ref_id="0xsig1", payload={"pattern_type": "cex_withdrawal_hold"})]
        monkeypatch.setattr(app_module.l2_db, "fetch_one", lambda sql, params=None: self._case_row())
        monkeypatch.setattr(app_module.l2_db, "fetch_all", lambda sql, params=None: with_pattern)
        summary = self._get(client).get_json()["events"][1]["summary"]
        assert summary == "Signal attached: cex_withdrawal_hold"

        no_pattern = [self._artifact_row("signal", ref_id="0xsig1", payload={})]
        monkeypatch.setattr(app_module.l2_db, "fetch_all", lambda sql, params=None: no_pattern)
        summary2 = self._get(client).get_json()["events"][1]["summary"]
        assert summary2 == "Signal attached: 0xsig1"

    def test_trace_snapshot_summary_includes_abbreviated_address_and_direction(self, client, monkeypatch):
        artifacts = [self._artifact_row("trace_snapshot", payload={"address": "0x1234567890abcdef1234567890abcdef12345678", "direction": "backward"})]
        monkeypatch.setattr(app_module.l2_db, "fetch_one", lambda sql, params=None: self._case_row())
        monkeypatch.setattr(app_module.l2_db, "fetch_all", lambda sql, params=None: artifacts)
        summary = self._get(client).get_json()["events"][1]["summary"]
        assert summary.startswith("Trace snapshot saved:")
        assert "(backward)" in summary
        assert "0x1234567890abcdef1234567890abcdef12345678" not in summary  # abbreviated, not the full address

    # ── case_updated marker (not a fake status-change log) ────────────

    def test_case_updated_event_included_when_later_than_created(self, client, monkeypatch):
        row = self._case_row(updated_at=datetime(2026, 1, 5, tzinfo=timezone.utc))
        monkeypatch.setattr(app_module.l2_db, "fetch_one", lambda sql, params=None: row)
        monkeypatch.setattr(app_module.l2_db, "fetch_all", lambda sql, params=None: [])
        data = self._get(client).get_json()
        assert [e["type"] for e in data["events"]] == ["case_opened", "case_updated"]

    def test_case_updated_event_omitted_when_same_as_created(self, client, monkeypatch):
        # default fixture: updated_at == created_at (never edited)
        monkeypatch.setattr(app_module.l2_db, "fetch_one", lambda sql, params=None: self._case_row())
        monkeypatch.setattr(app_module.l2_db, "fetch_all", lambda sql, params=None: [])
        data = self._get(client).get_json()
        assert [e["type"] for e in data["events"]] == ["case_opened"]

    def test_audit_events_show_case_changes_and_lifecycle(self, client, monkeypatch):
        created_at = datetime(2026, 1, 1, 9, 0, tzinfo=timezone.utc)
        changed_at = datetime(2026, 1, 2, 9, 0, tzinfo=timezone.utc)
        event_rows = [
            {
                "event_type": "case_created",
                "details": {"title": "Investigation Alpha"},
                "created_at": created_at,
                "actor": "local_analyst",
            },
            {
                "event_type": "case_metadata_updated",
                "details": {"changes": {
                    "status": {"before": "open", "after": "closed"},
                    "priority": {"before": "REVIEW", "after": "HIGH"},
                }},
                "created_at": changed_at,
                "actor": "local_analyst",
            },
            {
                "event_type": "case_archived",
                "details": {"archived": True},
                "created_at": datetime(2026, 1, 3, 9, 0, tzinfo=timezone.utc),
                "actor": "local_analyst",
            },
            {
                "event_type": "case_restored",
                "details": {"archived": False},
                "created_at": datetime(2026, 1, 4, 9, 0, tzinfo=timezone.utc),
                "actor": "local_analyst",
            },
        ]
        monkeypatch.setattr(app_module.l2_db, "fetch_one", lambda sql, params=None: self._case_row())
        monkeypatch.setattr(app_module.l2_db, "fetch_all", lambda sql, params=None: event_rows)
        events = self._get(client).get_json()["events"]
        assert [event["type"] for event in events] == [
            "case_created",
            "case_metadata_updated",
            "case_archived",
            "case_restored",
        ]
        assert "status, priority" in events[1]["summary"]
        assert events[1]["details"]["changes"]["status"]["before"] == "open"
        assert events[1]["actor"] == "local_analyst"

    # ── unknown case / errors / DB gating ─────────────────────────────

    def test_unknown_case_404(self, client, monkeypatch):
        monkeypatch.setattr(app_module.l2_db, "fetch_one", lambda sql, params=None: None)
        monkeypatch.setattr(app_module.l2_db, "fetch_all", lambda sql, params=None: [])
        resp = self._get(client)
        assert resp.status_code == 404
        assert "error" in resp.get_json()

    def test_db_error_is_reported_as_unavailable(self, client, monkeypatch):
        def boom(sql, params=None):
            raise RuntimeError("connection refused")
        monkeypatch.setattr(app_module.l2_db, "fetch_one", boom)
        monkeypatch.setattr(app_module.l2_db, "fetch_all", boom)
        resp = self._get(client)
        assert resp.status_code == 503
        assert resp.get_json() == {"error": "Could not load case activity"}

    def test_l2_unavailable_returns_error_without_querying(self, client, monkeypatch):
        monkeypatch.setattr(app_module, "L2_AVAILABLE", False)
        fetch_one = MagicMock(return_value=self._case_row())
        monkeypatch.setattr(app_module.l2_db, "fetch_one", fetch_one)
        resp = self._get(client)
        assert resp.status_code == 503
        assert resp.get_json() == {"error": "Case storage is unavailable"}
        fetch_one.assert_not_called()

    # ── SQL is parameterized ──────────────────────────────────────────

    def test_query_is_parameterized(self, client, monkeypatch):
        fetch_one = MagicMock(return_value=self._case_row())
        fetch_all = MagicMock(return_value=[])
        monkeypatch.setattr(app_module.l2_db, "fetch_one", fetch_one)
        monkeypatch.setattr(app_module.l2_db, "fetch_all", fetch_all)
        self._get(client)

        sql1, params1 = fetch_one.call_args[0]
        assert "WHERE id = %s" in sql1
        assert params1 == (self.CASE_ID,)
        assert str(self.CASE_ID) not in sql1

        sql2, params2 = fetch_all.call_args[0]
        assert sql2.count("WHERE case_id = %s") == 2
        assert params2 == (self.CASE_ID, self.CASE_ID)
        assert str(self.CASE_ID) not in sql2


class TestCaseArtifactUpdateEndpoint:
    """PUT /api/cases/<id>/artifacts/<artifact_id> — in-place update of a
    trace_snapshot's payload (fold a layout-only change into the same snapshot
    rather than appending a duplicate)."""

    def _snap(self, **over):
        row = {"id": 5, "case_id": 1, "artifact_type": "trace_snapshot",
               "ref_id": None, "payload": {"address": "0xabc"}}
        row.update(over)
        return row

    def test_update_rejects_non_object_json(self, client):
        response = client.put("/api/cases/1/artifacts/5", json=["bad"])
        assert response.status_code == 400
        assert response.get_json()["error"] == "request body must be a JSON object"

    def test_update_trace_snapshot_in_place(self, client, monkeypatch):
        _patch_l2_insert(monkeypatch, fetch_one=self._snap())
        resp = client.put("/api/cases/1/artifacts/5",
                          json={"payload": {"address": "0xabc",
                                            "nodes": [{"id": "0xabc", "x": 1, "y": 2}]}})
        assert resp.status_code == 200
        assert resp.get_json()["id"] == 5

    def test_update_404_when_artifact_missing(self, client, monkeypatch):
        _patch_l2_insert(monkeypatch, fetch_one=None)
        resp = client.put("/api/cases/1/artifacts/999", json={"payload": {"x": 1}})
        assert resp.status_code == 404

    def test_update_rejects_non_trace_snapshot(self, client, monkeypatch):
        _patch_l2_insert(monkeypatch, fetch_one={"artifact_type": "note"})
        resp = client.put("/api/cases/1/artifacts/5", json={"payload": {"x": 1}})
        assert resp.status_code == 400

    def test_update_rejects_non_object_payload(self, client):
        resp = client.put("/api/cases/1/artifacts/5", json={"payload": "not-an-object"})
        assert resp.status_code == 400

    def test_update_503_when_l2_down(self, client, monkeypatch):
        monkeypatch.setattr(app_module, "L2_AVAILABLE", False)
        resp = client.put("/api/cases/1/artifacts/5", json={"payload": {"x": 1}})
        assert resp.status_code == 503
