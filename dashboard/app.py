"""
dashboard/app.py
Flask backend for Blockchain Intelligence Dashboard.
Reads existing CSV output files and spawns investigation/trace subprocesses.
Never imports from or modifies the existing toolkit scripts.
"""

import csv
import json
import os
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

from flask import Flask, Response, jsonify, request, send_from_directory, stream_with_context
from flask_cors import CORS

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
try:
    from wallet_investigator import KNOWN_LABELS as _KNOWN_LABELS
except Exception:
    _KNOWN_LABELS = {}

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
    from tweet_generator import TweetGenerator
    from signal_engine import SignalEvent
    L2_AVAILABLE = True
except Exception as _l2_err:
    L2_AVAILABLE = False
    print(f"[app.py] Layer 2 not available: {_l2_err}")


def get_node_type(address: str) -> str:
    info = _KNOWN_LABELS.get(address.lower(), {})
    category = info.get("category", "").lower()
    if category == "mixer":     return "mixer"
    if category == "cex":       return "cex"
    if category == "defi":      return "defi"
    if category == "bridge":    return "bridge"
    if category == "high_risk": return "high_risk"
    return "unknown"


def get_node_label(address: str) -> str:
    """Get human-readable label for an address, if known."""
    info = _KNOWN_LABELS.get(address.lower(), {})
    return info.get("label", "")

app = Flask(__name__, static_folder=str(FRONTEND_DIST), static_url_path="")
CORS(app, resources={r"/api/*": {"origins": "*"}})

# Job registry: job_id -> {type, process, lines, status, returncode, meta}
jobs: dict = {}
jobs_lock = threading.Lock()
MAX_JOBS = 3

# Positional schema for alerts CSV (actual file has 33 cols; we map all)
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


def sse_stream(job_id: str):
    """Generator that yields SSE events from a job's stdout buffer."""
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
            yield f"data: {json.dumps({'line': line})}\n\n"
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

@app.get("/api/alerts")
def api_alerts():
    alerts = read_alerts_csv()
    alerts.reverse()  # newest first
    return jsonify(alerts)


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
    manual_rows = _read_triage_file(TRIAGE_LOG, "manual")
    auto_rows   = _read_triage_file(AUTO_TRIAGE, "auto")

    # best[addr] = highest-scoring normalised row seen so far
    # sources[addr] = set of source_tags that contained this address
    best: dict    = {}
    sources: dict = {}

    for row in manual_rows + auto_rows:
        addr = row["address"]
        sources.setdefault(addr, set()).add(row["source"])

        if addr not in best:
            best[addr] = row
        else:
            existing = best[addr]
            if row["score"] > existing["score"]:
                best[addr] = row
            elif row["score"] == existing["score"]:
                # Tie-break: most recent completed_at wins (lexicographic on ISO timestamps)
                if row["completed_at"] > existing["completed_at"]:
                    best[addr] = row

    # Build final list; set source='both' where the address appeared in both files
    merged = []
    for addr, row in best.items():
        if len(sources[addr]) > 1:
            row["source"] = "both"
        merged.append(row)

    merged.sort(key=lambda r: r["score"], reverse=True)
    return jsonify(merged)


