"""
triage_alerts.py
================
Batch triage script for chain_monitor.py alerts.

Reads alerts/chain_monitor_alerts.csv, deduplicates flagged addresses,
runs WalletInvestigator on each one, scores them by suspicion level,
and outputs a ranked triage report.

WHY DIRECT IMPORT INSTEAD OF SUBPROCESS
────────────────────────────────────────
WalletInvestigator.investigate() returns a structured dict with DataFrames,
NetworkX graphs, and typed values. Subprocess + string parsing would lose
all of that precision. Direct import gives us exact scores, not approximations.

SCORING MODEL
─────────────
Each address receives a numeric suspicion score from three sources:

    1. Risk flags from WalletInvestigator (the hard signals)
       SANCTIONS_HIT, MIXER_INTERACTION, PASSTHROUGH_PATTERN, etc.

    2. Balance sheet analysis (derived from full transaction history)
       Mixer outflows, high unknown outflow ratio, ETH retention

    3. Alert context (from the chain_monitor CSV)
       Number of unique senders, total ETH received in the fan-in window,
       wallet age at time of alert

Priority bands:
    🔴 CRITICAL    score ≥ 90   — escalate immediately
    🔴 HIGH        score ≥ 60   — investigate today
    🟠 ELEVATED    score ≥ 35   — investigate this week
    🟡 REVIEW      score ≥ 15   — manual review
    🟢 LOW         score <  15  — deprioritise

Usage
─────
    # Triage everything in the alerts CSV
    python triage_alerts.py

    # Only FAN_IN alerts with at least 1 ETH received
    python triage_alerts.py --alert-type FAN_IN_DETECTED --min-eth 1.0

    # Only alerts with 8+ unique senders
    python triage_alerts.py --min-senders 8

    # Top 20 by ETH received (fastest path to highest-value hits)
    python triage_alerts.py --top 20

    # Specific alert IDs (e.g. the ones you noticed manually)
    python triage_alerts.py --alert-ids ALERT-000025 ALERT-000033 ALERT-000038

    # Check what would be run without executing
    python triage_alerts.py --dry-run

    # Re-triage only addresses not yet in the triage log
    python triage_alerts.py --skip-known

    # Cross-chain (default is ethereum)
    python triage_alerts.py --chain ethereum

Part of the blockchain-intelligence toolkit.
Imports WalletInvestigator from wallet_investigator.py.
"""

import os
import sys
import time
import json
import argparse
import traceback
from datetime import datetime, timezone

import pandas as pd
from dotenv import load_dotenv

load_dotenv()

_SCRIPT_DIR  = os.path.dirname(os.path.abspath(__file__))
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

# ─────────────────────────────────────────────────────────────────
# IMPORTS FROM TOOLKIT
# ─────────────────────────────────────────────────────────────────

try:
    from wallet_investigator import WalletInvestigator, KNOWN_LABELS
except ImportError as e:
    print(f"[!!] Cannot import WalletInvestigator: {e}")
    print(f"     Expected: {_SCRIPT_DIR}/wallet_investigator.py")
    sys.exit(1)

from triage_alert_store import lock_triage_logs

# ─────────────────────────────────────────────────────────────────
# PATHS
# ─────────────────────────────────────────────────────────────────

_ALERTS_CSV  = os.path.join(_SCRIPT_DIR, "alerts", "chain_monitor_alerts.csv")
_TRIAGE_DIR  = os.path.join(_SCRIPT_DIR, "alerts", "triage")
_TRIAGE_LOG  = os.path.join(_TRIAGE_DIR, "triage_log.csv")
_STATE_FILE  = os.path.join(_TRIAGE_DIR, "triage_state.json")

# ─────────────────────────────────────────────────────────────────
# TERMINAL COLORS
# ─────────────────────────────────────────────────────────────────

class _C:
    RESET   = "\033[0m"
    BOLD    = "\033[1m"
    DIM     = "\033[2m"
    RED     = "\033[91m"
    ORANGE  = "\033[38;5;208m"
    YELLOW  = "\033[93m"
    GREEN   = "\033[92m"
    CYAN    = "\033[96m"
    MAGENTA = "\033[95m"
    WHITE   = "\033[97m"

# ─────────────────────────────────────────────────────────────────
# SCORING RULES
# Calibrated against the actual rule names from get_risk_flags()
# and the real balance_sheet / identity / volume dict keys.
# ─────────────────────────────────────────────────────────────────

# ── Risk flag scores (rule name → points) ────────────────────────
# These map exactly to the strings in flag["rule"] from
# WalletInvestigator.get_risk_flags()
FLAG_SCORES: dict[str, int] = {
    # Critical — immediate escalation regardless of other signals
    "SANCTIONS_HIT":              100,

    # High — strong indicators of bad actor
    "MIXER_INTERACTION":           50,   # direct ETH tx to/from mixer
    "MIXER_INTERACTION_INTERNAL":  45,   # internal tx via mixer (harder to detect)
    "SANCTIONS_PROXIMITY":         40,   # counterparty on OFAC SDN
    "PASSTHROUGH_PATTERN":         35,   # receives → immediately forwards (>85%)

    # Step 4 — Spoof token signals (from chain_monitor Step 4 alert types)
    # These fire in triage when the chain_monitor CSV contains Step 4 alerts.
    # SPOOF_TOKEN_SENDER scores higher — active distribution = operation in progress.
    "SPOOF_TOKEN_SENDER":          45,   # actively sending homoglyph tokens to victims
    "SPOOF_CONTRACT_DEPLOYMENT":   30,   # deployed a spoof ERC-20 contract

    # Medium — corroborating signals
    "SINGLE_FUNDER":               20,   # all ETH from one address (structuring)
    "LOW_NONCE":                   20,   # very few outbound txs (fresh wallet)
    "TRANSACTION_BURST":           15,   # 8+ txs in a 60-min window
    "LIKELY_AUTOMATED":            15,   # bot-like timing intervals
    "CONCENTRATED_TIMING":         10,   # >50% activity in narrow UTC window
}

