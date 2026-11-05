"""
dashboard/app.py
Flask backend for Blockchain Intelligence Dashboard.
Reads existing CSV output files and spawns investigation/trace subprocesses.
Never imports from or modifies the existing toolkit scripts.
"""
# CHANGE LOG
# 2026-06-11  NEW: SelfHealingPipe — _ensure_monitor_pipe() now logs
#             pipe-pane failures (previously swallowed) and skips quietly
#             when the pipe is already attached; /api/system/status also
#             calls it so a dropped pipe re-attaches on the next dashboard
#             poll without manual intervention.

import csv
import hashlib
import html
import json
import os
import re as _re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from collections import defaultdict, deque
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlparse

from flask import Flask, Response, jsonify, request, send_from_directory, stream_with_context

# Path resolution: os.path anchored to the file's location so it works
# regardless of the working directory when the server is started.
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ALERTS_CSV   = os.path.join(PROJECT_ROOT, "alerts", "chain_monitor_alerts.csv")
TRIAGE_LOG   = os.path.join(PROJECT_ROOT, "alerts", "triage", "triage_log.csv")
AUTO_TRIAGE  = os.path.join(PROJECT_ROOT, "alerts", "triage", "auto_triage_results.csv")

# Keep PROJECT_DIR as a Path for the rest of the code that uses it
PROJECT_DIR   = Path(PROJECT_ROOT)
FRONTEND_DIST = Path(__file__).parent / "frontend" / "dist"

# Fix 2: load KNOWN_LABELS from the toolkit for node-type classification in the graph endpoint
sys.path.insert(0, PROJECT_ROOT)
from monitor_alert_store import ensure_alert_sequence, lock_alert_log
from triage_alert_store import lock_triage_logs

try:
    from wallet_investigator import (
        CHAIN_CONFIG as _CHAIN_CONFIG,
        KNOWN_LABELS as _KNOWN_LABELS,
        get_known_label as _get_known_label,
    )
except Exception:
    _CHAIN_CONFIG = {}
    _KNOWN_LABELS = {}
    _get_known_label = None

# Layer 2 imports — add project root to path
_L2_ROOT = os.path.dirname(PROJECT_ROOT) if 'dashboard' in PROJECT_ROOT else PROJECT_ROOT
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

try:
    # Ensure .env is loaded for core modules regardless of CWD
    from dotenv import load_dotenv as _load_dotenv
    _load_dotenv(os.path.join(PROJECT_ROOT, '.env'), override=False)
except Exception:
    pass

try:
    from core.database import db as l2_db
    from core.config import config as l2_config
    # entity_manager sets up a FileHandler(config.log_file) at module level.
    # If app.py runs from dashboard/, the relative path resolves incorrectly.
    # Fix it to absolute before any downstream import touches it.
    if not os.path.isabs(l2_config.log_file):
        l2_config.log_file = os.path.join(PROJECT_ROOT, l2_config.log_file)
    os.makedirs(os.path.dirname(l2_config.log_file), exist_ok=True)
    from tweet_generator import DraftValidationError, TweetGenerator
    from signal_engine import SignalEvent
    from core.reporting import (
        build_signal_report,
        signal_evidence_digest,
        validate_claim_evidence,
    )
    L2_AVAILABLE = True
except Exception as _l2_err:
    L2_AVAILABLE = False
    build_signal_report = None
    signal_evidence_digest = None
    validate_claim_evidence = None
    print(f"[app.py] Layer 2 not available: {_l2_err}")

try:
    from watchlist import watchlist as _watchlist
except Exception as _wl_err:
    _watchlist = None
    print(f"[app.py] Watchlist not available: {_wl_err}")


def _category_to_indicator(category: str) -> str:
    """Map an address category slug to a TraceGraph risk indicator. New slugs
    (exchange_cex, scammer, …) plus legacy fallbacks (cex, defi) for records
    labelled before the category list was revised. Shared by get_node_type
    (KNOWN_LABELS) and the trace endpoint's DB address_type fallback."""
    category = (category or "").lower()
    if category in ("mixer",):                               return "mixer"
    if category in ("exchange_cex", "cex_deposit", "cex"):   return "cex"
    if category in ("exchange_dex", "defi_protocol", "defi"): return "defi"
    if category in ("bridge",):                              return "bridge"
    if category in ("high_risk", "scammer", "hacker"):       return "high_risk"
    if category in ("sanctioned",):                          return "sanctioned"  # NEW: TraceGraph risk indicator
    return "unknown"  # treasury, smart_contract, etc. → no special color


def get_node_type(address: str, chain: str = "ethereum") -> str:
    normalized_chain = (chain or "ethereum").strip().lower()
    if _get_known_label is not None:
        info = _get_known_label(address, normalized_chain, labels=_KNOWN_LABELS)
    else:
        label_key = (
            address.lower().strip()
            if normalized_chain == "ethereum"
            else f"{normalized_chain}:{address.lower().strip()}"
        )
        info = _KNOWN_LABELS.get(label_key, {})
    return _category_to_indicator(info.get("category", ""))


def get_node_label(address: str, chain: str = "ethereum") -> str:
    """Get human-readable label for an address, if known."""
    normalized_chain = (chain or "ethereum").strip().lower()
    if _get_known_label is not None:
        info = _get_known_label(address, normalized_chain, labels=_KNOWN_LABELS)
    else:
        label_key = (
            address.lower().strip()
            if normalized_chain == "ethereum"
            else f"{normalized_chain}:{address.lower().strip()}"
        )
        info = _KNOWN_LABELS.get(label_key, {})
    return info.get("label", "")

app = Flask(__name__, static_folder=str(FRONTEND_DIST), static_url_path="")
# CORS intentionally omitted: the dashboard is same-origin in both dev
# (vite proxies /api -> :5000) and prod (Flask serves the built SPA + API
# on one port), so no Access-Control headers are needed. (audit Medium #3)

# Job registry: job_id -> {type, process, lines, status, returncode, meta}
jobs: dict = {}
jobs_lock = threading.Lock()
MAX_JOBS = 3

# NEW: EdgeInvestigationPanel — per-trace edge cache.
# Keyed by (seed_address_lower, direction) -> list of serialized edge dicts.
# Populated after each successful /api/trace/result build; last trace per
# seed+direction wins (single-trace workflow). Served by /api/trace/edges.
_trace_edge_cache: dict = {}

# Persist the edge cache to disk so edge panels keep working after a Flask
# restart (the in-memory dict is otherwise lost). One JSON file per
# (seed, direction); each file capped to avoid unbounded growth.
EDGE_CACHE_DIR = Path(__file__).parent / "cache"
EDGE_CACHE_MAX = 500  # max edges persisted per (seed, direction) file
_SEED_RE = _re.compile(r"^0x[0-9a-f]{40}$")
_VALID_DIRECTIONS = {"forward", "backward", "both"}


def _persist_edge_cache(seed: str, direction: str, edges: list) -> None:
    """Write a (seed, direction) cache entry to dashboard/cache/edges_<seed>_<dir>.json.
    Capped at EDGE_CACHE_MAX edges. Fail-safe: any error logs and continues."""
    if not _SEED_RE.match(seed or "") or direction not in _VALID_DIRECTIONS:
        return  # guard against odd values ending up in a filename
    try:
        EDGE_CACHE_DIR.mkdir(parents=True, exist_ok=True)
        path = EDGE_CACHE_DIR / f"edges_{seed}_{direction}.json"
        path.write_text(json.dumps(edges[:EDGE_CACHE_MAX]))
    except Exception as e:
        print(f"[app.py] edge cache persist failed for {seed} {direction}: {e}")


def _load_edge_cache_from_disk() -> None:
    """Load all edges_*.json files into _trace_edge_cache on startup."""
    try:
        if not EDGE_CACHE_DIR.exists():
            return
        loaded = 0
        for path in EDGE_CACHE_DIR.glob("edges_*.json"):
            # filename: edges_<seed>_<direction>.json
            stem = path.stem[len("edges_"):]
            seed, _, direction = stem.rpartition("_")
            if not _SEED_RE.match(seed) or direction not in _VALID_DIRECTIONS:
                continue
            try:
                _trace_edge_cache[(seed, direction)] = json.loads(path.read_text())[:EDGE_CACHE_MAX]
                loaded += 1
            except Exception as e:
                print(f"[app.py] edge cache load failed for {path.name}: {e}")
        if loaded:
            print(f"[app.py] loaded {loaded} edge cache file(s) from disk")
    except Exception as e:
        print(f"[app.py] edge cache load scan failed: {e}")


_load_edge_cache_from_disk()

# NEW: EdgeInvestigationPanel — current ETH spot price for USD conversion in
# the edges endpoint. Imported fail-safe: a missing oracle just means null USD.
try:
    from core.price_oracle import oracle as _price_oracle
except Exception as _po_err:
    _price_oracle = None
    print(f"[app.py] Price oracle not available: {_po_err}")

# NEW: AnsiColors — server-side ANSI stripper. Applied only to the pipeline,
# enrichment, and triage SSE streams (plain text suffices there). The monitor
# and investigate/trace streams keep their escape codes; the frontend renders
# them as colors with ansi-to-html.
_ANSI_ESCAPE = _re.compile(r'\x1B(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])')


def strip_ansi(text: str) -> str:
    return _ANSI_ESCAPE.sub('', text)

# System process state — NEW: ControlTab
# The chain monitor runs in a tmux session so it outlives the Flask process;
# its "job id" is the sentinel string 'tmux:monitor', never a jobs{} entry.
# Pipeline / enrichment / triage are short-lived spawn_job() subprocesses.
_monitor_job_id = None
_monitor_start_time = None
_pipeline_job_id = None
_enrich_job_id = None
_triage_job_id = None
_last_pipeline_summary = None

MONITOR_TMUX_SESSION = "monitor"
# Dashboard-managed window inside the session. Targeting a dedicated window
# (not the session's active pane) matters: the analyst keeps an interactive
# shell in this session, and stop must never kill their shell.
MONITOR_TMUX_WINDOW = "chainmon"
MONITOR_TMUX_TARGET = f"{MONITOR_TMUX_SESSION}:{MONITOR_TMUX_WINDOW}"
MONITOR_LOG = os.path.join(PROJECT_ROOT, "logs", "monitor.log")

# Current positional schema; appended fields keep legacy rows readable.
ALERT_SCHEMA = [
    "alert_id", "timestamp_utc", "block_number", "alert_type", "matched_address",
    "address_label", "address_category", "direction", "explorer_url", "notes",
    "counterparty_address", "counterparty_label", "value_eth", "tx_hash",
    "unique_sender_count", "window_minutes", "total_eth_received", "senders",
    "tx_hashes", "first_seen_block",
    "wallet_age_days", "tx_count_in_window", "velocity_window_minutes",
    "eth_received_window", "max_nonce", "velocity_signals",
    "token_symbol", "token_contract", "token_creator", "spoof_reason",
    "resembles", "recipients", "recipient_count",
    "chain",
]


# ── CSV helpers ─────────────────────────────────────────────────────

def read_alerts_csv() -> list[dict]:
    if not os.path.exists(ALERTS_CSV):
        return []
    rows = []
    try:
        with open(ALERTS_CSV, newline="", encoding="utf-8") as f:
            reader = csv.reader(f)
            next(reader, None)  # skip header row (may be mismatched)
            for row in reader:
                record = {col: (row[i] if i < len(row) else "") for i, col in enumerate(ALERT_SCHEMA)}
                rows.append(record)
    except Exception as e:
        app.logger.error(f"Error reading alerts CSV: {e}")
    return rows


def read_csv_dicts(path) -> list[dict]:
    if not os.path.exists(path):
        return []
    try:
        with open(path, newline="", encoding="utf-8") as f:
            return [dict(row) for row in csv.DictReader(f)]
    except Exception as e:
        app.logger.error(f"Error reading {path}: {e}")
        return []


# ── Job management ──────────────────────────────────────────────────

def active_job_count() -> int:
    with jobs_lock:
        return sum(1 for j in jobs.values() if j["status"] == "running")


def _drain_subprocess(job_id: str, process) -> None:
    job = jobs[job_id]
    try:
        for raw in iter(process.stdout.readline, ""):
            if raw:
                with jobs_lock:
                    job["lines"].append(raw.rstrip("\n"))
    except Exception:
        pass
    process.wait()
    with jobs_lock:
        if job["status"] != "cancelled":
            job["status"] = "done" if process.returncode == 0 else "error"
        job["returncode"] = process.returncode


def spawn_job(cmd: list[str], meta: dict) -> str:
    import subprocess
    job_id = str(uuid.uuid4())

    # Cause 1 fix: child Python process buffers stdout in 8 KB blocks when
    # writing to a pipe (not a TTY). -u and PYTHONUNBUFFERED=1 together force
    # line-by-line flushing so readline() in _drain_subprocess unblocks
    # immediately after each print(), not after 8 KB accumulates.
    env = os.environ.copy()
    env["PYTHONUNBUFFERED"] = "1"
    if cmd and cmd[0] == sys.executable:
        cmd = [cmd[0], "-u"] + cmd[1:]

    process = subprocess.Popen(
        cmd,
        cwd=str(PROJECT_DIR),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
        env=env,
    )
    with jobs_lock:
        jobs[job_id] = {**meta, "process": process, "lines": [], "status": "running", "returncode": None}
    t = threading.Thread(target=_drain_subprocess, args=(job_id, process), daemon=True)
    t.start()
    return job_id


def sse_stream(job_id: str, strip: bool = False):
    """Generator that yields SSE events from a job's stdout buffer.
    strip=True removes ANSI escape codes server-side (pipeline, enrichment,
    triage); default False preserves them for client-side color rendering."""
    sent = 0
    while True:
        with jobs_lock:
            job = jobs.get(job_id)
            if job is None:
                yield f"data: {json.dumps({'error': 'job not found'})}\n\n"
                return
            current_lines = list(job["lines"])
            status = job["status"]

        new_lines = current_lines[sent:]
        for line in new_lines:
            out = strip_ansi(line) if strip else line  # NEW: AnsiColors
            yield f"data: {json.dumps({'line': out})}\n\n"
            sent += 1

        if status != "running" and sent >= len(current_lines):
            yield f"data: {json.dumps({'done': True, 'status': status})}\n\n"
            return

        time.sleep(0.08)


def _cancel_job(job_id: str) -> str:
    """Terminate a running job. Returns the final status string."""
    with jobs_lock:
        job = jobs.get(job_id)
        if job is None:
            return "not_found"
        if job["status"] != "running":
            return job["status"]
        proc = job["process"]
        job["status"] = "cancelled"   # set BEFORE releasing lock and calling terminate

    # Outside lock: signal the process
    try:
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
    except Exception:
        pass
    return "cancelled"


# ── API routes ──────────────────────────────────────────────────────

_ETH_ADDRESS_RE = _re.compile(r"^0x[0-9a-fA-F]{40}$")


def is_valid_eth_address(addr: str) -> bool:
    """True if addr is a well-formed 0x-prefixed 20-byte hex address."""
    return bool(addr) and bool(_ETH_ADDRESS_RE.match(addr))


@app.get("/api/alerts")
def api_alerts():
    alerts = read_alerts_csv()
    alerts.reverse()  # newest first
    return jsonify(alerts)


def _delete_monitor_alerts(alert_ids=None, delete_all=False):
    """Delete active monitor CSV rows atomically; archives and cursor stay intact."""
    with lock_alert_log(ALERTS_CSV):
        if not os.path.exists(ALERTS_CSV):
            return 0

        ensure_alert_sequence(ALERTS_CSV)
        csv.field_size_limit(sys.maxsize)
        with open(ALERTS_CSV, newline="", encoding="utf-8") as alerts_file:
            reader = csv.DictReader(alerts_file)
            fieldnames = reader.fieldnames
            if not fieldnames or "alert_id" not in fieldnames:
                raise ValueError("Monitor alert CSV is missing its alert_id column")
            rows = list(reader)

        if any(None in row for row in rows):
            raise ValueError("Monitor alert CSV contains malformed rows; no alerts were deleted")

        target_ids = set(alert_ids or [])
        target_counts = {}
        for row in rows:
            alert_id = row.get("alert_id", "")
            if alert_id in target_ids:
                target_counts[alert_id] = target_counts.get(alert_id, 0) + 1
        duplicates = sorted(alert_id for alert_id, count in target_counts.items() if count > 1)
        if duplicates and not delete_all:
            raise ValueError(
                "Duplicate alert IDs prevent safe selected deletion; clear all active alerts instead"
            )

        if delete_all:
            deleted_count = len(rows)
            remaining = []
        else:
            remaining = [row for row in rows if row.get("alert_id", "") not in target_ids]
            deleted_count = len(rows) - len(remaining)
            if deleted_count == 0:
                return 0

        directory = os.path.dirname(os.path.abspath(ALERTS_CSV))
        descriptor, temporary_path = tempfile.mkstemp(prefix=".alerts-", dir=directory)
        try:
            with os.fdopen(descriptor, "w", newline="", encoding="utf-8") as output:
                writer = csv.DictWriter(output, fieldnames=fieldnames, extrasaction="raise")
                writer.writeheader()
                writer.writerows(
                    {field: row.get(field, "") for field in fieldnames}
                    for row in remaining
                )
                output.flush()
                os.fsync(output.fileno())
            os.replace(temporary_path, ALERTS_CSV)
        except Exception:
            try:
                os.unlink(temporary_path)
            except FileNotFoundError:
                pass
            raise
        return deleted_count


@app.delete("/api/alerts/<alert_id>")
def api_alert_delete(alert_id: str):
    """Permanently delete one alert from the active monitor history."""
    if not _re.fullmatch(r"ALERT-\d+", alert_id):
        return jsonify({"error": "Invalid alert ID"}), 400
    try:
        deleted_count = _delete_monitor_alerts(alert_ids=[alert_id])
        if deleted_count == 0:
            return jsonify({"error": f"Alert {alert_id} not found"}), 404
        return jsonify({"alert_id": alert_id, "deleted_count": deleted_count})
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 409
    except Exception as exc:
        app.logger.error(f"[api_alert_delete] {alert_id}: {exc}")
        return jsonify({"error": "Could not delete monitor alert"}), 500


@app.post("/api/alerts/delete")
def api_alerts_delete_many():
    """Delete selected active alerts or all active alerts with typed confirmation."""
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "JSON object required"}), 400

    delete_all = data.get("all") is True
    if delete_all:
        if data.get("confirm") != "DELETE ALL MONITOR ALERTS":
            return jsonify({
                "error": "confirm must equal 'DELETE ALL MONITOR ALERTS' to clear all monitor alerts"
            }), 400
        alert_ids = None
    else:
        raw_ids = data.get("ids")
        if (
            not isinstance(raw_ids, list)
            or not raw_ids
            or any(not isinstance(alert_id, str) or not _re.fullmatch(r"ALERT-\d+", alert_id)
                   for alert_id in raw_ids)
        ):
            return jsonify({
                "error": "ids must be a non-empty list of valid alert IDs"
            }), 400
        alert_ids = sorted(set(raw_ids))

    try:
        deleted_count = _delete_monitor_alerts(alert_ids=alert_ids, delete_all=delete_all)
        return jsonify({"all": delete_all, "deleted_count": deleted_count})
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 409
    except Exception as exc:
        app.logger.error(f"[api_alerts_delete_many] all={delete_all}: {exc}")
        return jsonify({"error": "Could not delete monitor alerts"}), 500


def _read_triage_file(path: str, source_tag: str) -> list[dict]:
    """
    Read one triage CSV with csv.reader, normalise to a common schema,
    and tag every row with source_tag. Returns [] if the file is absent,
    empty, or unreadable. Skips rows with a missing / non-0x address.
    """
    if not os.path.exists(path):
        return []
    rows = []
    try:
        # NEW: [TriageFieldLimit] legacy rows carry flag_rules fields far above
        # the 128KB stdlib default; without this the reader aborts at the first
        # oversized row and silently hides everything written after it
        csv.field_size_limit(sys.maxsize)
        with open(path, newline="", encoding="utf-8") as f:
            reader = csv.reader(f)
            header = next(reader, None)
            if not header:
                return []
            header = [h.strip() for h in header]
            idx = {col: i for i, col in enumerate(header)}

            def get(row, col):
                i = idx.get(col)
                return row[i].strip() if i is not None and i < len(row) else ""

            for row in reader:
                addr = get(row, "address")
                if not addr.startswith("0x"):
                    continue
                try:
                    score = int(float(get(row, "score") or 0))
                except (ValueError, TypeError):
                    score = 0
                rows.append({
                    "address":          addr,
                    "chain":            get(row, "chain").lower() or None,
                    "score":            score,
                    "priority":         get(row, "priority"),
                    "alert_type":       get(row, "alert_type"),
                    "source":           source_tag,
                    "flag_rules":       get(row, "flag_rules"),
                    "eth_in":           get(row, "eth_in"),
                    "eth_retained":     get(row, "eth_retained"),
                    "triggered_at":     get(row, "triggered_at"),
                    "completed_at":     get(row, "completed_at"),
                    "triaged_at":       get(row, "completed_at") or get(row, "triggered_at"),
                    "duration_seconds": get(row, "duration_seconds"),
                    "etherscan_url":    get(row, "etherscan_url"),
                })
    except Exception as e:
        app.logger.error(f"Error reading triage file {path}: {e}")
    return rows


@app.get("/api/triage")
def api_triage():
    with lock_triage_logs(os.path.dirname(TRIAGE_LOG)):
        manual_rows = _read_triage_file(TRIAGE_LOG, "manual")
        auto_rows   = _read_triage_file(AUTO_TRIAGE, "auto")

    # Keep chains separate; legacy rows without provenance remain unassigned.
    best: dict    = {}
    sources: dict = {}

    for row in manual_rows + auto_rows:
        addr = row["address"]
        identity = (row["chain"], addr.lower())
        sources.setdefault(identity, set()).add(row["source"])

        if identity not in best:
            best[identity] = row
        else:
            existing = best[identity]
            if row["score"] > existing["score"]:
                best[identity] = row
            elif row["score"] == existing["score"]:
                # Tie-break: most recent completed_at wins (lexicographic on ISO timestamps)
                if row["completed_at"] > existing["completed_at"]:
                    best[identity] = row

    # Build final list; set source='both' where the address appeared in both files
    merged = []
    for identity, row in best.items():
        if len(sources[identity]) > 1:
            row["source"] = "both"
        merged.append(row)

    merged.sort(key=lambda r: r["score"], reverse=True)
    return jsonify(merged)


