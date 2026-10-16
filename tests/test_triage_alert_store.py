import csv

from triage_alert_store import append_triage_csv_rows


def _read_rows(path):
    with open(path, newline="", encoding="utf-8") as csv_file:
        return list(csv.DictReader(csv_file))


def test_shared_writer_appends_multiple_outputs_with_one_header(tmp_path):
    triage_dir = tmp_path / "triage"
    manual_log = triage_dir / "triage_log.csv"
    automatic_log = triage_dir / "auto_triage_results.csv"
    columns = ["address", "score"]

    append_triage_csv_rows(
        str(triage_dir),
        [
            (str(manual_log), {"address": "0xabc", "score": 50}, columns),
            (
                str(automatic_log),
                {"address": "0xabc", "score": 50, "ignored": "extra"},
                columns,
            ),
        ],
    )
    append_triage_csv_rows(
        str(triage_dir),
        [(str(manual_log), {"address": "0xdef", "score": 25}, columns)],
    )

    assert _read_rows(manual_log) == [
        {"address": "0xabc", "score": "50"},
        {"address": "0xdef", "score": "25"},
    ]
    assert _read_rows(automatic_log) == [{"address": "0xabc", "score": "50"}]
    assert (triage_dir / ".triage-logs.lock").exists()