# ── Balance sheet derived scores ─────────────────────────────────
# Applied after inspecting balance_sheet and volume dicts
BS_MIXER_ANY        = 40   # any ETH sent to a labelled mixer
BS_MIXER_GT_1       = 10   # additional bonus if > 1 ETH to mixer
BS_UNKNOWN_RATIO_80 = 25   # > 80% of outflows to unknown addresses
BS_UNKNOWN_RATIO_60 = 10   # > 60% of outflows to unknown addresses
BS_RETENTION_GT_50  = 25   # currently holding > 50 ETH (hasn't moved it)
BS_RETENTION_GT_10  = 15   # currently holding > 10 ETH
BS_RETENTION_GT_1   = 5    # currently holding > 1 ETH

# ── Identity derived scores ───────────────────────────────────────
IDENTITY_ZERO_NONCE = 15   # nonce == 0 (never sent a tx, only received)
IDENTITY_AGE_LT_7D  = 25   # wallet < 7 days old at alert time
IDENTITY_AGE_LT_30D = 15   # wallet < 30 days old

# ── Alert context scores (from the CSV, not the investigation) ────
ALERT_SENDERS_GT_20 = 20   # 20+ unique senders in the fan-in window
ALERT_SENDERS_GT_10 = 15   # 10+ unique senders
ALERT_ETH_GT_50     = 20   # 50+ ETH received in the fan-in window
ALERT_ETH_GT_10     = 10   # 10+ ETH received

# ── Priority thresholds ───────────────────────────────────────────
CRITICAL_THRESHOLD  = 90
HIGH_THRESHOLD      = 60
ELEVATED_THRESHOLD  = 35
REVIEW_THRESHOLD    = 15

# ── Triage log columns ────────────────────────────────────────────
TRIAGE_COLUMNS = [
    "address",
    "chain",
    "alert_id",           # the triggering alert
    "alert_type",
    "priority",           # CRITICAL | HIGH | ELEVATED | REVIEW | LOW
    "score",
    "triaged_at",
    # From WalletInvestigator
    "balance_eth",
    "nonce",
    "is_contract",
    "known_label",
    "wallet_age_days",
    "eth_in",
    "eth_out",
    "eth_retained",
    "to_known_mixer",
    "to_unknown",
    "unknown_ratio_pct",
    "accounted_pct",
    "unique_tokens",
    # From alert CSV
    "unique_sender_count",
    "total_eth_received",  # fan-in window total
    "window_minutes",
    # Risk flags
    "flag_count",
    "flag_high_count",
    "flag_rules",          # pipe-separated list
    "score_breakdown",     # pipe-separated key: points pairs
    # Navigation
    "etherscan_url",
    "explorer_block_url",
]


# ═══════════════════════════════════════════════════════════════════
# SCORING ENGINE
# ═══════════════════════════════════════════════════════════════════

def score_address(report: dict, alert_row: pd.Series) -> tuple[int, list[str]]:
    """
    Compute a suspicion score for an investigated address.

    Parameters
    ----------
    report    : dict returned by WalletInvestigator.investigate()
    alert_row : row from the chain_monitor alerts CSV

    Returns
    -------
    (score, breakdown)
        score     : int    total suspicion score
        breakdown : list[str]  each triggered rule and its points
    """
    score:     int       = 0
    breakdown: list[str] = []

    identity = report.get("identity",      {})
    volume   = report.get("volume",        {})
    bs       = report.get("balance_sheet", {})
    flags    = report.get("risk_flags",    [])

    def add(points: int, label: str):
        nonlocal score
        score += points
        breakdown.append(f"{label}:+{points}")

    # ── 1. Risk flags ─────────────────────────────────────────────
    # NEW: [FlagDedup] Each flag rule scores once per address regardless of how
    # many transactions matched. Without this, a mixer wallet with 15k internal
    # txs produces MIXER_INTERACTION_INTERNAL 15k times → score of 675,000.
    seen_rules: set[str] = set()
    for flag in flags:
        rule = flag.get("rule", "")
        if rule in seen_rules:
            continue
        seen_rules.add(rule)
        pts = FLAG_SCORES.get(rule, 0)
        if pts > 0:
            add(pts, rule)

    # ── 2. Balance sheet analysis ─────────────────────────────────
    mixer_out      = bs.get("to_known_mixer", 0.0)
    total_received = bs.get("total_received", 0.0)
    total_out      = (
        bs.get("to_known_cex",    0.0) +
        bs.get("to_known_defi",   0.0) +
        bs.get("to_known_bridge", 0.0) +
        bs.get("to_known_mixer",  0.0) +
        bs.get("to_unknown",      0.0)
    )
    unknown_out    = bs.get("to_unknown",      0.0)
    current_bal    = bs.get("current_balance", 0.0)

    # Mixer destination
    if mixer_out > 0:
        add(BS_MIXER_ANY, "MIXER_DESTINATION")
        if mixer_out > 1:
            add(BS_MIXER_GT_1, "MIXER_GT_1_ETH")

    # Unknown outflow ratio — what fraction of outflows went to unlabelled addresses?
    # High ratio = the wallet is dispersing funds to places we can't track.
    # This is the key structuring/layering signal.
    if total_out > 0:
        unknown_ratio = unknown_out / total_out
        if unknown_ratio > 0.80:
            add(BS_UNKNOWN_RATIO_80, f"UNKNOWN_RATIO_80pct({unknown_ratio*100:.0f}%)")
        elif unknown_ratio > 0.60:
            add(BS_UNKNOWN_RATIO_60, f"UNKNOWN_RATIO_60pct({unknown_ratio*100:.0f}%)")

    # ETH retention — wallet received funds but hasn't moved them yet
    eth_in  = volume.get("eth_in", 0.0)
    eth_out = volume.get("eth_out", 0.0)
    retained = eth_in - eth_out
    if retained > 50:
        add(BS_RETENTION_GT_50, f"RETENTION_GT_50({retained:.2f} ETH)")
    elif retained > 10:
        add(BS_RETENTION_GT_10, f"RETENTION_GT_10({retained:.2f} ETH)")
    elif retained > 1:
        add(BS_RETENTION_GT_1,  f"RETENTION_GT_1({retained:.2f} ETH)")

    # ── 3. Identity — wallet age ──────────────────────────────────
    active_days = volume.get("active_days", 9999)
    nonce       = identity.get("nonce", 9999)

    if nonce == 0:
        add(IDENTITY_ZERO_NONCE, "ZERO_NONCE")
    if active_days < 7:
        add(IDENTITY_AGE_LT_7D,  f"AGE_LT_7D({active_days}d)")
    elif active_days < 30:
        add(IDENTITY_AGE_LT_30D, f"AGE_LT_30D({active_days}d)")

    # ── 4. Alert context — fan-in window stats ────────────────────
    n_senders  = int(alert_row.get("unique_sender_count") or 0)
    fan_in_eth = _safe_float(alert_row.get("total_eth_received"))

    if n_senders >= 20:
        add(ALERT_SENDERS_GT_20, f"FAN_IN_SENDERS_GT20({n_senders})")
    elif n_senders >= 10:
        add(ALERT_SENDERS_GT_10, f"FAN_IN_SENDERS_GT10({n_senders})")

    if fan_in_eth >= 50:
        add(ALERT_ETH_GT_50, f"FAN_IN_ETH_GT50({fan_in_eth:.2f})")
    elif fan_in_eth >= 10:
        add(ALERT_ETH_GT_10, f"FAN_IN_ETH_GT10({fan_in_eth:.2f})")

    return score, breakdown