def _delete_triage_records(addresses=None, delete_all=False):
    """Delete per-address results from both triage logs without touching evidence."""
    log_paths = [TRIAGE_LOG, AUTO_TRIAGE]
    target_addresses = {address.lower() for address in (addresses or [])}

    with lock_triage_logs(os.path.dirname(TRIAGE_LOG)):
        snapshots = {}
        rewrites = {}
        staged = {}
        deleted_count = 0

        for path in log_paths:
            if not os.path.exists(path):
                continue
            with open(path, "rb") as source:
                snapshots[path] = source.read()

            with open(path, newline="", encoding="utf-8") as source:
                reader = csv.DictReader(source)
                fieldnames = reader.fieldnames
                if not fieldnames or "address" not in fieldnames:
                    raise ValueError(f"{os.path.basename(path)} is missing its address column")
                rows = list(reader)
            if any(None in row for row in rows):
                raise ValueError(f"{os.path.basename(path)} contains malformed rows")

            if delete_all:
                deleted_count += len(rows)
                remaining = []
            else:
                remaining = [
                    row for row in rows
                    if (row.get("address") or "").strip().lower() not in target_addresses
                ]
                deleted_count += len(rows) - len(remaining)
            rewrites[path] = (fieldnames, remaining)

        try:
            for path, (fieldnames, remaining) in rewrites.items():
                directory = os.path.dirname(path)
                descriptor, temporary_path = tempfile.mkstemp(prefix=".triage-", dir=directory)
                try:
                    with os.fdopen(descriptor, "w", newline="", encoding="utf-8") as output:
                        writer = csv.DictWriter(
                            output, fieldnames=fieldnames, extrasaction="raise"
                        )
                        writer.writeheader()
                        writer.writerows(
                            {field: row.get(field, "") for field in fieldnames}
                            for row in remaining
                        )
                        output.flush()
                        os.fsync(output.fileno())
                    staged[path] = temporary_path
                except Exception:
                    try:
                        os.unlink(temporary_path)
                    except FileNotFoundError:
                        pass
                    raise
        except Exception:
            for staged_path in staged.values():
                try:
                    os.unlink(staged_path)
                except FileNotFoundError:
                    pass
            raise

        if not delete_all and deleted_count == 0:
            for staged_path in staged.values():
                os.unlink(staged_path)
            return 0

        replaced = []
        try:
            for path, temporary_path in staged.items():
                os.replace(temporary_path, path)
                replaced.append(path)
        except Exception:
            for path in reversed(replaced):
                descriptor, restore_path = tempfile.mkstemp(
                    prefix=".triage-restore-", dir=os.path.dirname(path)
                )
                with os.fdopen(descriptor, "wb") as restore_file:
                    restore_file.write(snapshots[path])
                    restore_file.flush()
                    os.fsync(restore_file.fileno())
                os.replace(restore_path, path)
            raise
        finally:
            for temporary_path in staged.values():
                try:
                    os.unlink(temporary_path)
                except FileNotFoundError:
                    pass

        return deleted_count


@app.delete("/api/triage/<address>")
def api_triage_delete(address: str):
    """Delete all manual and automatic triage rows for one wallet address."""
    if not is_valid_eth_address(address):
        return jsonify({"error": "Invalid Ethereum address"}), 400
    address = address.lower()
    try:
        deleted_count = _delete_triage_records(addresses=[address])
        if deleted_count == 0:
            return jsonify({"error": f"No triage results found for {address}"}), 404
        return jsonify({"address": address, "deleted_count": deleted_count})
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 409
    except Exception as exc:
        app.logger.error(f"[api_triage_delete] {address}: {exc}")
        return jsonify({"error": "Could not delete triage results"}), 500


@app.post("/api/triage/delete")
def api_triage_delete_many():
    """Delete selected addresses from both triage logs or clear them all."""
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "JSON object required"}), 400

    delete_all = data.get("all") is True
    if delete_all:
        if data.get("confirm") != "DELETE ALL TRIAGE RESULTS":
            return jsonify({
                "error": "confirm must equal 'DELETE ALL TRIAGE RESULTS' to clear triage"
            }), 400
        addresses = None
    else:
        raw_addresses = data.get("addresses")
        if (
            not isinstance(raw_addresses, list)
            or not raw_addresses
            or any(
                not isinstance(address, str) or not is_valid_eth_address(address)
                for address in raw_addresses
            )
        ):
            return jsonify({
                "error": "addresses must be a non-empty list of valid Ethereum addresses"
            }), 400
        addresses = sorted({address.lower() for address in raw_addresses})

    try:
        deleted_count = _delete_triage_records(addresses=addresses, delete_all=delete_all)
        return jsonify({"all": delete_all, "deleted_count": deleted_count})
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 409
    except Exception as exc:
        app.logger.error(f"[api_triage_delete_many] all={delete_all}: {exc}")
        return jsonify({"error": "Could not delete triage results"}), 500


@app.post("/api/investigate")
def api_investigate():
    data = request.get_json(silent=True) or {}
    address = (data.get("address") or "").strip()
    chain = (data.get("chain") or "ethereum").strip().lower()
    enrich_usd = data.get("enrich_usd", True)  # NEW: Feature3(USD trace) — on by default
    if not address:
        return jsonify({"error": "address required"}), 400
    if active_job_count() >= MAX_JOBS:
        return jsonify({"error": "max 3 concurrent jobs — try again shortly"}), 429

    cmd = [sys.executable, str(PROJECT_DIR / "wallet_investigator.py"), address, chain]
    if enrich_usd:  # NEW: Feature3(USD trace)
        cmd.append("--enrich-usd")  # NEW: Feature3(USD trace)
    job_id = spawn_job(cmd, {"type": "investigate", "address": address, "chain": chain,
                             "enrich_usd": bool(enrich_usd)})  # NEW: Feature3(USD trace)
    return jsonify({"job_id": job_id})