@app.post("/api/investigate")
def api_investigate():
    data = request.get_json(silent=True) or {}
    address = (data.get("address") or "").strip()
    chain = (data.get("chain") or "ethereum").strip()
    if not address:
        return jsonify({"error": "address required"}), 400
    if active_job_count() >= MAX_JOBS:
        return jsonify({"error": "max 3 concurrent jobs — try again shortly"}), 429

    cmd = [sys.executable, str(PROJECT_DIR / "wallet_investigator.py"), address, chain]
    job_id = spawn_job(cmd, {"type": "investigate", "address": address, "chain": chain})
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
    chain = (data.get("chain") or "ethereum").strip()
    if not address:
        return jsonify({"error": "address required"}), 400
    if active_job_count() >= MAX_JOBS:
        return jsonify({"error": "max 3 concurrent jobs — try again shortly"}), 429

    cmd = [
        sys.executable, str(PROJECT_DIR / "multi_hop_tracer.py"),
        address, direction, depth, min_eth, chain,
    ]
    job_id = spawn_job(
        cmd,
        {"type": "trace", "address": address, "direction": direction,
         "depth": depth, "min_eth": min_eth, "chain": chain},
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
    # Forward: keep only edges where seed=from (outflows from seed).
    # Backward: keep only edges where seed=to (inflows toward seed).
    # Normalize seed to lowercase for consistent comparison.
    seed = address.lower()
    edges_before = len(edges)

    if direction == "forward":
        filtered_edges = []
        for e in edges:
            from_addr = str(e.get("from", "")).lower()
            if from_addr == seed:
                filtered_edges.append(e)
        edges = filtered_edges
    else:  # backward
        filtered_edges = []
        for e in edges:
            to_addr = str(e.get("to", "")).lower()
            if to_addr == seed:
                filtered_edges.append(e)
        edges = filtered_edges

    app.logger.info(f"[trace/result] Filtered {edges_before} → {len(edges)} edges for {direction} trace on {seed}")

    # Fix 2: build per-node type info so the frontend can colour nodes from KNOWN_LABELS
    node_ids: set = set()
    for e in edges:
        if e.get("from"): node_ids.add(e["from"])
        if e.get("to"):   node_ids.add(e["to"])
    graph_nodes = [
        {
            "id": addr,
            "node_type": get_node_type(addr),
            "label": get_node_label(addr)
        }
        for addr in node_ids
    ]

    return jsonify({"edges": edges, "nodes": graph_nodes, "status": job["status"], "address": address})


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

@app.get("/api/signals")
def api_signals():
    if not L2_AVAILABLE:
        return jsonify({"error": "Layer 2 not available"}), 503
    try:
        status_filter = request.args.get("status", "")
        min_score     = request.args.get("min_score", "")
        exchange_filter = request.args.get("exchange", "")

        sql = """
            SELECT
                se.id,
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
                e.confidence AS from_entity_confidence
            FROM signal_events se
            LEFT JOIN addresses a ON se.to_address = a.address
            LEFT JOIN entities e ON se.from_entity_id = e.id
            WHERE se.tweet_status NOT IN ('ignored', 'published')
            ORDER BY se.score DESC, se.created_at DESC
            LIMIT 200
        """
        rows = l2_db.fetch_all(sql)

        result = []
        for row in rows:
            r = dict(row)
            # Parse context_json if stored as a string
            if isinstance(r.get('context_json'), str):
                try:
                    r['context_json'] = json.loads(r['context_json'])
                except Exception:
                    r['context_json'] = {}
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

        return jsonify(result)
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

        # Return existing draft without calling the API again — unless the
        # analyst supplied notes, which means they want a fresh generation.
        if not analyst_notes and row.get('tweet_status') in ('drafted', 'approved') and row.get('tweet_draft'):
            return jsonify({
                "signal_id": signal_id,
                "tweet_draft": row['tweet_draft'],
                "status": row['tweet_status'],
            })

        # Ensure context_json is a dict, not a string
        if isinstance(row.get('context_json'), str):
            try:
                row['context_json'] = json.loads(row['context_json'])
            except Exception:
                row['context_json'] = {}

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

        return jsonify({
            "signal_id": signal_id,
            "tweet_draft": draft,
            "status": "drafted",
        })
    except Exception as e:
        app.logger.error(f"[api_signals_generate] signal {signal_id}: {e}")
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


# NEW: RelatedAddressExpansion
@app.get("/api/signals/wallet/<address>")
def api_signals_wallet(address: str):
    """All signals where the address appears as from_address or to_address,
    last 30 days, newest first."""
    if not L2_AVAILABLE:
        return jsonify({"error": "Layer 2 not available"}), 503
    try:
        sql = """
            SELECT
                se.id, se.pattern_type, se.score, se.block_time,
                se.from_address, se.to_address, se.from_entity_name,
                se.token_symbol, se.amount_usd, se.tweet_status,
                se.tx_hash, se.created_at,
                COALESCE(a.best_label, se.to_address) AS receiver_label,
                a.address_type
            FROM signal_events se
            LEFT JOIN addresses a ON se.to_address = a.address
            WHERE (
                LOWER(se.from_address) = LOWER(%s)
                OR LOWER(se.to_address) = LOWER(%s)
            )
              AND se.tweet_status != 'ignored'
              AND se.created_at >= NOW() - INTERVAL '30 days'
            ORDER BY se.created_at DESC
            LIMIT 50
        """
        rows = l2_db.fetch_all(sql, (address, address))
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
    made, net flow, and exchange interaction count over the last 30 days."""
    if not L2_AVAILABLE:
        return jsonify({"error": "Layer 2 not available"}), 503
    try:
        sql = """
            SELECT
                se.id, se.pattern_type, se.score, se.block_time,
                se.from_address, se.to_address,
                se.from_entity_name, se.to_entity_name,
                se.token_symbol, se.amount_usd, se.tweet_status,
                se.tx_hash, se.created_at
            FROM signal_events se
            WHERE (
                LOWER(se.from_address) = LOWER(%s)
                OR LOWER(se.to_address) = LOWER(%s)
            )
              AND se.tweet_status != 'ignored'
              AND se.created_at >= NOW() - INTERVAL '30 days'
            ORDER BY se.created_at DESC
        """
        rows = l2_db.fetch_all(sql, (address, address))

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
    print(f"[dashboard] Project dir : {PROJECT_DIR}")
    print(f"[dashboard] Alerts CSV  : {ALERTS_CSV} ({'found' if os.path.exists(ALERTS_CSV) else 'missing'})")
    print(f"[dashboard] Triage log  : {TRIAGE_LOG} ({'found' if os.path.exists(TRIAGE_LOG) else 'missing'})")
    print(f"[dashboard] Frontend    : {FRONTEND_DIST} ({'built' if (FRONTEND_DIST / 'index.html').exists() else 'NOT BUILT — run: cd frontend && npm install && npm run build'})")
    print("[dashboard] Starting at http://localhost:5000")
    app.run(host="0.0.0.0", port=5000, debug=False, threaded=True)
