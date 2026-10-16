import csv

from monitor_alert_store import ensure_alert_sequence, lock_alert_log, next_alert_id
from chain_monitor import ALERT_COLUMNS, AlertLogger


def _write_alert_csv(path, alert_ids):
    with open(path, "w", newline="", encoding="utf-8") as alerts_file:
        writer = csv.DictWriter(alerts_file, fieldnames=["alert_id"])
        writer.writeheader()
        writer.writerows({"alert_id": alert_id} for alert_id in alert_ids)


def test_sequence_recovers_from_active_and_archived_alerts(tmp_path):
    alerts_path = tmp_path / "chain_monitor_alerts.csv"
    archive_dir = tmp_path / "archive"
    archive_dir.mkdir()
    _write_alert_csv(alerts_path, ["ALERT-000004"])
    _write_alert_csv(
        archive_dir / "chain_monitor_alerts_2026-10-15.csv",
        ["ALERT-000006"],
    )

    with lock_alert_log(str(alerts_path)):
        ensure_alert_sequence(str(alerts_path))
        first_id = next_alert_id(str(alerts_path))

    assert first_id == "ALERT-000007"
    assert (tmp_path / "chain_monitor_alerts.csv.sequence").read_text() == "7\n"


def test_sequence_is_not_reused_after_active_log_is_cleared(tmp_path):
    alerts_path = tmp_path / "chain_monitor_alerts.csv"
    _write_alert_csv(alerts_path, ["ALERT-000012"])

    with lock_alert_log(str(alerts_path)):
        ensure_alert_sequence(str(alerts_path))
    _write_alert_csv(alerts_path, [])

    with lock_alert_log(str(alerts_path)):
        next_id = next_alert_id(str(alerts_path))

    assert next_id == "ALERT-000013"


def test_alert_logger_adds_chain_column_without_losing_legacy_alerts(tmp_path):
    alerts_path = tmp_path / "chain_monitor_alerts.csv"
    legacy_row = {"alert_id": "ALERT-000004", "matched_address": "0xabc"}
    with open(alerts_path, "w", newline="", encoding="utf-8") as alerts_file:
        writer = csv.DictWriter(alerts_file, fieldnames=ALERT_COLUMNS[:-1])
        writer.writeheader()
        writer.writerow(legacy_row)

    logger = AlertLogger(str(tmp_path))
    logger.log({
        "chain": "polygon",
        "matched_address": "0xdef",
        "alert_type": "KNOWN_ADDRESS_TRANSACTION",
    })

    with open(alerts_path, newline="", encoding="utf-8") as alerts_file:
        rows = list(csv.DictReader(alerts_file))

    assert len(rows) == 2
    assert rows[0]["alert_id"] == "ALERT-000004"
    assert rows[0]["matched_address"] == "0xabc"
    assert rows[0]["chain"] == ""
    assert rows[1]["chain"] == "polygon"