def priority_label(score: int) -> str:
    if score >= CRITICAL_THRESHOLD:
        return "CRITICAL"
    elif score >= HIGH_THRESHOLD:
        return "HIGH"
    elif score >= ELEVATED_THRESHOLD:
        return "ELEVATED"
    elif score >= REVIEW_THRESHOLD:
        return "REVIEW"
    else:
        return "LOW"


def priority_icon(priority: str) -> str:
    return {
        "CRITICAL":  f"{_C.RED}{_C.BOLD}🔴 CRITICAL{_C.RESET}",
        "HIGH":      f"{_C.RED}🔴 HIGH    {_C.RESET}",
        "ELEVATED":  f"{_C.ORANGE}🟠 ELEVATED{_C.RESET}",
        "REVIEW":    f"{_C.YELLOW}🟡 REVIEW  {_C.RESET}",
        "LOW":       f"{_C.GREEN}🟢 LOW     {_C.RESET}",
    }.get(priority, f"❓ {priority}")


def _safe_float(val) -> float:
    try:
        return float(val) if val is not None and str(val).strip() != "" else 0.0
    except (ValueError, TypeError):
        return 0.0


# ═══════════════════════════════════════════════════════════════════
# STATE MANAGER — resume after interruption
# ═══════════════════════════════════════════════════════════════════

class TriageState:
    """
    Persists the set of chain/address identities already triaged.
    Lets you interrupt (Ctrl-C) and resume without re-running
    investigations on addresses already processed.
    """

    def __init__(self):
        os.makedirs(_TRIAGE_DIR, exist_ok=True)
        self._done: set[str] = set()
        self._load()

    def _load(self):
        if os.path.exists(_STATE_FILE):
            try:
                with open(_STATE_FILE) as f:
                    self._done = set(json.load(f).get("done", []))
                if self._done:
                    print(f"[+] State: {len(self._done)} wallet identities already triaged "
                          f"(pass --ignore-state to re-run all)")
            except Exception:
                pass

    def save(self):
        with open(_STATE_FILE, "w") as f:
            json.dump({
                "done":        list(self._done),
                "last_updated": datetime.now(timezone.utc).isoformat(),
            }, f, indent=2)

    @staticmethod
    def _key(address: str, chain: str | None):
        normalized_address = address.lower()
        return f"{chain.lower()}:{normalized_address}" if chain else normalized_address

    def mark_done(self, address: str, chain: str | None = None):
        self._done.add(self._key(address, chain))
        self.save()

    def is_done(self, address: str, chain: str | None = None) -> bool:
        return self._key(address, chain) in self._done

    def clear(self):
        self._done.clear()
        if os.path.exists(_STATE_FILE):
            os.remove(_STATE_FILE)


# ═══════════════════════════════════════════════════════════════════
# REPORT PRINTER
# ═══════════════════════════════════════════════════════════════════

