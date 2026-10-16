"""Cross-process coordination for the manual and automatic triage CSV logs."""

import fcntl
import csv
import os
from contextlib import contextmanager


@contextmanager
def lock_triage_logs(triage_dir):
    """Serialize reads, appends, and rewrites of the paired triage logs."""
    os.makedirs(triage_dir, exist_ok=True)
    lock_path = os.path.join(triage_dir, ".triage-logs.lock")
    with open(lock_path, "a", encoding="utf-8") as lock_file:
        fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)


def append_triage_csv_rows(triage_dir, entries):
    """Append rows to one or more triage CSVs while holding the shared lock."""
    with lock_triage_logs(triage_dir):
        for csv_path, row, columns in entries:
            parent = os.path.dirname(csv_path)
            if parent:
                os.makedirs(parent, exist_ok=True)
            write_header = not os.path.exists(csv_path) or os.path.getsize(csv_path) == 0
            with open(csv_path, "a", newline="", encoding="utf-8") as csv_file:
                writer = csv.DictWriter(
                    csv_file, fieldnames=columns, extrasaction="ignore"
                )
                if write_header:
                    writer.writeheader()
                writer.writerow(row)
                csv_file.flush()
                os.fsync(csv_file.fileno())