@app.get("/api/investigate/stream/<job_id>")
def api_investigate_stream(job_id: str):
    if job_id not in jobs:
        return jsonify({"error": "job not found"}), 404
    # Cause 2 fix: stream_with_context keeps the Flask app context alive for
    # the lifetime of the generator; Connection: keep-alive prevents proxies
    # from closing the SSE connection prematurely.
    return Response(
        stream_with_context(sse_stream(job_id)),
        mimetype="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )


@app.post("/api/trace")
def api_trace():
    data = request.get_json(silent=True) or {}
    address = (data.get("address") or "").strip()
    direction = (data.get("direction") or "forward").strip()
    depth = str(data.get("depth") or 2)
    min_eth = str(data.get("min_eth") or 0.1)
    chain = (data.get("chain") or "ethereum").strip().lower()
    min_usd_raw = data.get("min_usd")  # NEW: Feature3(USD trace)
    min_usd = str(min_usd_raw) if min_usd_raw not in (None, "") else ""  # NEW: Feature3(USD trace)
    integer_options = {
        "start_block": 0,
        "end_block": 99_999_999,
        "seed_record_cap": 0,
    }
    parsed_options = {}
    for name, default in integer_options.items():
        raw_value = data.get(name)
        if raw_value in (None, ""):
            parsed_options[name] = default
            continue
        if isinstance(raw_value, bool):
            return jsonify({"error": f"{name} must be a non-negative integer"}), 400
        try:
            parsed = int(raw_value)
        except (TypeError, ValueError):
            return jsonify({"error": f"{name} must be a non-negative integer"}), 400
        if parsed < 0 or str(parsed) != str(raw_value).strip():
            return jsonify({"error": f"{name} must be a non-negative integer"}), 400
        parsed_options[name] = parsed

    if parsed_options["end_block"] < parsed_options["start_block"]:
        return jsonify({"error": "end_block must be greater than or equal to start_block"}), 400
    trace_tokens = data.get("trace_tokens", True)
    if not isinstance(trace_tokens, bool):
        return jsonify({"error": "trace_tokens must be a boolean"}), 400
    if not address:
        return jsonify({"error": "address required"}), 400
    if active_job_count() >= MAX_JOBS:
        return jsonify({"error": "max 3 concurrent jobs — try again shortly"}), 429

    cmd = [
        sys.executable, str(PROJECT_DIR / "multi_hop_tracer.py"),
        address, direction, depth, min_eth, chain, min_usd,  # NEW: Feature3(USD trace)
        "--start-block", str(parsed_options["start_block"]),
        "--end-block", str(parsed_options["end_block"]),
        "--seed-record-cap", str(parsed_options["seed_record_cap"]),
    ]
    if not trace_tokens:
        cmd.append("--no-token-tracing")
    job_id = spawn_job(
        cmd,
        {"type": "trace", "address": address, "direction": direction,
         "depth": depth, "min_eth": min_eth, "chain": chain,
         "min_usd": min_usd, "start_block": parsed_options["start_block"],
         "end_block": parsed_options["end_block"],
         "seed_record_cap": parsed_options["seed_record_cap"],
         "trace_tokens": trace_tokens},  # NEW: Feature3(USD trace)
    )
    return jsonify({"job_id": job_id})


@app.get("/api/trace/stream/<job_id>")
def api_trace_stream(job_id: str):
    if job_id not in jobs:
        return jsonify({"error": "job not found"}), 404
    return Response(
        stream_with_context(sse_stream(job_id)),
        mimetype="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )


# NEW: TraceResultReachabilityFilter — direction-aware BFS reachability filter
# for api_trace_result(). Replaces the old seed-adjacency filter, which kept
# only edges directly touching the seed and silently dropped every hop-2+
# edge of a multi-hop trace (a depth-2/3 trace request would render as if it
# had only run depth 1). Forward traces walk from -> to starting at the
# seed; backward traces walk to -> from. Any edge whose relevant endpoint is
# not reachable from the seed in that direction is dropped (genuinely
# disconnected/misdirected edges), preserving the original defense-in-depth
# intent while keeping legitimate hop-2+ edges.
def _filter_reachable_edges(edges: list, seed: str, direction: str) -> list:
    adjacency = defaultdict(list)
    for e in edges:
        from_addr = str(e.get("from", "")).lower()
        to_addr = str(e.get("to", "")).lower()
        if direction == "forward":
            adjacency[from_addr].append(to_addr)
        else:  # backward
            adjacency[to_addr].append(from_addr)

    reachable = {seed}
    queue = deque([seed])
    while queue:
        node = queue.popleft()
        for neighbor in adjacency.get(node, []):
            if neighbor not in reachable:
                reachable.add(neighbor)
                queue.append(neighbor)

    if direction == "forward":
        return [e for e in edges if str(e.get("from", "")).lower() in reachable]
    else:  # backward
        return [e for e in edges if str(e.get("to", "")).lower() in reachable]


@app.get("/api/trace/result/<job_id>")
def api_trace_result(job_id: str):
    if job_id not in jobs:
        app.logger.warning(f"[trace/result] job not found: {job_id}")
        return jsonify({"error": "job not found", "edges": [], "nodes": []}), 404
    job = jobs[job_id]
    address = job.get("address", "")
    direction = job.get("direction", "forward")

    # Log what we're looking for
    app.logger.info(f"[trace/result] job={job_id} address={address} direction={direction}")

    short = f"{address[:8]}...{address[-4:]}" if len(address) > 12 else address
    out_dir = PROJECT_DIR / short
    edges = []
    if out_dir.exists():
        # Look for trace CSV matching direction
        for candidate in sorted(out_dir.glob(f"trace_*_{direction}.csv")):
            edges = read_csv_dicts(candidate)
            app.logger.info(f"[trace/result] Loaded {len(edges)} edges from {candidate.name}")
            break
        if not edges:
            for candidate in sorted(out_dir.glob("trace_*.csv")):
                edges = read_csv_dicts(candidate)
                app.logger.info(f"[trace/result] Loaded {len(edges)} edges from {candidate.name} (fallback)")
                break
    else:
        app.logger.warning(f"[trace/result] output dir not found: {out_dir}")

    # FIX 4: Apply direction filter server-side for defense-in-depth.
    # The CSV is already filtered by multi_hop_tracer.py, but this ensures
    # no misdirected edges slip through due to file mismatches or corruption.
    # Normalize seed to lowercase for consistent comparison.
    seed = address.lower()
    edges_before = len(edges)

    edges = _filter_reachable_edges(edges, seed, direction)

    app.logger.info(f"[trace/result] Filtered {edges_before} → {len(edges)} edges for {direction} trace on {seed}")

    # NEW: EvidencePersistence — persist a system-derived evidence record for the
    # trace result when the persistence schema is available. This is intentionally
    # fail-safe and does not block the trace result response if the DB is down.
    try:
        from core.evidence import persist_result_evidence
        persist_result_evidence(
            result_type="multi_hop_trace",
            result_id=f"trace:{job_id}",
            chain=job.get("chain", "ethereum").lower(),
            address=seed,
            payload={
                "direction": direction,
                "edge_count": len(edges),
                "node_count": len(graph_nodes),
                "artifact": "trace_csv",
            },
            source="system",
            evidence_type="report_snapshot",
            status="derived",
        )
    except Exception:
        pass

    # NEW: EdgeInvestigationPanel — cache a richer per-edge dict for the
    # /api/trace/edges endpoint. The dashboard reads CSV rows (one per tx) rather
    # than a live NetworkX graph, so we map the trace CSV columns
    # (from, to, weight, tx_hash, block_time, internal) into the cache schema.
    # USD is computed at request time from the current ETH spot price, never here.
    def _to_cache_edge(e: dict) -> dict:
        try:
            amt = float(e.get("weight") or 0)
        except (TypeError, ValueError):
            amt = 0.0
        try:
            blk = int(float(e.get("block"))) if str(e.get("block", "")).strip() else 0
        except (TypeError, ValueError):
            blk = 0
        return {
            "from":        str(e.get("from", "")).lower(),
            "to":          str(e.get("to", "")).lower(),
            "amount_eth":  amt,
            "tx_hash":     e.get("tx_hash", "") or "",
            "block_time":  e.get("block_time", "") or "",
            "block":       blk,
            "is_internal": str(e.get("internal", "")).strip().lower() in ("true", "1"),
            "token":       e.get("token", "ETH") or "ETH",
            # NEW: EdgePanelHistoricalUSD — carry the tracer's historical price
            # (present when a trace was run with min_usd) so the edge panel can
            # show the value at the time of the transaction, tokens included.
            "usd_value":   e.get("usd_value"),
        }

    _trace_edge_cache[(seed, direction)] = [_to_cache_edge(e) for e in edges]
    _persist_edge_cache(seed, direction, _trace_edge_cache[(seed, direction)])

    # Fix 2: build per-node type info so the frontend can colour nodes from KNOWN_LABELS
    node_ids: set = set()
    for e in edges:
        if e.get("from"): node_ids.add(e["from"])
        if e.get("to"):   node_ids.add(e["to"])

    # Batched fallback: addresses not in KNOWN_LABELS may have an analyst-applied
    # category in addresses.address_type (set via the Label modal). One query for
    # all node addresses keeps this O(1) round-trips. KNOWN_LABELS stays the source
    # of truth; the DB only fills gaps. Fail-safe: any error → empty map, graph
    # still renders from KNOWN_LABELS alone.
    db_types: dict = {}
    if L2_AVAILABLE and node_ids:
        try:
            rows = l2_db.fetch_all(
                "SELECT address, address_type FROM addresses "
                "WHERE chain = %s AND address = ANY(%s)",
                ((job.get("chain") or "ethereum").lower(), [a.lower() for a in node_ids]),
            )
            db_types = {r["address"]: r["address_type"] for r in rows}
        except Exception as e:
            app.logger.warning(f"[trace/result] address_type fallback lookup failed: {e}")

    def _node_type(addr: str) -> str:
        nt = get_node_type(addr, job.get("chain") or "ethereum")  # KNOWN_LABELS first
        if nt == "unknown":
            nt = _category_to_indicator(db_types.get(addr.lower(), ""))
        return nt

    graph_nodes = [
        {
            "id": addr,
            "node_type": _node_type(addr),
            "label": get_node_label(addr, job.get("chain") or "ethereum")
        }
        for addr in node_ids
    ]

    token_triage_path = out_dir / f"token_triage_{short}_{direction}.json"
    token_triage = {
        "status": "disabled" if not job.get("trace_tokens", True) else "unavailable",
        "reason": (
            "disabled_by_request"
            if not job.get("trace_tokens", True)
            else "artifact_not_found"
        ),
        "coverage_status": (
            "disabled"
            if not job.get("trace_tokens", True)
            else "not_fetched"
        ),
        "transfer_event_count": None,
        "positions": [],
        "balance_queries": {},
        "price_states": {},
        "fetch_scope": {},
        "fetches": [],
    }
    warnings = []
    if token_triage_path.exists():
        try:
            loaded_triage = json.loads(token_triage_path.read_text(encoding="utf-8"))
            if not isinstance(loaded_triage, dict) or not isinstance(
                loaded_triage.get("positions"), list
            ):
                raise ValueError("malformed token triage artifact")
            if loaded_triage.get("status") not in {
                "available", "disabled", "unavailable"
            }:
                raise ValueError("invalid token triage status")
            if loaded_triage["status"] == "available" and (
                isinstance(loaded_triage.get("transfer_event_count"), bool)
                or not isinstance(loaded_triage.get("transfer_event_count"), int)
                or loaded_triage["transfer_event_count"] < 0
                or not all(isinstance(row, dict) for row in loaded_triage["positions"])
                or not isinstance(loaded_triage.get("fetches"), list)
                or not loaded_triage["fetches"]
                or not all(
                    isinstance(row, dict)
                    and row.get("transaction_type") == "erc20"
                    for row in loaded_triage["fetches"]
                )
            ):
                raise ValueError("incomplete available token triage artifact")
            token_triage = loaded_triage
        except (OSError, json.JSONDecodeError, ValueError) as exc:
            app.logger.warning(
                f"[trace/result] failed to read token triage artifact "
                f"{token_triage_path}: {exc}"
            )
            token_triage["status"] = "unavailable"
            token_triage["reason"] = "artifact_read_failed"
    if token_triage["status"] == "unavailable":
        warnings.append(
            "ERC-20 triage artifact unavailable; absence of rows is not evidence "
            "that the wallet has no token activity or holdings."
        )

    trace_status = job["status"]
    if trace_status == "done":
        trace_status = "completed"
    elif trace_status in ("error", "failed"):
        trace_status = "failed"
    return jsonify({
        "schema_version": "1.0",
        "result_type": "multi_hop_trace",
        "result_id": f"trace:{job_id}",
        "status": trace_status,
        "request": {
            "chain": job.get("chain", "ethereum"),
            "seed_address": seed,
            "direction": direction,
            "max_depth": job.get("depth"),
            "min_eth": job.get("min_eth"),
            "min_usd": job.get("min_usd") or None,
            "start_block": job.get("start_block", 0),
            "end_block": job.get("end_block", 99_999_999),
            "seed_record_cap_per_type": job.get("seed_record_cap", 0),
            "trace_tokens": job.get("trace_tokens", True),
        },
        # Legacy dashboard fields remain at the top level for compatibility.
        "edges": edges,
        "nodes": graph_nodes,
        "summary": {
            "node_count": len(graph_nodes),
            "edge_count": len(edges),
            "direction": direction,
            "token_transfer_event_count": token_triage.get("transfer_event_count"),
            "token_position_count": (
                len(token_triage["positions"])
                if token_triage.get("status") == "available"
                else None
            ),
        },
        "token_triage": token_triage,
        "warnings": warnings,
        "errors": [],
        "address": address,
    })


# ── NEW: EdgeInvestigationPanel — paginated edge transactions ──────────────────

_EDGE_SORTERS = {
    "time_desc":   (lambda e: e.get("block_time") or "", True),
    "time_asc":    (lambda e: e.get("block_time") or "", False),
    "amount_desc": (lambda e: e.get("amount_eth") or 0.0, True),
    "amount_asc":  (lambda e: e.get("amount_eth") or 0.0, False),
}


def _current_eth_price():
    """Current ETH spot price, or None if unavailable. Never raises."""
    if _price_oracle is None:
        return None
    try:
        _price_oracle.fetch_all()  # uses the 5-min price cache when warm
        return _price_oracle.get_price("ETH")
    except Exception as e:
        app.logger.warning(f"[trace/edges] price lookup failed: {e}")
        return None


def _get_historical_oracle():
    """Layer-1 PriceOracle for historical (at-transaction-time) USD pricing, or
    None if unavailable. DefiLlama, daily granularity, cached to
    _cache/prices_historical.json. Isolated in its own function so tests can
    substitute a deterministic oracle (and so unit tests stay network-free)."""
    try:
        from wallet_investigator import PriceOracle  # already importable; free
        return PriceOracle()
    except Exception as e:
        app.logger.warning(f"[trace/edges] historical price oracle unavailable: {e}")
        return None


def _historical_tx_usd(oracle, e):
    """USD value of one trace edge at the TIME OF THE TRANSACTION (forensic
    value), or None. Resolution order:
      1. a usd_value the tracer already priced historically (min_usd runs);
      2. ETH edges priced at the historical ETH price on the tx's own date;
      3. None — shown as "—", never a misleading current-price figure.
    Fail-safe: any error yields None."""
    v = e.get("usd_value")
    if v not in (None, ""):
        try:
            return round(float(v), 2)
        except (TypeError, ValueError):
            pass
    if oracle is None:
        return None
    if (e.get("token") or "ETH") != "ETH":
        return None  # non-ETH token: no contract in the edge cache to price it
    bt = e.get("block_time")
    if not bt:
        return None
    try:
        dt = datetime.fromisoformat(str(bt))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        price = oracle.get_eth_price(dt)
        if price:
            return round((e.get("amount_eth") or 0.0) * float(price), 2)
    except Exception:
        return None
    return None


@app.get("/api/trace/edges")
def get_trace_edges():
    """Return paginated transactions between two nodes from the last trace result.
    Serves only from the in-memory edge cache — never calls Etherscan."""
    seed = (request.args.get("seed") or "").strip().lower()
    direction = (request.args.get("direction") or "").strip()
    from_addr = (request.args.get("from_addr") or "").strip().lower()
    to_addr = (request.args.get("to_addr") or "").strip().lower()

    if not seed:
        return jsonify({"error": "Missing required parameter: seed"}), 400
    if not direction:
        return jsonify({"error": "Missing required parameter: direction"}), 400
    if not from_addr:
        return jsonify({"error": "Missing required parameter: from_addr"}), 400
    if not to_addr:
        return jsonify({"error": "Missing required parameter: to_addr"}), 400

    # "both" merges the forward and backward cache entries for the seed.
    if direction == "both":
        cached = []
        found = False
        for d in ("forward", "backward"):
            entry = _trace_edge_cache.get((seed, d))
            if entry is not None:
                found = True
                cached += entry
        if not found:
            return jsonify({"error": "No trace result found for this seed/direction. Run a trace first."}), 404
    else:
        entry = _trace_edge_cache.get((seed, direction))
        if entry is None:
            return jsonify({"error": "No trace result found for this seed/direction. Run a trace first."}), 404
        cached = entry

    # Match the unordered pair on lowercased endpoints.
    def _pair(e):
        return (e["from"] == from_addr and e["to"] == to_addr) \
            or (e["from"] == to_addr and e["to"] == from_addr)

    matched = [e for e in cached if _pair(e)]

    # NEW: EdgePanelCrossSeed — an edge created by expanding a node runs a
    # SEPARATE trace with that node's own seed, so its transactions live in a
    # different (seed, direction) cache than the original trace seed the edge
    # panel always queries with. When the requested seed's cache has no rows for
    # this pair, fall back to searching every cached trace (respecting the
    # requested direction) so multi-hop / expanded edges still resolve their
    # transaction detail. Deduplicated by tx_hash.
    if not matched:
        fallback_dirs = ("forward", "backward") if direction == "both" else (direction,)
        seen = set()
        for (_cseed, cdir), entry in _trace_edge_cache.items():
            if cdir not in fallback_dirs:
                continue
            for e in entry:
                if not _pair(e):
                    continue
                k = e.get("tx_hash") or f"{e.get('from')}|{e.get('to')}|{e.get('block_time')}|{e.get('amount_eth')}"
                if k not in seen:
                    seen.add(k)
                    matched.append(e)

    # Pagination params.
    try:
        page = max(1, int(request.args.get("page", 1)))
    except (TypeError, ValueError):
        page = 1
    try:
        per_page = int(request.args.get("per_page", 25))
    except (TypeError, ValueError):
        per_page = 25
    per_page = max(1, min(per_page, 100))

    sort = request.args.get("sort", "time_desc")
    key_fn, reverse = _EDGE_SORTERS.get(sort, _EDGE_SORTERS["time_desc"])

    # Per-transaction USD at the TIME OF EACH TRANSACTION (forensic value), not a
    # current-price estimate. Each row is priced on its own date via the cached
    # historical oracle; a shallow copy carries "_usd" so the shared edge cache
    # is never mutated. `eth_price` (current spot) is still returned for reference.
    eth_price = _current_eth_price()
    _oracle = _get_historical_oracle()
    rows = [{**e, "_usd": _historical_tx_usd(_oracle, e)} for e in matched]

    total = len(rows)
    total_eth = round(sum(r.get("amount_eth") or 0.0 for r in rows), 6)
    _priced = [r["_usd"] for r in rows if r["_usd"] is not None]
    total_usd = round(sum(_priced), 2) if _priced else None
    block_times = sorted(r["block_time"] for r in rows if r.get("block_time"))
    first_block_time = block_times[0] if block_times else ""
    last_block_time = block_times[-1] if block_times else ""

    # Sort then paginate.
    rows.sort(key=key_fn, reverse=reverse)
    pages = (total + per_page - 1) // per_page if total else 0
    start = (page - 1) * per_page
    page_rows = rows[start:start + per_page]

    out_edges = []
    for r in page_rows:
        amt = r.get("amount_eth") or 0.0
        tx_hash = r.get("tx_hash") or ""
        out_edges.append({
            "tx_hash":      tx_hash,
            "block_time":   r.get("block_time", ""),
            # block omitted: the trace CSV carries no block number (always 0), so
            # it was misleading. block_time is the accurate temporal field.
            "amount_eth":   amt,
            "amount_usd":   r["_usd"],          # historical: value at tx time
            "from":         r["from"],
            "to":           r["to"],
            "is_internal":  bool(r.get("is_internal", False)),
            "token":        r.get("token", "ETH"),
            "etherscan_url": f"https://etherscan.io/tx/{tx_hash}" if tx_hash else None,
        })

    return jsonify({
        "total":            total,
        "page":             page,
        "per_page":         per_page,
        "pages":            pages,
        "seed":             seed,
        "direction":        direction,
        "from":             from_addr,
        "to":               to_addr,
        "eth_price_usd":    eth_price,
        "total_eth":        total_eth,
        "total_usd":        total_usd,
        "first_block_time": first_block_time,
        "last_block_time":  last_block_time,
        "edges":            out_edges,
    })


# ── NEW: ReportGeneration — sealed, timestamped investigation report ──────────
# Design decision (stated here per the task): the report is assembled by a
# dedicated backend route, not the CLI's --export-pdf (which only covers the
# single-wallet investigation path, not the trace graph). HTML over PDF for
# the MVP — no heavy PDF deps, and an analyst can print-to-PDF from the
# browser. The D3 trace graph can't render server-side, so the frontend
# rasterises the current graph to a PNG data URL (exportGraphPng.js) and
# posts it here alongside the edge list. Exposure is accepted as a
# client-computed summary (exposureEngine.js) rather than recomputed in
# Python, so the report can never diverge from the same taint-attribution
# algorithm the analyst is looking at on screen.
#
# Filesystem-only (no DB dependency) — works under L2_AVAILABLE=false.
REPORTS_DIR = PROJECT_DIR / "reports"


def _canonical_json(payload: dict) -> str:
    """Deterministic JSON encoding used for the tamper-evidence hash — sorted
    keys, no incidental whitespace, so identical input always serializes
    identically regardless of dict construction order."""
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)


def _report_content_hash(payload: dict) -> str:
    return hashlib.sha256(_canonical_json(payload).encode("utf-8")).hexdigest()


def _esc(v) -> str:
    """HTML-escape any value for safe interpolation into the report (the
    report embeds analyst-controlled free text and posted edge data, so every
    interpolated value must be escaped to keep the exhibit inert)."""
    return html.escape("" if v is None else str(v), quote=True)


def _report_fmt_pct(v) -> str:
    try:
        return f"{max(0.0, float(v)):.1f}%"
    except (TypeError, ValueError):
        return "0.0%"


def _report_fmt_amount(v, mode) -> str:
    try:
        v = float(v)
    except (TypeError, ValueError):
        v = 0.0
    if v <= 0:
        return "—"
    return f"${v:,.2f}" if mode == "usd" else f"{v:,.4f} ETH"


def _report_exposure_html(exposure) -> str:
    if not isinstance(exposure, dict) or not exposure:
        return '<p class="none">No exposure data provided.</p>'

    mode = exposure.get("valueMode", "eth")

    def bucket_cells(bucket):
        bucket = bucket if isinstance(bucket, dict) else {}
        cells = []
        for cat in ("sanctioned", "mixer", "high_risk", "aggregate"):
            c = bucket.get(cat) if isinstance(bucket.get(cat), dict) else {}
            cells.append(
                f"<td>{_esc(_report_fmt_pct(c.get('pct')))} "
                f"({_esc(_report_fmt_amount(c.get('amount'), mode))})</td>"
            )
        return "".join(cells)

    rows = []
    for flow_label, flow_key in (("Outbound", "outbound"), ("Inbound", "inbound")):
        flow = exposure.get(flow_key) if isinstance(exposure.get(flow_key), dict) else {}
        for kind_label, kind_key in (("Direct", "direct"), ("Indirect", "indirect")):
            rows.append(
                f"<tr><td>{_esc(flow_label)}</td><td>{_esc(kind_label)}</td>"
                f"{bucket_cells(flow.get(kind_key))}</tr>"
            )

    return (
        '<table class="exposure"><thead><tr>'
        "<th>Flow</th><th>Type</th><th>Sanctioned</th><th>Mixer</th>"
        "<th>High risk</th><th>Aggregate</th>"
        "</tr></thead><tbody>" + "".join(rows) + "</tbody></table>"
        f'<p class="value-mode">Value basis: {_esc(mode.upper())}</p>'
    )


def _report_tx_table_html(edges) -> str:
    edges = edges if isinstance(edges, list) else []
    if not edges:
        return (
            '<table class="txtable"><thead><tr>'
            "<th>From</th><th>To</th><th>Token</th><th>Value</th>"
            "<th>USD value</th><th>Tx hash</th><th>Block time</th>"
            '</tr></thead><tbody><tr><td colspan="7" class="none">'
            "No transactions.</td></tr></tbody></table>"
        )
    rows = []
    for e in edges:
        e = e if isinstance(e, dict) else {}
        token = e.get("token") or "ETH"
        # NEW: accept either `weight` (the field name used throughout the
        # trace CSV/graph) or `value`, so the route isn't coupled to one
        # caller's naming.
        value = e.get("weight", e.get("value", ""))
        usd = e.get("usd_value")
        usd_disp = usd if usd not in (None, "") else "—"
        rows.append(
            "<tr>"
            f"<td>{_esc(e.get('from', ''))}</td>"
            f"<td>{_esc(e.get('to', ''))}</td>"
            f"<td>{_esc(token)}</td>"
            f"<td>{_esc(value)}</td>"
            f"<td>{_esc(usd_disp)}</td>"
            f"<td>{_esc(e.get('tx_hash', ''))}</td>"
            f"<td>{_esc(e.get('block_time', ''))}</td>"
            "</tr>"
        )
    return (
        '<table class="txtable"><thead><tr>'
        "<th>From</th><th>To</th><th>Token</th><th>Value</th>"
        "<th>USD value</th><th>Tx hash</th><th>Block time</th>"
        "</tr></thead><tbody>" + "".join(rows) + "</tbody></table>"
    )


_REPORT_CSS = """
  body { background:#0b0e16; color:#e2e8f0; font-family:'DejaVu Sans Mono',monospace;
         font-size:13px; margin:0; padding:24px 32px 48px; }
  h1 { font-size:18px; letter-spacing:0.04em; margin:0 0 4px; }
  h2 { font-size:12px; letter-spacing:0.12em; text-transform:uppercase; color:#94a3b8;
       border-bottom:1px solid #2a3142; padding-bottom:6px; margin:28px 0 12px; }
  .section { margin-bottom:8px; }
  table { border-collapse:collapse; width:100%; margin-bottom:8px; }
  th, td { border:1px solid #2a3142; padding:5px 8px; text-align:left; font-size:12px;
           word-break:break-all; }
  th { background:#131722; color:#94a3b8; font-weight:600; }
  tr:nth-child(even) td { background:#0f1420; }
  .meta th { width:200px; background:transparent; color:#64748b; }
  .none { color:#64748b; font-style:italic; }
  .graph { max-width:100%; border:1px solid #2a3142; background:#060a14; }
  .notes { white-space:pre-wrap; background:#131722; border:1px solid #2a3142;
           border-radius:3px; padding:10px 12px; }
  .hash code { display:block; word-break:break-all; background:#131722;
               border:1px solid #2a3142; border-radius:3px; padding:10px 12px;
               color:#e8b833; }
  .value-mode { color:#64748b; font-size:11px; }
"""


def _build_report_html(ctx: dict) -> str:
    depth = ctx.get("depth")
    depth_disp = depth if depth not in (None, "") else "—"
    graph_png = ctx.get("graph_png") or ""
    graph_section = (
        f'<img class="graph" src="{_esc(graph_png)}" alt="Fund flow graph" />'
        if graph_png else '<p class="none">No graph image provided.</p>'
    )
    notes = (ctx.get("notes") or "").strip()
    notes_section = (
        f'<pre class="notes">{_esc(notes)}</pre>' if notes
        else '<p class="none">No notes provided.</p>'
    )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<title>Investigation Report — {_esc(ctx.get('seed', ''))}</title>
<style>{_REPORT_CSS}</style>
</head>
<body>
  <div class="section">
    <h1>Investigation Report</h1>
    <table class="meta">
      <tr><th>Seed address</th><td>{_esc(ctx.get('seed', ''))}</td></tr>
      <tr><th>Chain</th><td>{_esc(ctx.get('chain', ''))}</td></tr>
      <tr><th>Direction / depth</th><td>{_esc(ctx.get('direction', ''))} / {_esc(depth_disp)}</td></tr>
      <tr><th>Generated (UTC)</th><td>{_esc(ctx.get('generated_at', ''))}</td></tr>
    </table>
  </div>

  <h2>Graph</h2>
  <div class="section">{graph_section}</div>

  <h2>Exposure summary (within this trace)</h2>
  <div class="section">{_report_exposure_html(ctx.get('exposure'))}</div>

  <h2>Transactions</h2>
  <div class="section">{_report_tx_table_html(ctx.get('edges'))}</div>

  <h2>Analyst / case notes</h2>
  <div class="section">{notes_section}</div>

  <h2>Tamper-evidence</h2>
  <div class="section hash">
    <p>SHA-256 of the canonical report content (excludes this generation timestamp):</p>
    <code>{_esc(ctx.get('content_hash', ''))}</code>
  </div>
</body>
</html>
"""


@app.post("/api/report")
def api_generate_report():
    """Assemble a sealed, timestamped HTML investigation report from a posted
    trace context and persist it to reports/. Fail-safe: missing exposure or
    notes still generates a report, with those sections marked "none"."""
    data = request.get_json(silent=True) or {}

    seed = str(data.get("seed") or "").strip()
    if not is_valid_eth_address(seed):
        return jsonify({"error": "seed must be a valid 0x address"}), 400

    edges = data.get("edges")
    if not isinstance(edges, list):
        return jsonify({"error": "edges must be a list"}), 400

    chain = str(data.get("chain") or "ethereum")
    direction = str(data.get("direction") or "forward")
    depth = data.get("depth")
    graph_png = data.get("graph_png") if isinstance(data.get("graph_png"), str) else ""
    exposure = data.get("exposure") if isinstance(data.get("exposure"), dict) else None
    notes = str(data.get("notes") or "").strip()

    # Hashed payload excludes only the generation timestamp — everything else
    # that shapes the report content is included, so identical input always
    # yields an identical hash.
    hash_payload = {
        "seed": seed.lower(), "chain": chain, "direction": direction,
        "depth": depth, "graph_png": graph_png, "edges": edges,
        "exposure": exposure, "notes": notes,
    }
    content_hash = _report_content_hash(hash_payload)

    now = datetime.now(timezone.utc)
    generated_at = now.strftime("%Y-%m-%dT%H:%M:%SZ")

    html_doc = _build_report_html({
        **hash_payload,
        "generated_at": generated_at,
        "content_hash": content_hash,
    })

    short = f"{seed[:8]}...{seed[-4:]}" if len(seed) > 12 else seed
    ts_compact = now.strftime("%Y%m%dT%H%M%S") + f"{now.microsecond:06d}Z"
    filename = f"report_{short}_{ts_compact}.html"

    try:
        REPORTS_DIR.mkdir(parents=True, exist_ok=True)
        (REPORTS_DIR / filename).write_text(html_doc, encoding="utf-8")
    except Exception as e:
        app.logger.warning(f"[report] failed to persist report for {short}: {e}")

    # NEW: ReportHashManifest — record the content hash independently of the
    # HTML (which embeds it), so the seal is verifiable chain-of-custody rather
    # than self-referential: an edit to a retained report can be detected by
    # comparing its embedded hash against this append-only manifest / sidecar.
    # Best-effort and isolated from report generation — a failure here never
    # breaks the response.
    try:
        REPORTS_DIR.mkdir(parents=True, exist_ok=True)
        manifest_line = json.dumps({
            "file": filename,
            "hash": content_hash,
            "generated_at": generated_at,
            "seed": seed.lower(),
            "chain": chain,
            "direction": direction,
        }, sort_keys=True)
        with (REPORTS_DIR / "manifest.jsonl").open("a", encoding="utf-8") as mf:
            mf.write(manifest_line + "\n")
        (REPORTS_DIR / f"{filename}.sha256").write_text(
            content_hash + "\n", encoding="utf-8")
        app.logger.info(f"[report] generated {filename} sha256={content_hash}")
    except Exception as e:
        app.logger.warning(f"[report] failed to record hash manifest for {short}: {e}")

    resp = Response(html_doc, mimetype="text/html")
    resp.headers["Content-Disposition"] = f'attachment; filename="{filename}"'
    resp.headers["X-Report-Hash"] = content_hash
    resp.headers["X-Report-Path"] = f"reports/{filename}"
    return resp


# ── NEW: Phase C — evidence images (durable, shared, server-side) ──────────────
# Files live at dashboard/evidence/<seed>/<uuid>.<ext>; a per-trace manifest.json
# holds each image's on-canvas {x,y,w,h}. Keyed by the seed address so any browser
# opening that trace sees the same evidence in the same spots.
EVIDENCE_DIR = Path(__file__).parent / "evidence"
_EV_ADDR_RE = _re.compile(r"^0x[0-9a-fA-F]{40}$")
_EV_ALLOWED_EXT = {"png", "jpg", "jpeg", "gif", "webp"}


def _evidence_dir(seed: str):
    """Validate the seed address (guards path traversal) and return its dir."""
    seed = (seed or "").lower()
    if not _EV_ADDR_RE.match(seed):
        return None
    d = EVIDENCE_DIR / seed
    d.mkdir(parents=True, exist_ok=True)
    return d


@app.post("/api/trace/evidence/<seed>")
def api_evidence_upload(seed: str):
    """Store an uploaded evidence image (original quality) and return its URL."""
    d = _evidence_dir(seed)
    if d is None:
        return jsonify({"error": "invalid seed address"}), 400
    file = request.files.get("file")
    if file is None or not file.filename:
        return jsonify({"error": "no file"}), 400
    ext = file.filename.rsplit(".", 1)[-1].lower() if "." in file.filename else "png"
    if ext == "jpeg":
        ext = "jpg"
    if ext not in _EV_ALLOWED_EXT:
        return jsonify({"error": f"unsupported image type: {ext}"}), 400
    fid = uuid.uuid4().hex
    fname = f"{fid}.{ext}"
    try:
        file.save(str(d / fname))
    except Exception as e:
        app.logger.warning(f"[evidence] save failed for {seed[:10]}: {e}")
        return jsonify({"error": "save failed"}), 500
    return jsonify({"id": fid, "filename": fname,
                    "url": f"/api/trace/evidence/{seed.lower()}/file/{fname}"})


@app.get("/api/trace/evidence/<seed>/file/<path:filename>")
def api_evidence_file(seed: str, filename: str):
    """Serve a stored evidence image (send_from_directory guards traversal)."""
    d = _evidence_dir(seed)
    if d is None:
        return jsonify({"error": "invalid seed address"}), 400
    return send_from_directory(str(d), filename)


@app.get("/api/trace/evidence/<seed>/manifest")
def api_evidence_manifest_get(seed: str):
    """Return the saved image-layout manifest for a trace (empty if none)."""
    d = _evidence_dir(seed)
    if d is None:
        return jsonify({"error": "invalid seed address"}), 400
    mf = d / "manifest.json"
    if not mf.exists():
        return jsonify({"images": {}})
    try:
        return jsonify(json.loads(mf.read_text()))
    except Exception:
        return jsonify({"images": {}})


@app.put("/api/trace/evidence/<seed>/manifest")
def api_evidence_manifest_put(seed: str):
    """Persist the image-layout manifest (positions/sizes) for a trace."""
    d = _evidence_dir(seed)
    if d is None:
        return jsonify({"error": "invalid seed address"}), 400
    data = request.get_json(silent=True) or {}
    images = data.get("images", {})
    if not isinstance(images, dict):
        return jsonify({"error": "images must be an object"}), 400
    try:
        (d / "manifest.json").write_text(json.dumps({"images": images}))
    except Exception as e:
        app.logger.warning(f"[evidence] manifest write failed for {seed[:10]}: {e}")
        return jsonify({"error": "write failed"}), 500
    return jsonify({"ok": True})


# ── NEW: ServerSideState — durable investigation state (filesystem KV) ─────
# Design choice: JSON files under dashboard/state/<key>.json, atomic writes
# (temp file + os.replace, same directory so the rename stays on one
# filesystem). No DB dependency — works identically whether L2_AVAILABLE is
# True or False, needs no schema/migration, and survives a server restart.
# Matches the single-analyst usage model this dashboard is built for; a
# Postgres-backed table would only pay off once state needs to be queried
# or shared across analysts, which isn't a current requirement. The
# frontend keeps localStorage as a write-through cache — this endpoint is
# additive, and if it's unreachable the UI falls back to local state exactly
# as before this feature existed.
STATE_DIR = Path(__file__).parent / "state"
_STATE_KEY_RE = _re.compile(r"^[A-Za-z0-9_\-]{1,128}$")


def _state_path(key: str):
    return STATE_DIR / f"{key}.json"


@app.get("/api/state/<key>")
def api_state_get(key: str):
    """Return {"key", "value"} for a stored state key, or 404 if unset."""
    if not _STATE_KEY_RE.match(key or ""):
        return jsonify({"error": "invalid key"}), 400
    p = _state_path(key)
    if not p.exists():
        return jsonify({"error": "not found"}), 404
    try:
        value = json.loads(p.read_text(encoding="utf-8"))
    except Exception as e:
        app.logger.warning(f"[state] read failed for {key}: {e}")
        return jsonify({"error": "not found"}), 404
    return jsonify({"key": key, "value": value})


# NEW: ActiveCaseSilent404 — "no active case set yet" is the expected
# startup state (not an error), but the generic /api/state/<key> GET below
# returns a real HTTP 404 for any unset key, and browsers log a
# "Failed to load resource: 404" console error for any fetch()/XHR that
# completes with a non-2xx status — that happens at the network layer
# before application JS ever sees the response, so no amount of .catch()
# on the frontend can suppress it. This static route (Werkzeug matches
# static path segments before the <key> variable one, regardless of
# declaration order, so it takes priority over api_state_get for this one
# path) answers 200 with a null value instead, so the console stays clean
# on every normal page load. Every other /api/state/<key> keeps its
# existing 404-for-unset contract — those callers rely on the 404 ->
# "unreachable, keep using local" distinction (see stateSync.js), which
# this route intentionally does not disturb.
@app.get("/api/state/active_case")
def api_state_get_active_case():
    """Active case is expected to be unset most of the time — always 200."""
    p = _state_path("active_case")
    if not p.exists():
        return jsonify({"key": "active_case", "value": None})
    try:
        value = json.loads(p.read_text(encoding="utf-8"))
    except Exception as e:
        app.logger.warning(f"[state] read failed for active_case: {e}")
        return jsonify({"key": "active_case", "value": None})
    return jsonify({"key": "active_case", "value": value})


@app.put("/api/state/<key>")
def api_state_put(key: str):
    """Persist an arbitrary JSON-serializable value under `key`, atomically."""
    if not _STATE_KEY_RE.match(key or ""):
        return jsonify({"error": "invalid key"}), 400
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or "value" not in data:
        return jsonify({"error": 'body must be {"value": ...}'}), 400
    value = data["value"]
    try:
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        fd, tmp_path = tempfile.mkstemp(dir=str(STATE_DIR), prefix=f".{key}.", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(value, f)
            os.replace(tmp_path, str(_state_path(key)))
        except Exception:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
            raise
    except Exception as e:
        app.logger.warning(f"[state] write failed for {key}: {e}")
        return jsonify({"error": "write failed"}), 500
    return jsonify({"ok": True})


@app.get("/api/investigate/files/<job_id>")
def api_investigate_files(job_id: str):
    """Return list of output files for a completed investigation."""
    if job_id not in jobs:
        return jsonify({"files": []}), 404
    job = jobs[job_id]
    address = job.get("address", "")
    short = f"{address[:8]}...{address[-4:]}" if len(address) > 12 else address
    out_dir = PROJECT_DIR / short
    files = []
    if out_dir.exists():
        for f in sorted(out_dir.iterdir()):
            if f.is_file():
                files.append({"name": f.name, "path": str(f.relative_to(PROJECT_DIR)), "size": f.stat().st_size})
    return jsonify({"files": files})


@app.get("/api/investigate/result/<job_id>")
def api_investigate_result(job_id: str):
    """Return the structured investigation_summary.json for a completed
    investigation (written by wallet_investigator.py's CLI entry point).
    Mirrors /api/trace/result: locate the job's output dir and read the
    artifact file — never imports wallet_investigator. 404s cleanly if the
    job is unknown or the artifact wasn't produced (older run, or the
    Layer-1 write failed and print_report()-only output is all there is)."""
    if job_id not in jobs:
        return jsonify({"error": "job not found"}), 404
    job = jobs[job_id]
    address = job.get("address", "")
    short = f"{address[:8]}...{address[-4:]}" if len(address) > 12 else address
    summary_path = PROJECT_DIR / short / "investigation_summary.json"
    if not summary_path.exists():
        return jsonify({"error": "summary not available"}), 404
    try:
        return jsonify(json.loads(summary_path.read_text(encoding="utf-8")))
    except Exception as e:
        app.logger.warning(f"[investigate/result] failed to read {summary_path}: {e}")
        return jsonify({"error": "summary not available"}), 404


@app.post("/api/investigate/web-intelligence")
def api_investigate_web_intelligence():
    """Run explicit, bounded public-mention research for one address."""
    data = request.get_json(silent=True) or {}
    address = str(data.get("address") or "").strip()
    chain = str(data.get("chain") or "ethereum").strip().lower()
    if not is_valid_eth_address(address):
        return jsonify({"error": "invalid address format"}), 400
    if not chain:
        return jsonify({"error": "chain is required"}), 400
    related_addresses = data.get("related_addresses") or []
    if not isinstance(related_addresses, list) or len(related_addresses) > 50:
        return jsonify({"error": "related_addresses must be a list of at most 50 addresses"}), 400
    if any(not isinstance(value, str) or not is_valid_eth_address(value)
           for value in related_addresses):
        return jsonify({"error": "related_addresses contains an invalid address"}), 400

    result_id = data.get("result_id")
    if not result_id and data.get("job_id") in jobs:
        result_id = (
            f"investigation:{chain}:{address.lower()}"
        )
    try:
        from core.web_intelligence import WebIntelligenceService
        result = WebIntelligenceService().search_address(
            address=address,
            chain=chain,
            result_id=result_id,
            related_addresses=[value.lower() for value in related_addresses],
        )
        return jsonify(result)
    except Exception as exc:
        app.logger.warning("[investigate/web-intelligence] failed: %s", exc)
        return jsonify({
            "status": "failed",
            "provider": "web_search",
            "mentions": [],
            "evidence_ids": [],
            "warnings": [{
                "code": "WEB_SEARCH_FAILED",
                "message": "Web intelligence could not be completed",
            }],
        }), 200


@app.post("/api/investigate/web-intelligence/compare")
def api_compare_web_intelligence():
    """Manually compare selected, persisted public mentions using the LLM."""
    data = request.get_json(silent=True) or {}
    address = str(data.get("address") or "").strip()
    chain = str(data.get("chain") or "ethereum").strip().lower()
    evidence_ids = data.get("evidence_ids")
    if not is_valid_eth_address(address):
        return jsonify({"error": "invalid address format"}), 400
    if not chain:
        return jsonify({"error": "chain is required"}), 400
    if not isinstance(evidence_ids, list) or not 2 <= len(evidence_ids) <= 20:
        return jsonify({"error": "evidence_ids must contain between 2 and 20 IDs"}), 400
    try:
        normalized_ids = [str(uuid.UUID(value)) for value in evidence_ids]
    except (ValueError, TypeError, AttributeError):
        return jsonify({"error": "evidence_ids must contain valid UUIDs"}), 400
    if len(set(normalized_ids)) != len(normalized_ids):
        return jsonify({"error": "evidence_ids must be distinct"}), 400
    try:
        from core.web_intelligence import WebIntelligenceService
        analysis = WebIntelligenceService().compare_persisted_mentions(
            evidence_ids=normalized_ids,
            chain=chain,
            address=address,
        )
        if analysis["status"] == "evidence_unavailable":
            return jsonify(analysis), 404
        return jsonify(analysis)
    except Exception as exc:
        app.logger.warning("[investigate/web-intelligence/compare] failed: %s", exc)
        return jsonify({"error": "source comparison could not be completed"}), 503


@app.post("/api/investigate/web-intelligence/review")
def api_review_web_mention():
    """Append a relevance disposition for a persisted web mention."""
    data = request.get_json(silent=True) or {}
    address = str(data.get("address") or "").strip()
    chain = str(data.get("chain") or "ethereum").strip().lower()
    evidence_id = str(data.get("evidence_id") or "").strip()
    disposition = str(data.get("disposition") or "").strip().lower()
    notes = str(data.get("notes") or "").strip()
    if not is_valid_eth_address(address):
        return jsonify({"error": "invalid address format"}), 400
    if not evidence_id:
        return jsonify({"error": "evidence_id is required"}), 400
    try:
        uuid.UUID(evidence_id)
    except ValueError:
        return jsonify({"error": "evidence_id must be a UUID"}), 400
    if disposition not in {"relevant", "not_relevant", "needs_follow_up"}:
        return jsonify({"error": "invalid disposition"}), 400
    if len(notes) > 2000:
        return jsonify({"error": "notes must be 2000 characters or fewer"}), 400

    try:
        from core.evidence import EvidenceStore
        review = EvidenceStore().record_web_mention_review(
            evidence_id=evidence_id,
            chain=chain,
            address=address,
            disposition=disposition,
            notes=notes or None,
        )
    except Exception as exc:
        app.logger.warning("[investigate/web-intelligence/review] failed: %s", exc)
        return jsonify({"error": "evidence review storage unavailable"}), 503
    if review is None:
        return jsonify({"error": "web evidence not found for this address"}), 404
    return jsonify(review), 201


@app.post("/api/investigate/web-intelligence/contradiction-review")
def api_review_web_contradiction():
    """Append a review decision for two persisted public sources."""
    data = request.get_json(silent=True) or {}
    address = str(data.get("address") or "").strip()
    chain = str(data.get("chain") or "ethereum").strip().lower()
    evidence_a = str(data.get("evidence_a_id") or "").strip()
    evidence_b = str(data.get("evidence_b_id") or "").strip()
    disposition = str(data.get("disposition") or "").strip().lower()
    result_id = str(data.get("result_id") or "").strip() or None
    notes = str(data.get("notes") or "").strip() or None
    raw_case_id = data.get("case_id")

    if not is_valid_eth_address(address):
        return jsonify({"error": "invalid address format"}), 400
    if not chain:
        return jsonify({"error": "chain is required"}), 400
    if not evidence_a or not evidence_b:
        return jsonify({"error": "two evidence IDs are required"}), 400
    try:
        evidence_a = str(uuid.UUID(evidence_a))
        evidence_b = str(uuid.UUID(evidence_b))
    except ValueError:
        return jsonify({"error": "evidence IDs must be UUIDs"}), 400
    if evidence_a == evidence_b:
        return jsonify({"error": "two distinct evidence IDs are required"}), 400
    if disposition not in {
        "possible_contradiction_confirmed",
        "not_a_contradiction",
        "needs_follow_up",
    }:
        return jsonify({"error": "invalid contradiction review disposition"}), 400
    if result_id and len(result_id) > 255:
        return jsonify({"error": "result_id must be 255 characters or fewer"}), 400
    if notes and len(notes) > 2000:
        return jsonify({"error": "notes must be 2000 characters or fewer"}), 400

    case_id = None
    if raw_case_id is not None:
        if isinstance(raw_case_id, bool) or not (
            isinstance(raw_case_id, int)
            or isinstance(raw_case_id, str) and _re.fullmatch(r"[1-9][0-9]*", raw_case_id)
        ):
            return jsonify({"error": "case_id must be a positive integer"}), 400
        case_id = int(raw_case_id)
        try:
            if not _case_exists(case_id):
                return jsonify({"error": "case not found"}), 404
        except Exception as exc:
            app.logger.warning("[web-intelligence/contradiction-review] case lookup failed: %s", exc)
            return jsonify({"error": "case lookup unavailable"}), 503

    try:
        from core.evidence import EvidenceStore
        review = EvidenceStore().record_web_contradiction_review(
            evidence_a=evidence_a,
            evidence_b=evidence_b,
            chain=chain,
            address=address,
            disposition=disposition,
            result_id=result_id,
            case_id=case_id,
            notes=notes,
        )
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    except Exception as exc:
        app.logger.warning("[web-intelligence/contradiction-review] failed: %s", exc)
        return jsonify({"error": "contradiction review storage unavailable"}), 503
    if review is None:
        return jsonify({"error": "source pair not found for this address"}), 404
    return jsonify(review), 201


# NEW: DurableInvestigateResult — investigation_summary.json is written to
# disk keyed by address (PROJECT_DIR/{short}/investigation_summary.json),
# but api_investigate_result() above gates on the in-memory `jobs` dict,
# which is empty after a server restart. That made a job_id from the
# (durable, server-backed) investigate history 404 even though the summary
# file was still on disk. This route reads the artifact directly by address,
# with no `jobs` dependency, so a completed investigation's summary is
# retrievable regardless of server restarts or job age. Frontend callers
# (CompareTab, InvestigateIntelPanel, ScoreCard) try the job_id route first
# (fresher for an in-flight run) and fall back to this one.
#
# Unlike the job_id route, "never investigated" is the *common* case here —
# CompareTab calls this for arbitrary user-entered addresses on every
# compare, most of which were never run through Investigate. A 404 for that
# expected miss makes Chrome log a "Failed to load resource" console error
# on every fetch() to a non-2xx status regardless of how the caller handles
# the response (same class of issue as the active_case route above) — so,
# same fix: answer 200 with a `null` body instead of 404.
@app.get("/api/investigate/result/by-address/<address>")
def api_investigate_result_by_address(address: str):
    """Return the structured investigation_summary.json for the most recent
    investigation of `address`, read directly from disk, or `null` (200) if
    no investigation has ever produced a summary for this address."""
    if not is_valid_eth_address(address):
        return jsonify({"error": "invalid address format"}), 400
    short = f"{address[:8]}...{address[-4:]}" if len(address) > 12 else address
    summary_path = PROJECT_DIR / short / "investigation_summary.json"
    if not summary_path.exists():
        return jsonify(None)
    try:
        return jsonify(json.loads(summary_path.read_text(encoding="utf-8")))
    except Exception as e:
        app.logger.warning(f"[investigate/result/by-address] failed to read {summary_path}: {e}")
        return jsonify(None)


# NEW: CompareInvestigateInPlace — polling /api/investigate/result/by-address
# alone can't distinguish "still running" from "failed" (both read as a
# missing summary file). This route answers straight from the in-memory
# jobs dict so a poller gets a precise done/error/running signal.
@app.get("/api/investigate/status/<job_id>")
def api_investigate_status(job_id: str):
    job = jobs.get(job_id)
    if job is None:
        return jsonify({"error": "job not found"}), 404
    return jsonify({"status": job["status"], "address": job.get("address", "")})


@app.post("/api/investigate/cancel/<job_id>")
def api_investigate_cancel(job_id: str):
    status = _cancel_job(job_id)
    return jsonify({"status": status})


@app.post("/api/trace/cancel/<job_id>")
def api_trace_cancel(job_id: str):
    status = _cancel_job(job_id)
    return jsonify({"status": status})


@app.get("/api/triage/files/<address>")
def api_triage_files(address: str):
    """Return list of output files for a triaged address (by address, not job_id)."""
    if not is_valid_eth_address(address):
        return jsonify({"error": "invalid address format"}), 400
    short = f"{address[:8]}...{address[-4:]}" if len(address) > 12 else address
    out_dir = PROJECT_DIR / short
    files = []
    if out_dir.exists():
        for f in sorted(out_dir.iterdir()):
            if f.is_file():
                files.append({"name": f.name, "path": str(f.relative_to(PROJECT_DIR)), "size": f.stat().st_size})
    return jsonify({"files": files})


@app.get("/api/files/<path:filepath>")
def api_serve_file(filepath: str):
    """Serve a project output file as a download, verifying it is under PROJECT_DIR."""
    try:
        target = (PROJECT_DIR / filepath).resolve()
        project_resolved = PROJECT_DIR.resolve()
        # Security check: must be inside PROJECT_DIR
        target.relative_to(project_resolved)
    except (ValueError, Exception):
        return jsonify({"error": "forbidden"}), 403
    if not target.is_file():
        return jsonify({"error": "not found"}), 404
    return send_from_directory(str(target.parent), target.name, as_attachment=True)


@app.get("/api/status")
def api_status():
    monitor_running = False
    try:
        import psutil
        for proc in psutil.process_iter(["cmdline"]):
            if any("chain_monitor.py" in str(c) for c in (proc.info.get("cmdline") or [])):
                monitor_running = True
                break
    except Exception:
        pass

    return jsonify({
        "monitor_running": monitor_running,
        "active_jobs": active_job_count(),
        "alerts_exists": os.path.exists(ALERTS_CSV),
        "triage_exists": os.path.exists(TRIAGE_LOG),
    })


# ── Layer 2 — signal endpoints ──────────────────────────────────────

def _draft_validation_status(draft, context):
    if not isinstance(context, dict) or not context:
        return {
            "status": "unverified",
            "reason": "Structured source context is unavailable.",
            "scope": "numeric lexical match only; semantic claims require analyst review",
        }
    is_valid, reason = TweetGenerator._validate_draft(draft, context)
    return {
        "status": "passed" if is_valid else "failed",
        "reason": reason,
        "scope": "numeric lexical match only; semantic claims require analyst review",
    }


def _record_signal_workflow_event(
    signal_id, chain, event_type, draft_snapshot=None, evidence=None, details=None
):
    l2_db.execute(
        """
        INSERT INTO signal_workflow_events
            (signal_id, chain, event_type, actor, draft_snapshot, evidence_json, details_json)
        VALUES (%s, %s, %s, 'local_analyst', %s, %s::jsonb, %s::jsonb)
        """,
        (
            signal_id,
            chain,
            event_type,
            draft_snapshot,
            json.dumps(evidence or [], default=_workflow_json_default),
            json.dumps(details or {}, default=_workflow_json_default),
        ),
    )


def _transition_signal_workflow(
    signal_id, event_type, update_statement, update_params, evidence=None, details=None
):
    sql = f"""
        WITH changed AS (
            {update_statement}
            RETURNING id, chain, tweet_draft
        )
        INSERT INTO signal_workflow_events
            (signal_id, chain, event_type, actor, draft_snapshot, evidence_json, details_json)
        SELECT id, chain, %s, 'local_analyst', tweet_draft, %s::jsonb, %s::jsonb
        FROM changed
    """
    params = tuple(update_params) + (
        event_type,
        json.dumps(evidence or [], default=_workflow_json_default),
        json.dumps(details or {}, default=_workflow_json_default),
    )
    return l2_db.execute(sql, params)


def _workflow_json_default(value):
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    raise TypeError(f"Unsupported workflow JSON value: {type(value).__name__}")


@app.get("/api/signals")
def api_signals():
    # NEW: DbDownGracefulSignals — L2 being down is an expected, common
    # condition (dev machine with no Postgres, DB restart, etc.), not a
    # client error. A 503 here made the browser log a console error for
    # this endpoint's automatic page-load poll on every DB-down session —
    # same class of issue as the active_case fix above. Every other
    # DB-gated list endpoint (e.g. /api/address/<addr>/cases,
    # /api/cases/<id>/timeline) already answers 200 with a clean empty
    # result when L2_AVAILABLE is false; this brings /api/signals in line.
    if not L2_AVAILABLE:
        try:
            limit = int(request.args.get("limit", 200))
            offset = int(request.args.get("offset", 0))
        except (ValueError, TypeError):
            limit, offset = 200, 0
        return jsonify({"results": [], "total_count": 0, "limit": limit, "offset": offset})
    try:
        status_filter = request.args.get("status", "")
        min_score     = request.args.get("min_score", "")
        exchange_filter = request.args.get("exchange", "")
        # NEW: SignalsPagination — limit/offset with backward-compatible default
        try:
            limit = int(request.args.get("limit", 200))
            offset = int(request.args.get("offset", 0))
        except (ValueError, TypeError):
            limit, offset = 200, 0

        # NEW: SignalsPagination — count total matching rows (before pagination)
        count_sql = """
            SELECT COUNT(*) AS total_count
            FROM signal_events se
            WHERE se.tweet_status NOT IN ('ignored', 'published')
        """
        count_row = l2_db.fetch_one(count_sql)
        total_count = int(count_row['total_count']) if count_row else 0

        sql = """
            SELECT
                se.id,
                se.chain,
                se.pattern_type,
                se.severity,
                se.score,
                se.tx_hash,
                se.block_time,
                se.from_address,
                se.to_address,
                se.token_symbol,
                se.amount,
                se.amount_usd,
                se.from_entity_name,
                se.to_entity_name,
                se.tweet_status,
                se.tweet_draft,
                se.created_at,
                se.context_json,
                -- NEW: CexDeposit — direction indicator for the frontend
                CASE
                    WHEN se.pattern_type = 'cex_deposit' THEN 'deposit'
                    ELSE 'withdrawal'
                END AS flow_direction,
                COALESCE(a.best_label, se.to_address) AS receiver_label,
                a.is_cex_wallet,
                e.name AS from_entity_name_full,
                e.confidence AS from_entity_confidence,
                sr.disposition AS analyst_feedback
            FROM signal_events se
            LEFT JOIN addresses a ON se.to_address = a.address AND se.chain = a.chain
            LEFT JOIN entities e ON se.from_entity_id = e.id
            LEFT JOIN LATERAL (
                SELECT disposition, created_at
                FROM signal_reviews
                WHERE signal_id = se.id
                ORDER BY created_at DESC, id DESC
                LIMIT 1
            ) sr ON TRUE
            WHERE se.tweet_status NOT IN ('ignored', 'published')
            ORDER BY se.score DESC, se.created_at DESC
            LIMIT %s OFFSET %s
        """
        rows = l2_db.fetch_all(sql, (limit, offset))

        result = []
        for row in rows:
            r = dict(row)
            # Parse context_json if stored as a string
            if isinstance(r.get('context_json'), str):
                try:
                    r['context_json'] = json.loads(r['context_json'])
                except Exception:
                    r['context_json'] = {}
            if r.get("tweet_draft"):
                r["draft_validation"] = _draft_validation_status(
                    r["tweet_draft"], r.get("context_json")
                )
            # Serialize datetime objects
            for key in ('block_time', 'created_at'):
                if r.get(key) and hasattr(r[key], 'isoformat'):
                    r[key] = r[key].isoformat()
            # Round amount_usd
            if r.get('amount_usd') is not None:
                try:
                    r['amount_usd'] = round(float(r['amount_usd']), 2)
                except Exception:
                    pass
            # Apply optional query param filters
            if status_filter and r.get('tweet_status') != status_filter:
                continue
            if min_score:
                try:
                    if (r.get('score') or 0) < int(min_score):
                        continue
                except Exception:
                    pass
            if exchange_filter:
                entity_name = (
                    r.get('from_entity_name_full') or r.get('from_entity_name') or ''
                ).lower()
                if exchange_filter.lower() not in entity_name:
                    continue
            result.append(r)

        # NEW: SignalsPagination — wrap in envelope with total_count
        return jsonify({
            'results': result,
            'total_count': total_count,
            'limit': limit,
            'offset': offset,
        })
    except Exception as e:
        app.logger.error(f"[api_signals] {e}")
        return jsonify({"error": str(e)}), 500


@app.post("/api/signals/<int:signal_id>/generate")
def api_signals_generate(signal_id: int):
    if not L2_AVAILABLE:
        return jsonify({"error": "Layer 2 not available"}), 503
    try:
        data = request.get_json(silent=True) or {}
        analyst_notes = (data.get('analyst_notes') or '').strip()

        row = l2_db.fetch_one(
            "SELECT * FROM signal_events WHERE id = %s", (signal_id,)
        )
        if not row:
            return jsonify({"error": f"Signal {signal_id} not found"}), 404

        if analyst_notes:
            # Merge notes into context_json so the generator (and later reads)
            # see them. COALESCE guards the NULL || jsonb = NULL trap.
            l2_db.execute(
                "UPDATE signal_events"
                " SET context_json = COALESCE(context_json, '{}'::jsonb) || %s::jsonb,"
                "     updated_at = NOW()"
                " WHERE id = %s",
                (json.dumps({"analyst_notes": analyst_notes}), signal_id),
            )
            # Re-fetch so SignalEvent gets the updated context_json
            row = l2_db.fetch_one(
                "SELECT * FROM signal_events WHERE id = %s", (signal_id,)
            )

        row = dict(row)

        # Ensure context_json is a dict, not a string
        if isinstance(row.get('context_json'), str):
            try:
                row['context_json'] = json.loads(row['context_json'])
            except (TypeError, ValueError) as exc:
                raise ValueError("Signal source context is malformed; draft cannot be validated") from exc
        if not isinstance(row.get("context_json"), dict) or not row["context_json"]:
            return jsonify({"error": "Structured source context is unavailable; cannot validate draft"}), 422

        # Reuse saved drafts only after validating against their stored source context.
        # Invalid legacy drafts fall through to generation so the analyst can replace them.
        if not analyst_notes and row.get('tweet_status') in ('drafted', 'approved') and row.get('tweet_draft'):
            is_valid, reason = TweetGenerator._validate_draft(
                row["tweet_draft"], row["context_json"]
            )
            if is_valid:
                return jsonify({
                    "signal_id": signal_id,
                    "tweet_draft": row['tweet_draft'],
                    "status": row['tweet_status'],
                    "draft_validation": _draft_validation_status(
                        row["tweet_draft"], row["context_json"]
                    ),
                })
            app.logger.warning(
                f"[api_signals_generate] stored draft {signal_id} failed validation: {reason}"
            )

        # Build SignalEvent using only fields the dataclass accepts
        se_fields = set(SignalEvent.__dataclass_fields__.keys())
        signal_event = SignalEvent(**{k: v for k, v in row.items() if k in se_fields})

        app.logger.info(f"[api_signals_generate] Calling Claude API for signal {signal_id}")

        generator = TweetGenerator()
        # Fix prompt_dir to absolute path (app may run from dashboard/ subdir)
        if not generator.prompts:
            generator.prompt_dir = os.path.join(PROJECT_ROOT, "prompts")
            generator.prompts = generator._load_prompts()

        draft = generator.generate(signal_event)

        if not draft:
            # generator.generate() may still have saved the draft; check DB
            updated = l2_db.fetch_one(
                "SELECT tweet_draft, tweet_status FROM signal_events WHERE id = %s",
                (signal_id,),
            )
            if updated and updated.get('tweet_draft'):
                return jsonify({
                    "signal_id": signal_id,
                    "tweet_draft": updated['tweet_draft'],
                    "status": updated.get('tweet_status') or 'drafted',
                })
            return jsonify({"error": "Tweet generation returned no draft"}), 500

        # generator.generate() saves to DB, but double-check
        check = l2_db.fetch_one(
            "SELECT tweet_draft FROM signal_events WHERE id = %s", (signal_id,)
        )
        if not check or not check.get('tweet_draft'):
            l2_db.execute(
                "UPDATE signal_events SET tweet_draft = %s, tweet_status = 'drafted',"
                " updated_at = NOW() WHERE id = %s",
                (draft, signal_id),
            )
        report_signal = dict(row)
        report_signal["tweet_draft"] = draft
        report = build_signal_report(report_signal)
        _record_signal_workflow_event(
            signal_id,
            report_signal.get("chain") or "ethereum",
            "draft_generated",
            draft,
            report["evidence"],
            {
                "validation_status": "unverified",
                "note": "Generated copy requires analyst sentence-level evidence review.",
            },
        )

        return jsonify({
            "signal_id": signal_id,
            "tweet_draft": draft,
            "status": "drafted",
            "draft_validation": _draft_validation_status(draft, signal_event.context_json),
        })
    except DraftValidationError as e:
        app.logger.warning(f"[api_signals_generate] validation failed for {signal_id}: {e}")
        return jsonify({"error": f"Draft failed factual validation: {e}"}), 422
    except Exception as e:
        app.logger.error(f"[api_signals_generate] signal {signal_id}: {e}")
        return jsonify({"error": str(e)}), 500


@app.get("/api/signals/<int:signal_id>/report")
def api_signal_report(signal_id: int):
    if not L2_AVAILABLE:
        return jsonify({"error": "Layer 2 not available"}), 503
    try:
        row = l2_db.fetch_one(
            "SELECT * FROM signal_events WHERE id = %s", (signal_id,)
        )
        if not row:
            return jsonify({"error": f"Signal {signal_id} not found"}), 404
        signal = dict(row)
        report = build_signal_report(signal)
        context_for_validation = signal.get("context_json")
        if isinstance(context_for_validation, str):
            try:
                context_for_validation = json.loads(context_for_validation)
            except ValueError:
                context_for_validation = None
        events = l2_db.fetch_all(
            """
            SELECT id, event_type, actor, draft_snapshot, evidence_json,
                   details_json, created_at
            FROM signal_workflow_events
            WHERE signal_id = %s AND chain = %s
            ORDER BY created_at, id
            """,
            (signal_id, signal.get("chain") or "ethereum"),
        )
        serialized_events = []
        latest_review = None
        for event in events:
            item = dict(event)
            for key in ("evidence_json", "details_json"):
                if isinstance(item.get(key), str):
                    item[key] = json.loads(item[key])
            if item.get("created_at") and hasattr(item["created_at"], "isoformat"):
                item["created_at"] = item["created_at"].isoformat()
            if (
                item.get("event_type") == "draft_saved"
                and item.get("draft_snapshot") == signal.get("tweet_draft")
            ):
                latest_review = item.get("details_json") or {}
            serialized_events.append(item)
        evidence_stale = bool(
            latest_review
            and latest_review.get("evidence_sha256")
            != signal_evidence_digest(report["evidence"])
        )
        if evidence_stale:
            latest_review = {**latest_review, "evidence_stale": True}
        return jsonify({
            "report": report,
            "workflow_events": serialized_events,
            "draft_review": latest_review,
            "draft_validation": (
                {
                    "status": "unverified",
                    "reason": "Signal evidence changed after the draft was reviewed.",
                    "scope": "Refresh evidence citations and analyst attestation before approval.",
                }
                if evidence_stale else
                {
                    "status": latest_review.get("validation_status", "unverified"),
                    "reason": (
                        (latest_review.get("numeric_validation") or {}).get("reason", "")
                        + " "
                        + (latest_review.get("claim_validation") or {}).get("reason", "")
                    ).strip(),
                    "scope": (latest_review.get("claim_validation") or {}).get(
                        "scope",
                        "Source review is required; semantic claims are not automatically proven.",
                    ),
                }
                if latest_review
                else _draft_validation_status(
                    signal.get("tweet_draft"), context_for_validation
                ) if signal.get("tweet_draft") else None
            ),
        })
    except Exception as e:
        app.logger.error(f"[api_signal_report] signal {signal_id}: {e}")
        return jsonify({"error": str(e)}), 500


@app.put("/api/signals/<int:signal_id>/draft")
def api_signal_save_draft(signal_id: int):
    if not L2_AVAILABLE:
        return jsonify({"error": "Layer 2 not available"}), 503
    try:
        data = request.get_json(silent=True) or {}
        draft = data.get("tweet_draft")
        if not isinstance(draft, str) or not draft.strip():
            return jsonify({"error": "A non-empty tweet_draft is required"}), 400
        if len(draft) > 4000:
            return jsonify({"error": "Draft exceeds the 4000-character storage limit"}), 400

        row = l2_db.fetch_one(
            "SELECT * FROM signal_events WHERE id = %s", (signal_id,)
        )
        if not row:
            return jsonify({"error": f"Signal {signal_id} not found"}), 404
        signal = dict(row)
        context = signal.get("context_json")
        if isinstance(context, str):
            context = json.loads(context)
        if not isinstance(context, dict) or not context:
            return jsonify({"error": "Structured source context is unavailable"}), 422

        report = build_signal_report(signal)
        claim_validation = validate_claim_evidence(
            draft,
            report["evidence"],
            data.get("claim_evidence"),
            analyst_reviewed=data.get("analyst_reviewed") is True,
        )
        numeric_valid, numeric_reason = TweetGenerator._validate_draft(draft, context)
        validation_status = (
            "passed"
            if numeric_valid and claim_validation["status"] == "passed"
            else "failed"
        )
        details = {
            "claim_evidence": claim_validation["claims"],
            "analyst_reviewed": data.get("analyst_reviewed") is True,
            "validation_status": validation_status,
            "evidence_sha256": signal_evidence_digest(report["evidence"]),
            "numeric_validation": {
                "status": "passed" if numeric_valid else "failed",
                "reason": numeric_reason,
            },
            "claim_validation": claim_validation,
        }
        changed = _transition_signal_workflow(
            signal_id,
            "draft_saved",
            """
            UPDATE signal_events
            SET tweet_draft = %s, tweet_status = 'drafted',
                rejection_reason = NULL, updated_at = NOW()
            WHERE id = %s AND tweet_status <> 'published'
            """,
            (draft, signal_id),
            report["evidence"],
            details,
        )
        if isinstance(changed, int) and changed == 0:
            return jsonify({"error": "Published drafts cannot be edited"}), 409
        return jsonify({
            "signal_id": signal_id,
            "tweet_draft": draft,
            "status": "drafted",
            "draft_validation": {
                "status": validation_status,
                "reason": (
                    " ".join(
                        part for part in (
                            numeric_reason if not numeric_valid else "",
                            claim_validation.get("reason", ""),
                        ) if part
                    )
                ),
                "scope": claim_validation.get("scope", "Analyst review and evidence citations required."),
            },
            "claim_validation": claim_validation,
        })
    except Exception as e:
        app.logger.error(f"[api_signal_save_draft] signal {signal_id}: {e}")
        return jsonify({"error": str(e)}), 500


@app.post("/api/signals/<int:signal_id>/approve")
def api_signal_approve(signal_id: int):
    if not L2_AVAILABLE:
        return jsonify({"error": "Layer 2 not available"}), 503
    try:
        signal = l2_db.fetch_one(
            "SELECT * FROM signal_events WHERE id = %s", (signal_id,)
        )
        if not signal:
            return jsonify({"error": f"Signal {signal_id} not found"}), 404
        signal = dict(signal)
        latest = l2_db.fetch_one(
            """
            SELECT draft_snapshot, details_json
            FROM signal_workflow_events
            WHERE signal_id = %s AND chain = %s AND event_type = 'draft_saved'
            ORDER BY created_at DESC, id DESC LIMIT 1
            """,
            (signal_id, signal.get("chain") or "ethereum"),
        )
        if not latest or latest.get("draft_snapshot") != signal.get("tweet_draft"):
            return jsonify({"error": "Save and source-review the current draft before approval"}), 422
        details = latest.get("details_json") or {}
        if isinstance(details, str):
            details = json.loads(details)
        context = signal.get("context_json")
        if isinstance(context, str):
            context = json.loads(context)
        if not isinstance(context, dict) or not context:
            return jsonify({"error": "Structured source context is unavailable"}), 422
        report = build_signal_report(signal)
        if details.get("evidence_sha256") != signal_evidence_digest(report["evidence"]):
            return jsonify({
                "error": "Signal evidence changed since review; refresh the report and review the current draft again",
            }), 422
        validation = validate_claim_evidence(
            signal.get("tweet_draft") or "",
            report["evidence"],
            details.get("claim_evidence"),
            analyst_reviewed=details.get("analyst_reviewed") is True,
        )
        numeric_valid, numeric_reason = TweetGenerator._validate_draft(
            signal.get("tweet_draft") or "", context
        )
        if not numeric_valid or validation["status"] != "passed":
            return jsonify({
                "error": "Draft is not ready for approval",
                "numeric_validation": {"status": "passed" if numeric_valid else "failed", "reason": numeric_reason},
                "claim_validation": validation,
            }), 422
        changed = _transition_signal_workflow(
            signal_id,
            "approved",
            """
            UPDATE signal_events
            SET tweet_status = 'approved', updated_at = NOW()
            WHERE id = %s AND tweet_status = 'drafted' AND tweet_draft = %s
            """,
            (signal_id, signal.get("tweet_draft")),
            report["evidence"],
            {"validation_status": "passed", "claim_evidence": validation["claims"]},
        )
        if isinstance(changed, int) and changed == 0:
            return jsonify({"error": "Draft changed during approval; reload and review it again"}), 409
        return jsonify({"signal_id": signal_id, "status": "approved", "claim_validation": validation})
    except Exception as e:
        app.logger.error(f"[api_signal_approve] signal {signal_id}: {e}")
        return jsonify({"error": str(e)}), 500


@app.post("/api/signals/<int:signal_id>/reject")
def api_signal_reject(signal_id: int):
    if not L2_AVAILABLE:
        return jsonify({"error": "Layer 2 not available"}), 503
    try:
        data = request.get_json(silent=True) or {}
        reason = data.get("reason")
        if not isinstance(reason, str) or not reason.strip():
            return jsonify({"error": "A non-empty rejection reason is required"}), 400
        signal = l2_db.fetch_one(
            "SELECT id, chain, tweet_draft FROM signal_events WHERE id = %s",
            (signal_id,),
        )
        if not signal:
            return jsonify({"error": f"Signal {signal_id} not found"}), 404
        signal = dict(signal)
        changed = _transition_signal_workflow(
            signal_id,
            "rejected",
            """
            UPDATE signal_events
            SET tweet_status = 'rejected', rejection_reason = %s, updated_at = NOW()
            WHERE id = %s AND tweet_status NOT IN ('published', 'ignored')
            """,
            (reason.strip(), signal_id),
            details={"reason": reason.strip()},
        )
        if isinstance(changed, int) and changed == 0:
            return jsonify({"error": "Published or ignored signals cannot be rejected"}), 409
        return jsonify({"signal_id": signal_id, "status": "rejected", "reason": reason.strip()})
    except Exception as e:
        app.logger.error(f"[api_signal_reject] signal {signal_id}: {e}")
        return jsonify({"error": str(e)}), 500


@app.post("/api/signals/<int:signal_id>/publication")
def api_signal_record_publication(signal_id: int):
    if not L2_AVAILABLE:
        return jsonify({"error": "Layer 2 not available"}), 503
    try:
        data = request.get_json(silent=True) or {}
        published_url = data.get("published_url")
        parsed_url = urlparse(published_url) if isinstance(published_url, str) else None
        if not parsed_url or parsed_url.scheme != "https" or not parsed_url.netloc:
            return jsonify({"error": "Provide the HTTPS URL of an already-published post"}), 400
        signal = l2_db.fetch_one(
            "SELECT * FROM signal_events WHERE id = %s",
            (signal_id,),
        )
        if not signal:
            return jsonify({"error": f"Signal {signal_id} not found"}), 404
        signal = dict(signal)
        if signal.get("tweet_status") != "approved":
            return jsonify({"error": "Only an approved draft can have publication recorded"}), 409
        report = build_signal_report(signal)
        changed = _transition_signal_workflow(
            signal_id,
            "publication_recorded",
            """
            UPDATE signal_events
            SET tweet_status = 'published', published_at = NOW(), published_url = %s,
                updated_at = NOW()
            WHERE id = %s AND tweet_status = 'approved'
            """,
            (published_url.strip(), signal_id),
            report["evidence"],
            {"published_url": published_url.strip()},
        )
        if isinstance(changed, int) and changed == 0:
            return jsonify({"error": "Signal status changed before publication could be recorded"}), 409
        return jsonify({
            "signal_id": signal_id,
            "status": "published",
            "published_url": published_url.strip(),
            "publication_recorded_only": True,
        })
    except Exception as e:
        app.logger.error(f"[api_signal_record_publication] signal {signal_id}: {e}")
        return jsonify({"error": str(e)}), 500


@app.post("/api/signals/<int:signal_id>/ignore")
def api_signals_ignore(signal_id: int):
    if not L2_AVAILABLE:
        return jsonify({"error": "Layer 2 not available"}), 503
    try:
        l2_db.execute(
            "UPDATE signal_events SET tweet_status = 'ignored', updated_at = NOW()"
            " WHERE id = %s",
            (signal_id,),
        )
        return jsonify({"signal_id": signal_id, "status": "ignored"})
    except Exception as e:
        app.logger.error(f"[api_signals_ignore] signal {signal_id}: {e}")
        return jsonify({"error": str(e)}), 500


def _delete_signal_records(signal_ids=None, delete_all=False):
    """Permanently delete selected signals and reviews; retain activity/case history."""
    with l2_db.get_connection() as conn:
        try:
            with conn.cursor() as cur:
                if delete_all:
                    cur.execute(
                        "LOCK TABLE signal_events IN SHARE ROW EXCLUSIVE MODE"
                    )
                    cur.execute("SELECT id FROM signal_events FOR UPDATE")
                else:
                    cur.execute(
                        "SELECT id FROM signal_events WHERE id = ANY(%s) FOR UPDATE",
                        (signal_ids,),
                    )
                existing_ids = [row[0] for row in cur.fetchall()]

                if not existing_ids:
                    conn.commit()
                    return {
                        "deleted_count": 0,
                        "deleted_review_count": 0,
                        "deleted_workflow_event_count": 0,
                        "detached_activity_count": 0,
                    }

                cur.execute(
                    "DELETE FROM signal_workflow_events WHERE signal_id = ANY(%s)",
                    (existing_ids,),
                )
                deleted_workflow_event_count = cur.rowcount

                cur.execute(
                    "DELETE FROM signal_reviews WHERE signal_id = ANY(%s)",
                    (existing_ids,),
                )
                deleted_review_count = cur.rowcount

                cur.execute(
                    "UPDATE entity_activity_log SET signal_event_id = NULL"
                    " WHERE signal_event_id = ANY(%s)",
                    (existing_ids,),
                )
                detached_activity_count = cur.rowcount

                cur.execute(
                    "DELETE FROM signal_events WHERE id = ANY(%s) RETURNING id",
                    (existing_ids,),
                )
                deleted_count = len(cur.fetchall())
                if deleted_count != len(existing_ids):
                    raise RuntimeError(
                        "Signal rows changed during deletion; transaction rolled back."
                    )
            conn.commit()
            return {
                "deleted_count": deleted_count,
                "deleted_review_count": deleted_review_count,
                "deleted_workflow_event_count": deleted_workflow_event_count,
                "detached_activity_count": detached_activity_count,
            }
        except Exception:
            conn.rollback()
            raise


@app.delete("/api/signals/<int:signal_id>")
def api_signals_delete(signal_id: int):
    """Permanently delete one signal, its reviews, and detach activity references."""
    if not L2_AVAILABLE:
        return jsonify({"error": "Layer 2 not available"}), 503
    try:
        result = _delete_signal_records(signal_ids=[signal_id])
        if result["deleted_count"] == 0:
            return jsonify({"error": f"Signal {signal_id} not found"}), 404
        return jsonify({"signal_id": signal_id, **result})
    except Exception as e:
        app.logger.error(f"[api_signals_delete] signal {signal_id}: {e}")
        return jsonify({"error": str(e)}), 500


@app.post("/api/signals/delete")
def api_signals_delete_many():
    """Delete explicit signal IDs or all signal rows with a typed confirmation."""
    if not L2_AVAILABLE:
        return jsonify({"error": "Layer 2 not available"}), 503

    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "JSON object required"}), 400

    delete_all = data.get("all") is True
    if delete_all:
        if data.get("confirm") != "DELETE ALL SIGNALS":
            return jsonify({
                "error": "confirm must equal 'DELETE ALL SIGNALS' to clear all signals"
            }), 400
        signal_ids = None
    else:
        raw_ids = data.get("ids")
        if (
            not isinstance(raw_ids, list)
            or not raw_ids
            or any(type(signal_id) is not int or signal_id <= 0 for signal_id in raw_ids)
        ):
            return jsonify({
                "error": "ids must be a non-empty list of positive integers"
            }), 400
        signal_ids = sorted(set(raw_ids))

    try:
        result = _delete_signal_records(signal_ids=signal_ids, delete_all=delete_all)
        return jsonify({"all": delete_all, **result})
    except Exception as e:
        app.logger.error(f"[api_signals_delete_many] all={delete_all}: {e}")
        return jsonify({"error": str(e)}), 500


@app.post("/api/signals/<int:signal_id>/review")
def api_signals_review(signal_id: int):
    """Append an analyst usefulness/noise assessment without changing the score."""
    if not L2_AVAILABLE:
        return jsonify({"error": "Layer 2 not available"}), 503

    data = request.get_json(silent=True)
    disposition = data.get("disposition") if isinstance(data, dict) else None
    if not isinstance(disposition, str) or disposition not in {"useful", "noisy"}:
        return jsonify({"error": "disposition must be 'useful' or 'noisy'"}), 400

    try:
        signal = l2_db.fetch_one(
            "SELECT id FROM signal_events WHERE id = %s",
            (signal_id,),
        )
        if not signal:
            return jsonify({"error": f"Signal {signal_id} not found"}), 404

        l2_db.execute(
            "INSERT INTO signal_reviews (signal_id, disposition) VALUES (%s, %s)",
            (signal_id, disposition),
        )
        return jsonify({
            "signal_id": signal_id,
            "disposition": disposition,
        })
    except Exception as e:
        app.logger.error(f"[api_signals_review] signal {signal_id}: {e}")
        return jsonify({"error": str(e)}), 500


# NEW: RelatedAddressExpansion
@app.get("/api/signals/wallet/<address>")
def api_signals_wallet(address: str):
    """All signals where the address appears as from_address or to_address,
    last 30 days, newest first."""
    if not is_valid_eth_address(address):
        return jsonify({"error": "invalid address format"}), 400
    if not L2_AVAILABLE:
        return jsonify({"error": "Layer 2 not available"}), 503
    chain = (request.args.get("chain") or "ethereum").strip().lower()
    try:
        sql = """
            SELECT
                se.id, se.chain, se.pattern_type, se.score, se.block_time,
                se.from_address, se.to_address, se.from_entity_name,
                se.token_symbol, se.amount_usd, se.tweet_status,
                se.tx_hash, se.created_at,
                COALESCE(a.best_label, se.to_address) AS receiver_label,
                a.address_type
            FROM signal_events se
            LEFT JOIN addresses a ON se.to_address = a.address AND se.chain = a.chain
            WHERE (
                LOWER(se.from_address) = LOWER(%s)
                OR LOWER(se.to_address) = LOWER(%s)
            )
              AND se.chain = %s
              AND se.tweet_status != 'ignored'
              AND se.created_at >= NOW() - INTERVAL '30 days'
            ORDER BY se.created_at DESC
            LIMIT 50
        """
        rows = l2_db.fetch_all(sql, (address, address, chain))
        result = []
        for row in rows:
            r = dict(row)
            for key in ('block_time', 'created_at'):
                if r.get(key) and hasattr(r[key], 'isoformat'):
                    r[key] = r[key].isoformat()
            if r.get('amount_usd') is not None:
                try:
                    r['amount_usd'] = round(float(r['amount_usd']), 2)
                except Exception:
                    pass
            result.append(r)
        return jsonify(result)
    except Exception as e:
        app.logger.error(f"[api_signals_wallet] {address}: {e}")
        return jsonify({"error": str(e)}), 500


# NEW: RelatedAddressExpansion
@app.get("/api/signals/wallet/<address>/lifecycle")
def api_signals_wallet_lifecycle(address: str):
    """Structured lifecycle for a wallet: withdrawals received, deposits
    made, net flow, and exchange interaction count in the 30 days before a
    reference signal timestamp."""
    if not is_valid_eth_address(address):
        return jsonify({"error": "invalid address format"}), 400
    if not L2_AVAILABLE:
        return jsonify({"error": "Layer 2 not available"}), 503
    chain = (request.args.get("chain") or "ethereum").strip().lower()
    reference_at = request.args.get("at")
    if reference_at:
        try:
            reference_time = datetime.fromisoformat(reference_at.replace("Z", "+00:00"))
            if reference_time.tzinfo is None:
                reference_time = reference_time.replace(tzinfo=timezone.utc)
        except ValueError:
            return jsonify({"error": "invalid reference timestamp"}), 400
    else:
        reference_time = datetime.now(timezone.utc)
    try:
        sql = """
            SELECT
                se.id, se.chain, se.pattern_type, se.score, se.block_time,
                se.from_address, se.to_address,
                se.from_entity_name, se.to_entity_name,
                se.token_symbol, se.amount_usd, se.tweet_status,
                se.tx_hash, se.created_at
            FROM signal_events se
            WHERE (
                LOWER(se.from_address) = LOWER(%s)
                OR LOWER(se.to_address) = LOWER(%s)
            )
              AND se.chain = %s
              AND se.tweet_status != 'ignored'
              AND COALESCE(se.block_time, se.created_at)
                    BETWEEN %s::timestamptz - INTERVAL '30 days'
                        AND %s::timestamptz
            ORDER BY COALESCE(se.block_time, se.created_at) DESC
        """
        rows = l2_db.fetch_all(
            sql, (address, address, chain, reference_time, reference_time)
        )

        addr_lower = address.lower()
        withdrawals, deposits = [], []
        exchanges = set()
        timestamps = []

        for row in rows:
            r = dict(row)
            for key in ('block_time', 'created_at'):
                if r.get(key) and hasattr(r[key], 'isoformat'):
                    r[key] = r[key].isoformat()
            if r.get('amount_usd') is not None:
                try:
                    r['amount_usd'] = round(float(r['amount_usd']), 2)
                except Exception:
                    pass
            ts = r.get('block_time') or r.get('created_at')
            if ts:
                timestamps.append(ts)

            if r.get('pattern_type') == 'cex_deposit' and (r.get('from_address') or '').lower() == addr_lower:
                deposits.append(r)
                if r.get('to_entity_name'):
                    exchanges.add(r['to_entity_name'])
            elif (r.get('to_address') or '').lower() == addr_lower:
                withdrawals.append(r)
                if r.get('from_entity_name'):
                    exchanges.add(r['from_entity_name'])

        total_withdrawn = sum(w.get('amount_usd') or 0 for w in withdrawals)
        total_deposited = sum(d.get('amount_usd') or 0 for d in deposits)

        return jsonify({
            "address": addr_lower,
            "chain": chain,
            "reference_at": reference_time.isoformat(),
            "event_count": len(rows),
            "withdrawal_count": len(withdrawals),
            "deposit_count": len(deposits),
            "withdrawals": withdrawals,
            "deposits": deposits,
            "on_chain": [],  # future: DeFi/swap activity
            "total_withdrawn_usd": round(total_withdrawn, 2),
            "total_deposited_usd": round(total_deposited, 2),
            "net_flow_usd": round(total_withdrawn - total_deposited, 2),
            "first_seen": min(timestamps) if timestamps else None,
            "last_seen": max(timestamps) if timestamps else None,
            "exchange_count": len(exchanges),
        })
    except Exception as e:
        app.logger.error(f"[api_signals_wallet_lifecycle] {address}: {e}")
        return jsonify({"error": str(e)}), 500


# ── Manual address labelling — NEW: ManualLabelling ─────────────────
# Lets the analyst permanently label any address they discover (Lookonchain,
# Arkham, own investigation) straight from the dashboard. Writes the current
# best label to `addresses` (respecting the investigator-source lock) and
# always appends a history row to `address_labels`.

# Valid category values for addresses.address_type. The column is a plain
# VARCHAR(50) (no Postgres ENUM constraint — see schema.sql:41), so this set is
# the *application-level* allowlist. The first block is the current dropdown
# list; the legacy block is kept for backward compatibility with addresses that
# were labelled before the list was revised. Free-text ("other") categories are
# also accepted when they match _CUSTOM_CATEGORY_RE below.
LABEL_CATEGORIES = {
    # Current dropdown options
    "unknown", "exchange_cex", "exchange_dex", "defi_protocol", "bridge",
    "mixer", "treasury", "smart_contract", "miner", "nft_marketplace",
    "gambling", "high_risk", "sanctioned", "scammer", "hacker",
    "cex_deposit", "personal_wallet",
    # Legacy values — retained so re-saving an older address never 400s
    "exchange", "market_maker", "institution", "whale", "protocol",
    "fund", "retail", "scam", "deposit_wallet", "hot_wallet", "cold_storage",
}

# A free-text "other" category is accepted if it is a safe lowercase slug that
# fits the VARCHAR(50) column: starts with a letter, then letters/digits/_.
_CUSTOM_CATEGORY_RE = _re.compile(r"^[a-z][a-z0-9_]{0,49}$")
LABEL_SOURCES = {
    "investigator", "lookonchain", "arkham", "etherscan", "dune", "inferred",
}

# Cached result of the address_labels.source_url column probe (None = unknown).
_ADDRESS_LABELS_HAS_SOURCE_URL = None


def _address_labels_has_source_url() -> bool:
    """True if address_labels has a source_url column. Probed once and cached
    so labelling works whether or not the column has been migrated in."""
    global _ADDRESS_LABELS_HAS_SOURCE_URL
    if _ADDRESS_LABELS_HAS_SOURCE_URL is None:
        try:
            row = l2_db.fetch_one(
                "SELECT 1 AS present FROM information_schema.columns"
                " WHERE table_name = 'address_labels' AND column_name = 'source_url'"
            )
            _ADDRESS_LABELS_HAS_SOURCE_URL = bool(row)
        except Exception:
            _ADDRESS_LABELS_HAS_SOURCE_URL = False
    return _ADDRESS_LABELS_HAS_SOURCE_URL


@app.get("/api/addresses/<address>")
def get_address_label(address):
    """
    Return the current label, category, and source for an address.
    Used by GraphLabelForm to pre-fill on open.

    Response:
        200 { label, category, best_label_source }  — address found in DB
        200 { label: "", category: "unknown", best_label_source: null }  — not found
    """
    if not L2_AVAILABLE:
        return jsonify({"label": "", "category": "unknown", "best_label_source": None})

    addr = address.lower().strip()
    chain = (request.args.get("chain") or "ethereum").strip().lower()
    try:
        row = l2_db.fetch_one(
            "SELECT best_label, address_type, best_label_source FROM addresses "
            "WHERE address = %s AND chain = %s",
            (addr, chain),
        )
    except Exception as e:
        return jsonify({"error": str(e)}), 500

    if row:
        return jsonify({
            "label":             row["best_label"]        or "",
            "category":          row["address_type"]      or "unknown",
            "best_label_source": row["best_label_source"] or None,
        })
    return jsonify({
        "label":             "",
        "category":          "unknown",
        "best_label_source": None,
    })


# ── Node intelligence — NEW: NodeInvestigationPanel ────────────────
# Derived risk score by address_type — addresses table has no risk_score column
_RISK_SCORE_BY_TYPE = {
    'sanctioned':     100,
    'scam':            85,
    'mixer':           90,
    'high_risk':       80,
    'bridge':          45,
    'defi':            30,
    'deposit_wallet':  20,
    'whale':           20,
    'cex':             15,
    'hot_wallet':      10,
    'cold_storage':     5,
    'contract':         5,
    'institution':      5,
    'unknown':          0,
}


def _derive_risk_score(address_type, signals):
    """Blend address-type base score with highest signal score."""
    base = _RISK_SCORE_BY_TYPE.get(address_type or 'unknown', 0)
    if signals:
        max_sig = max((s.get('score') or 0) for s in signals)
        return max(base, min(95, max_sig))
    return base


def _derive_risk_flags(address_type, is_cex_wallet, signals):
    """Return list of string flag identifiers for the node intelligence panel."""
    flags = []
    if address_type == 'sanctioned':      flags.append('sanctioned_entity')
    if address_type == 'scam':            flags.append('scam_address')
    if address_type == 'mixer':           flags.append('mixer_interaction')
    if address_type == 'high_risk':       flags.append('high_risk_entity')
    if address_type == 'bridge':          flags.append('bridge_contract')
    if address_type == 'deposit_wallet':  flags.append('cex_deposit_wallet')
    if is_cex_wallet:                     flags.append('cex_deposit_wallet')
    if any((s.get('score') or 0) >= 80 for s in signals):
        flags.append('high_risk_signals')
    # dedupe while preserving order — deposit_wallet + is_cex_wallet can both
    # yield 'cex_deposit_wallet'
    return list(dict.fromkeys(flags))


@app.route("/api/node/intelligence/<address>")
def get_node_intelligence(address):
    """
    Return intelligence summary for a single address.

    Aggregates data from:
      - addresses table (label, type, cex flag)
      - signal_events table (related signals via from_address or to_address)
      - watchlist check (reuse the same _watchlist mechanism as
        /api/watchlist/check)

    Risk score and flags are derived — the addresses table has no risk_score
    column.
    """
    addr = (address or "").strip().lower()
    chain = (request.args.get("chain") or "ethereum").strip().lower()
    if not addr:
        return jsonify({"error": "address required"}), 400

    # ── 1. Address row ────────────────────────────────────────────────
    addr_row = None
    if L2_AVAILABLE:
        try:
            addr_row = l2_db.fetch_one(
                """
                SELECT best_label, best_label_source, address_type,
                       is_cex_wallet, chain, confidence, entity_id
                FROM   addresses
                WHERE  address = %s AND chain = %s
                """,
                (addr, chain),
            )
        except Exception as e:
            app.logger.warning(f"[node/intelligence] address lookup failed: {e}")

    label          = addr_row["best_label"]                       if addr_row else None
    best_label_src = addr_row["best_label_source"]                if addr_row else None
    address_type   = (addr_row["address_type"] or "unknown")      if addr_row else "unknown"
    is_cex_wallet  = bool(addr_row["is_cex_wallet"])              if addr_row else False
    chain          = addr_row["chain"]                            if addr_row else chain
    is_sanctioned  = (address_type == "sanctioned")

    # NEW: SurfaceConfidence — most specific available confidence (0-1 scale,
    # entities/addresses/address_labels.confidence per db/schema.sql:19,44,74).
    # Fallback chain: address (this exact address's own row) -> entity (the
    # real-world actor's confidence, shared across all its addresses) ->
    # label (the address_labels row backing best_label_source, or the most
    # recent active one). Any miss/failure at any tier -> null; stays inside
    # this route's existing L2/DB-gated try/except pattern. .get() (not
    # bracket indexing) throughout so a row shaped without these columns
    # (e.g. an older cached row) degrades instead of raising KeyError.
    confidence        = None
    confidence_source = None
    if addr_row:
        addr_confidence = addr_row.get("confidence")
        if addr_confidence is not None:
            confidence, confidence_source = float(addr_confidence), "address"

        entity_id = addr_row.get("entity_id")
        if confidence is None and entity_id is not None and L2_AVAILABLE:
            try:
                entity_row = l2_db.fetch_one(
                    "SELECT confidence FROM entities WHERE id = %s",
                    (entity_id,),
                )
                entity_confidence = entity_row.get("confidence") if entity_row else None
                if entity_confidence is not None:
                    confidence, confidence_source = float(entity_confidence), "entity"
            except Exception as e:
                app.logger.warning(f"[node/intelligence] entity confidence lookup failed: {e}")

        if confidence is None and L2_AVAILABLE:
            try:
                label_row = l2_db.fetch_one(
                    """
                    SELECT confidence
                    FROM   address_labels
                    WHERE  address = %s AND chain = %s AND is_active = TRUE
                    ORDER  BY (source = %s) DESC, created_at DESC
                    LIMIT  1
                    """,
                    (addr, chain, best_label_src or ""),
                )
                label_confidence = label_row.get("confidence") if label_row else None
                if label_confidence is not None:
                    confidence, confidence_source = float(label_confidence), "label"
            except Exception as e:
                app.logger.warning(f"[node/intelligence] label confidence lookup failed: {e}")

    # NEW: EntityAliases — the address's other active labels (distinct
    # sources may each label the same address differently, e.g. "Binance" /
    # "Binance Hot Wallet 14" / "Binance 14"). Ordered by confidence (the
    # only stored priority signal for address_labels rows — there is no
    # defined source-ranking table), then recency. De-duped case-
    # insensitively, and the primary label (already shown separately) is
    # excluded so aliases never repeats what "Label" already displays.
    aliases = []
    if L2_AVAILABLE:
        try:
            alias_rows = l2_db.fetch_all(
                """
                SELECT label, source, confidence
                FROM   address_labels
                WHERE  address = %s AND chain = %s AND is_active = TRUE
                ORDER  BY confidence DESC NULLS LAST, created_at DESC
                """,
                (addr, chain),
            )
            primary_key = (label or "").strip().lower()
            seen = {primary_key} if primary_key else set()
            for r in (alias_rows or []):
                alias_label = (r.get("label") or "").strip()
                if not alias_label:
                    continue
                key = alias_label.lower()
                if key in seen:
                    continue
                seen.add(key)
                aliases.append({"label": alias_label, "source": r.get("source")})
        except Exception as e:
            app.logger.warning(f"[node/intelligence] alias lookup failed: {e}")

    # ── 2. Related signals (most recent 5, either direction) ──────────
    sig_rows = None
    if L2_AVAILABLE:
        try:
            sig_rows = l2_db.fetch_all(
                """
                SELECT id, pattern_type, severity, score, tx_hash, block_time,
                       from_address, to_address, amount, amount_usd
                FROM   signal_events
                WHERE (LOWER(from_address) = %s OR LOWER(to_address) = %s)
                  AND chain = %s
                ORDER  BY created_at DESC
                LIMIT  5
                """,
                (addr, addr, chain),
            )
        except Exception as e:
            app.logger.warning(f"[node/intelligence] signal lookup failed: {e}")

    signals = [
        {
            "id":           r["id"],
            "pattern_type": r["pattern_type"],
            "severity":     r["severity"] or "medium",
            "score":        r["score"] or 0,
            "tx_hash":      r["tx_hash"] or "",
            "block_time":   r["block_time"].isoformat() if r["block_time"] else "",
            "from_address": r["from_address"] or "",
            "to_address":   r["to_address"] or "",
            "amount":       float(r["amount"]) if r["amount"] else None,
            "amount_usd":   float(r["amount_usd"]) if r["amount_usd"] else None,
        }
        for r in (sig_rows or [])
    ]

    # ── 3. Watchlist check — reuse the in-memory _watchlist used by
    #       /api/watchlist/check/<address> (no internal HTTP sub-request) ──
    is_watched = (
        bool(_watchlist.contains(addr, chain)) if _watchlist is not None else False
    )

    # ── 4. Derive risk ────────────────────────────────────────────────
    risk_score = _derive_risk_score(address_type, signals)
    risk_flags = _derive_risk_flags(address_type, is_cex_wallet, signals)

    return jsonify({
        "address":           addr,
        "label":             label,
        "category":          address_type,
        "is_sanctioned":     is_sanctioned,
        "is_cex_wallet":     is_cex_wallet,
        "best_label_source": best_label_src,
        "risk_score":        risk_score,
        "risk_flags":        risk_flags,
        "watchlist":         is_watched,
        "chain":             chain,
        "signals":           signals,
        "confidence":        confidence,         # NEW: SurfaceConfidence — 0-1, or null
        "confidence_source": confidence_source,   # NEW: SurfaceConfidence — "address" | "entity" | "label" | null
        "aliases":           aliases,             # NEW: EntityAliases — [{label, source}], excludes the primary
    })


@app.post("/api/addresses/label")
def api_addresses_label():
    if not L2_AVAILABLE:
        return jsonify({"error": "Layer 2 not available"}), 503

    data = request.get_json(silent=True) or {}

    # ── Validation ──────────────────────────────────────────────────
    address = (data.get("address") or "").strip()
    if not address.startswith("0x") or len(address) != 42:
        return jsonify({"error": "address must start with 0x and be 42 chars"}), 400
    address = address.lower()  # every DB op assumes lowercase hex

    label = (data.get("label") or "").strip()
    if not label:
        return jsonify({"error": "label is required"}), 400
    if len(label) > 200:
        return jsonify({"error": "label must be 200 characters or fewer"}), 400

    # Accept a known category, or a safe free-text ("other") slug. The slug is
    # lowercased so it stays consistent with stored address_type conventions.
    category = (data.get("category") or "").strip().lower()
    if category not in LABEL_CATEGORIES and not _CUSTOM_CATEGORY_RE.match(category):
        return jsonify({
            "error": "category must be a known type or a custom slug "
                     "(lowercase letter, then letters/digits/underscore, ≤50 chars)"
        }), 400

    source = (data.get("source") or "").strip()
    if source not in LABEL_SOURCES:
        return jsonify({"error": f"source must be one of: {', '.join(sorted(LABEL_SOURCES))}"}), 400

    confidence = data.get("confidence", 0.75)
    try:
        confidence = float(confidence)
    except (TypeError, ValueError):
        return jsonify({"error": "confidence must be a number between 0.0 and 1.0"}), 400
    if not (0.0 <= confidence <= 1.0):
        return jsonify({"error": "confidence must be between 0.0 and 1.0"}), 400

    source_url = data.get("source_url")
    if source_url is not None:
        source_url = str(source_url).strip() or None

    is_cex_wallet = bool(data.get("is_cex_wallet", False))
    chain = (data.get("chain") or "ethereum").strip().lower()

    params = {
        "address": address, "chain": chain, "label": label,
        "source": source, "category": category, "confidence": confidence,
        "is_cex_wallet": is_cex_wallet,
    }

    # ── DB writes ───────────────────────────────────────────────────
    try:
        # Read existing best label first so we can report whether this write
        # actually replaced a prior label (investigator labels are protected).
        existing = l2_db.fetch_one(
            "SELECT best_label, best_label_source FROM addresses "
            "WHERE address = %s AND chain = %s",
            (address, chain),
        )

        # Write 1 — addresses (current best label, investigator-source locked)
        l2_db.execute(
            """
            INSERT INTO addresses (
                address, chain, best_label, best_label_source,
                address_type, confidence, is_cex_wallet, needs_review,
                first_seen_at, last_active_at
            )
            VALUES (
                %(address)s, %(chain)s, %(label)s, %(source)s,
                %(category)s, %(confidence)s, %(is_cex_wallet)s,
                FALSE, NOW(), NOW()
            )
            ON CONFLICT (chain, address) DO UPDATE SET
                best_label = CASE
                    WHEN addresses.best_label_source = 'investigator'
                    THEN addresses.best_label
                    ELSE EXCLUDED.best_label
                END,
                best_label_source = CASE
                    WHEN addresses.best_label_source = 'investigator'
                    THEN addresses.best_label_source
                    ELSE EXCLUDED.best_label_source
                END,
                address_type = CASE
                    WHEN addresses.best_label_source = 'investigator'
                    THEN addresses.address_type
                    ELSE EXCLUDED.address_type
                END,
                confidence = CASE
                    WHEN addresses.best_label_source = 'investigator'
                    THEN addresses.confidence
                    ELSE EXCLUDED.confidence
                END,
                needs_review = FALSE,
                last_active_at = NOW()
            """,
            params,
        )

        # Write 2 — address_labels (always append, preserve history). Include
        # source_url only when the column exists so this never hard-fails.
        if _address_labels_has_source_url():
            l2_db.execute(
                """
                INSERT INTO address_labels (
                    chain, address, label, source, category, confidence,
                    source_url, is_active, created_at
                )
                VALUES (
                    %(chain)s, %(address)s, %(label)s, %(source)s, %(category)s,
                    %(confidence)s, %(source_url)s, TRUE, NOW()
                )
                ON CONFLICT DO NOTHING
                """,
                {**params, "source_url": source_url},
            )
        else:
            l2_db.execute(
                """
                INSERT INTO address_labels (
                    chain, address, label, source, category, confidence,
                    is_active, created_at
                )
                VALUES (
                    %(chain)s, %(address)s, %(label)s, %(source)s, %(category)s,
                    %(confidence)s, TRUE, NOW()
                )
                ON CONFLICT DO NOTHING
                """,
                params,
            )
    except Exception as e:
        app.logger.error(f"[api_addresses_label] {address}: {e}")
        return jsonify({"error": f"Database error: {e}"}), 500

    # was_overwritten: an existing, non-investigator label was actually changed.
    if existing is None:
        was_overwritten = False
    elif existing.get("best_label_source") == "investigator":
        was_overwritten = False
    else:
        was_overwritten = existing.get("best_label") != label

    return jsonify({
        "status": "saved",
        "address": address,
        "label": label,
        "source": source,
        "was_overwritten": was_overwritten,
    })


# ── Watchlist API ─────────────────────────────────────────────────────────────

@app.route("/api/watchlist", methods=["GET"])
def get_watchlist():
    """List all watched addresses with their metadata."""
    if _watchlist is None:
        return jsonify({"error": "watchlist not available"}), 503
    chain = request.args.get("chain") or None
    entries = _watchlist.get_all(chain=chain)
    return jsonify({
        "count": len(entries),
        "addresses": [
            {"address": info.get("address", addr), **info}
            for addr, info in sorted(entries.items())
        ]
    })


@app.route("/api/watchlist/check/<address>", methods=["GET"])
def check_watchlist(address):
    """Check if a single address is on the watchlist."""
    if _watchlist is None:
        return jsonify({"error": "watchlist not available"}), 503
    chain = (request.args.get("chain") or "ethereum").strip().lower()
    watched = _watchlist.contains(address, chain)
    entry   = _watchlist.get_entry(address, chain) if watched else None
    return jsonify({"watched": watched, "entry": entry})


@app.route("/api/watchlist/add", methods=["POST"])
def add_to_watchlist():
    """Add an address to the watchlist."""
    if _watchlist is None:
        return jsonify({"error": "watchlist not available"}), 503
    data     = request.get_json(force=True) or {}
    address  = data.get("address", "").strip()
    if not address:
        return jsonify({"error": "address required"}), 400
    label    = data.get("label",    "Watched")
    category = data.get("category", "high_risk")
    notes    = data.get("notes",    "")
    added_by = data.get("added_by", "dashboard")
    chain    = (data.get("chain") or "ethereum").strip().lower()
    added    = _watchlist.add(
        address, label=label, category=category,
        notes=notes, added_by=added_by, chain=chain
    )
    return jsonify({
        "success": True,
        "added":   added,          # False means it was already on the list
        "address": address.lower(),
        "chain":   chain,
    })


@app.route("/api/watchlist/<address>", methods=["DELETE"])
def remove_from_watchlist(address):
    """Remove an address from the watchlist."""
    if _watchlist is None:
        return jsonify({"error": "watchlist not available"}), 503
    chain = (request.args.get("chain") or "ethereum").strip().lower()
    removed = _watchlist.remove(address, chain)
    return jsonify({"success": True, "removed": removed})


# ── Cases API — NEW: Case ──────────────────────────────────────────────────────
# A Case bundles a trace, its signals, and labelled addresses into a named
# investigation. Archived cases remain recoverable with all their artifacts.

CASE_STATUSES = ("open", "awaiting_action", "closed")
# Active five-band UPPERCASE priority vocabulary (see db/cases_schema.sql).
CASE_PRIORITIES = ("CRITICAL", "HIGH", "ELEVATED", "REVIEW", "LOW")
CASE_CHAINS = frozenset(_CHAIN_CONFIG) or frozenset({
    "ethereum", "arbitrum", "polygon", "base", "optimism", "bsc", "avalanche",
})
# Columns a PATCH may touch.
_CASE_PATCHABLE = (
    "title", "description", "seed_address", "seed_chain", "status", "priority", "notes"
)


def _insert_case_audit_event(cursor, case_id: int, event_type: str, details: dict):
    cursor.execute(
        """
        INSERT INTO case_audit_events (case_id, event_type, details)
        VALUES (%s, %s, %s)
        """,
        (case_id, event_type, json.dumps(details)),
    )


def _insert_case_artifact(cursor, case_id: int, artifact_type: str, ref_id, payload):
    cursor.execute(
        """
        WITH writable_case AS MATERIALIZED (
            SELECT id
            FROM cases
            WHERE id = %s AND archived_at IS NULL
            FOR UPDATE
        )
        INSERT INTO case_artifacts (case_id, artifact_type, ref_id, payload)
        SELECT id, %s, %s, %s
        FROM writable_case
        RETURNING id
        """,
        (case_id, artifact_type, ref_id, json.dumps(payload)),
    )
    row = cursor.fetchone()
    return row[0] if row else None


def _normalize_case_chain(value):
    """Normalize an optional case chain and reject unsupported identities."""
    if value is None:
        return None, None
    if not isinstance(value, str):
        return None, "chain must be a string"
    chain = value.strip().lower() or None
    if chain is not None and chain not in CASE_CHAINS:
        return None, f"chain must be one of: {', '.join(sorted(CASE_CHAINS))}"
    return chain, None


@app.get("/api/cases")
def api_cases_list():
    """List cases newest first. Archived cases are excluded unless
    ?archived=true is supplied; optional ?status= filters by workflow state."""
    if not L2_AVAILABLE:
        return jsonify({"error": "Case storage is unavailable"}), 503

    status = (request.args.get("status") or "").strip()
    archived = (request.args.get("archived") or "").strip().lower()
    if archived not in ("", "true", "false"):
        return jsonify({"error": "archived must be true or false"}), 400
    try:
        where = []
        params = []
        if status:
            if status not in CASE_STATUSES:
                return jsonify({
                    "error": f"status must be one of: {', '.join(CASE_STATUSES)}"
                }), 400
            where.append("status = %s")
            params.append(status)
        if archived == "true":
            where.append("archived_at IS NOT NULL")
        else:
            where.append("archived_at IS NULL")
        rows = l2_db.fetch_all(
            "SELECT * FROM cases WHERE " + " AND ".join(where)
            + " ORDER BY created_at DESC, id DESC",
            tuple(params),
        )
    except Exception as e:
        app.logger.error(f"[api_cases_list] {e}")
        return jsonify({"error": f"Database error: {e}"}), 500

    cases = [dict(r) for r in rows]
    return jsonify({"count": len(cases), "cases": cases})


@app.post("/api/cases")
def api_cases_create():
    """Create a case. Required: title. Optional: description, seed_address,
    seed_chain, priority, notes. status always starts 'open'."""
    if not L2_AVAILABLE:
        return jsonify({"error": "Layer 2 not available"}), 503

    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "request body must be a JSON object"}), 400

    # ── Validation ──────────────────────────────────────────────────
    title = data.get("title", "")
    if not isinstance(title, str):
        return jsonify({"error": "title must be a string"}), 400
    title = title.strip()
    if not title:
        return jsonify({"error": "title is required"}), 400

    priority = data.get("priority", "REVIEW")
    if not isinstance(priority, str):
        return jsonify({"error": "priority must be a string"}), 400
    priority = priority.strip()
    if priority not in CASE_PRIORITIES:
        return jsonify({
            "error": f"priority must be one of: {', '.join(CASE_PRIORITIES)}"
        }), 400

    description = data.get("description")
    if description is not None:
        if not isinstance(description, str):
            return jsonify({"error": "description must be a string"}), 400
        description = description.strip() or None

    seed_address = data.get("seed_address")
    if seed_address is not None:
        if not isinstance(seed_address, str):
            return jsonify({"error": "seed_address must be a string"}), 400
        seed_address = seed_address.strip().lower() or None
    if seed_address and not is_valid_eth_address(seed_address):
        return jsonify({"error": "seed_address must be a valid 0x address"}), 400

    seed_chain = data.get("seed_chain")
    seed_chain, chain_error = _normalize_case_chain(seed_chain)
    if chain_error:
        return jsonify({"error": f"seed_chain {chain_error}"}), 400

    notes = data.get("notes")
    if notes is not None:
        if not isinstance(notes, str):
            return jsonify({"error": "notes must be a string"}), 400
        notes = notes.strip() or None

    # ── DB write ────────────────────────────────────────────────────
    # INSERT ... RETURNING needs an explicit commit: l2_db.fetch_one() does not
    # commit, so the row would not persist. Follow the established precedent in
    # entity_manager.create_entity (get_connection + cursor + commit).
    try:
        with l2_db.get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO cases
                        (title, description, seed_address, seed_chain, priority, notes)
                    VALUES
                        (%(title)s, %(description)s, %(seed_address)s, %(seed_chain)s,
                         %(priority)s, %(notes)s)
                    RETURNING id
                    """,
                    {
                        "title": title, "description": description,
                        "seed_address": seed_address, "seed_chain": seed_chain,
                        "priority": priority,
                        "notes": notes,
                    },
                )
                new_id = cur.fetchone()[0]
                _insert_case_audit_event(
                    cur,
                    new_id,
                    "case_created",
                    {
                        "title": title,
                        "description": description,
                        "seed_address": seed_address,
                        "seed_chain": seed_chain,
                        "priority": priority,
                        "notes": notes,
                        "status": "open",
                    },
                )
            conn.commit()
        row = l2_db.fetch_one("SELECT * FROM cases WHERE id = %s", (new_id,))
    except Exception as e:
        app.logger.error(f"[api_cases_create] {e}")
        return jsonify({"error": f"Database error: {e}"}), 500

    return jsonify(dict(row)), 201