class TriageReporter:
    """Formats and prints the triage results table."""

    def __init__(self, results: list[dict], alert_count: int, session_ts: str):
        self.df          = pd.DataFrame(results).sort_values("score", ascending=False).reset_index(drop=True)
        self.alert_count = alert_count
        self.session_ts  = session_ts

    def print_summary(self):
        c   = _C
        df  = self.df

        counts = df["priority"].value_counts()
        bands  = ["CRITICAL", "HIGH", "ELEVATED", "REVIEW", "LOW"]

        print(f"\n{c.BOLD}{'═'*65}{c.RESET}")
        print(f"{c.BOLD}  TRIAGE REPORT{c.RESET}")
        print(f"  Generated  : {self.session_ts}")
        print(f"  Alerts in  : {self.alert_count}")
        print(f"  Addresses  : {len(df)} investigated")
        print(f"{'─'*65}")

        icons = {"CRITICAL": "🔴", "HIGH": "🔴", "ELEVATED": "🟠",
                 "REVIEW": "🟡", "LOW": "🟢"}
        for band in bands:
            n = counts.get(band, 0)
            if n > 0:
                print(f"  {icons[band]} {band:10s} : {n}")
        print(f"{c.BOLD}{'═'*65}{c.RESET}")

    def print_detail(self, priority_filter: list[str] = None):
        c  = _C
        df = self.df

        if priority_filter:
            df = df[df["priority"].isin(priority_filter)]
        if df.empty:
            return

        for _, row in df.iterrows():
            icon = priority_icon(row["priority"])
            sep  = "─" * 65

            print(f"\n{c.DIM}{sep}{c.RESET}")
            print(f"  {icon}  score={c.BOLD}{row['score']}{c.RESET}")
            print(f"  {c.BOLD}Address  :{c.RESET} {row['address']}")
            print(f"  {c.BOLD}Alert    :{c.RESET} {row['alert_id']}  "
                  f"{c.DIM}({row['alert_type']}){c.RESET}")

            # Identity line
            age_str   = f"{int(row['wallet_age_days'])}d" if row['wallet_age_days'] >= 0 else "unknown"
            label_str = f"  [{row['known_label']}]" if row.get('known_label') else ""
            print(f"  {c.BOLD}Identity :{c.RESET} "
                  f"nonce={row['nonce']}  age={age_str}  "
                  f"bal={_safe_float(row['balance_eth']):.4f} ETH"
                  f"{c.CYAN}{label_str}{c.RESET}")

            # Volume line
            retained_str = f"{_safe_float(row['eth_retained']):+.4f}"
            print(f"  {c.BOLD}Volume   :{c.RESET} "
                  f"in={_safe_float(row['eth_in']):.4f} ETH  "
                  f"out={_safe_float(row['eth_out']):.4f} ETH  "
                  f"retained={retained_str} ETH")

            # Balance sheet destinations
            mixer_eth = _safe_float(row.get("to_known_mixer"))
            unk_pct   = _safe_float(row.get("unknown_ratio_pct"))
            acc_pct   = _safe_float(row.get("accounted_pct"))
            if mixer_eth > 0:
                print(f"  {c.BOLD}Mixer    :{c.RESET} {c.RED}{mixer_eth:.4f} ETH sent to mixer ⚠️{c.RESET}")
            print(f"  {c.BOLD}Dest     :{c.RESET} "
                  f"unknown={unk_pct:.0f}%  accounted={acc_pct:.0f}%")

            # Fan-in context
            print(f"  {c.BOLD}Fan-In   :{c.RESET} "
                  f"{int(row['unique_sender_count'] or 0)} senders  "
                  f"{_safe_float(row['total_eth_received']):.4f} ETH  "
                  f"window={row.get('window_minutes','?')}min")

            # Risk flags
            if row.get("flag_rules"):
                flags    = str(row["flag_rules"]).split("|")
                high_str = f"  ({c.RED}{row['flag_high_count']} high-severity{c.RESET})" \
                           if int(row.get("flag_high_count") or 0) > 0 else ""
                print(f"  {c.BOLD}Flags    :{c.RESET} "
                      f"{', '.join(f.strip() for f in flags[:4])}"
                      + (f" +{len(flags)-4} more" if len(flags) > 4 else "")
                      + high_str)

            # Score breakdown (compact)
            if row.get("score_breakdown"):
                items = str(row["score_breakdown"]).split("|")[:5]
                print(f"  {c.BOLD}Scoring  :{c.RESET} {c.DIM}{' | '.join(i.strip() for i in items)}"
                      + (f" +{len(str(row['score_breakdown']).split('|'))-5} more" if len(str(row['score_breakdown']).split('|')) > 5 else "")
                      + c.RESET)

            print(f"  {c.BOLD}Explorer :{c.RESET} {c.CYAN}{row['etherscan_url']}{c.RESET}")

        print(f"\n{c.DIM}{'─'*65}{c.RESET}")


# ═══════════════════════════════════════════════════════════════════
# CORE TRIAGE FUNCTION
# ═══════════════════════════════════════════════════════════════════

