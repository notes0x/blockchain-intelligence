"""
tests/test_triage_alerts.py
Tests triage_alerts.py: module-level importability of score_address,
FLAG_SCORES values, priority thresholds/labels, the scoring engine, and
positional CSV parsing (load_and_deduplicate with schema mismatch).
"""

import os

import pandas as pd
import pytest

import triage_alerts
from triage_alerts import (
    FLAG_SCORES,
    CRITICAL_THRESHOLD,
    HIGH_THRESHOLD,
    ELEVATED_THRESHOLD,
    REVIEW_THRESHOLD,
    score_address,
    priority_label,
    load_and_deduplicate,
    _SCHEMA_14,
    _SCHEMA_20,
)


class TestModuleLevelImports:
    def test_score_address_importable_and_callable(self):
        assert callable(score_address)

    def test_score_address_is_module_level(self):
        assert hasattr(triage_alerts, "score_address")
        assert triage_alerts.score_address is score_address


class TestFlagScores:
    @pytest.mark.parametrize("rule,points", [
        ("SANCTIONS_HIT", 100),
        ("MIXER_INTERACTION", 50),
        ("SPOOF_TOKEN_SENDER", 45),
        ("PASSTHROUGH_PATTERN", 35),
    ])
    def test_required_flag_scores(self, rule, points):
        assert rule in FLAG_SCORES
        assert FLAG_SCORES[rule] == points

    def test_all_scores_positive_ints(self):
        for rule, points in FLAG_SCORES.items():
            assert isinstance(points, int) and points > 0, rule


class TestPriorityThresholds:
    def test_threshold_values(self):
        assert CRITICAL_THRESHOLD == 90
        assert HIGH_THRESHOLD == 60
        assert ELEVATED_THRESHOLD == 35
        assert REVIEW_THRESHOLD == 15

    @pytest.mark.parametrize("score,expected", [
        (100, "CRITICAL"), (90, "CRITICAL"),
        (89, "HIGH"), (60, "HIGH"),
        (59, "ELEVATED"), (35, "ELEVATED"),
        (34, "REVIEW"), (15, "REVIEW"),
        (14, "LOW"), (0, "LOW"),
    ])
    def test_priority_label_bands(self, score, expected):
        assert priority_label(score) == expected


class TestScoreAddress:
    @staticmethod
    def _alert_row(**overrides):
        row = {"unique_sender_count": 0, "total_eth_received": 0.0}
        row.update(overrides)
        return pd.Series(row)

    @staticmethod
    def _report(flags=None, **overrides):
        report = {
            "identity": {"nonce": 10},
            "volume": {"eth_in": 0.0, "eth_out": 0.0, "active_days": 365},
            "balance_sheet": {},
            "risk_flags": flags or [],
        }
        report.update(overrides)
        return report

    def test_sanctions_hit_scores_critical(self):
        report = self._report(flags=[{"rule": "SANCTIONS_HIT"}])
        score, breakdown = score_address(report, self._alert_row())
        assert score >= CRITICAL_THRESHOLD
        assert any("SANCTIONS_HIT" in b for b in breakdown)

    def test_clean_old_wallet_scores_zero(self):
        score, breakdown = score_address(self._report(), self._alert_row())
        assert score == 0
        assert breakdown == []

    def test_mixer_destination_bonus(self):
        report = self._report()
        report["balance_sheet"] = {"to_known_mixer": 2.0, "to_unknown": 0.0}
        score, breakdown = score_address(report, self._alert_row())
        # BS_MIXER_ANY(40) + BS_MIXER_GT_1(10)
        assert score == 50
        assert any("MIXER_DESTINATION" in b for b in breakdown)

    def test_unknown_ratio_80pct(self):
        report = self._report()
        report["balance_sheet"] = {"to_known_cex": 1.0, "to_unknown": 9.0}
        score, breakdown = score_address(report, self._alert_row())
        assert any("UNKNOWN_RATIO_80pct" in b for b in breakdown)

    def test_fan_in_context_scores(self):
        report = self._report()
        row = self._alert_row(unique_sender_count=25,
                              total_eth_received=60.0)
        score, breakdown = score_address(report, row)
        # ALERT_SENDERS_GT_20(20) + ALERT_ETH_GT_50(20)
        assert score == 40

    def test_fresh_wallet_signals(self):
        report = self._report()
        report["identity"]["nonce"] = 0
        report["volume"]["active_days"] = 3
        score, breakdown = score_address(report, self._alert_row())
        # ZERO_NONCE(15) + AGE_LT_7D(25)
        assert score == 40

    def test_returns_breakdown_list(self):
        report = self._report(flags=[{"rule": "SANCTIONS_HIT"}])
        score, breakdown = score_address(report, self._alert_row())
        assert isinstance(score, int)
        assert isinstance(breakdown, list)