@app.post("/api/cases/<int:case_id>/archive")
def api_cases_archive(case_id: int):
    """Hide a case from the active list without deleting its history."""
    if not L2_AVAILABLE:
        return jsonify({"error": "Layer 2 not available"}), 503
    try:
        with l2_db.get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT archived_at FROM cases WHERE id = %s FOR UPDATE", (case_id,))
                row = cur.fetchone()
                if row is None:
                    conn.rollback()
                    return jsonify({"error": f"case {case_id} not found"}), 404
                archived_at = row[0]
                if archived_at is None:
                    cur.execute(
                        "UPDATE cases SET archived_at = NOW(), updated_at = NOW() WHERE id = %s",
                        (case_id,),
                    )
                    _insert_case_audit_event(
                        cur, case_id, "case_archived", {"archived": True}
                    )
            conn.commit()
        row = l2_db.fetch_one("SELECT * FROM cases WHERE id = %s", (case_id,))
    except Exception as e:
        app.logger.error(f"[api_cases_archive] case {case_id}: {e}")
        return jsonify({"error": "Could not archive case"}), 500
    return jsonify(dict(row))


@app.post("/api/cases/<int:case_id>/restore")
def api_cases_restore(case_id: int):
    """Restore an archived case without changing its attached evidence."""
    if not L2_AVAILABLE:
        return jsonify({"error": "Layer 2 not available"}), 503
    try:
        with l2_db.get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT archived_at FROM cases WHERE id = %s FOR UPDATE", (case_id,))
                row = cur.fetchone()
                if row is None:
                    conn.rollback()
                    return jsonify({"error": f"case {case_id} not found"}), 404
                archived_at = row[0]
                if archived_at is not None:
                    cur.execute(
                        "UPDATE cases SET archived_at = NULL, updated_at = NOW() WHERE id = %s",
                        (case_id,),
                    )
                    _insert_case_audit_event(
                        cur, case_id, "case_restored", {"archived": False}
                    )
            conn.commit()
        row = l2_db.fetch_one("SELECT * FROM cases WHERE id = %s", (case_id,))
    except Exception as e:
        app.logger.error(f"[api_cases_restore] case {case_id}: {e}")
        return jsonify({"error": "Could not restore case"}), 500
    return jsonify(dict(row))