def triage_address(
    address:   str,
    alert_row: pd.Series,
    inv:       WalletInvestigator,
    chain:     str = "ethereum",
) -> dict | None:
    """
    Run a full WalletInvestigator investigation on one address,
    score the result, and return a flat triage record dict.

    Returns None on failure (network error, timeout, etc).
    """
    try:
        report = inv.investigate(address)
    except KeyboardInterrupt:
        raise   # propagate so outer loop can save state
    except Exception as e:
        print(f"  {_C.RED}[!!]{_C.RESET} Investigation failed: {type(e).__name__}: {e}")
        if "--verbose" in sys.argv:
            traceback.print_exc()
        return None

    identity = report.get("identity",      {})
    volume   = report.get("volume",        {})
    bs       = report.get("balance_sheet", {})
    flags    = report.get("risk_flags",    [])

    # ── Score ─────────────────────────────────────────────────────
    score, breakdown = score_address(report, alert_row)
    priority         = priority_label(score)

    # ── Derived metrics ───────────────────────────────────────────
    eth_in   = volume.get("eth_in",  0.0)
    eth_out  = volume.get("eth_out", 0.0)
    retained = eth_in - eth_out

    total_out    = (
        bs.get("to_known_cex",    0.0) +
        bs.get("to_known_defi",   0.0) +
        bs.get("to_known_bridge", 0.0) +
        bs.get("to_known_mixer",  0.0) +
        bs.get("to_unknown",      0.0)
    )
    unknown_out   = bs.get("to_unknown", 0.0)
    unknown_ratio = (unknown_out / total_out * 100) if total_out > 0 else 0.0

    flag_rules      = [f["rule"] for f in flags]
    high_flag_count = sum(1 for f in flags if f.get("severity") in ("high", "critical"))

    return {
        "address":             address.lower(),
        "chain":               chain.lower(),
        "alert_id":            alert_row.get("alert_id", ""),
        "alert_type":          alert_row.get("alert_type", ""),
        "priority":            priority,
        "score":               score,
        "triaged_at":          datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
        # From WalletInvestigator
        "balance_eth":         identity.get("balance_eth",  0.0),
        "nonce":               identity.get("nonce",        0),
        "is_contract":         identity.get("is_contract",  False),
        "known_label":         identity.get("label")        or "",
        "wallet_age_days":     volume.get("active_days",    -1),
        "eth_in":              eth_in,
        "eth_out":             eth_out,
        "eth_retained":        retained,
        "to_known_mixer":      bs.get("to_known_mixer",     0.0),
        "to_unknown":          unknown_out,
        "unknown_ratio_pct":   unknown_ratio,
        "accounted_pct":       bs.get("accounted_pct",      0.0),
        "unique_tokens":       volume.get("unique_tokens",  0),
        # From alert CSV
        "unique_sender_count": alert_row.get("unique_sender_count", 0),
        "total_eth_received":  _safe_float(alert_row.get("total_eth_received")),
        "window_minutes":      alert_row.get("window_minutes", ""),
        # Risk flags
        "flag_count":          len(flags),
        "flag_high_count":     high_flag_count,
        "flag_rules":          " | ".join(dict.fromkeys(flag_rules)),  # NEW: [FlagDedup] dedup, order-preserving; flag_count above keeps the true count
        "score_breakdown":     " | ".join(breakdown),
        # Navigation
        "etherscan_url":       f"https://etherscan.io/address/{address}",
        "explorer_block_url":  f"https://etherscan.io/block/{alert_row.get('block_number','')}",
    }


# ═══════════════════════════════════════════════════════════════════
# ALERT LOADER + DEDUPLICATION
# ═══════════════════════════════════════════════════════════════════

def _is_eth_address(val) -> bool:
    """Return True if val looks like a valid Ethereum address."""
    import re
    if not isinstance(val, str):
        return False
    return bool(re.match(r"^0x[0-9a-fA-F]{40}$", val.strip()))


def _detect_address_column(df: pd.DataFrame, candidates: list) -> str:
    """
    Find the column that contains Ethereum addresses.

    Strategy:
        1. If a named candidate exists in the DataFrame columns, use it.
           Column-name matching is deterministic and never wrong for CSVs
           produced by chain_monitor.py. No hit-rate sampling needed.
        2. Fallback: scan all columns, pick the one with the highest
           proportion of values matching the ETH address regex.
           This handles completely unknown schemas.
        3. Last resort: first column.

    Named candidates in priority order:
        matched_address  — current chain_monitor schema
        recipient        — old standalone schema
        address          — generic fallback

    Why not hit-rate sampling for named candidates?
    ────────────────────────────────────────────────
    Hit-rate sampling on `matched_address` can return 0.0 if pandas has
    read the column as a non-string type (e.g. float NaN for empty cells
    in a sparse column), or if the sample window misses populated rows.
    Column-name matching is safer: if the header says matched_address,
    trust it — the _is_eth_address filter downstream will drop any bad rows.
    """
    import re

    # Strategy 1: trusted column name (deterministic, no sampling)
    for col in candidates:
        if col in df.columns:
            return col

    # Strategy 2: scan all columns by ETH address hit rate (unknown schema)
    def eth_hit_rate(series):
        vals = series.dropna().astype(str)
        if len(vals) == 0:
            return 0.0
        sample = vals.head(100)
        hits = sample.apply(
            lambda v: bool(re.match(r"^0x[0-9a-fA-F]{40}$", v.strip()))
        ).sum()
        return hits / len(sample)

    best_col, best_rate = None, 0.0
    for col in df.columns:
        rate = eth_hit_rate(df[col])
        if rate > best_rate:
            best_rate, best_col = rate, col

    if best_col and best_rate > 0.05:
        return best_col

    # Last resort
    return df.columns[0]


# ─────────────────────────────────────────────────────────────────
# KNOWN CSV SCHEMAS — both versions of chain_monitor ALERT_COLUMNS
# Used to correctly interpret rows whose field count doesn't match
# the header (happens when the CSV was started by one version and
# appended to by a newer version).
# ─────────────────────────────────────────────────────────────────

# v1.0.0-step1  — 14-column Step 1 standalone
_SCHEMA_14 = [
    "alert_id", "timestamp_utc", "block_number", "alert_type",
    "matched_address", "address_label", "address_category", "direction",
    "counterparty_address", "counterparty_label", "value_eth", "tx_hash",
    "explorer_url", "notes",
]

# v2.0.0-step2  — 20-column Step 1+2 plugin architecture
_SCHEMA_20 = [
    "alert_id", "timestamp_utc", "block_number", "alert_type",
    "matched_address", "address_label", "address_category", "direction",
    "explorer_url", "notes",
    "counterparty_address", "counterparty_label", "value_eth", "tx_hash",
    "unique_sender_count", "window_minutes", "total_eth_received",
    "senders", "tx_hashes", "first_seen_block",
]

# Registry: field count → column names
_KNOWN_SCHEMAS: dict = {14: _SCHEMA_14, 20: _SCHEMA_20}


def _detect_address_column_from_header(header: list, candidates: list) -> str:
    """
    Find the address column name from the raw CSV header list.
    Checks named candidates first; falls back to position 0.
    """
    for col in candidates:
        if col in header:
            return col
    return header[0]


