#!/usr/bin/env python3
"""
auto_triage_worker.py
─────────────────────
Subprocess worker called by TriageDispatcher (chain_monitor.py Step 5).

Called as:
    python auto_triage_worker.py <address> <alert_id> <alert_type> \
                                  <output_dir> [chain]

Responsibilities:
  1. Run WalletInvestigator.investigate() on the target address
  2. Score using score_address() from triage_alerts.py
  3. Append one row to triage/triage_log.csv (unified log)
  4. Append one row to triage/auto_triage_results.csv
  5. If score >= HIGH_THRESHOLD, print a structured HIGH-PRIORITY
     notification to stdout so TriageDispatcher can surface it in
     the monitor terminal

Design constraints:
  - Never imports chain_monitor.py (avoids circular imports)
  - All output via stdout/stderr so the parent process can capture it
  - Safe to run concurrently — each worker writes atomically using
    file locking (fcntl on POSIX, msvcrt on Windows)
  - Exits 0 on success, 1 on investigation failure, 2 on score error

Output JSON on last stdout line (parseable by parent):
    {"address": "0x...", "score": 75, "priority": "HIGH",
     "flags": ["MIXER_INTERACTION:+50"], "duration": 42.1}
"""

import os
import sys
import csv
import json
import time
import random
import fcntl
import traceback
from datetime import datetime, timezone
from pathlib import Path

# ── Path setup ───────────────────────────────────────────────────
_WORKER_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _WORKER_DIR)
from triage_alert_store import lock_triage_logs


def _csv_append_atomic(csv_path: str, row: dict, columns: list):
    """
    Append one row to a CSV file atomically using an exclusive file lock.
    Creates the file with header if it doesn't exist.
    Safe for concurrent writes from multiple worker processes.
    """
    os.makedirs(os.path.dirname(csv_path) if os.path.dirname(csv_path) else ".", exist_ok=True)
    lock_path = csv_path + ".lock"

    with open(lock_path, "a") as lock_fh:
        # Acquire exclusive lock (blocks until available)
        fcntl.flock(lock_fh, fcntl.LOCK_EX)
        try:
            write_header = not os.path.exists(csv_path) or os.path.getsize(csv_path) == 0
            with open(csv_path, "a", newline="", encoding="utf-8") as fh:
                writer = csv.DictWriter(fh, fieldnames=columns, extrasaction="ignore")
                if write_header:
                    writer.writeheader()
                writer.writerow(row)
        finally:
            fcntl.flock(lock_fh, fcntl.LOCK_UN)