@app.get("/api/cases/<int:case_id>")
def api_cases_get(case_id: int):
    """Fetch a single case. 404 if not found."""
    if not L2_AVAILABLE:
        return jsonify({"error": "Layer 2 not available"}), 503

    try:
        row = l2_db.fetch_one("SELECT * FROM cases WHERE id = %s", (case_id,))
    except Exception as e:
        app.logger.error(f"[api_cases_get] case {case_id}: {e}")
        return jsonify({"error": f"Database error: {e}"}), 500

    if row is None:
        return jsonify({"error": f"case {case_id} not found"}), 404
    return jsonify(dict(row))


# Artifact types the CHECK constraint allows (db/cases_schema.sql:39). Each
# type has its own validation shape in _validate_artifact_payload — see
# api_cases_artifacts_create.
CASE_ARTIFACT_TYPES = (
    "trace_snapshot", "signal", "address_label", "note", "web_evidence",
    "monitor_alert", "triage_result", "investigation_result",
)


def _case_exists(case_id: int) -> bool:
    return l2_db.fetch_one("SELECT 1 FROM cases WHERE id = %s", (case_id,)) is not None


def _case_write_error(case_id: int):
    """Return an API error response when a case is missing or archived."""
    row = l2_db.fetch_one("SELECT archived_at FROM cases WHERE id = %s", (case_id,))
    if row is None:
        return jsonify({"error": f"case {case_id} not found"}), 404
    if row.get("archived_at") is not None:
        return jsonify({"error": "archived cases are read-only; restore the case first"}), 409
    return None


