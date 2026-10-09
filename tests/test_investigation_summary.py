"""
tests/test_investigation_summary.py
Unit tests for the StructuredReport JSON summary in wallet_investigator.py
(build_investigation_summary / write_investigation_summary / _json_safe).
Uses synthetic investigate()-shaped dicts — no network, no live investigation.
"""
import json
import math

import networkx as nx
import numpy as np
import pandas as pd
import pytest

from wallet_investigator import (
    _json_safe,
    _rank_counterparties,
    _top_counterparties,
    build_investigation_summary,
    write_investigation_summary,
)

CHAIN_CFG = {"native_token": "ETH"}


def _counterparties_df():
    return pd.DataFrame([
        {"address": "0xaaa", "eth_sent": 0.0, "eth_received": 5.0,
         "sent_count": 0, "recv_count": 3, "is_bidirectional": False,
         "address_label": "Binance"},
        {"address": "0xbbb", "eth_sent": 2.0, "eth_received": 0.0,
         "sent_count": 1, "recv_count": 0, "is_bidirectional": False,
         "address_label": None},
        {"address": "0xccc", "eth_sent": 1.0, "eth_received": 1.0,
         "sent_count": 1, "recv_count": 1, "is_bidirectional": True,
         "address_label": None},
    ])


def _report(**overrides):
    G = nx.DiGraph()
    G.add_edge("0xseed", "0xaaa")
    G.add_edge("0xbbb", "0xseed")
    report = {
        "address": "0xseed",
        "chain": "ethereum",
        "identity": {
            "balance_eth": 1.5, "nonce": 10, "is_contract": False,
            "label": "Test Wallet", "ens": None, "category": "cex",
            "is_cex": True, "is_mixer": False,
        },
        "volume": {
            "eth_in": 5.0, "eth_out": 2.0,
            "internal_eth_in": 0.0, "internal_eth_out": 0.0,
            "total_tx_fees_eth": 0.01, "unique_tokens": 2,
            "first_seen": pd.Timestamp("2023-01-01", tz="UTC"),
            "last_seen":  pd.Timestamp("2026-01-01", tz="UTC"),
            "active_days": 1096,
            "eth_in_usd": np.float64(12500.5),
        },
        "balance_sheet": {
            "total_received": 5.0, "to_known_cex": 2.0, "to_known_defi": 0.0,
            "to_known_bridge": 0.0, "to_known_mixer": 0.0, "to_unknown": 0.0,
            "fees_paid": 0.01, "current_balance": 1.5,
            "unaccounted": float("nan"), "accounted_pct": 40.0,
        },
        "counterparties": _counterparties_df(),
        "risk_flags": [
            {"rule": "LOW_NONCE", "severity": "medium", "evidence": "Nonce=10"},
        ],
        "graph": G,
    }
    report.update(overrides)
    return report


class TestJsonSafe:
    def test_passes_through_plain_json_types(self):
        assert _json_safe({"a": 1, "b": "x", "c": [1, 2], "d": None, "e": True}) == \
            {"a": 1, "b": "x", "c": [1, 2], "d": None, "e": True}

    def test_converts_pandas_timestamp_to_isoformat_string(self):
        ts = pd.Timestamp("2026-01-01T12:00:00", tz="UTC")
        out = _json_safe(ts)
        assert isinstance(out, str)
        assert out.startswith("2026-01-01T12:00:00")

    def test_converts_numpy_scalars_to_native_python(self):
        out = _json_safe({"i": np.int64(5), "f": np.float64(1.5), "b": np.bool_(True)})
        assert out == {"i": 5, "f": 1.5, "b": True}
        assert isinstance(out["i"], int)
        assert isinstance(out["f"], float)
        assert isinstance(out["b"], bool)

    def test_nan_becomes_none(self):
        assert _json_safe(float("nan")) is None
        assert _json_safe({"x": np.float64("nan")})["x"] is None

    def test_recurses_into_nested_structures(self):
        out = _json_safe({"outer": [{"ts": pd.Timestamp("2026-01-01", tz="UTC"), "n": np.int64(3)}]})
        assert out["outer"][0]["n"] == 3
        assert isinstance(out["outer"][0]["ts"], str)

    def test_output_is_always_json_dumpable(self):
        payload = {
            "ts": pd.Timestamp("2026-01-01", tz="UTC"),
            "nan": float("nan"),
            "nums": [np.int64(1), np.float64(2.5)],
        }
        json.dumps(_json_safe(payload))  # must not raise


class TestTopCounterparties:
    def test_ranks_by_amount_descending_and_caps_at_n(self):
        cps = _counterparties_df()
        top = _top_counterparties(cps, "eth_received", "recv_count", n=1)
        assert len(top) == 1
        assert top[0]["address"] == "0xaaa"
        assert top[0]["eth"] == 5.0
        assert top[0]["txs"] == 3

    def test_shared_cli_and_summary_ranking_uses_eth_amount_not_interactions(self):
        cps = _counterparties_df()
        cps.loc[cps["address"] == "0xaaa", "total_interactions"] = 1
        cps.loc[cps["address"] == "0xccc", "total_interactions"] = 100

        ranked = _rank_counterparties(cps, "eth_received")
        summary = _top_counterparties(cps, "eth_received", "recv_count")

        assert ranked.iloc[0]["address"] == "0xaaa"
        assert summary[0]["address"] == ranked.iloc[0]["address"]

    def test_uses_label_when_present_else_address(self):
        cps = _counterparties_df()
        top = _top_counterparties(cps, "eth_sent", "sent_count")
        by_addr = {r["address"]: r for r in top}
        assert by_addr["0xbbb"]["label"] == "0xbbb"  # no label -> falls back to address
        assert by_addr["0xccc"]["label"] == "0xccc"

    def test_excludes_zero_amount_rows(self):
        cps = _counterparties_df()
        top = _top_counterparties(cps, "eth_received", "recv_count")
        assert all(r["eth"] > 0 for r in top)
        assert "0xbbb" not in [r["address"] for r in top]  # eth_received == 0

    def test_empty_or_missing_dataframe_returns_empty_list(self):
        assert _top_counterparties(pd.DataFrame(), "eth_received", "recv_count") == []
        assert _top_counterparties(None, "eth_received", "recv_count") == []