def load_and_deduplicate(
    alerts_path:    str,
    alert_type:     str   = "all",
    min_eth:        float = 0.0,
    min_senders:    int   = 0,
    alert_ids:      list  = None,
    top_n:          int   = 0,
) -> pd.DataFrame:
    """
    Load the alerts CSV using Python's csv.reader (not pandas.read_csv)
    and return one deduplicated row per unique address.

    WHY csv.reader INSTEAD OF pd.read_csv
    ──────────────────────────────────────
    The alerts CSV can have a header written by one version of
    chain_monitor (e.g. 14-column Step 1 standalone) and data rows
    appended by a later version (e.g. 20-column Step 2 refactor).
    pandas.read_csv raises or silently produces all-NaN rows when
    the field count per row does not match the header. csv.reader
    reads each row as a raw list of strings, letting us handle the
    mismatch explicitly: we always map by POSITION (not column name)
    for the address field, then build the DataFrame ourselves.
    """
    import csv as _csv

    if not os.path.exists(alerts_path):
        print(f"[!!] Alerts CSV not found: {alerts_path}")
        sys.exit(1)

    # ── Step 1: raw parse with csv.reader ─────────────────────────
    rows_raw = []
    header   = []
    with open(alerts_path, newline="", encoding="utf-8", errors="replace") as fh:
        reader = _csv.reader(fh)
        for line_no, row in enumerate(reader):
            if line_no == 0:
                header = row
                continue
            rows_raw.append(row)

    if not header:
        print("[!!] CSV has no header row.")
        sys.exit(1)

    total_raw = len(rows_raw)
    print(f"[+] Loaded {total_raw} alerts from {alerts_path}")
    print(f"    Header  : {len(header)} columns")

    # ── Step 2: detect address column position ────────────────────
    # Preferred column names in priority order (covers all known versions)
    _ADDR_CANDIDATES = ["matched_address", "recipient", "address"]
    addr_col  = _detect_address_column_from_header(header, _ADDR_CANDIDATES)
    addr_pos  = header.index(addr_col)
    print(f"    Address column: '{addr_col}' (position {addr_pos})")

    # ── Step 3: select the correct schema for data rows ─────────
    # The header may be from an older version of chain_monitor while
    # data rows were appended by a newer version with more columns.
    # We detect the actual schema from the first row's field count
    # and use it as the authoritative column mapping.
    # If the field count is unrecognised, we fall back to the header.
    first_row_len  = len(rows_raw[0]) if rows_raw else len(header)
    actual_schema  = _KNOWN_SCHEMAS.get(first_row_len, header)

    if actual_schema is not header and actual_schema is not header:
        schema_name = {14: "v1.0.0-step1 (14-col)", 20: "v2.0.0-step2 (20-col)"}.get(
            first_row_len, f"unknown ({first_row_len}-col)"
        )
        print(f"    Row schema  : {schema_name} "
              f"({'matches header' if first_row_len == len(header) else 'differs from header — using row schema'})")

    # ── Step 3b: build rows using the correct schema ───────────
    parsed_rows = []
    for raw in rows_raw:
        padded   = raw + [""] * max(0, len(actual_schema) - len(raw))
        row_dict = {col: padded[i] for i, col in enumerate(actual_schema)}
        parsed_rows.append(row_dict)

    # Rebuild addr_col / addr_pos against the actual schema in case
    # the schema switch changed which column name is authoritative
    if addr_col not in actual_schema:
        addr_col = _detect_address_column_from_header(actual_schema, _ADDR_CANDIDATES)
        addr_pos = actual_schema.index(addr_col)
        print(f"    Address col re-detected in row schema: '{addr_col}' (pos {addr_pos})")

    if not parsed_rows:
        print("[!!] CSV has no data rows.")
        sys.exit(1)

    # Use actual_schema as the column list — this is what the row dicts
    # were built from. Using `header` would silently drop columns that
    # exist in actual_schema but are absent from the (older) header.
    df = pd.DataFrame(parsed_rows, columns=actual_schema)

    # ── Step 4: drop rows with invalid addresses ──────────────────
    before_drop = len(df)
    df = df[df[addr_col].apply(_is_eth_address)].copy()
    dropped = before_drop - len(df)
    if dropped:
        print(f"    Dropped {dropped} rows with invalid/empty address values")

    if df.empty:
        print("[!!] No rows with valid Ethereum addresses found.")
        print(f"     Sample address values from raw file: "
              f"{[r[addr_pos] for r in rows_raw[:5] if len(r) > addr_pos]}")
        sys.exit(1)

    # Normalise address to lowercase
    df[addr_col] = df[addr_col].str.lower().str.strip()
    print(f"    Valid rows: {len(df)}")

    # ── Step 5: type coercion ─────────────────────────────────────
    # All values are strings after csv.reader — convert numeric cols
    for col in ["unique_sender_count", "total_eth_received"]:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce").fillna(0)
        else:
            df[col] = 0

    # ── Step 6: filters ───────────────────────────────────────────
    if alert_type != "all" and "alert_type" in df.columns:
        df = df[df["alert_type"] == alert_type]
        print(f"    Type filter '{alert_type}': {len(df)} remaining")

    if alert_ids:
        if "alert_id" in df.columns:
            df = df[df["alert_id"].isin(alert_ids)]
        print(f"    ID filter: {len(df)} remaining")

    if min_eth > 0:
        df = df[df["total_eth_received"] >= min_eth]
        print(f"    Min ETH {min_eth}: {len(df)} remaining")

    if min_senders > 0:
        df = df[df["unique_sender_count"] >= min_senders]
        print(f"    Min senders {min_senders}: {len(df)} remaining")

    if df.empty:
        print("[!!] No alerts match the given filters.")
        sys.exit(0)

    # ── Step 7: deduplicate — keep highest sender count per address
    sort_cols = [c for c in ["unique_sender_count", "total_eth_received"]
                 if c in df.columns]
    if sort_cols:
        df = df.sort_values(sort_cols, ascending=False)

    df = df.drop_duplicates(subset=addr_col).reset_index(drop=True)
    print(f"[+] {len(df)} unique addresses to triage")

    if top_n > 0:
        df = df.head(top_n)
        print(f"[+] Limited to top {top_n}")

    return df, addr_col