def _normalize_artifact_row(row: dict) -> dict:
    """payload is JSONB; psycopg2 usually hydrates it to a dict, but defend
    against it arriving as a string (mirrors the context_json handling above)."""
    out = dict(row)
    if isinstance(out.get("payload"), str):
        try:
            out["payload"] = json.loads(out["payload"])
        except Exception:
            pass
    return out


def _clean_ref_id(raw_ref_id):
    if raw_ref_id is None:
        return None
    cleaned = str(raw_ref_id).strip()
    return cleaned or None


def _validate_artifact_payload(artifact_type: str, payload, raw_ref_id):
    """Per-type validation for POST /api/cases/<id>/artifacts. Returns
    (cleaned_ref_id, error_message_or_None) — on error the route responds
    400 with that message; the caller never inserts on error.

    Each type stores something meaningful into (ref_id, payload):
      - note:           free-text; payload.text required (non-empty).
                         ref_id not required (stays whatever was sent, cleaned)
                         — a plain case-level note has none; a NEW: NodeTx
                         Annotations note has ref_id = the annotated address
                         or tx_hash. payload.tags, if present, must be a list
                         of strings (a non-string entry -> 400). payload.
                         target_type, if present, must be "node" or
                         "transaction".
      - address_label:  ref_id = the labelled address, validated as a 0x
                         address and stored lowercase; payload.label required
                         (non-empty) — a self-contained snapshot
                         (label/category/confidence), independent of whatever
                         the live addresses/address_labels rows say later.
      - signal:         ref_id = the signal reference (e.g. tx_hash or numeric
                         id), required; payload must be a non-empty object —
                         a full snapshot so the case stays self-contained even
                         if the live signal changes.
      - trace_snapshot: unchanged — payload.address required.
      - monitor_alert / triage_result / investigation_result: source
        reference required, with a valid payload.address and explicit chain.
    """
    ref_id = _clean_ref_id(raw_ref_id)

    if not isinstance(payload, dict):
        return ref_id, "payload is required and must be an object"

    if artifact_type == "note":
        if not str(payload.get("text") or "").strip():
            return ref_id, "payload.text is required for a note artifact"
        # NEW: NodeTxAnnotations — optional tags + target_type for a
        # per-node/tx note (a plain case-level note simply omits both).
        tags = payload.get("tags")
        if tags is not None:
            if not isinstance(tags, list) or not all(isinstance(t, str) for t in tags):
                return ref_id, "payload.tags must be a list of strings"
        target_type = payload.get("target_type")
        if target_type is not None and target_type not in ("node", "transaction"):
            return ref_id, "payload.target_type must be 'node' or 'transaction'"
        return ref_id, None

    if artifact_type == "address_label":
        addr = (ref_id or "").lower()
        if not is_valid_eth_address(addr):
            return ref_id, "ref_id must be a valid 0x address for an address_label artifact"
        if not str(payload.get("label") or "").strip():
            return ref_id, "payload.label is required for an address_label artifact"
        confidence = payload.get("confidence")
        if confidence is not None:
            try:
                confidence = float(confidence)
            except (TypeError, ValueError):
                return ref_id, "payload.confidence must be a number between 0.0 and 1.0"
            if not (0.0 <= confidence <= 1.0):
                return ref_id, "payload.confidence must be between 0.0 and 1.0"
        return addr, None

    if artifact_type == "signal":
        if not ref_id:
            return ref_id, "ref_id is required for a signal artifact (e.g. tx_hash or signal id)"
        if not payload:
            return ref_id, "payload must be a non-empty snapshot of the signal"
        return ref_id, None

    if artifact_type in ("monitor_alert", "triage_result", "investigation_result"):
        if not ref_id:
            return ref_id, f"ref_id is required for a {artifact_type} artifact"
        if not is_valid_eth_address(str(payload.get("address") or "").lower()):
            return ref_id, f"payload.address must be a valid 0x address for a {artifact_type} artifact"
        chain, chain_error = _normalize_case_chain(payload.get("chain"))
        if chain_error:
            allowed = ", ".join(sorted(CASE_CHAINS))
            return ref_id, f"payload.chain must be one of: {allowed}"
        if not chain:
            return ref_id, f"payload.chain is required for a {artifact_type} artifact"
        payload["chain"] = chain
        payload["address"] = str(payload["address"]).lower()
        return ref_id, None

    if artifact_type == "web_evidence":
        if not is_valid_eth_address((ref_id or "").lower()):
            return ref_id, "ref_id must be a valid wallet address for web evidence"
        if not str(payload.get("title") or "").strip():
            return ref_id, "payload.title is required for web evidence"
        if not str(payload.get("source_url") or "").strip():
            return ref_id, "payload.source_url is required for web evidence"
        source_url = urlparse(str(payload["source_url"]))
        if source_url.scheme not in {"http", "https"} or not source_url.netloc:
            return ref_id, "payload.source_url must be an http or https URL"
        if not isinstance(payload.get("snippet"), str) or len(payload["snippet"]) > 4000:
            return ref_id, "payload.snippet must be a string of at most 4000 characters"
        if payload.get("claim_status") != "reported":
            return ref_id, "web evidence claim_status must remain 'reported'"
        if not str(payload.get("evidence_id") or "").strip():
            return ref_id, "payload.evidence_id is required for web evidence"
        try:
            uuid.UUID(str(payload["evidence_id"]))
        except (ValueError, TypeError, AttributeError):
            return ref_id, "payload.evidence_id must be a UUID"
        chain, chain_error = _normalize_case_chain(payload.get("chain"))
        if chain_error:
            allowed = ", ".join(sorted(CASE_CHAINS))
            return ref_id, f"payload.chain must be one of: {allowed}"
        if not chain:
            return ref_id, "payload.chain is required for web evidence"
        payload["chain"] = chain
        return str(ref_id).lower(), None

    # trace_snapshot — unchanged behavior
    if not str(payload.get("address") or "").strip():
        return ref_id, "payload.address is required"
    return ref_id, None


