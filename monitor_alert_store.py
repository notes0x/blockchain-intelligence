"""Shared locking and alert-ID sequencing for the active monitor CSV."""

import csv
import fcntl
import os
import re
import tempfile
from contextlib import contextmanager


_ALERT_ID_RE = re.compile(r"^ALERT-(\d+)$")


@contextmanager
def lock_alert_log(csv_path):
    """Serialize active-alert CSV mutations across the monitor and dashboard."""
    lock_path = f"{csv_path}.lock"
    os.makedirs(os.path.dirname(os.path.abspath(lock_path)), exist_ok=True)
    with open(lock_path, "a", encoding="utf-8") as lock_file:
        fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)


def _sequence_path(csv_path):
    return f"{csv_path}.sequence"


def _max_logged_sequence(csv_path):
    highest = 0
    paths = [csv_path]
    archive_dir = os.path.join(os.path.dirname(csv_path), "archive")
    if os.path.isdir(archive_dir):
        paths.extend(
            os.path.join(archive_dir, name)
            for name in os.listdir(archive_dir)
            if name.startswith("chain_monitor_alerts_") and name.endswith(".csv")
        )

    for path in paths:
        if not os.path.exists(path):
            continue
        with open(path, newline="", encoding="utf-8") as csv_file:
            reader = csv.DictReader(csv_file)
            if not reader.fieldnames or "alert_id" not in reader.fieldnames:
                raise ValueError(f"Cannot recover alert sequence from {path}: missing alert_id column")
            for row in reader:
                match = _ALERT_ID_RE.fullmatch((row.get("alert_id") or "").strip())
                if match:
                    highest = max(highest, int(match.group(1)))
    return highest


def _read_sequence(csv_path):
    try:
        with open(_sequence_path(csv_path), encoding="ascii") as sequence_file:
            value = int(sequence_file.read().strip())
    except FileNotFoundError:
        value = _max_logged_sequence(csv_path)
    except (ValueError, OSError) as exc:
        raise RuntimeError(f"Could not read monitor alert sequence for {csv_path}: {exc}") from exc
    if value < 0:
        raise RuntimeError(f"Invalid negative monitor alert sequence for {csv_path}")
    return value


def _write_sequence(csv_path, value):
    sequence_path = _sequence_path(csv_path)
    descriptor, temporary_path = tempfile.mkstemp(
        prefix=".alert-sequence-", dir=os.path.dirname(os.path.abspath(csv_path))
    )
    try:
        with os.fdopen(descriptor, "w", encoding="ascii") as sequence_file:
            sequence_file.write(f"{value}\n")
            sequence_file.flush()
            os.fsync(sequence_file.fileno())
        os.replace(temporary_path, sequence_path)
    except Exception:
        try:
            os.unlink(temporary_path)
        except FileNotFoundError:
            pass
        raise


def ensure_alert_sequence(csv_path):
    """Initialize the durable sequence sidecar while holding the alert lock."""
    sequence_path = _sequence_path(csv_path)
    if not os.path.exists(sequence_path):
        _write_sequence(csv_path, _read_sequence(csv_path))


def next_alert_id(csv_path):
    """Reserve a globally unique, durable ID; caller must hold lock_alert_log."""
    value = _read_sequence(csv_path) + 1
    _write_sequence(csv_path, value)
    return f"ALERT-{value:06d}"