# ═══════════════════════════════════════════════════════════════════
# TRIAGE LOG PERSISTENCE
# ═══════════════════════════════════════════════════════════════════

def save_triage_log(new_results: list[dict]) -> pd.DataFrame:
    """
    Append new triage results to the persistent triage log.
    Deduplicates by chain and address, keeping the most recent triage run.
    Returns the updated full log DataFrame.
    """
    os.makedirs(_TRIAGE_DIR, exist_ok=True)
    new_df = pd.DataFrame(new_results, columns=TRIAGE_COLUMNS)

    # Ensure all columns present (fill missing with empty string)
    for col in TRIAGE_COLUMNS:
        if col not in new_df.columns:
            new_df[col] = ""

    with lock_triage_logs(_TRIAGE_DIR):
        if os.path.exists(_TRIAGE_LOG) and os.path.getsize(_TRIAGE_LOG) > 0:
            existing = pd.read_csv(_TRIAGE_LOG)
            combined = pd.concat([existing, new_df], ignore_index=True)
            if "chain" not in combined.columns:
                combined["chain"] = ""
            combined["chain"] = combined["chain"].fillna("").astype(str).str.lower()
            combined["address"] = combined["address"].astype(str).str.lower()
            combined = combined.drop_duplicates(subset=["chain", "address"], keep="last")
        else:
            combined = new_df

        combined = combined.sort_values("score", ascending=False).reset_index(drop=True)
        combined.to_csv(_TRIAGE_LOG, index=False)
    return combined


def load_triage_log() -> pd.DataFrame | None:
    with lock_triage_logs(_TRIAGE_DIR):
        if os.path.exists(_TRIAGE_LOG) and os.path.getsize(_TRIAGE_LOG) > 0:
            try:
                return pd.read_csv(_TRIAGE_LOG)
            except Exception:
                pass
    return None


# ═══════════════════════════════════════════════════════════════════
# CLI
# ═══════════════════════════════════════════════════════════════════