@app.post("/api/cases/<int:case_id>/artifacts")
def api_cases_artifacts_create(case_id: int):
    """Attach an artifact to a case — trace_snapshot, signal, address_label,
    note, web_evidence, monitor_alert, triage_result, or
    investigation_result, each with its own validation."""
    if not L2_AVAILABLE:
        return jsonify({"error": "Layer 2 not available"}), 503

    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "request body must be a JSON object"}), 400

    # ── Validation ──────────────────────────────────────────────────
    try:
        write_error = _case_write_error(case_id)
        if write_error:
            return write_error
    except Exception as e:
        app.logger.error(f"[api_cases_artifacts_create] case {case_id}: {e}")
        return jsonify({"error": f"Database error: {e}"}), 500

    artifact_type = data.get("artifact_type", "")
    if not isinstance(artifact_type, str):
        return jsonify({"error": "artifact_type must be a string"}), 400
    artifact_type = artifact_type.strip()
    if artifact_type not in CASE_ARTIFACT_TYPES:
        return jsonify({
            "error": f"artifact_type must be one of: {', '.join(CASE_ARTIFACT_TYPES)}"
        }), 400

    payload = data.get("payload")
    ref_id, err = _validate_artifact_payload(artifact_type, payload, data.get("ref_id"))
    if err:
        return jsonify({"error": err}), 400

    # ── DB write ────────────────────────────────────────────────────
    if artifact_type == "web_evidence":
        try:
            from core.evidence import EvidenceStore
            if not EvidenceStore(l2_db).is_available():
                return jsonify({"error": "Evidence storage is unavailable"}), 503
            evidence_id = str(payload["evidence_id"])
            normalized_chain = str(payload["chain"]).strip().lower()
            with l2_db.get_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        SELECT id, source_url, payload
                        FROM evidence_records
                        WHERE id = %s
                          AND evidence_type = 'web_mention'
                          AND status = 'reported'
                          AND chain = %s
                          AND address = %s
                          AND superseded_at IS NULL
                        """,
                        (evidence_id, normalized_chain, ref_id),
                    )
                    evidence_row = cur.fetchone()
                    if evidence_row is None:
                        conn.rollback()
                        return jsonify({"error": "Saved web evidence not found for this wallet"}), 404
                    saved_payload = evidence_row[2]
                    if isinstance(saved_payload, str):
                        saved_payload = json.loads(saved_payload)
                    if not isinstance(saved_payload, dict):
                        conn.rollback()
                        return jsonify({"error": "Saved web evidence payload is invalid"}), 409
                    canonical_payload = {
                        "evidence_id": evidence_id,
                        "chain": normalized_chain,
                        "title": str(saved_payload.get("title") or ""),
                        "source_url": str(evidence_row[1] or ""),
                        "source_domain": str(saved_payload.get("source_domain") or ""),
                        "source_type": saved_payload.get("source_type") or {
                            "code": "unclassified",
                            "label": "Unclassified",
                            "reason": "Publisher type is not available in the saved evidence.",
                        },
                        "relevance": saved_payload.get("relevance") or {
                            "code": "contextual",
                            "label": "Contextual / unverified",
                            "reason": (
                                "The saved mention predates relevance classification; "
                                "its source text has not been independently checked."
                            ),
                        },
                        "published_at": saved_payload.get("published_at"),
                        "snippet": str(saved_payload.get("snippet") or ""),
                        "claim_status": "reported",
                    }
                    if (
                        not canonical_payload["title"]
                        or not canonical_payload["source_url"]
                        or len(canonical_payload["snippet"]) > 4000
                    ):
                        conn.rollback()
                        return jsonify({"error": "Saved web evidence cannot be attached"}), 409
                    new_id = _insert_case_artifact(
                        cur, case_id, artifact_type, ref_id, canonical_payload
                    )
                    if new_id is None:
                        conn.rollback()
                        return jsonify({
                            "error": "case is archived; restore it before adding artifacts"
                        }), 409
                    cur.execute(
                        """
                        INSERT INTO evidence_links
                            (evidence_id, result_type, result_id, role)
                        VALUES (%s, 'case', %s, 'case_attachment')
                        ON CONFLICT (evidence_id, result_type, result_id, role)
                        DO NOTHING
                        """,
                        (evidence_id, str(case_id)),
                    )
                conn.commit()
            row = l2_db.fetch_one("SELECT * FROM case_artifacts WHERE id = %s", (new_id,))
            return jsonify(_normalize_artifact_row(row)), 201
        except Exception as e:
            app.logger.error(f"[api_cases_artifacts_create] web evidence case {case_id}: {e}")
            return jsonify({"error": "Unable to attach saved web evidence to case"}), 500
    # INSERT ... RETURNING needs an explicit commit (l2_db.fetch_one does not
    # commit). Same pattern as POST /api/cases (entity_manager.create_entity).
    try:
        with l2_db.get_connection() as conn:
            with conn.cursor() as cur:
                new_id = _insert_case_artifact(
                    cur, case_id, artifact_type, ref_id, payload
                )
                if new_id is None:
                    conn.rollback()
                    return jsonify({
                        "error": "case is archived; restore it before adding artifacts"
                    }), 409
            conn.commit()
        row = l2_db.fetch_one("SELECT * FROM case_artifacts WHERE id = %s", (new_id,))
    except Exception as e:
        app.logger.error(f"[api_cases_artifacts_create] case {case_id}: {e}")
        return jsonify({"error": f"Database error: {e}"}), 500

    return jsonify(_normalize_artifact_row(row)), 201


@app.put("/api/cases/<int:case_id>/artifacts/<int:artifact_id>")
def api_cases_artifact_update(case_id: int, artifact_id: int):
    """Update a trace_snapshot artifact's payload in place — used to fold a
    layout-only change (node positions) into the SAME snapshot instead of
    appending a duplicate. Only trace_snapshot payloads are updatable; a
    substantive change (new edge/node, re-trace, label, image) still POSTs a
    new snapshot via the create endpoint above."""
    if not L2_AVAILABLE:
        return jsonify({"error": "Layer 2 not available"}), 503

    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "request body must be a JSON object"}), 400
    payload = data.get("payload")
    if not isinstance(payload, dict):
        return jsonify({"error": "payload must be an object"}), 400

    try:
        row = l2_db.fetch_one(
            """
            SELECT a.artifact_type, c.archived_at
            FROM case_artifacts a
            JOIN cases c ON c.id = a.case_id
            WHERE a.id = %s AND a.case_id = %s
            """,
            (artifact_id, case_id),
        )
        if not row:
            return jsonify({"error": "artifact not found"}), 404
        if row.get("archived_at") is not None:
            return jsonify({"error": "archived cases are read-only; restore the case first"}), 409
        if row["artifact_type"] != "trace_snapshot":
            return jsonify({"error": "only trace_snapshot artifacts can be updated"}), 400
        with l2_db.get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    WITH writable_case AS MATERIALIZED (
                        SELECT id
                        FROM cases
                        WHERE id = %s AND archived_at IS NULL
                        FOR UPDATE
                    )
                    UPDATE case_artifacts
                    SET payload = %s
                    WHERE id = %s
                      AND case_id = (SELECT id FROM writable_case)
                    RETURNING id
                    """,
                    (case_id, json.dumps(payload), artifact_id),
                )
                if cur.fetchone() is None:
                    conn.rollback()
                    return jsonify({
                        "error": "archived cases are read-only; restore the case first"
                    }), 409
            conn.commit()
        updated = l2_db.fetch_one("SELECT * FROM case_artifacts WHERE id = %s", (artifact_id,))
    except Exception as e:
        app.logger.error(f"[api_cases_artifact_update] case {case_id} art {artifact_id}: {e}")
        return jsonify({"error": f"Database error: {e}"}), 500

    return jsonify(_normalize_artifact_row(updated))


@app.get("/api/cases/<int:case_id>/artifacts")
def api_cases_artifacts_list(case_id: int):
    """List a case's artifacts, newest first. Optional ?artifact_type= and
    ?ref_id= filters (composable). 404 if the case does not exist.

    NEW: NodeTxAnnotations — ?ref_id= lets the node/tx annotation panels ask
    "what's already recorded for this exact address/tx_hash in this case?"
    without pulling every artifact and filtering client-side."""
    if not L2_AVAILABLE:
        return jsonify({"error": "Layer 2 not available"}), 503

    artifact_type = (request.args.get("artifact_type") or "").strip()
    if artifact_type and artifact_type not in CASE_ARTIFACT_TYPES:
        return jsonify({
            "error": f"artifact_type must be one of: {', '.join(CASE_ARTIFACT_TYPES)}"
        }), 400
    ref_id = (request.args.get("ref_id") or "").strip()

    try:
        if not _case_exists(case_id):
            return jsonify({"error": f"case {case_id} not found"}), 404

        where = ["case_id = %s"]
        params = [case_id]
        if artifact_type:
            where.append("artifact_type = %s")
            params.append(artifact_type)
        if ref_id:
            where.append("ref_id = %s")
            params.append(ref_id)

        rows = l2_db.fetch_all(
            f"SELECT * FROM case_artifacts WHERE {' AND '.join(where)}"
            " ORDER BY created_at DESC, id DESC",
            tuple(params),
        )
    except Exception as e:
        app.logger.error(f"[api_cases_artifacts_list] case {case_id}: {e}")
        return jsonify({"error": f"Database error: {e}"}), 500

    artifacts = [_normalize_artifact_row(r) for r in rows]
    return jsonify({"count": len(artifacts), "artifacts": artifacts})


# NEW: ConnectedCases — a dedicated route (not folded into
# /api/node/intelligence) so the node panel's "Connected investigations"
# section works in BOTH contexts it renders in: the trace-graph drawer
# (fed by /api/node/intelligence) AND the Investigate inline panel (fed by
# the Phase-6 summary JSON, which has no DB access at all). The panel just
# fetches this route whenever it has an address, independent of which
# source supplied the rest of the intel.
@app.get("/api/address/<address>/cases")
def api_address_cases(address):
    """Cases where this address already appears in case_artifacts —
    'this address also appears in case #12'.

    Counts two sources (a case matching via either or both is returned
    once, distinct — see the GROUP BY):
      - case_artifacts.ref_id — address_label / note annotations
        (Phases 10/12) whose ref_id IS the address.
      - trace_snapshot artifacts' payload->>'address' — the seed address
        of a saved trace snapshot.

    Parameterized SQL only: the WHERE clause is a fixed string: two
    fragments, two %s value placeholders — no per-request string building,
    mirroring api_cases_artifacts_list's ?ref_id= filter.

    A malformed address naturally matches zero rows. Storage failures are
    returned explicitly so they cannot masquerade as an address with no cases.
    """
    addr = (address or "").strip().lower()
    if not addr:
        return jsonify({"cases": []})
    if not L2_AVAILABLE:
        return jsonify({"error": "Case storage is unavailable"}), 503

    try:
        rows = l2_db.fetch_all(
            """
            SELECT c.id AS case_id, c.title, c.status,
                   ARRAY_AGG(DISTINCT ca.artifact_type) AS artifact_types
            FROM   case_artifacts ca
            JOIN   cases c ON c.id = ca.case_id
            WHERE  LOWER(ca.ref_id) = %s
                OR (ca.artifact_type = 'trace_snapshot' AND LOWER(ca.payload->>'address') = %s)
            GROUP  BY c.id, c.title, c.status
            ORDER  BY c.id DESC
            """,
            (addr, addr),
        )
    except Exception as e:
        app.logger.warning(f"[address/cases] lookup failed for {addr}: {e}")
        return jsonify({"error": "Could not load connected cases"}), 503

    cases = [
        {
            "case_id":        r["case_id"],
            "title":          r["title"],
            "status":         r["status"],
            "artifact_types": sorted(r["artifact_types"] or []),
        }
        for r in (rows or [])
    ]
    return jsonify({"cases": cases})


# NEW: CaseTimeline — one short summary per artifact type, derived from its
# payload (mirrors _validate_artifact_payload's per-type shapes from Phase
# 10/12: note.text, address_label.label, signal payload/ref_id, trace_snapshot
# payload.address).
def _artifact_event_summary(artifact_type: str, ref_id, payload: dict) -> str:
    payload = payload or {}
    if artifact_type == "note":
        text = str(payload.get("text") or "").strip()
        if not text:
            return "Note added"
        return f"Note: {text[:80]}{'…' if len(text) > 80 else ''}"
    if artifact_type == "address_label":
        label = str(payload.get("label") or "").strip()
        return f"Label added: {label}" if label else "Label added"
    if artifact_type == "signal":
        pattern = str(payload.get("pattern_type") or "").strip()
        if pattern:
            return f"Signal attached: {pattern}"
        return f"Signal attached: {ref_id}" if ref_id else "Signal attached"
    if artifact_type == "trace_snapshot":
        addr = str(payload.get("address") or "").strip()
        direction = str(payload.get("direction") or "").strip()
        if not addr:
            return "Trace snapshot saved"
        abbrev = f"{addr[:6]}…{addr[-4:]}" if len(addr) > 12 else addr
        return f"Trace snapshot saved: {abbrev}" + (f" ({direction})" if direction else "")
    if artifact_type in ("monitor_alert", "triage_result", "investigation_result"):
        addr = str(payload.get("address") or "").strip()
        chain = str(payload.get("chain") or "").strip()
        identity = f"{chain}: {addr[:6]}…{addr[-4:]}" if addr and chain else addr
        label = artifact_type.replace("_", " ").title()
        return f"{label}: {identity}" if identity else f"{label} attached"
    return f"{(artifact_type or 'artifact').replace('_', ' ').title()} added"