class TestBuildInvestigationSummary:
    def test_produces_valid_json_with_expected_top_level_keys(self):
        summary = build_investigation_summary(_report(), CHAIN_CFG, sanctioned=False)
        json.dumps(summary)  # must not raise
        for key in ("schema_version", "address", "chain", "native_token",
                    "generated_at", "identity", "activity", "volume",
                    "balance_sheet", "counterparties", "risk_flags",
                    "sanctioned", "graph", "result_type", "result_id",
                    "status", "request", "web_intelligence", "evidence",
                    "warnings", "errors"):
            assert key in summary, f"missing key: {key}"

    def test_result_metadata_is_stable_and_machine_readable(self):
        summary = build_investigation_summary(_report(), CHAIN_CFG)
        assert summary["result_type"] == "wallet_investigation"
        assert summary["result_id"] == "investigation:ethereum:0xseed"
        assert summary["status"] == "partial"
        assert summary["request"]["address"] == "0xseed"
        assert summary["web_intelligence"]["status"] == "not_requested"
        assert summary["evidence"]["status"] == "partial"

    def test_identity_and_native_token_mapped_correctly(self):
        summary = build_investigation_summary(_report(), CHAIN_CFG)
        assert summary["address"] == "0xseed"
        assert summary["chain"] == "ethereum"
        assert summary["native_token"] == "ETH"
        assert summary["identity"]["balance_eth"] == 1.5
        assert summary["identity"]["is_cex"] is True

    def test_activity_pulled_from_volume_and_timestamps_stringified(self):
        summary = build_investigation_summary(_report(), CHAIN_CFG)
        assert summary["activity"]["active_days"] == 1096
        assert isinstance(summary["activity"]["first_seen"], str)
        assert summary["activity"]["first_seen"].startswith("2023-01-01")

    def test_nan_in_balance_sheet_becomes_none(self):
        summary = build_investigation_summary(_report(), CHAIN_CFG)
        assert summary["balance_sheet"]["unaccounted"] is None

    def test_counterparties_totals_and_top_lists(self):
        summary = build_investigation_summary(_report(), CHAIN_CFG)
        cps = summary["counterparties"]
        assert cps["total_unique"] == 3
        assert cps["bidirectional"] == 1
        assert len(cps["funders"]) == 2       # eth_received > 0 rows: 0xaaa, 0xccc
        assert len(cps["recipients"]) == 2    # eth_sent > 0 rows: 0xbbb, 0xccc
        assert cps["funders"][0]["address"] == "0xaaa"  # highest eth_received first

    def test_risk_flags_pass_through(self):
        summary = build_investigation_summary(_report(), CHAIN_CFG)
        assert summary["risk_flags"] == [
            {"rule": "LOW_NONCE", "severity": "medium", "evidence": "Nonce=10"}
        ]

    def test_sanctioned_flag_passed_through_untouched(self):
        assert build_investigation_summary(_report(), CHAIN_CFG, sanctioned=True)["sanctioned"] is True
        assert build_investigation_summary(_report(), CHAIN_CFG, sanctioned=False)["sanctioned"] is False
        assert build_investigation_summary(_report(), CHAIN_CFG, sanctioned=None)["sanctioned"] is None

    def test_graph_node_and_edge_counts(self):
        summary = build_investigation_summary(_report(), CHAIN_CFG)
        assert summary["graph"] == {"nodes": 3, "edges": 2}

    def test_missing_optional_sections_degrade_gracefully(self):
        report = _report()
        report["counterparties"] = pd.DataFrame()
        report["risk_flags"] = []
        report["graph"] = None
        summary = build_investigation_summary(report, CHAIN_CFG)
        assert summary["counterparties"] == {
            "total_unique": 0, "bidirectional": 0, "funders": [], "recipients": [],
        }
        assert summary["risk_flags"] == []
        assert summary["graph"] == {"nodes": 0, "edges": 0}


class TestWriteInvestigationSummary:
    def test_writes_valid_json_file_and_returns_path(self, tmp_path):
        out_dir = tmp_path / "0xseedab...eeed"
        path = write_investigation_summary(_report(), CHAIN_CFG, str(out_dir), sanctioned=False)
        assert path is not None
        written = json.loads(open(path, encoding="utf-8").read())
        assert written["address"] == "0xseed"
        assert written["sanctioned"] is False

    def test_creates_output_dir_if_missing(self, tmp_path):
        out_dir = tmp_path / "does" / "not" / "exist"
        assert not out_dir.exists()
        path = write_investigation_summary(_report(), CHAIN_CFG, str(out_dir))
        assert out_dir.exists()
        assert path is not None

    def test_serialization_failure_is_fail_safe_returns_none(self, monkeypatch, tmp_path, capsys):
        # A report that can't be JSON-serialized even after _json_safe (an
        # object with no sane conversion) must not raise — the CLI has
        # already finished by the time this runs.
        class Unserializable:
            pass

        report = _report()
        report["identity"]["label"] = Unserializable()
        path = write_investigation_summary(report, CHAIN_CFG, str(tmp_path / "out"))
        assert path is None
        assert "Structured summary write failed" in capsys.readouterr().out
