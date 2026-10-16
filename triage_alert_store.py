"""Cross-process coordination for the manual and automatic triage CSV logs."""

import fcntl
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