@app.get("/api/cases/<int:case_id>/timeline")
def api_cases_timeline(case_id: int):
    """Chronological (oldest -> newest) record of what happened in this
    case — 'what happened, when', distinct from the trace graph's
    transaction scrubber.

    New case metadata and archive lifecycle events come from the append-only
    case_audit_events table. Artifact additions remain sourced from the
    artifact rows themselves, including for cases created before the audit
    table existed.

    Parameterized SQL only. A missing case returns 404; unavailable case
    storage returns an explicit service error rather than an empty timeline.
    """
    if not L2_AVAILABLE:
        return jsonify({"error": "Case storage is unavailable"}), 503

    try:
        case_row = l2_db.fetch_one(
            "SELECT title, seed_address, created_at, updated_at FROM cases WHERE id = %s",
            (case_id,),
        )
        if case_row is None:
            return jsonify({"error": f"case {case_id} not found"}), 404

        event_rows = l2_db.fetch_all(
            """
            SELECT 'artifact_added'::text AS event_type,
                   id::bigint AS source_id,
                   artifact_type, ref_id, payload AS details, created_at,
                   NULL::text AS actor
            FROM case_artifacts
            WHERE case_id = %s
            UNION ALL
            SELECT event_type, id AS source_id, NULL::text AS artifact_type,
                   NULL::text AS ref_id, details, created_at, actor
            FROM case_audit_events
            WHERE case_id = %s
            ORDER BY created_at ASC, source_id ASC
            """,
            (case_id, case_id),
        )
    except Exception as e:
        app.logger.warning(f"[cases/timeline] case {case_id}: {e}")
        return jsonify({"error": "Could not load case activity"}), 503

    created_at = case_row.get("created_at")
    events = []
    audit_rows = [
        r for r in (event_rows or [])
        if r.get("event_type") not in (None, "artifact_added")
    ]
    has_audit_events = bool(audit_rows)
    has_created_event = any(r.get("event_type") == "case_created" for r in audit_rows)
    if not has_created_event:
        events.append((created_at, {
            "type":         "case_opened",
            "summary":      f"Case opened: {case_row.get('title') or 'Untitled case'}",
            "title":        case_row.get("title"),
            "seed_address": case_row.get("seed_address"),
        }))

    field_labels = {
        "title": "title",
        "description": "description",
        "seed_address": "seed address",
        "seed_chain": "seed chain",
        "status": "status",
        "priority": "priority",
        "notes": "notes",
    }
    for r in (event_rows or []):
        event_type = r.get("event_type", "artifact_added")
        details = r.get("details", r.get("payload"))
        if isinstance(details, str):
            try:
                details = json.loads(details)
            except Exception:
                details = {}
        if not isinstance(details, dict):
            details = {}
        if event_type == "artifact_added":
            events.append((r.get("created_at"), {
                "type":          "artifact_added",
                "artifact_type": r.get("artifact_type"),
                "ref_id":        r.get("ref_id"),
                "summary":       _artifact_event_summary(
                    r.get("artifact_type"), r.get("ref_id"), details
                ),
            }))
            continue

        if event_type == "case_created":
            summary = f"Case created: {details.get('title') or 'Untitled case'}"
        elif event_type == "case_metadata_updated":
            changed_fields = details.get("changes") or {}
            labels = [
                field_labels.get(field, field.replace("_", " "))
                for field in changed_fields
            ]
            summary = "Case details updated"
            if labels:
                summary += ": " + ", ".join(labels)
        elif event_type == "case_archived":
            summary = "Case archived"
        elif event_type == "case_restored":
            summary = "Case restored"
        else:
            summary = "Case updated"
        events.append((r.get("created_at"), {
            "type": event_type,
            "summary": summary,
            "actor": r.get("actor"),
            "details": details,
        }))

    updated_at = case_row.get("updated_at")
    if (
        not has_audit_events
        and updated_at
        and created_at
        and updated_at > created_at
    ):
        events.append((updated_at, {
            "type": "case_updated",
            "summary": "Case details last updated",
        }))

    # Oldest -> newest ("steps taken"); a missing timestamp sorts first
    # (defensive — every source column is NOT NULL in practice).
    events.sort(key=lambda pair: pair[0] or datetime.min.replace(tzinfo=timezone.utc))

    out_events = []
    for ts, ev in events:
        ev["timestamp"] = ts.isoformat() if ts else None
        out_events.append(ev)

    return jsonify({"case_id": case_id, "events": out_events})


@app.patch("/api/cases/<int:case_id>")
def api_cases_update(case_id: int):
    """Update case metadata, including chain-aware seed wallet identity.
    Always bumps updated_at on success. Archived cases are read-only."""
    if not L2_AVAILABLE:
        return jsonify({"error": "Layer 2 not available"}), 503

    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "request body must be a JSON object"}), 400

    # ── Validation ──────────────────────────────────────────────────
    updates = {}

    if "title" in data:
        title = data.get("title")
        if not isinstance(title, str):
            return jsonify({"error": "title must be a string"}), 400
        title = title.strip()
        if not title:
            return jsonify({"error": "title must not be blank"}), 400
        updates["title"] = title

    if "status" in data:
        status = data.get("status")
        if not isinstance(status, str):
            return jsonify({"error": "status must be a string"}), 400
        status = status.strip()
        if status not in CASE_STATUSES:
            return jsonify({
                "error": f"status must be one of: {', '.join(CASE_STATUSES)}"
            }), 400
        updates["status"] = status

    if "priority" in data:
        priority = data.get("priority")
        if not isinstance(priority, str):
            return jsonify({"error": "priority must be a string"}), 400
        priority = priority.strip()
        if priority not in CASE_PRIORITIES:
            return jsonify({
                "error": f"priority must be one of: {', '.join(CASE_PRIORITIES)}"
            }), 400
        updates["priority"] = priority

    for col in ("description", "seed_address", "notes"):
        if col in data:
            val = data.get(col)
            if val is not None:
                if not isinstance(val, str):
                    return jsonify({"error": f"{col} must be a string"}), 400
                val = val.strip() or None
                if col == "seed_address" and val:
                    val = val.lower()
            updates[col] = val

    if "seed_address" in updates and updates["seed_address"]:
        if not is_valid_eth_address(updates["seed_address"]):
            return jsonify({"error": "seed_address must be a valid 0x address"}), 400

    if "seed_chain" in data:
        seed_chain, chain_error = _normalize_case_chain(data.get("seed_chain"))
        if chain_error:
            return jsonify({"error": f"seed_chain {chain_error}"}), 400
        updates["seed_chain"] = seed_chain

    if not updates:
        return jsonify({
            "error": "no updatable fields supplied; allowed: "
                     + ", ".join(_CASE_PATCHABLE)
        }), 400

    # Lock the row so the archived check, update, and audit event are atomic.
    set_clause = ", ".join(f"{col} = %({col})s" for col in updates)
    case_columns = (
        "title", "description", "seed_address", "seed_chain",
        "status", "priority", "notes", "archived_at",
    )
    try:
        with l2_db.get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT title, description, seed_address, seed_chain, status, "
                    "priority, notes, archived_at FROM cases WHERE id = %s FOR UPDATE",
                    (case_id,),
                )
                current_row = cur.fetchone()
                if current_row is None:
                    conn.rollback()
                    return jsonify({"error": f"case {case_id} not found"}), 404
                current = dict(zip(case_columns, current_row))
                if current["archived_at"] is not None:
                    conn.rollback()
                    return jsonify({
                        "error": "archived cases are read-only; restore the case first"
                    }), 409

                changes = {
                    key: {"before": current[key], "after": value}
                    for key, value in updates.items()
                    if current[key] != value
                }
                if changes:
                    cur.execute(
                        f"UPDATE cases SET {set_clause}, updated_at = NOW() WHERE id = %(case_id)s",
                        {**updates, "case_id": case_id},
                    )
                    _insert_case_audit_event(
                        cur,
                        case_id,
                        "case_metadata_updated",
                        {"changes": changes},
                    )
            conn.commit()
        if current_row is None:
            return jsonify({"error": f"case {case_id} not found"}), 404
        row = l2_db.fetch_one("SELECT * FROM cases WHERE id = %s", (case_id,))
    except Exception as e:
        app.logger.error(f"[api_cases_update] case {case_id}: {e}")
        return jsonify({"error": "Could not update case"}), 500

    return jsonify(dict(row))


# ── System control — NEW: ControlTab ───────────────────────────────
# The Control tab replaces day-to-day terminal commands: start/stop the
# chain monitor (tmux), run the pipeline, enrichment, and manual triage
# (spawn_job subprocesses), and stream their output over SSE.

def _monitor_process_info():
    """(pid, started_at_iso, uptime_seconds) of any running chain_monitor.py
    process, however it was started. (None, None, None) when absent.
    Process truth, not tmux truth: the 'monitor' session can exist as an
    idle analyst shell long after the monitor itself has died."""
    try:
        import psutil
        for proc in psutil.process_iter(["pid", "cmdline", "create_time"]):
            cmdline = proc.info.get("cmdline") or []
            if any("chain_monitor.py" in str(c) for c in cmdline):
                created = datetime.fromtimestamp(
                    proc.info["create_time"], tz=timezone.utc
                )
                uptime = int((datetime.now(timezone.utc) - created).total_seconds())
                return proc.info["pid"], created.isoformat(), uptime
    except Exception:
        pass
    return None, None, None


def _monitor_is_running() -> bool:
    pid, _, _ = _monitor_process_info()
    return pid is not None


def _monitor_window_exists() -> bool:
    """True when the dashboard-managed window monitor:chainmon exists."""
    try:
        result = subprocess.run(
            ['tmux', 'list-windows', '-t', MONITOR_TMUX_SESSION,
             '-F', '#{window_name}'],
            capture_output=True, text=True
        )
        return result.returncode == 0 and MONITOR_TMUX_WINDOW in result.stdout.split()
    except Exception:
        return False


def _ensure_monitor_pipe():
    """Attach tmux pipe-pane on the managed window so monitor output lands
    in MONITOR_LOG. -o makes this idempotent (no-op when a pipe is open).
    Does nothing when the monitor is not dashboard-managed."""
    if not _monitor_window_exists():
        return
    try:
        # NEW: SelfHealingPipe — skip quietly when a pipe is already
        # attached so the frequently polled status route does not spam
        # the Flask log with attach messages.
        check = subprocess.run(
            ['tmux', 'list-panes', '-t', MONITOR_TMUX_TARGET,
             '-F', '#{pane_pipe}'],
            capture_output=True, text=True
        )
        if check.returncode == 0 and '1' in check.stdout.split():
            return
        os.makedirs(os.path.dirname(MONITOR_LOG), exist_ok=True)
        result = subprocess.run(
            ['tmux', 'pipe-pane', '-o', '-t', MONITOR_TMUX_TARGET,
             f'cat >> {MONITOR_LOG}'],
            capture_output=True
        )
        # NEW: SelfHealingPipe — surface silent pipe-pane failures in the
        # Flask log instead of swallowing them.
        if result.returncode != 0:
            print(f"[app] pipe-pane failed: "
                  f"{result.stderr.decode(errors='replace').strip()}", flush=True)
        else:
            print("[app] pipe-pane attached successfully", flush=True)
    except Exception:
        pass


def _start_monitor(catchup_blocks=600):
    """Start chain_monitor.py in the dashboard-managed tmux window
    monitor:chainmon (creating the session if needed, joining the
    analyst's existing session otherwise). Returns (job_id, error)."""
    global _monitor_job_id, _monitor_start_time

    if _monitor_is_running():
        return None, "Monitor already running"

    if not shutil.which('tmux'):
        return None, "tmux not found — install with: sudo apt install tmux"

    monitor_cmd = [
        sys.executable, '-u',
        os.path.join(PROJECT_ROOT, 'chain_monitor.py'),
        '--catchup-blocks', str(catchup_blocks),
        '--auto-triage'
    ]

    session_exists = subprocess.run(
        ['tmux', 'has-session', '-t', MONITOR_TMUX_SESSION],
        capture_output=True
    ).returncode == 0

    if session_exists:
        # Remove a leftover dead managed window, then add ours without
        # stealing focus from an attached analyst (-d).
        if _monitor_window_exists():
            subprocess.run(['tmux', 'kill-window', '-t', MONITOR_TMUX_TARGET],
                           capture_output=True)
        cmd = ['tmux', 'new-window', '-d', '-t', f'{MONITOR_TMUX_SESSION}:',
               '-n', MONITOR_TMUX_WINDOW, '-c', PROJECT_ROOT] + monitor_cmd
    else:
        cmd = ['tmux', 'new-session', '-d', '-s', MONITOR_TMUX_SESSION,
               '-n', MONITOR_TMUX_WINDOW, '-c', PROJECT_ROOT] + monitor_cmd

    result = subprocess.run(cmd, capture_output=True)
    if result.returncode != 0:
        return None, f"tmux error: {result.stderr.decode(errors='replace').strip()}"

    _ensure_monitor_pipe()
    _monitor_job_id = 'tmux:monitor'
    _monitor_start_time = datetime.now(timezone.utc)
    return 'tmux:monitor', None


def _stop_monitor() -> bool:
    """Stop chain_monitor.py however it was started.
    Tries tmux kill-window first (clean for dashboard-managed processes),
    then falls back to direct SIGTERM on the PID so processes started
    outside the dashboard can also be stopped."""
    global _monitor_job_id, _monitor_start_time

    stopped = False

    if _monitor_window_exists():
        result = subprocess.run(
            ['tmux', 'kill-window', '-t', MONITOR_TMUX_TARGET],
            capture_output=True
        )
        if result.returncode == 0:
            stopped = True

    if not stopped:
        pid, _, _ = _monitor_process_info()
        if pid is not None:
            try:
                import signal as _signal
                os.kill(pid, _signal.SIGTERM)
                stopped = True
            except ProcessLookupError:
                stopped = True  # already gone
            except Exception:
                pass

    _monitor_job_id = None
    _monitor_start_time = None
    return stopped


def _monitor_sse_stream(last_n_lines=50):
    """SSE generator tailing MONITOR_LOG. Never ends while the monitor
    runs; emits a ':' heartbeat every 15 s of silence so proxies do not
    close the stream, and a done event when the tmux session dies."""
    try:
        with open(MONITOR_LOG, encoding="utf-8", errors="replace") as ctx:
            for line in ctx.readlines()[-last_n_lines:]:
                yield f"data: {json.dumps({'line': line.rstrip()})}\n\n"
    except FileNotFoundError:
        pass

    last_beat = time.time()
    last_check = time.time()
    f = None
    try:
        while True:
            if f is None:
                try:
                    f = open(MONITOR_LOG, encoding="utf-8", errors="replace")
                    f.seek(0, 2)  # follow new lines only
                except FileNotFoundError:
                    pass
            line = f.readline() if f else ""
            if line:
                yield f"data: {json.dumps({'line': line.rstrip()})}\n\n"
                last_beat = time.time()
                continue
            now = time.time()
            if now - last_check > 5:
                last_check = now
                if not _monitor_is_running():
                    yield f"data: {json.dumps({'done': True, 'status': 'stopped'})}\n\n"
                    return
            if now - last_beat > 15:
                yield ":\n\n"  # SSE comment heartbeat
                last_beat = now
            time.sleep(0.1)
    finally:
        if f:
            f.close()


def _job_state(job_id):
    """(running, started_at) for a spawn_job id, (False, None) if unknown."""
    if not job_id:
        return False, None
    with jobs_lock:
        job = jobs.get(job_id)
        if not job:
            return False, None
        return job["status"] == "running", job.get("started_at")


def _parse_pipeline_summary():
    """Extract the most recent 'Pipeline complete: {...}' dict from the
    pipeline job's output lines. Cached in _last_pipeline_summary so it
    survives until the next run."""
    global _last_pipeline_summary
    if not _pipeline_job_id:
        return _last_pipeline_summary
    with jobs_lock:
        job = jobs.get(_pipeline_job_id)
        lines = list(job["lines"]) if job else []
    for line in reversed(lines):
        m = _re.search(r"Pipeline complete: (\{.*\})", line)
        if m:
            try:
                import ast
                _last_pipeline_summary = ast.literal_eval(m.group(1))
            except Exception:
                pass
            break
    return _last_pipeline_summary


@app.get("/api/system/status")
def api_system_status():
    _ensure_monitor_pipe()  # NEW: SelfHealingPipe — re-attach dropped pipe
    pid, started_at, uptime = _monitor_process_info()
    monitor_running = pid is not None

    try:
        last_alert_count = len(read_alerts_csv())
    except Exception:
        last_alert_count = 0

    pipeline_running, pipeline_started = _job_state(_pipeline_job_id)
    enrich_running, _ = _job_state(_enrich_job_id)
    triage_running, _ = _job_state(_triage_job_id)

    queue_depth = 0
    pending_count = 0
    if L2_AVAILABLE:
        try:
            row = l2_db.fetch_one(
                "SELECT COUNT(*) AS c FROM enrichment_jobs WHERE status = 'queued'"
            )
            queue_depth = int(row['c']) if row else 0
        except Exception:
            pass
        try:
            row = l2_db.fetch_one(
                "SELECT COUNT(*) AS c FROM signal_events WHERE tweet_status = 'pending'"
            )
            pending_count = int(row['c']) if row else 0
        except Exception:
            pass

    return jsonify({
        "monitor": {
            "running": monitor_running,
            "pid": pid,
            "started_at": started_at,
            "uptime_seconds": uptime,
            "last_alert_count": last_alert_count,
            "job_id": "tmux:monitor" if monitor_running else None,
            # False when the monitor runs outside the dashboard-managed
            # tmux window — STOP is refused in that case.
            "managed": _monitor_window_exists(),
        },
        "pipeline": {
            "running": pipeline_running,
            "job_id": _pipeline_job_id,
            "last_run_at": pipeline_started,
            "last_run_summary": None if pipeline_running else _parse_pipeline_summary(),
        },
        "enrichment": {
            "running": enrich_running,
            "job_id": _enrich_job_id,
            "queue_depth": queue_depth,
        },
        "triage": {
            "running": triage_running,
            "job_id": _triage_job_id,
            "pending_count": pending_count,
        },
    })


@app.post("/api/system/monitor/start")
def api_system_monitor_start():
    data = request.get_json(silent=True) or {}
    try:
        catchup_blocks = int(data.get("catchup_blocks") or 600)
    except (TypeError, ValueError):
        catchup_blocks = 600

    job_id, err = _start_monitor(catchup_blocks)
    if err:
        status = 409 if "already running" in err.lower() else 500
        return jsonify({"error": err}), status
    return jsonify({"job_id": job_id, "status": "started"})


@app.post("/api/system/monitor/stop")
def api_system_monitor_stop():
    if not _monitor_is_running():
        return jsonify({"status": "not_running"})
    ok = _stop_monitor()
    return jsonify({"status": "stopped" if ok else "error"})


@app.get("/api/system/monitor/stream/<path:job_id>")
def api_system_monitor_stream(job_id: str):
    # job_id is the 'tmux:monitor' sentinel — the stream always tails the
    # monitor log regardless of its value.
    _ensure_monitor_pipe()
    return Response(
        stream_with_context(_monitor_sse_stream()),
        mimetype="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )


@app.post("/api/system/pipeline/run")
def api_system_pipeline_run():
    global _pipeline_job_id
    data = request.get_json(silent=True) or {}
    try:
        hours = int(data.get("hours") or 24)
    except (TypeError, ValueError):
        hours = 24
    try:
        min_usd = float(data.get("min_usd") or 500000)
    except (TypeError, ValueError):
        min_usd = 500000.0
    dry_run = bool(data.get("dry_run"))

    running, _ = _job_state(_pipeline_job_id)
    if running:
        return jsonify({"error": "Pipeline already running"}), 409

    cmd = [
        sys.executable, "-u",
        os.path.join(PROJECT_ROOT, "main.py"),
        "run",
        "--hours", str(hours),
        "--min-usd", str(min_usd),
    ]
    if dry_run:
        cmd.append("--dry-run")

    job_id = spawn_job(cmd, {
        "type": "pipeline",
        "started_at": datetime.now(timezone.utc).isoformat(),
        "hours": hours, "min_usd": min_usd, "dry_run": dry_run,
    })
    _pipeline_job_id = job_id
    return jsonify({"job_id": job_id, "status": "started"})


@app.get("/api/system/pipeline/stream/<job_id>")
def api_system_pipeline_stream(job_id: str):
    if job_id not in jobs:
        return jsonify({"error": "job not found"}), 404
    return Response(
        stream_with_context(sse_stream(job_id, strip=True)),
        mimetype="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )


@app.post("/api/system/enrich")
def api_system_enrich():
    global _enrich_job_id
    data = request.get_json(silent=True) or {}
    try:
        batch = int(data.get("batch") or 20)
    except (TypeError, ValueError):
        batch = 20

    running, _ = _job_state(_enrich_job_id)
    if running:
        return jsonify({"error": "Enrichment already running"}), 409

    cmd = [
        sys.executable, "-u",
        os.path.join(PROJECT_ROOT, "main.py"),
        "enrich",
        "--batch", str(batch),
    ]
    job_id = spawn_job(cmd, {
        "type": "enrich",
        "started_at": datetime.now(timezone.utc).isoformat(),
        "batch": batch,
    })
    _enrich_job_id = job_id
    return jsonify({"job_id": job_id, "status": "started"})


@app.get("/api/system/enrich/stream/<job_id>")
def api_system_enrich_stream(job_id: str):
    if job_id not in jobs:
        return jsonify({"error": "job not found"}), 404
    return Response(
        stream_with_context(sse_stream(job_id, strip=True)),
        mimetype="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )


@app.post("/api/system/triage")
def api_system_triage():
    global _triage_job_id
    data = request.get_json(silent=True) or {}
    skip_known = data.get("skip_known", True)
    try:
        min_eth = float(data.get("min_eth") or 1.0)
    except (TypeError, ValueError):
        min_eth = 1.0

    running, _ = _job_state(_triage_job_id)
    if running:
        return jsonify({"error": "Triage already running"}), 409

    cmd = [
        sys.executable, "-u",
        os.path.join(PROJECT_ROOT, "triage_alerts.py"),
        "--skip-known" if skip_known else "",
        "--min-eth", str(min_eth),
    ]
    cmd = [c for c in cmd if c]  # filter out empty strings

    job_id = spawn_job(cmd, {
        "type": "triage",
        "started_at": datetime.now(timezone.utc).isoformat(),
        "skip_known": bool(skip_known), "min_eth": min_eth,
    })
    _triage_job_id = job_id
    return jsonify({"job_id": job_id, "status": "started"})


@app.get("/api/system/triage/stream/<job_id>")
def api_system_triage_stream(job_id: str):
    if job_id not in jobs:
        return jsonify({"error": "job not found"}), 404
    return Response(
        stream_with_context(sse_stream(job_id, strip=True)),
        mimetype="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )


@app.post("/api/system/cancel/<job_id>")
def api_system_cancel(job_id: str):
    status = _cancel_job(job_id)
    return jsonify({"status": status})


# ── Serve built React app ────────────────────────────────────────────

@app.get("/")
@app.get("/<path:path>")
def serve_spa(path=""):
    dist = FRONTEND_DIST
    target = dist / path
    if path and target.exists() and target.is_file():
        return send_from_directory(str(dist), path)
    return send_from_directory(str(dist), "index.html")


if __name__ == "__main__":
    dashboard_host = os.getenv("DASHBOARD_HOST", "127.0.0.1").strip() or "127.0.0.1"
    print(f"[dashboard] Project dir : {PROJECT_DIR}")
    print(f"[dashboard] Alerts CSV  : {ALERTS_CSV} ({'found' if os.path.exists(ALERTS_CSV) else 'missing'})")
    print(f"[dashboard] Triage log  : {TRIAGE_LOG} ({'found' if os.path.exists(TRIAGE_LOG) else 'missing'})")
    print(f"[dashboard] Frontend    : {FRONTEND_DIST} ({'built' if (FRONTEND_DIST / 'index.html').exists() else 'NOT BUILT — run: cd frontend && npm install && npm run build'})")
    print(f"[dashboard] Starting at http://{dashboard_host}:5000")
    app.run(host=dashboard_host, port=5000, debug=False, threaded=True)