class TestPositionalCsvParsing:
    """load_and_deduplicate maps rows by POSITION using _KNOWN_SCHEMAS,
    handling CSVs whose header version differs from the data rows."""

    ADDR_A = "0x" + "a" * 40
    ADDR_B = "0x" + "b" * 40

    def _write_csv(self, path, header, rows):
        with open(path, "w", newline="", encoding="utf-8") as f:
            f.write(",".join(header) + "\n")
            for row in rows:
                f.write(",".join(str(v) for v in row) + "\n")

    def _row20(self, addr, alert_id="ALERT-000001", senders=5, eth=2.5):
        """A full 20-column v2 row matching _SCHEMA_20 positions."""
        return [
            alert_id, "2026-06-10T12:00:00Z", "20000000",
            "FAN_IN_DETECTED", addr, "", "", "IN", "url", "notes",
            "0x" + "c" * 40, "", "1.0", "0x" + "d" * 64,
            str(senders), "60", str(eth), "", "", "19999990",
        ]

    def test_matching_header_and_rows(self, tmp_path):
        csv_path = str(tmp_path / "alerts.csv")
        self._write_csv(csv_path, _SCHEMA_20,
                        [self._row20(self.ADDR_A),
                         self._row20(self.ADDR_B, "ALERT-000002")])
        df, addr_col = load_and_deduplicate(csv_path)
        assert addr_col == "matched_address"
        assert len(df) == 2
        assert set(df[addr_col]) == {self.ADDR_A, self.ADDR_B}

    def test_old_header_new_rows_uses_row_schema(self, tmp_path):
        """Header from v1 (14 cols), data rows from v2 (20 cols)."""
        csv_path = str(tmp_path / "alerts.csv")
        self._write_csv(csv_path, _SCHEMA_14,
                        [self._row20(self.ADDR_A)])
        df, addr_col = load_and_deduplicate(csv_path)
        assert len(df) == 1
        assert df.iloc[0][addr_col] == self.ADDR_A
        # v2-only columns must survive the schema switch
        assert int(df.iloc[0]["unique_sender_count"]) == 5

    def test_deduplicates_keeping_highest_sender_count(self, tmp_path):
        csv_path = str(tmp_path / "alerts.csv")
        self._write_csv(csv_path, _SCHEMA_20, [
            self._row20(self.ADDR_A, "ALERT-000001", senders=3),
            self._row20(self.ADDR_A, "ALERT-000002", senders=12),
        ])
        df, addr_col = load_and_deduplicate(csv_path)
        assert len(df) == 1
        assert int(df.iloc[0]["unique_sender_count"]) == 12

    def test_invalid_addresses_dropped(self, tmp_path):
        csv_path = str(tmp_path / "alerts.csv")
        bad = self._row20("not-an-address")
        self._write_csv(csv_path, _SCHEMA_20,
                        [self._row20(self.ADDR_A), bad])
        df, addr_col = load_and_deduplicate(csv_path)
        assert len(df) == 1

    def test_addresses_lowercased(self, tmp_path):
        csv_path = str(tmp_path / "alerts.csv")
        self._write_csv(csv_path, _SCHEMA_20,
                        [self._row20("0x" + "A" * 40)])
        df, addr_col = load_and_deduplicate(csv_path)
        assert df.iloc[0][addr_col] == "0x" + "a" * 40

    def test_current_monitor_schema_preserves_chain_column(self, tmp_path):
        csv_path = str(tmp_path / "alerts.csv")
        header = _SCHEMA_20 + ["chain"]
        row = self._row20(self.ADDR_A) + ["polygon"]
        self._write_csv(csv_path, header, [row])

        df, _ = load_and_deduplicate(csv_path)

        assert df.iloc[0]["chain"] == "polygon"

    def test_min_senders_filter(self, tmp_path):
        csv_path = str(tmp_path / "alerts.csv")
        self._write_csv(csv_path, _SCHEMA_20, [
            self._row20(self.ADDR_A, senders=3),
            self._row20(self.ADDR_B, "ALERT-000002", senders=12),
        ])
        df, addr_col = load_and_deduplicate(csv_path, min_senders=8)
        assert len(df) == 1
        assert df.iloc[0][addr_col] == self.ADDR_B

    def test_missing_file_exits(self, tmp_path):
        with pytest.raises(SystemExit):
            load_and_deduplicate(str(tmp_path / "nope.csv"))


class TestChainAwareTriage:
    ADDRESS = "0x1234567890123456789012345678901234567890"

    def test_triage_state_does_not_conflate_chains(self, tmp_path, monkeypatch):
        monkeypatch.setattr(triage_alerts, "_TRIAGE_DIR", str(tmp_path))
        monkeypatch.setattr(triage_alerts, "_STATE_FILE", str(tmp_path / "state.json"))
        state = triage_alerts.TriageState()

        state.mark_done(self.ADDRESS, "ethereum")

        assert state.is_done(self.ADDRESS, "ethereum")
        assert not state.is_done(self.ADDRESS, "polygon")
        assert triage_alerts.TriageState().is_done(self.ADDRESS, "ethereum")

    def test_triage_log_deduplication_keeps_chain_identities(self, tmp_path, monkeypatch):
        monkeypatch.setattr(triage_alerts, "_TRIAGE_DIR", str(tmp_path))
        monkeypatch.setattr(triage_alerts, "_TRIAGE_LOG", str(tmp_path / "triage.csv"))
        triage_alerts.save_triage_log([
            {"address": self.ADDRESS, "chain": "ethereum", "score": 60},
            {"address": self.ADDRESS, "chain": "polygon", "score": 70},
        ])

        result = triage_alerts.save_triage_log([
            {"address": self.ADDRESS, "chain": "ethereum", "score": 80},
        ])

        assert len(result) == 2
        assert set(zip(result["chain"], result["score"])) == {
            ("ethereum", 80), ("polygon", 70),
        }

    def test_triage_record_carries_selected_chain(self, monkeypatch):
        class Investigator:
            def investigate(self, address):
                return {"identity": {}, "volume": {}, "balance_sheet": {}, "risk_flags": []}

        monkeypatch.setattr(triage_alerts, "score_address", lambda report, alert: (15, []))
        result = triage_alerts.triage_address(
            self.ADDRESS, pd.Series({}), Investigator(), chain="polygon",
        )

        assert result["address"] == self.ADDRESS
        assert result["chain"] == "polygon"