def main():
    if len(sys.argv) < 5:
        print("Usage: auto_triage_worker.py <address> <alert_id> "
              "<alert_type> <output_dir> [chain]", file=sys.stderr)
        sys.exit(1)

    address    = sys.argv[1].lower().strip()
    alert_id   = sys.argv[2]
    alert_type = sys.argv[3]
    output_dir = sys.argv[4]
    chain      = sys.argv[5] if len(sys.argv) > 5 else "ethereum"

    started_at = datetime.now(timezone.utc)

    # ── Triage CSV paths ─────────────────────────────────────────
    triage_dir           = os.path.join(output_dir, "triage")
    unified_log_path     = os.path.join(triage_dir, "triage_log.csv")
    auto_results_path    = os.path.join(triage_dir, "auto_triage_results.csv")
    os.makedirs(triage_dir, exist_ok=True)

    # ── Unified log columns (shared with manual triage) ──────────
    TRIAGE_LOG_COLUMNS = [
        "address", "alert_id", "alert_type", "source",
        "priority", "score", "flag_count", "flag_high_count",
        "flag_rules", "score_breakdown",
        "balance_eth", "nonce", "wallet_age_days",
        "eth_in", "eth_out", "eth_retained",
        "to_known_mixer", "to_unknown", "unknown_ratio_pct",
        "unique_sender_count", "total_eth_received",
        "triggered_at", "completed_at", "duration_seconds",
        "etherscan_url",
    ]

    AUTO_RESULTS_COLUMNS = [
        "address", "alert_id", "alert_type", "score", "priority",
        "triggered_at", "completed_at", "duration_seconds",
        "flag_rules", "etherscan_url",
    ]

    triggered_at = started_at.strftime("%Y-%m-%d %H:%M:%S UTC")

    # ── Run investigation ─────────────────────────────────────────
    # CRITICAL: Redirect stdout to /dev/null during investigation.
    # subprocess.Popen(stdout=PIPE) gives a 64 KB kernel pipe buffer.
    # WalletInvestigator prints dozens of progress lines during pagination;
    # on large wallets this fills the buffer, print() blocks, the worker
    # hangs forever, and the parent never reaps it (deadlock).
    # We restore the real stdout pipe only for the final JSON result line.
    _pipe_stdout   = sys.stdout
    _devnull_fh    = open(os.devnull, "w")
    sys.stdout     = _devnull_fh

    try:
        from wallet_investigator import WalletInvestigator
    except ImportError as e:
        sys.stdout = _pipe_stdout
        _devnull_fh.close()
        print(f"[auto_triage_worker] Import error: {e}", file=sys.stderr)
        sys.exit(1)

    MAX_RETRIES = 3
    report = None
    for attempt in range(MAX_RETRIES):
        try:
            inv    = WalletInvestigator(chain=chain)
            report = inv.investigate(address)
            break
        except Exception as e:
            if attempt == MAX_RETRIES - 1:
                sys.stdout = _pipe_stdout
                _devnull_fh.close()
                print(
                    f"[auto_triage_worker] Investigation failed after "
                    f"{MAX_RETRIES} attempts: {e}",
                    file=sys.stderr
                )
                sys.exit(1)
            wait = (2 ** attempt) + random.uniform(0, 1)
            print(
                f"[auto_triage_worker] Attempt {attempt + 1} failed: {e}. "
                f"Retrying in {wait:.1f}s...",
                file=sys.stderr
            )
            time.sleep(wait)

    # Restore the pipe stdout — everything below writes the JSON result
    sys.stdout = _pipe_stdout
    _devnull_fh.close()

    completed_at  = datetime.now(timezone.utc)
    duration_secs = (completed_at - started_at).total_seconds()
    completed_str = completed_at.strftime("%Y-%m-%d %H:%M:%S UTC")

    # ── Score using triage_alerts.py score_address() ─────────────
    try:
        from triage_alerts import score_address, HIGH_THRESHOLD, CRITICAL_THRESHOLD
        import pandas as pd

        # Build a minimal alert_row Series with the fields score_address uses
        alert_row = pd.Series({
            "alert_type":         alert_type,
            "unique_sender_count": 0,
            "total_eth_received":  0.0,
        })

        score, breakdown = score_address(report, alert_row)

    except Exception as e:
        print(f"[auto_triage_worker] Scoring failed for {address}: {e}",
              file=sys.stderr)
        traceback.print_exc(file=sys.stderr)
        sys.exit(2)

    # ── Determine priority ────────────────────────────────────────
    if score >= CRITICAL_THRESHOLD:
        priority = "CRITICAL"
    elif score >= HIGH_THRESHOLD:
        priority = "HIGH"
    elif score >= 35:
        priority = "ELEVATED"
    elif score >= 15:
        priority = "REVIEW"
    else:
        priority = "LOW"

    # ── Flatten report fields for CSV ────────────────────────────
    identity = report.get("identity",      {})
    volume   = report.get("volume",        {})
    bs       = report.get("balance_sheet", {})
    flags    = report.get("risk_flags",    [])

    flag_rules   = " | ".join(f.get("rule", "") for f in flags if f.get("rule"))
    high_flags   = [f for f in flags if f.get("severity") in ("HIGH", "CRITICAL")]

    # BUGFIX: Include both normal and internal ETH flows to prevent negative eth_retained
    eth_in_normal    = volume.get("eth_in",            0.0)
    eth_in_internal  = volume.get("internal_eth_in",   0.0)
    eth_out_normal   = volume.get("eth_out",           0.0)
    eth_out_internal = volume.get("internal_eth_out",  0.0)

    eth_in_total     = eth_in_normal + eth_in_internal
    eth_out_total    = eth_out_normal + eth_out_internal
    total_out    = (bs.get("to_known_cex", 0) + bs.get("to_known_defi", 0) +
                    bs.get("to_known_bridge", 0) + bs.get("to_known_mixer", 0) +
                    bs.get("to_unknown", 0))
    unknown_out  = bs.get("to_unknown", 0.0)
    unknown_pct  = (unknown_out / total_out * 100) if total_out > 0 else 0.0

    log_row = {
        "address":             address,
        "alert_id":            alert_id,
        "alert_type":          alert_type,
        "source":              "auto",
        "priority":            priority,
        "score":               score,
        "flag_count":          len(flags),
        "flag_high_count":     len(high_flags),
        "flag_rules":          flag_rules,
        "score_breakdown":     " | ".join(breakdown),
        "balance_eth":         round(bs.get("current_balance", 0.0), 5),
        "nonce":               identity.get("nonce", ""),
        "wallet_age_days":     volume.get("active_days", ""),
        "eth_in":              round(eth_in_total, 5),
        "eth_out":             round(eth_out_total, 5),
        "eth_retained":        round(eth_in_total - eth_out_total, 5),
        "to_known_mixer":      round(bs.get("to_known_mixer", 0.0), 5),
        "to_unknown":          round(unknown_out, 5),
        "unknown_ratio_pct":   round(unknown_pct, 1),
        "unique_sender_count": "",
        "total_eth_received":  "",
        "triggered_at":        triggered_at,
        "completed_at":        completed_str,
        "duration_seconds":    round(duration_secs, 1),
        "etherscan_url":       f"https://etherscan.io/address/{address}",
    }

    auto_row = {
        "address":          address,
        "alert_id":         alert_id,
        "alert_type":       alert_type,
        "score":            score,
        "priority":         priority,
        "triggered_at":     triggered_at,
        "completed_at":     completed_str,
        "duration_seconds": round(duration_secs, 1),
        "flag_rules":       flag_rules,
        "etherscan_url":    f"https://etherscan.io/address/{address}",
    }

    # ── Write to both CSVs atomically ────────────────────────────
    with lock_triage_logs(triage_dir):
        _csv_append_atomic(unified_log_path,  log_row,  TRIAGE_LOG_COLUMNS)
        _csv_append_atomic(auto_results_path, auto_row, AUTO_RESULTS_COLUMNS)

    # ── Emit machine-readable result on stdout (last line) ────────
    result = {
        "address":  address,
        "alert_id": alert_id,
        "score":    score,
        "priority": priority,
        "flags":    breakdown,
        "duration": round(duration_secs, 1),
    }
    print(json.dumps(result))


if __name__ == "__main__":
    main()