def _parse_args():
    p = argparse.ArgumentParser(
        description="Batch triage for chain_monitor alerts",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python triage_alerts.py                              # triage all alerts
  python triage_alerts.py --alert-type FAN_IN_DETECTED  # fan-in only
  python triage_alerts.py --min-eth 1.0                # min 1 ETH received
  python triage_alerts.py --min-senders 8              # 8+ unique senders
  python triage_alerts.py --top 20                     # highest-value 20
  python triage_alerts.py --alert-ids ALERT-000025 ALERT-000033
  python triage_alerts.py --dry-run                    # preview, no RPC
  python triage_alerts.py --show-log                   # print saved log
  python triage_alerts.py --skip-known                 # skip already-triaged
  python triage_alerts.py --ignore-state               # ignore resume state
        """,
    )
    p.add_argument("--alerts",        default=_ALERTS_CSV,   metavar="PATH",
                   help=f"Path to alerts CSV (default: {_ALERTS_CSV})")
    p.add_argument("--chain",         default="ethereum",    metavar="CHAIN",
                   help="Chain for WalletInvestigator (default: ethereum)")
    p.add_argument("--alert-type",    default="all",
                   choices=["all", "FAN_IN_DETECTED", "KNOWN_ADDRESS_TRANSACTION"],
                   help="Filter by alert type (default: all)")
    p.add_argument("--min-eth",       type=float, default=0.0,    metavar="ETH",
                   help="Min total_eth_received to include (default: 0)")
    p.add_argument("--min-senders",   type=int,   default=0,      metavar="N",
                   help="Min unique_sender_count to include (default: 0)")
    p.add_argument("--alert-ids",     nargs="+",                  metavar="ID",
                   help="Specific alert IDs to triage")
    p.add_argument("--top",           type=int,   default=0,      metavar="N",
                   help="Only triage top N addresses by sender count (0=all)")
    p.add_argument("--dry-run",       action="store_true",
                   help="Show what would be triaged without running any RPC")
    p.add_argument("--show-log",      action="store_true",
                   help="Print the saved triage log and exit")
    p.add_argument("--skip-known",    action="store_true",
                   help="Skip addresses already in the triage log")
    p.add_argument("--ignore-state",  action="store_true",
                   help="Ignore the resume state file (re-triage everything)")
    p.add_argument("--delay",         type=float, default=1.5,    metavar="SEC",
                   help="Seconds between investigations (default: 1.5)")
    p.add_argument("--show-all",      action="store_true",
                   help="Show all priorities in detail (default: CRITICAL+HIGH+ELEVATED)")
    p.add_argument("--verbose",       action="store_true",
                   help="Print full traceback on investigation errors")
    return p.parse_args()


# ═══════════════════════════════════════════════════════════════════
# MAIN
# ═══════════════════════════════════════════════════════════════════

def main():
    args = _parse_args()

    # ── --show-log: print saved log and exit ──────────────────────
    if args.show_log:
        log = load_triage_log()
        if log is None:
            print(f"[!] No triage log found at {_TRIAGE_LOG}")
            return
        print(f"\n[+] Saved triage log: {len(log)} addresses\n")
        reporter = TriageReporter(log.to_dict("records"), 0, "saved")
        reporter.print_summary()
        detail_bands = (["CRITICAL", "HIGH", "ELEVATED", "REVIEW", "LOW"]
                        if args.show_all else ["CRITICAL", "HIGH", "ELEVATED"])
        reporter.print_detail(priority_filter=detail_bands)
        return

    # ── Load + filter alerts CSV ──────────────────────────────────
    to_triage, addr_col = load_and_deduplicate(
        alerts_path  = args.alerts,
        alert_type   = args.alert_type,
        min_eth      = args.min_eth,
        min_senders  = args.min_senders,
        alert_ids    = args.alert_ids,
        top_n        = args.top,
    )

    # ── Apply --skip-known filter ─────────────────────────────────
    if args.skip_known:
        log = load_triage_log()
        if log is not None and "address" in log.columns:
            already = set(log["address"].str.lower().tolist())
            before  = len(to_triage)
            to_triage = to_triage[
                ~to_triage[addr_col].str.lower().isin(already)
            ].reset_index(drop=True)
            print(f"[+] --skip-known: {before - len(to_triage)} already triaged, "
                  f"{len(to_triage)} remaining")
        if to_triage.empty:
            print("[+] All addresses already triaged. Use --ignore-state to re-run.")
            return

    # ── --dry-run: print plan and exit ────────────────────────────
    if args.dry_run:
        print(f"\n{'─'*60}")
        print(f"  DRY RUN — {len(to_triage)} addresses would be triaged")
        print(f"{'─'*60}")
        for _, row in to_triage.iterrows():
            addr       = row[addr_col]
            senders    = int(row.get("unique_sender_count") or 0)
            eth        = _safe_float(row.get("total_eth_received"))
            alert_type = row.get("alert_type", "")
            print(f"  {addr}  [{alert_type}]  {senders} senders  {eth:.4f} ETH")
        print(f"{'─'*60}")
        estimated = len(to_triage) * (30 + args.delay)
        print(f"  Estimated time: ~{estimated/60:.1f} min "
              f"({args.delay}s delay + ~30s/address)")
        return

    # ── Init WalletInvestigator ───────────────────────────────────
    print(f"\n[+] Initialising WalletInvestigator (chain={args.chain})...")
    try:
        inv = WalletInvestigator(chain=args.chain)
    except Exception as e:
        print(f"[!!] Cannot initialise WalletInvestigator: {e}")
        sys.exit(1)

    # ── Resume state ──────────────────────────────────────────────
    state = TriageState()
    if args.ignore_state:
        state.clear()

    # ── Run triage ────────────────────────────────────────────────
    os.makedirs(_TRIAGE_DIR, exist_ok=True)
    results          = []
    session_start    = datetime.now(timezone.utc)
    session_start_ts = session_start.strftime("%Y-%m-%d %H:%M:%S UTC")
    n                = len(to_triage)

    print(f"\n[+] Starting triage: {n} addresses  "
          f"(~{n*(30+args.delay)/60:.1f} min estimated)\n")

    try:
        for i, (_, alert_row) in enumerate(to_triage.iterrows(), 1):
            address = str(alert_row[addr_col]).lower()
            raw_recorded_chain = alert_row.get("chain")
            recorded_chain = (
                "" if pd.isna(raw_recorded_chain)
                else str(raw_recorded_chain).strip().lower()
            )
            requested_chain = str(args.chain).strip().lower()
            if recorded_chain and recorded_chain != requested_chain:
                print(
                    f"[{i:3d}/{n}] {address[:12]}... chain mismatch "
                    f"(alert={recorded_chain}, selected={requested_chain}) — skipping"
                )
                continue

            if state.is_done(address, args.chain):
                print(f"[{i:3d}/{n}] {address[:12]}... already done — skipping")
                continue

            n_senders = int(alert_row.get("unique_sender_count") or 0)
            eth_total = _safe_float(alert_row.get("total_eth_received"))
            print(f"\n[{i:3d}/{n}] {_C.CYAN}{address}{_C.RESET}")
            print(f"         alert={alert_row.get('alert_id','')}  "
                  f"senders={n_senders}  "
                  f"ETH={eth_total:.4f}  "
                  f"block={alert_row.get('block_number','?')}")

            record = triage_address(address, alert_row, inv, chain=args.chain)

            if record is None:
                print(f"         {_C.YELLOW}[skip] investigation failed{_C.RESET}")
                state.mark_done(address, args.chain)
                if i < n:
                    time.sleep(args.delay)
                continue

            results.append(record)
            state.mark_done(address, args.chain)

            # Print brief result inline so you can watch priorities arrive
            p_icon = priority_icon(record["priority"])
            print(f"         {p_icon}  score={record['score']}  "
                  f"bal={_safe_float(record['balance_eth']):.4f} ETH  "
                  f"age={record['wallet_age_days']}d  "
                  f"flags={record['flag_count']}"
                  + (f"  {_C.RED}mixer={_safe_float(record['to_known_mixer']):.4f} ETH{_C.RESET}"
                     if _safe_float(record['to_known_mixer']) > 0 else ""))

            if i < n:
                time.sleep(args.delay)

    except KeyboardInterrupt:
        print(f"\n\n[!] Interrupted after {len(results)} addresses. "
              f"State saved — re-run to continue.")

    # ── Save triage log ───────────────────────────────────────────
    if not results:
        print("\n[+] No results to save.")
        return

    full_log = save_triage_log(results)
    print(f"\n[+] Triage log updated: {_TRIAGE_LOG}  ({len(full_log)} total records)")

    # ── Print ranked report ───────────────────────────────────────
    reporter = TriageReporter(results, len(to_triage), session_start_ts)
    reporter.print_summary()

    detail_bands = (
        ["CRITICAL", "HIGH", "ELEVATED", "REVIEW", "LOW"]
        if args.show_all
        else ["CRITICAL", "HIGH", "ELEVATED"]
    )
    reporter.print_detail(priority_filter=detail_bands)

    # Elapsed
    elapsed = (datetime.now(timezone.utc) - session_start).total_seconds()
    print(f"  Elapsed    : {elapsed/60:.1f} min  "
          f"({elapsed/len(results):.0f}s avg per address)")
    print(f"  Log        : {_TRIAGE_LOG}\n")


if __name__ == "__main__":
    main()