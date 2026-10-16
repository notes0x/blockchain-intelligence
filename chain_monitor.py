"""
chain_monitor.py
================
Near real-time Ethereum monitoring for blockchain intelligence.
Detects suspected drainer and phishing wallets before they become publicly known.

CHANGE LOG
──────────
2026-06-12  NEW: [VelocityMinEth]   Velocity alerts with < min_eth ETH received
            in the window are suppressed silently (default 0.1, CLI flag
            --velocity-min-eth, set 0 to disable). Filters zero-ETH bots/minters.
2026-06-12  NEW: [AlertLogRotation] chain_monitor_alerts.csv rotates to
            alerts/archive/chain_monitor_alerts_YYYY-MM-DD.csv after 10,000
            rows; a fresh header-only hot file is started.

STEP 1 — Known Address Monitor
    Alert when any address in KNOWN_LABELS matching configured categories transacts.

STEP 2 — Fan-In Detector
    Flag any address receiving from N+ unique wallets within a rolling time window.
    Fan-in is the structural signature of: drainer collection addresses, phishing
    aggregators, structuring hubs, and pre-layering consolidation wallets.

ARCHITECTURE (plugin pattern — each Step adds one detector)
──────────────────────────────────────────────────────────
                 Alchemy WebSocket (newHeads)
                          │
                          ▼
               ChainMonitor._subscribe_new_heads()
                          │
                          ▼  one RPC call per block
               ChainMonitor._process_block()
                  _normalise_tx() for every tx
                          │
       ┌──────────┬──────────┬──────────────┐
       ▼          ▼          ▼              ▼
  KnownAddr   FanInDet  VelocityScorer  SpoofWatcher
  (Step 1)    (Step 2)  (Step 3)        (Step 4)
  .check_block() on identical normalised txs per block
               │                     │
               └──────────┬──────────┘
                          ▼
              ChainMonitor._dispatch_alerts()
                          │
               ┌──────────┴──────────┐
               ▼                     ▼
         AlertLogger            TriageDispatcher
         .log() + print()       .dispatch() [Step 5 stub]

KEY DESIGN PRINCIPLE: each block is fetched EXACTLY ONCE.
All detectors receive identical pre-normalised tx dicts.

Usage
─────
    python chain_monitor.py                              # both steps active
    python chain_monitor.py --steps 1                   # Step 1 only
    python chain_monitor.py --steps 2                   # Step 2 only
    python chain_monitor.py --steps 1 2                 # explicit both
    python chain_monitor.py --fan-in-threshold 3        # lower bar (more sensitive)
    python chain_monitor.py --fan-in-window 30          # 30-min window
    python chain_monitor.py --fan-in-min-eth 0.05       # ignore dust
    python chain_monitor.py --velocity-min-eth 0.05     # Step 1: ignore sub-0.05 ETH txs
    python chain_monitor.py --velocity-min-eth 0        # Step 1: alert on all txs (disable filter)
    python chain_monitor.py --add-address 0xDEAD... --add-label "New Target"
    python chain_monitor.py --catchup-blocks 200
    python chain_monitor.py --poll                      # HTTP polling fallback
    python chain_monitor.py --auto-triage               # run wallet_investigator.py on hits
    python chain_monitor.py --list-watchset             # print Step 1 watchset and exit
    python chain_monitor.py --steps 3                   # Step 3 only
    python chain_monitor.py --velocity-threshold 8      # stricter velocity
    python chain_monitor.py --velocity-max-age 7        # wallets under 7 days only
  python chain_monitor.py --steps 4                   # Spoof token watcher only
  python chain_monitor.py --spoof-min-recipients 5    # stricter Part B threshold

Dependencies
────────────
    pip install websockets web3 python-dotenv pandas requests
"""

# =============================================================================
# CHANGE LOG
# Step 1 — Known address monitor: newHeads WebSocket + per-block set lookup
# Step 2 — Fan-in detector: rolling-window unique-sender counter
#           Architectural change: extracted ChainMonitor orchestrator so every
#           block is fetched once and routed to all registered detector plugins.
#           KnownAddressMonitor now implements BaseDetector (loses its own loop).
#           All Step 1 alert output is unchanged.
# Step 3 — Velocity scorer: flags new wallets (< 30 days) crossing a tx
#           velocity threshold (default: 10 txs in 30 min). Two RPC calls
#           per flagged address (eth_getCode + eth_getBlockByNumber). Validated
#           against @0xUnihax0r drain case (0xF7cFFC27: 0d old, 11 txs/35min,
#           10.2 ETH via contract-call inflows). Adds LIME-colored terminal
#           alert with age, nonce, velocity, and ETH signal fields.
# 2026-06-11 — RpcRetry: boot-time RPC check in ChainMonitor.__init__ now
#           retries 3x with exponential backoff (1s, 2s) before exiting, so a
#           transient network blip at launch no longer kills the monitor.
# =============================================================================

import os
import sys
import json
import time
import asyncio
import argparse
import subprocess
import tempfile
from abc import ABC, abstractmethod
from collections import deque, defaultdict
from datetime import datetime, timedelta, timezone

import pandas as pd
from dotenv import load_dotenv
from web3 import Web3
from monitor_alert_store import lock_alert_log, next_alert_id, ensure_alert_sequence

load_dotenv()

# ─────────────────────────────────────────────────────────────────
# PATH SETUP
# ─────────────────────────────────────────────────────────────────

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

# ─────────────────────────────────────────────────────────────────
# IMPORT FROM WALLET_INVESTIGATOR
# ─────────────────────────────────────────────────────────────────

try:
    from wallet_investigator import KNOWN_LABELS, LabelEnricher
    from watchlist import watchlist as _watchlist
except ImportError as e:
    print(f"[!!] Cannot import from wallet_investigator.py: {e}")
    print(f"     Expected: {_SCRIPT_DIR}/wallet_investigator.py")
    sys.exit(1)

# ─────────────────────────────────────────────────────────────────
# WEBSOCKETS (optional — graceful fallback to HTTP polling)
# ─────────────────────────────────────────────────────────────────

try:
    import websockets as _ws_lib
    _WEBSOCKETS_AVAILABLE = True
except ImportError:
    _ws_lib = None
    _WEBSOCKETS_AVAILABLE = False
    print("[!] websockets not installed — will use HTTP polling fallback.")
    print("    pip install websockets")

# ─────────────────────────────────────────────────────────────────
# CONSTANTS
# ─────────────────────────────────────────────────────────────────

MONITOR_VERSION = "3.0.0-step3"

# ── Step 1 defaults ──────────────────────────────────────────────
DEFAULT_WATCH_CATEGORIES = {"high_risk", "mixer"}

# ── Step 2 defaults ──────────────────────────────────────────────
FAN_IN_DEFAULT_THRESHOLD        = 5
FAN_IN_DEFAULT_WINDOW_MINUTES   = 60
FAN_IN_DEFAULT_MIN_ETH          = 0.01
FAN_IN_DEFAULT_COOLDOWN_MINUTES  = 120
FAN_IN_DEFAULT_MAX_WALLET_AGE_DAYS = 90    # wallets older than this are infrastructure

# ── Step 3 defaults ──────────────────────────────────────────────
VEL_DEFAULT_WINDOW_MINUTES    = 30    # rolling window for velocity count
VEL_DEFAULT_TX_THRESHOLD      = 10    # tx participations to trigger
VEL_DEFAULT_MAX_AGE_DAYS      = 30    # wallets older than this are skipped
VEL_YOUNG_AGE_DAYS            = 7     # threshold for enhanced signals
VEL_DEFAULT_COOLDOWN_MINUTES  = 60    # re-alert cooldown per address
VEL_ETH_RETAIN_THRESHOLD      = 5.0   # ETH retained signal (young wallets)
VEL_INTERNAL_RATIO_THRESHOLD  = 0.6   # contract-call inflow dominance
VEL_HIGH_TX_COUNT             = 50    # total tx count signal (young wallets)
VEL_MAX_NONCE                 = 500   # skip senders with nonce above this
VEL_DEFAULT_MIN_ETH           = 0.1   # NEW: [VelocityMinEth] suppress alerts below this ETH inflow

# ── Step 4 defaults ──────────────────────────────────────────────
SPOOF_DEFAULT_MIN_RECIPIENTS  = 3     # unique recipients to trigger Part B
SPOOF_DEFAULT_WINDOW_MINUTES  = 30    # rolling window for Part B sender tracking
SPOOF_DEFAULT_COOLDOWN_MINUTES = 120  # re-alert cooldown per sender+token

# Major tokens — used for visual similarity check
SPOOF_MAJOR_SYMBOLS = frozenset({
    "ETH", "USDT", "USDC", "BTC", "BNB", "WETH", "DAI",
    "WBTC", "MATIC", "SOL", "ARB", "OP", "LINK", "UNI",
})

# Generic scam names — case-insensitive match against token symbol
SPOOF_SCAM_NAMES = frozenset({
    "erc20", "erc-20", "token", "coin", "airdrop", "reward",
    "free", "claim", "gift", "bonus", "nft", "aidrop",
})

# ERC-20 function selectors (4-byte keccak prefixes, lowercase with 0x)
ERC20_TRANSFER_SEL     = "0xa9059cbb"   # transfer(address,uint256)
ERC20_TRANSFERFROM_SEL = "0x23b872dd"   # transferFrom(address,address,uint256)
ERC20_SYMBOL_SEL       = "0x95d89b41"   # symbol()

# Minimal ERC-20 ABI — only symbol() needed for spoof detection
ERC20_MINIMAL_ABI = [
    {"name": "symbol", "outputs": [{"type": "string"}],
     "stateMutability": "view", "type": "function", "inputs": []},
    {"name": "name",   "outputs": [{"type": "string"}],
     "stateMutability": "view", "type": "function", "inputs": []},
]

# ── Step 5 defaults ──────────────────────────────────────────────
TRIAGE_DEFAULT_MAX_CONCURRENT = 3     # max simultaneous triage processes
TRIAGE_WORKER_TIMEOUT         = 600   # seconds before a stuck worker is force-killed
TRIAGE_WORKER_SCRIPT          = "auto_triage_worker.py"
TRIAGE_REAP_INTERVAL_BLOCKS   = 1     # check for completed processes every N blocks

# Confidence thresholds — when to auto-trigger triage
TRIAGE_CONF_FAN_IN_SENDERS    = 8     # FAN_IN: min unique senders
TRIAGE_CONF_FAN_IN_ETH        = 1.0   # FAN_IN: min ETH received
TRIAGE_CONF_VELOCITY_TX_COUNT = 50    # VELOCITY: max on-chain txs (fresh wallet)
TRIAGE_CONF_VELOCITY_ETH      = 5.0   # VELOCITY: min ETH retained
TRIAGE_CONF_SPOOF_RECIPIENTS  = 5     # SPOOF: min unique recipients

# ── Alert CSV ────────────────────────────────────────────────────────
ALERT_LOG_FILENAME = "chain_monitor_alerts.csv"
ALERT_LOG_ROTATE_ROWS = 10_000        # NEW: [AlertLogRotation] rotate hot CSV after this many rows
ALERT_LOG_ARCHIVE_DIRNAME = "archive" # NEW: [AlertLogRotation] subdir of output_dir for rotated files

# Superset of all Step 1 + Step 2 columns.
# Columns not applicable to an alert_type are written as empty string.
ALERT_COLUMNS = [
    # ── Common ────────────────────────────────────────────────
    "alert_id",
    "timestamp_utc",
    "block_number",
    "alert_type",             # KNOWN_ADDRESS_TRANSACTION | FAN_IN_DETECTED
    "matched_address",        # Step 1: watched addr | Step 2: recipient
    "address_label",
    "address_category",
    "direction",              # "from" or "to"
    "explorer_url",
    "notes",
    # ── Step 1 only ───────────────────────────────────────────
    "counterparty_address",
    "counterparty_label",
    "value_eth",
    "tx_hash",
    # ── Step 2 only ───────────────────────────────────────────
    "unique_sender_count",
    "window_minutes",
    "total_eth_received",
    "senders",                # comma-separated (up to 20)
    "tx_hashes",              # comma-separated (up to 20)
    "first_seen_block",
    # ── Step 3 only ───────────────────────────────────────────
    "wallet_age_days",
    "tx_count_in_window",
    "velocity_window_minutes",
    "eth_received_window",
    "max_nonce",
    "velocity_signals",    # pipe-separated: ETH_GT_5 | INTERNAL_DOM | HIGH_TX_COUNT
    # ── Step 4 only ───────────────────────────────────────────
    "token_symbol",       # suspicious symbol detected (e.g. "EꓔH")
    "token_contract",     # contract address (deployed or used)
    "token_creator",      # deployer (Part A) or active sender (Part B)
    "spoof_reason",       # HOMOGLYPH | SCAM_NAME | VISUAL_SIMILAR (pipe-sep)
    "resembles",          # which major token it looks like
    "recipients",         # pipe-sep recipient list (Part B)
    "recipient_count",    # unique recipients in window (Part B)
    "chain",
]

# ── Transport ────────────────────────────────────────────────────
POLL_INTERVAL_SECONDS = 13
STATE_FILENAME        = "chain_monitor_state.json"


# ─────────────────────────────────────────────────────────────────
# TERMINAL COLORS (ANSI)
# ─────────────────────────────────────────────────────────────────

class _C:
    RESET   = "\033[0m"
    BOLD    = "\033[1m"
    DIM     = "\033[2m"
    RED     = "\033[91m"
    YELLOW  = "\033[93m"
    CYAN    = "\033[96m"
    GREEN   = "\033[92m"
    MAGENTA = "\033[95m"
    WHITE   = "\033[97m"
    BLUE    = "\033[94m"
    ORANGE  = "\033[38;5;208m"
    LIME    = "\033[38;5;118m"
    PURPLE  = "\033[38;5;129m"
    LIME    = "\033[38;5;118m"


# ═══════════════════════════════════════════════════════════════════
# SECTION 1 — SHARED INFRASTRUCTURE
# ═══════════════════════════════════════════════════════════════════

class AlertLogger:
    """
    Handles all alert output: append-mode CSV persistence + ANSI terminal.
    Shared by all detector plugins. Dispatches to the correct print method
    based on alert_type.
    """

    _STEP1_STYLE: dict = {
        "high_risk":  (_C.RED,     "🚨"),
        "mixer":      (_C.MAGENTA, "🌀"),
        "sanctioned": (_C.RED,     "⛔"),
        "cex":        (_C.BLUE,    "🏦"),
        "bridge":     (_C.CYAN,    "🌉"),
    }
    _DEFAULT_STEP1_STYLE = (_C.YELLOW, "⚠️ ")

    def __init__(self, output_dir: str):
        os.makedirs(output_dir, exist_ok=True)
        self.output_dir = output_dir
        self.csv_path   = os.path.join(output_dir, ALERT_LOG_FILENAME)
        self._seq       = 0
        self._rows_in_file = 0  # NEW: [AlertLogRotation] rows in the current hot file
        self._init_csv()

    def _init_csv(self):
        with lock_alert_log(self.csv_path):
            if not os.path.exists(self.csv_path) or os.path.getsize(self.csv_path) == 0:
                pd.DataFrame(columns=ALERT_COLUMNS).to_csv(self.csv_path, index=False)
                print(f"[+] Alert log created  : {self.csv_path}")
            else:
                temp_path = None
                try:
                    existing = pd.read_csv(self.csv_path, dtype=str, keep_default_na=False)
                    if "chain" not in existing.columns:
                        expected_legacy_columns = ALERT_COLUMNS[:-1]
                        if list(existing.columns) != expected_legacy_columns:
                            raise RuntimeError(
                                "Monitor alert CSV schema is not recognized; "
                                "refusing to append rows without preserving its columns"
                            )
                        existing["chain"] = ""
                        with tempfile.NamedTemporaryFile(
                            mode="w",
                            encoding="utf-8",
                            newline="",
                            dir=os.path.dirname(self.csv_path),
                            prefix=".chain-monitor-alerts-",
                            suffix=".csv",
                            delete=False,
                        ) as temp_file:
                            temp_path = temp_file.name
                            existing.to_csv(temp_file, index=False)
                            temp_file.flush()
                            os.fsync(temp_file.fileno())
                        os.replace(temp_path, self.csv_path)
                    elif list(existing.columns) != ALERT_COLUMNS:
                        raise RuntimeError(
                            "Monitor alert CSV columns do not match the current schema"
                        )
                    self._rows_in_file = len(existing)  # NEW: [AlertLogRotation]
                    print(f"[+] Alert log resumed  : {self.csv_path} ({self._rows_in_file} existing)")
                except Exception as exc:
                    if temp_path and os.path.exists(temp_path):
                        os.unlink(temp_path)
                    raise RuntimeError(
                        f"Cannot safely resume monitor alert CSV {self.csv_path}: {exc}"
                    ) from exc
            ensure_alert_sequence(self.csv_path)

    def log(self, alert: dict) -> str:
        """Write one alert row to CSV. Returns the generated alert_id."""
        with lock_alert_log(self.csv_path):
            alert_id = next_alert_id(self.csv_path)
            alert["alert_id"] = alert_id
            row = {col: alert.get(col, "") for col in ALERT_COLUMNS}
            pd.DataFrame([row]).to_csv(self.csv_path, mode="a", header=False, index=False)
            # NEW: [AlertLogRotation] keep the hot file small — archive after N rows
            self._rows_in_file += 1
            if self._rows_in_file >= ALERT_LOG_ROTATE_ROWS:
                self._rotate()
        return alert_id

    def _rotate(self):
        """
        NEW: [AlertLogRotation]
        Rename the hot CSV to {output_dir}/archive/chain_monitor_alerts_YYYY-MM-DD.csv
        and start a fresh header-only hot file. Fail-safe: on any error the hot
        file is left untouched and rotation retries on the next write.
        """
        try:
            archive_dir = os.path.join(self.output_dir, ALERT_LOG_ARCHIVE_DIRNAME)
            os.makedirs(archive_dir, exist_ok=True)
            stamp  = datetime.now(timezone.utc).strftime("%Y-%m-%d")
            target = os.path.join(archive_dir, f"chain_monitor_alerts_{stamp}.csv")
            if os.path.exists(target):
                # second rotation on the same UTC day — disambiguate with time
                stamp  = datetime.now(timezone.utc).strftime("%Y-%m-%d_%H%M%S")
                target = os.path.join(archive_dir, f"chain_monitor_alerts_{stamp}.csv")
            os.replace(self.csv_path, target)
            pd.DataFrame(columns=ALERT_COLUMNS).to_csv(self.csv_path, index=False)
            self._rows_in_file = 0
            print(f"[+] Alert log rotated  : {target}")
        except Exception as exc:
            print(f"[!] Alert log rotation failed (will retry on next write): {exc}")

    def print_alert(self, alert: dict, alert_id: str):
        """Route to the correct print method based on alert_type."""
        atype = alert.get("alert_type", "")
        if atype == "FAN_IN_DETECTED":
            self._print_fan_in(alert, alert_id)
        elif atype == "VELOCITY_ALERT":
            self._print_velocity(alert, alert_id)
        elif atype in ("SPOOF_CONTRACT_DEPLOYED", "SPOOF_TOKEN_SENDER"):
            self._print_spoof(alert, alert_id)
        else:
            self._print_known_address(alert, alert_id)

    def _print_known_address(self, alert: dict, alert_id: str):
        c          = _C
        cat        = alert.get("address_category", "")
        color, ico = self._STEP1_STYLE.get(cat, self._DEFAULT_STEP1_STYLE)
        sep        = f"{color}{c.BOLD}{'─'*62}{c.RESET}"
        direction  = alert.get("direction", "")
        dir_str    = (f"{direction.upper()}  "
                      f"← watched addr {'SENT' if direction == 'from' else 'RECEIVED'}")
        blk        = alert.get("block_number", "")

        print(sep)
        print(f"{ico}  {color}{c.BOLD}[KNOWN ADDRESS ALERT]{c.RESET}  "
              f"{c.DIM}{alert.get('timestamp_utc','')}{c.RESET}")
        print(f"  {c.BOLD}Alert ID   :{c.RESET} {c.WHITE}{alert_id}{c.RESET}")
        print(f"  {c.BOLD}Block      :{c.RESET} {c.CYAN}{blk:,}{c.RESET}  "
              f"{c.DIM}https://etherscan.io/block/{blk}{c.RESET}")
        print(f"  {c.BOLD}Address    :{c.RESET} {color}{alert.get('matched_address','')}{c.RESET}")
        print(f"  {c.BOLD}Label      :{c.RESET} {c.BOLD}{alert.get('address_label','Unknown')}{c.RESET}")
        print(f"  {c.BOLD}Category   :{c.RESET} {color}{cat.upper()}{c.RESET}")
        print(f"  {c.BOLD}Direction  :{c.RESET} {c.YELLOW}{dir_str}{c.RESET}")
        print(f"  {c.BOLD}Counterpty :{c.RESET} {alert.get('counterparty_address','')}  "
              f"{c.DIM}({alert.get('counterparty_label','Unknown')}){c.RESET}")
        print(f"  {c.BOLD}Value      :{c.RESET} {c.GREEN}"
              f"{float(alert.get('value_eth', 0) or 0):.5f} ETH{c.RESET}")
        print(f"  {c.BOLD}Tx Hash    :{c.RESET} {alert.get('tx_hash','')}")
        print(f"  {c.BOLD}Explorer   :{c.RESET} {c.CYAN}{alert.get('explorer_url','')}{c.RESET}")
        if alert.get("notes"):
            print(f"  {c.BOLD}Notes      :{c.RESET} {c.DIM}{alert['notes']}{c.RESET}")
        print(sep)

    def _print_fan_in(self, alert: dict, alert_id: str):
        c         = _C
        color     = c.ORANGE
        blk       = alert.get("block_number", "")
        n_senders = int(alert.get("unique_sender_count", 0) or 0)
        window    = alert.get("window_minutes", "?")
        total_eth = float(alert.get("total_eth_received", 0) or 0)
        avg_eth   = total_eth / n_senders if n_senders else 0
        first_blk = alert.get("first_seen_block", "?")

        # Sender preview: first 3 + "+N more"
        senders_raw = str(alert.get("senders", ""))
        slist       = [s.strip() for s in senders_raw.split(",") if s.strip()]
        if len(slist) <= 3:
            senders_str = "  ".join(slist)
        else:
            senders_str = (
                "  ".join(slist[:3]) +
                f"  {c.DIM}[+{len(slist)-3} more]{c.RESET}"
            )

        top = f"{color}{c.BOLD}╔{'═'*60}╗{c.RESET}"
        bot = f"{color}{c.BOLD}╚{'═'*60}╝{c.RESET}"

        print(top)
        print(f"📡  {color}{c.BOLD}[FAN-IN ALERT]{c.RESET}  "
              f"{c.DIM}{alert.get('timestamp_utc','')}{c.RESET}")
        print(f"  {c.BOLD}Alert ID   :{c.RESET} {c.WHITE}{alert_id}{c.RESET}")
        print(f"  {c.BOLD}Block      :{c.RESET} {c.CYAN}{blk:,}{c.RESET}  "
              f"{c.DIM}https://etherscan.io/block/{blk}{c.RESET}")
        print(f"  {c.BOLD}Recipient  :{c.RESET} "
              f"{color}{alert.get('matched_address','')}{c.RESET}  "
              f"{c.DIM}({alert.get('address_label','Unknown')}){c.RESET}")
        print(f"  {c.BOLD}Sndr Count :{c.RESET} "
              f"{color}{c.BOLD}{n_senders} unique{c.RESET} in {window}-min window  "
              f"{c.DIM}← threshold crossed{c.RESET}")
        print(f"  {c.BOLD}Total ETH  :{c.RESET} {c.GREEN}{total_eth:.5f} ETH{c.RESET}  "
              f"{c.DIM}(avg {avg_eth:.4f} ETH / sender){c.RESET}")
        if isinstance(first_blk, int):
            print(f"  {c.BOLD}First Seen :{c.RESET} block {first_blk:,}")
        else:
            print(f"  {c.BOLD}First Seen :{c.RESET} block {first_blk}")
        print(f"  {c.BOLD}Senders    :{c.RESET} {senders_str}")
        print(f"  {c.BOLD}Explorer   :{c.RESET} "
              f"{c.CYAN}{alert.get('explorer_url','')}{c.RESET}")
        if alert.get("notes"):
            print(f"  {c.BOLD}Notes      :{c.RESET} {c.DIM}{alert['notes']}{c.RESET}")
        print(bot)


    def _print_velocity(self, alert: dict, alert_id: str):
        """
        ╔════════════════════════════════════════════════════════════╗
        ⚡  [VELOCITY ALERT]  2026-05-16 04:39:23 UTC
          Alert ID   : ALERT-000218
          Block      : 25,105,392
          Address    : 0xF7cFFC27...  (Unknown)
          Age        : 0 days  ← wallet is brand new
          Nonce      : 11  (outbound tx count)
          Velocity   : 11 txs in 30-min window  ← threshold crossed
          ETH In     : 10.20000 ETH  (0.00 direct / 10.20 contract-call)
          Signals    : ETH_GT_5 | INTERNAL_DOMINATED
          Explorer   : https://etherscan.io/address/0xF7c...
        ╚════════════════════════════════════════════════════════════╝
        """
        c         = _C
        color     = c.LIME
        blk       = alert.get("block_number", "")
        onchain_tx = alert.get("wallet_age_days", "?")  # on-chain tx count
        tx_count   = alert.get("tx_count_in_window", "?")
        window    = alert.get("velocity_window_minutes", "?")
        eth_in    = float(alert.get("eth_received_window", 0) or 0)
        nonce     = alert.get("max_nonce", "?")
        signals   = str(alert.get("velocity_signals", ""))
        sig_list  = [s.strip() for s in signals.split("|") if s.strip()]

        # On-chain tx count label
        try:
            n = int(onchain_tx)
            if n <= 10:
                age_str = f"{color}{c.BOLD}{n} on-chain txs ← brand new{c.RESET}"
            elif n <= 50:
                age_str = f"{color}{c.BOLD}{n} on-chain txs ← under 50{c.RESET}"
            else:
                age_str = f"{c.YELLOW}{n} on-chain txs{c.RESET}"
        except (ValueError, TypeError):
            age_str = str(onchain_tx)

        top = f"{color}{c.BOLD}╔{'═'*60}╗{c.RESET}"
        bot = f"{color}{c.BOLD}╚{'═'*60}╝{c.RESET}"

        print(top)
        print(f"⚡  {color}{c.BOLD}[VELOCITY ALERT]{c.RESET}  "
              f"{c.DIM}{alert.get('timestamp_utc','')}{c.RESET}")
        print(f"  {c.BOLD}Alert ID   :{c.RESET} {c.WHITE}{alert_id}{c.RESET}")
        print(f"  {c.BOLD}Block      :{c.RESET} {c.CYAN}{blk:,}{c.RESET}  "
              f"{c.DIM}https://etherscan.io/block/{blk}{c.RESET}")
        print(f"  {c.BOLD}Address    :{c.RESET} "
              f"{color}{alert.get('matched_address','')}{c.RESET}  "
              f"{c.DIM}({alert.get('address_label','Unknown')}){c.RESET}")
        print(f"  {c.BOLD}On-chain tx:{c.RESET} {age_str}")
        print(f"  {c.BOLD}Nonce      :{c.RESET} {nonce}  "
              f"{c.DIM}(outbound tx count){c.RESET}")
        print(f"  {c.BOLD}Velocity   :{c.RESET} "
              f"{color}{c.BOLD}{tx_count} txs{c.RESET} in {window}-min window  "
              f"{c.DIM}← threshold crossed{c.RESET}")
        print(f"  {c.BOLD}ETH In     :{c.RESET} {c.GREEN}{eth_in:.5f} ETH{c.RESET}")
        if sig_list:
            print(f"  {c.BOLD}Signals    :{c.RESET} "
                  f"{color}{' | '.join(sig_list)}{c.RESET}")
        print(f"  {c.BOLD}Explorer   :{c.RESET} "
              f"{c.CYAN}{alert.get('explorer_url','')}{c.RESET}")
        if alert.get("notes"):
            print(f"  {c.BOLD}Notes      :{c.RESET} {c.DIM}{alert['notes']}{c.RESET}")
        print(bot)


    def _print_spoof(self, alert: dict, alert_id: str):
        """
        Terminal printer for Step 4 SPOOF_CONTRACT_DEPLOYED and SPOOF_TOKEN_SENDER.

        Part A (SPOOF_CONTRACT_DEPLOYED):
        ╔══════════════════════════════════════════════════════════════╗
        ☠  [SPOOF CONTRACT DEPLOYED]  2026-05-18 11:23:44 UTC
          Alert ID     : ALERT-000312
          Block        : 25,183,441
          Contract     : 0xBAD...      (deployer: 0xABC...)
          Symbol       : EꓔH
          Reason       : HOMOGLYPH
          Resembles    : ETH
          Explorer     : https://etherscan.io/address/0xBAD...
        ╚══════════════════════════════════════════════════════════════╝

        Part B (SPOOF_TOKEN_SENDER):
        ╔══════════════════════════════════════════════════════════════╗
        ☠  [SPOOF TOKEN SENDER]  2026-05-18 11:24:02 UTC
          Alert ID     : ALERT-000313
          Block        : 25,183,447
          Sender       : 0x62ace10c...  (Unknown)
          Token        : EꓔH  (contract: 0xDEAD...)
          Recipients   : 5 unique in 30-min window
          Reason       : HOMOGLYPH
          Explorer     : https://etherscan.io/address/0x62ace10c...
        ╚══════════════════════════════════════════════════════════════╝
        """
        c       = _C
        color   = c.PURPLE
        atype   = alert.get("alert_type", "")
        symbol  = alert.get("token_symbol", "?")
        reason  = alert.get("spoof_reason", "")
        resem   = alert.get("resembles", "")
        creator = alert.get("token_creator", "")
        contract= alert.get("token_contract", "")
        addr    = alert.get("matched_address", "")
        blk     = alert.get("block_number", "")
        n_recip = alert.get("recipient_count", "")
        recips  = alert.get("recipients", "")

        top = f"{color}{c.BOLD}╔{'═'*60}╗{c.RESET}"
        bot = f"{color}{c.BOLD}╚{'═'*60}╝{c.RESET}"

        if atype == "SPOOF_CONTRACT_DEPLOYED":
            label = "SPOOF CONTRACT DEPLOYED"
            icon  = "☠ "
        else:
            label = "SPOOF TOKEN SENDER"
            icon  = "☠ "

        print(top)
        print(f"{icon} {color}{c.BOLD}[{label}]{c.RESET}  "
              f"{c.DIM}{alert.get('timestamp_utc','')}{c.RESET}")
        print(f"  {c.BOLD}Alert ID     :{c.RESET} {c.WHITE}{alert_id}{c.RESET}")
        print(f"  {c.BOLD}Block        :{c.RESET} {c.CYAN}{blk:,}{c.RESET}  "
              f"{c.DIM}https://etherscan.io/block/{blk}{c.RESET}")

        if atype == "SPOOF_CONTRACT_DEPLOYED":
            print(f"  {c.BOLD}Contract     :{c.RESET} "
                  f"{color}{contract}{c.RESET}")
            if creator:
                print(f"  {c.BOLD}Deployer     :{c.RESET} {c.DIM}{creator}{c.RESET}")
        else:
            print(f"  {c.BOLD}Sender       :{c.RESET} "
                  f"{color}{addr}{c.RESET}  "
                  f"{c.DIM}({alert.get('address_label','Unknown')}){c.RESET}")
            print(f"  {c.BOLD}Token        :{c.RESET} "
                  f"{color}{c.BOLD}{symbol}{c.RESET}  "
                  f"{c.DIM}(contract: {contract}){c.RESET}")
            if n_recip:
                print(f"  {c.BOLD}Recipients   :{c.RESET} "
                      f"{color}{n_recip} unique{c.RESET} in window")
                if recips:
                    parts = [r.strip() for r in recips.split("|") if r.strip()]
                    shown = "  ".join(parts[:3])
                    extra = f"  [+{len(parts)-3} more]" if len(parts) > 3 else ""
                    print(f"               {c.DIM}{shown}{extra}{c.RESET}")

        print(f"  {c.BOLD}Symbol       :{c.RESET} "
              f"{color}{c.BOLD}{symbol}{c.RESET}")
        print(f"  {c.BOLD}Reason       :{c.RESET} "
              f"{color}{reason}{c.RESET}")
        if resem:
            print(f"  {c.BOLD}Resembles    :{c.RESET} {c.YELLOW}{resem}{c.RESET}")
        print(f"  {c.BOLD}Explorer     :{c.RESET} "
              f"{c.CYAN}{alert.get('explorer_url','')}{c.RESET}")
        if alert.get("notes"):
            print(f"  {c.BOLD}Notes        :{c.RESET} {c.DIM}{alert['notes']}{c.RESET}")
        print(bot)


    def _print_spoof(self, alert: dict, alert_id: str):
        """
        Terminal output for Step 4 alerts.

        SPOOF_CONTRACT_DEPLOYED:
        ╔════════════════════════════════════════════════════════════╗
        🪙  [SPOOF TOKEN DEPLOYED]  2026-05-16 04:39:23 UTC
          Alert ID   : ALERT-000301
          Block      : 25,105,392
          Contract   : 0xDeployed...  (new ERC-20)
          Creator    : 0xOperator...
          Symbol     : EꓔH
          Reason     : HOMOGLYPH
          Resembles  : ETH
          Explorer   : https://etherscan.io/address/0xDeployed...
        ╚════════════════════════════════════════════════════════════╝

        SPOOF_TOKEN_SENDER:
        ╔════════════════════════════════════════════════════════════╗
        🪙  [SPOOF TOKEN SENDER]  2026-05-16 04:39:23 UTC
          Alert ID   : ALERT-000302
          Block      : 25,105,392
          Sender     : 0x62ace10c...  (Unknown)
          Token      : 0xTokenAddr... (symbol: EꓔH)
          Reason     : HOMOGLYPH
          Recipients : 5 unique in 30-min window
          Explorer   : https://etherscan.io/address/0x62ace10c...
        ╚════════════════════════════════════════════════════════════╝
        """
        c        = _C
        color    = c.PURPLE
        atype    = alert.get("alert_type", "")
        is_deploy = atype == "SPOOF_CONTRACT_DEPLOYED"

        symbol   = alert.get("token_symbol", "?")
        contract = alert.get("token_contract", "")
        creator  = alert.get("token_creator", "")
        reason   = alert.get("spoof_reason", "")
        resembles= alert.get("resembles", "")
        rec_count= alert.get("recipient_count", "")
        blk      = alert.get("block_number", "")
        try:
            blk = f"{int(blk):,}"
        except Exception:
            pass

        label    = "SPOOF TOKEN DEPLOYED" if is_deploy else "SPOOF TOKEN SENDER"
        icon     = "🪙 "

        top = f"{color}{c.BOLD}╔{'═'*60}╗{c.RESET}"
        bot = f"{color}{c.BOLD}╚{'═'*60}╝{c.RESET}"

        print(top)
        print(f"{icon} {color}{c.BOLD}[{label}]{c.RESET}  "
              f"{c.DIM}{alert.get('timestamp_utc','')}{c.RESET}")
        print(f"  {c.BOLD}Alert ID   :{c.RESET} {c.WHITE}{alert_id}{c.RESET}")
        print(f"  {c.BOLD}Block      :{c.RESET} {c.CYAN}{blk}{c.RESET}  "
              f"{c.DIM}https://etherscan.io/block/{alert.get('block_number','')}{c.RESET}")

        if is_deploy:
            print(f"  {c.BOLD}Contract   :{c.RESET} {color}{contract}{c.RESET}  "
                  f"{c.DIM}(new ERC-20){c.RESET}")
            print(f"  {c.BOLD}Creator    :{c.RESET} {c.YELLOW}{creator}{c.RESET}")
        else:
            matched = alert.get("matched_address", "")
            addr_label = alert.get("address_label", "Unknown")
            print(f"  {c.BOLD}Sender     :{c.RESET} {color}{matched}{c.RESET}  "
                  f"{c.DIM}({addr_label}){c.RESET}")
            print(f"  {c.BOLD}Token      :{c.RESET} {c.CYAN}{contract}{c.RESET}  "
                  f"{c.DIM}(symbol: {symbol}){c.RESET}")

        print(f"  {c.BOLD}Symbol     :{c.RESET} {color}{c.BOLD}{symbol}{c.RESET}")

        reason_parts = [r.strip() for r in reason.split("|") if r.strip()]
        print(f"  {c.BOLD}Reason     :{c.RESET} {color}{' | '.join(reason_parts)}{c.RESET}")

        if resembles:
            print(f"  {c.BOLD}Resembles  :{c.RESET} {c.YELLOW}{resembles}{c.RESET}")

        if not is_deploy and rec_count:
            window = alert.get("velocity_window_minutes",
                               SPOOF_DEFAULT_WINDOW_MINUTES)
            print(f"  {c.BOLD}Recipients :{c.RESET} "
                  f"{color}{c.BOLD}{rec_count} unique{c.RESET} in {window}-min window")
            recs = alert.get("recipients", "")
            if recs:
                rec_list = [r.strip() for r in str(recs).split("|") if r.strip()][:3]
                for r in rec_list:
                    print(f"             {c.DIM}{r}{c.RESET}")

        print(f"  {c.BOLD}Explorer   :{c.RESET} "
              f"{c.CYAN}{alert.get('explorer_url','')}{c.RESET}")
        if alert.get("notes"):
            print(f"  {c.BOLD}Notes      :{c.RESET} {c.DIM}{alert['notes']}{c.RESET}")
        print(bot)


class StateManager:
    """Persists last processed block number to JSON across restarts."""

    def __init__(self, state_dir: str):
        self._path = os.path.join(state_dir, STATE_FILENAME)

    def load(self) -> dict:
        if os.path.exists(self._path):
            try:
                with open(self._path) as f:
                    return json.load(f)
            except Exception:
                pass
        return {}

    def save(self, last_block: int):
        with open(self._path, "w") as f:
            json.dump({
                "last_processed_block": last_block,
                "last_updated": datetime.now(timezone.utc).isoformat(),
            }, f, indent=2)

    @property
    def last_block(self):
        return self.load().get("last_processed_block")


def _safe_float(val) -> float:
    """Safely coerce a value to float, returning 0.0 on failure."""
    try:
        return float(val) if val not in (None, "", "nan") else 0.0
    except (ValueError, TypeError):
        return 0.0


class TriageDispatcher:
    """
    Step 5 — Fire-and-forget auto-triage via subprocess.

    DESIGN
    ──────
    The monitoring loop must never block. WalletInvestigator.investigate()
    takes 20-120 seconds per address (paginated Etherscan calls, graph
    construction, PDF export). Running it inline would stall block
    processing, missing real-time alerts.

    Solution: subprocess.Popen with stdout=PIPE. The parent process
    continues monitoring. A lightweight reap loop (_reap_finished) harvests
    completed processes on every dispatch() call and after each block.

    PROCESS LIFECYCLE
    ─────────────────
        1. dispatch(alert) called by _process_block
        2. Confidence gate: does this alert meet the threshold?
           If not → drop silently (no log, no subprocess)
        3. Dedup gate: has this address been queued this session?
           If yes → drop (one investigation per address)
        4. Concurrency gate: is the pool at max_concurrent?
           If yes → queue in _pending deque, retry on next reap cycle
        5. Spawn subprocess: auto_triage_worker.py <address> ...
           stdout=PIPE so we can read the JSON result line
        6. _reap_finished() polls all active Popens without blocking
           (poll(), not wait()). Completed processes → read stdout →
           parse JSON result → log to CSV → notify terminal if HIGH+.

    RESULT CAPTURE
    ──────────────
    auto_triage_worker.py prints one JSON line as its last stdout line:
        {"address": "0x...", "score": 75, "priority": "HIGH", ...}
    The parent reads this after the process exits. The worker also writes
    to triage/auto_triage_results.csv and triage/triage_log.csv directly
    (using file-level locking for safe concurrent writes).

    CONCURRENCY MODEL
    ─────────────────
    max_concurrent (default: 3) prevents hammering Etherscan API.
    Etherscan free tier: 5 req/sec. wallet_investigator.py uses ~1 req/sec
    per instance. 3 concurrent = ~3 req/sec, safely within free tier limits.
    Excess alerts go into _pending deque (FIFO). Processed as slots open.

    DEDUPLICATION
    ─────────────
    _queued set: address → never investigated twice in a session.
    This is intentional — if the same address appears in 10 FAN_IN alerts
    over 6 hours, we investigate it once and the result covers all alerts.
    """

    def __init__(
        self,
        script_dir:     str,
        output_dir:     str,
        enabled:        bool = False,
        max_concurrent: int  = TRIAGE_DEFAULT_MAX_CONCURRENT,
        chain:          str  = "ethereum",
    ):
        self._worker      = os.path.join(script_dir, TRIAGE_WORKER_SCRIPT)
        self._output_dir  = output_dir
        self._enabled     = enabled
        self._max_conc    = max_concurrent
        self._chain       = chain

        # Dedup: addresses investigated this session
        self._queued: set = set()

        # Active subprocesses: list of (Popen, address, alert_id, start_time)
        self._active: list = []

        # Overflow queue: alerts waiting for a free slot
        self._pending: deque = deque()

        # Counters
        self._dispatched  = 0
        self._completed   = 0
        self._high_hits   = 0
        self._dropped     = 0   # didn't meet confidence threshold

        if enabled:
            if not os.path.exists(self._worker):
                print(f"  [Step 5] WARNING: worker not found at {self._worker}")
                print(f"           Auto-triage will be disabled.")
                self._enabled = False
            else:
                print(f"  [Step 5] TriageDispatcher: "
                      f"max_concurrent={max_concurrent}  chain={chain}  "
                      f"worker={TRIAGE_WORKER_SCRIPT}")

    # ── Public interface ─────────────────────────────────────────

    def dispatch(self, alert: dict, alert_id: str):
        """
        Evaluate confidence gate and enqueue alert for triage if it passes.
        Called by _process_block for every alert fired by any detector.

        Parameters
        ----------
        alert    : full alert dict (keys from ALERT_COLUMNS)
        alert_id : e.g. "ALERT-000182"
        """
        if not self._enabled:
            return

        # Reap any completed processes first (maintain accurate slot count)
        self._reap_finished()

        address = alert.get("matched_address", "").lower().strip()
        if not address or not address.startswith("0x"):
            return

        # ── Dedup gate ────────────────────────────────────────────
        if address in self._queued:
            return

        # ── Confidence gate ───────────────────────────────────────
        if not self._meets_threshold(alert):
            self._dropped += 1
            return

        self._queued.add(address)

        # ── Slot gate ─────────────────────────────────────────────
        if len(self._active) >= self._max_conc:
            self._pending.append((alert, alert_id))
            print(f"  {_C.DIM}[Step 5] Queued (pool full {len(self._active)}/{self._max_conc})"
                  f": {address[:12]}...  {alert_id}{_C.RESET}")
            return

        self._spawn(address, alert_id, alert.get("alert_type", ""))

    def reap(self):
        """
        Called periodically by ChainMonitor (every TRIAGE_REAP_INTERVAL_BLOCKS).
        Harvests completed processes and drains the pending queue.
        """
        if not self._enabled:
            return
        self._reap_finished()

    def stats(self) -> dict:
        return {
            "dispatched":  self._dispatched,
            "active":      len(self._active),
            "pending":     len(self._pending),
            "completed":   self._completed,
            "high_hits":   self._high_hits,
            "dropped":     self._dropped,
        }

    # ── Internal helpers ─────────────────────────────────────────

    def _meets_threshold(self, alert: dict) -> bool:
        """
        Confidence gate: return True if this alert is high-confidence
        enough to warrant automatic triage.

        Rules (any one must pass):
            KNOWN_ADDRESS_TRANSACTION:  always triage
            FAN_IN_DETECTED:            senders >= 8  AND  eth >= 1.0
            VELOCITY_ALERT:             on-chain tx count <= 50 (fresh wallet)
                                        AND eth_in >= 5.0
            SPOOF_TOKEN_SENDER:         recipient_count >= 5
            SPOOF_CONTRACT_DEPLOYED:    always triage (rare, always interesting)

        Rationale:
            Low-confidence alerts (5 senders, 0.1 ETH) are noisy and
            would exhaust the Etherscan free tier. These thresholds match
            the analyst workflow: you'd manually investigate addresses
            with these characteristics.
        """
        atype = alert.get("alert_type", "")

        if atype == "KNOWN_ADDRESS_TRANSACTION":
            return True   # Step 1 alerts are always high-confidence

        if atype == "FAN_IN_DETECTED":
            senders = int(alert.get("unique_sender_count") or 0)
            eth     = _safe_float(alert.get("total_eth_received"))
            return senders >= TRIAGE_CONF_FAN_IN_SENDERS and eth >= TRIAGE_CONF_FAN_IN_ETH

        if atype == "VELOCITY_ALERT":
            tx_count = int(alert.get("wallet_age_days") or 9999)   # stores onchain tx count
            eth_in   = _safe_float(alert.get("eth_received_window"))
            return tx_count <= TRIAGE_CONF_VELOCITY_TX_COUNT and eth_in >= TRIAGE_CONF_VELOCITY_ETH

        if atype == "SPOOF_TOKEN_SENDER":
            recipients = int(alert.get("recipient_count") or 0)
            return recipients >= TRIAGE_CONF_SPOOF_RECIPIENTS

        if atype == "SPOOF_CONTRACT_DEPLOYED":
            return True   # rare events, always worth investigating

        return False

    def _spawn(self, address: str, alert_id: str, alert_type: str):
        """
        Launch auto_triage_worker.py as a non-blocking subprocess.
        stdout=PIPE so we can read the JSON result after the process exits.
        stderr goes to DEVNULL — worker writes errors there for cleanliness.
        """
        cmd = [
            sys.executable, "-u", self._worker,
            address, alert_id, alert_type,
            self._output_dir,
            self._chain,
        ]
        try:
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                cwd=_SCRIPT_DIR,
            )
            self._active.append((proc, address, alert_id, time.time()))
            self._dispatched += 1
            print(f"  {_C.CYAN}[Step 5]{_C.RESET} "
                  f"Auto-triage → {address[:16]}...  "
                  f"{alert_id}  [{alert_type}]  "
                  f"(active: {len(self._active)}/{self._max_conc})")
        except Exception as e:
            print(f"  [!!] Step 5 spawn failed for {address}: {e}")
            self._queued.discard(address)   # allow retry

    def _reap_finished(self):
        """
        Non-blocking harvest of completed subprocesses.
        Reads result JSON, logs terminal notification for HIGH+ scores,
        then drains pending queue into freed slots.
        """
        still_running = []
        for proc, address, alert_id, start_ts in self._active:
            elapsed = time.time() - start_ts

            # Timeout guard: kill workers stuck beyond TRIAGE_WORKER_TIMEOUT.
            # Root cause: investigate() fills the 64KB stdout pipe buffer,
            # blocking print(); proc.poll() never returns None → eternal hang.
            if elapsed > TRIAGE_WORKER_TIMEOUT:
                print(
                    f"  [!!] Step 5 timeout ({elapsed:.0f}s > {TRIAGE_WORKER_TIMEOUT}s) "
                    f"— killing stuck worker {alert_id} ({address[:16]}...)"
                )
                try:
                    proc.kill()
                except Exception:
                    pass
                self._completed += 1
                continue

            ret = proc.poll()  # None = still running, int = exit code
            if ret is None:
                still_running.append((proc, address, alert_id, start_ts))
                continue

            # Process finished — harvest result
            self._completed += 1
            duration = time.time() - start_ts

            result = self._read_result(proc, address, alert_id, duration)
            if result:
                self._notify_if_high(result, duration)

        self._active = still_running

        # Drain pending queue into freed slots
        while self._pending and len(self._active) < self._max_conc:
            pending_alert, pending_aid = self._pending.popleft()
            pending_addr = pending_alert.get("matched_address", "").lower()
            pending_type = pending_alert.get("alert_type", "")
            self._spawn(pending_addr, pending_aid, pending_type)

    def _read_result(
        self,
        proc:     "subprocess.Popen",
        address:  str,
        alert_id: str,
        duration: float,
    ) -> dict | None:
        """
        Read the JSON result line from a completed worker process.
        The worker prints exactly one JSON line as its last stdout output.
        Returns the parsed dict or None if parsing fails.
        """
        try:
            raw_out, _ = proc.communicate(timeout=5)
            if not raw_out:
                return None
            # Find the last non-empty line (the JSON result)
            lines = raw_out.decode("utf-8", errors="replace").strip().splitlines()
            for line in reversed(lines):
                line = line.strip()
                if line.startswith("{"):
                    return json.loads(line)
        except Exception:
            pass
        return None

    def _notify_if_high(self, result: dict, duration: float):
        """
        Print a prominent terminal notification when a completed triage
        returns a HIGH or CRITICAL score. This is the analyst's cue to
        immediately investigate the address.
        """
        priority = result.get("priority", "LOW")
        score    = result.get("score",    0)
        address  = result.get("address",  "")
        alert_id = result.get("alert_id", "")
        flags    = result.get("flags",    [])

        if score < 50:   # HIGH threshold from triage_alerts.py
            return

        self._high_hits += 1
        c     = _C
        color = c.RED if priority == "CRITICAL" else c.ORANGE
        band  = "🔴 CRITICAL" if priority == "CRITICAL" else "🔴 HIGH"

        print(f"\n{color}{c.BOLD}{'╔' + '═'*60 + '╗'}{c.RESET}")
        print(f"{color}{c.BOLD}  ⚠  AUTO-TRIAGE HIT — {band}  (score={score}){c.RESET}")
        print(f"{color}{c.BOLD}{'╠' + '═'*60 + '╣'}{c.RESET}")
        print(f"  {c.BOLD}Alert    :{c.RESET} {alert_id}")
        print(f"  {c.BOLD}Address  :{c.RESET} {color}{address}{c.RESET}")
        print(f"  {c.BOLD}Score    :{c.RESET} {color}{c.BOLD}{score}{c.RESET}")
        print(f"  {c.BOLD}Priority :{c.RESET} {color}{c.BOLD}{priority}{c.RESET}")
        if flags:
            print(f"  {c.BOLD}Flags    :{c.RESET} {color}{' | '.join(flags[:5])}{c.RESET}")
        print(f"  {c.BOLD}Duration :{c.RESET} {duration:.0f}s")
        print(f"  {c.BOLD}Explore  :{c.RESET} {c.CYAN}https://etherscan.io/address/{address}{c.RESET}")
        print(f"  {c.BOLD}Command  :{c.RESET} python wallet_investigator.py {address} ethereum")
        print(f"{color}{c.BOLD}{'╚' + '═'*60 + '╝'}{c.RESET}\n")


# ═══════════════════════════════════════════════════════════════════
# SECTION 2 — BASE DETECTOR (plugin interface)
# ═══════════════════════════════════════════════════════════════════

class BaseDetector(ABC):
    """
    Abstract base class for all chain_monitor detector plugins.

    CONTRACT
    ────────
    Receives per check_block():
        block_number : int
        txs          : list[dict]   pre-normalised by ChainMonitor._normalise_tx()
        block_ts     : datetime     UTC timestamp of the block

    Returns:
        list[dict]   zero or more alert dicts (keys from ALERT_COLUMNS)

    Rules:
        - MUST NOT make any RPC calls (that is ChainMonitor's job)
        - MUST NOT raise exceptions (catch internally and return [])
        - MAY be stateful (rolling windows, deduplication sets, etc.)
    """

    @property
    @abstractmethod
    def name(self) -> str: ...

    @abstractmethod
    def check_block(
        self,
        block_number: int,
        txs:          list,
        block_ts:     datetime,
    ) -> list: ...


# ═══════════════════════════════════════════════════════════════════
# SECTION 3 — STEP 1: KNOWN ADDRESS MONITOR
# ═══════════════════════════════════════════════════════════════════

class KnownAddressMonitor(BaseDetector):
    """
    Step 1 — Known address monitor.

    Watches a set of addresses derived from KNOWN_LABELS (filtered by
    category) and alerts whenever any of them appears as `from` or `to`
    in a confirmed block transaction.

    ARCHITECTURAL CHANGE FROM v1.0
    ──────────────────────────────
    KnownAddressMonitor no longer owns the WebSocket or run loop — those
    live in ChainMonitor so all detectors share one block stream.
    The public interface is now check_block(). Alert output is unchanged.

    WATCHSET LOOKUP
    ───────────────
    frozenset membership test is O(1). A typical mainnet block has ~200 txs
    × 2 addresses = ~400 lookups per block. Even with a 500-address watchset
    this runs in microseconds — no bottleneck.
    """

    name = "KNOWN_ADDRESS_MONITOR"

    def __init__(
        self,
        watch_categories: set      = None,
        extra_watchlist:  dict     = None,
        enricher:         LabelEnricher = None,
        min_eth_value:    float    = 0.0,
    ):
        self.watch_categories = watch_categories or DEFAULT_WATCH_CATEGORIES
        self._watchdict       = self._build_watchdict(extra_watchlist)
        self._watchset        = frozenset(self._watchdict.keys())
        self._enricher        = enricher or LabelEnricher()
        self._seen_txhashes   = deque(maxlen=10_000)
        self._min_eth_value   = min_eth_value
        if min_eth_value > 0:
            print(f"  [Step 1] Noise filter active: suppressing alerts below {min_eth_value} ETH")
            print(f"           (watchlist addresses exempt — always alert)")

    def _build_watchdict(self, extra):
        wdict = {
            addr.lower(): info
            for addr, info in KNOWN_LABELS.items()
            if info.get("category") in self.watch_categories
        }
        if extra:
            for addr, info in extra.items():
                wdict[addr.lower()] = info
        # Inject watchlist entries — tagged so sync_watchlist() can diff them
        wl_entries = _watchlist.get_all(chain="ethereum")
        for addr, info in wl_entries.items():
            if addr not in wdict:
                wdict[addr] = {**info, "_from_watchlist": True}
        if wl_entries:
            print(f"  [Step 1] Watchlist: {len(wl_entries)} watched address(es) injected")

        counts = {}
        for info in wdict.values():
            c = info.get("category", "?")
            counts[c] = counts.get(c, 0) + 1
        print(f"  [Step 1] Watchset: {len(wdict)} addresses | {dict(sorted(counts.items()))}")
        return wdict

    def add_address(self, address: str, label: str = "Manual Watch",
                    category: str = "high_risk"):
        addr = address.lower()
        self._watchdict[addr] = {"label": label, "category": category}
        self._watchset = frozenset(self._watchdict.keys())

    def remove_address(self, address: str) -> bool:
        """Remove an address from the watchset. Returns True if it was present."""
        addr = address.lower()
        if addr not in self._watchdict:
            return False
        del self._watchdict[addr]
        self._watchset = frozenset(self._watchdict.keys())
        return True

    def sync_watchlist(self, wl) -> int:
        """
        Hot-reload: diff watchlist.json against current _watchdict entries that
        originated from the watchlist (tagged _from_watchlist=True).
        Returns the number of changes (adds + removes).
        """
        current_wl_addrs = {
            addr for addr, info in self._watchdict.items()
            if info.get("_from_watchlist")
        }
        new_entries = wl.get_all(chain="ethereum")   # dict addr -> info
        new_set     = set(new_entries.keys())
        changes     = 0

        # Additions
        for addr, info in new_entries.items():
            if addr not in self._watchdict:
                self._watchdict[addr] = {**info, "_from_watchlist": True}
                print(
                    f"\n  {_C.CYAN}[WATCHLIST HOT-RELOAD]{_C.RESET} "
                    f"Added  {addr}  ({info.get('label', '')})"
                )
                changes += 1

        # Removals
        for addr in current_wl_addrs - new_set:
            del self._watchdict[addr]
            print(
                f"\n  {_C.CYAN}[WATCHLIST HOT-RELOAD]{_C.RESET} "
                f"Removed {addr}"
            )
            changes += 1

        if changes:
            self._watchset = frozenset(self._watchdict.keys())
            print(
                f"  [Step 1] Watchset updated: {len(self._watchdict)} addresses "
                f"({changes} change{'s' if changes != 1 else ''})"
            )

        return changes

    def watchset_size(self) -> int:
        return len(self._watchset)

    def check_block(self, block_number: int, txs: list, block_ts: datetime) -> list:
        """
        Scan all txs for watchset matches. O(1) per tx via frozenset.

        "from" match is checked before "to" because a watched address
        sending a tx is higher-signal (active use) than receiving one.
        """
        alerts = []
        ts_str = block_ts.strftime("%Y-%m-%d %H:%M:%S UTC")

        for tx in txs:
            tx_hash   = tx.get("hash", "")
            if not tx_hash or tx_hash in self._seen_txhashes:
                continue

            from_addr = tx.get("from", "")
            to_addr   = tx.get("to",   "")

            matched_addr = None
            direction    = None
            counterparty = None

            if from_addr in self._watchset:
                matched_addr, direction, counterparty = from_addr, "from", to_addr
            elif to_addr in self._watchset:
                matched_addr, direction, counterparty = to_addr, "to", from_addr

            if not matched_addr:
                continue

            self._seen_txhashes.append(tx_hash)
            info = self._watchdict[matched_addr]

            # Velocity noise filter — suppress sub-threshold ETH alerts.
            # Watchlist addresses (_from_watchlist=True) are always exempt:
            # the whole point of the watchlist is elevated sensitivity.
            if self._min_eth_value > 0 and not info.get("_from_watchlist"):
                if tx.get("value_eth", 0.0) < self._min_eth_value:
                    continue

            alerts.append({
                "timestamp_utc":        ts_str,
                "block_number":         block_number,
                "alert_type":           "KNOWN_ADDRESS_TRANSACTION",
                "matched_address":      matched_addr,
                "address_label":        info.get("label", "Unknown"),
                "address_category":     info.get("category", "unknown"),
                "direction":            direction,
                "counterparty_address": counterparty,
                "counterparty_label":   self._get_label(counterparty),
                "value_eth":            f"{tx.get('value_eth', 0.0):.5f}",
                "tx_hash":              tx_hash,
                "explorer_url":         f"https://etherscan.io/tx/{tx_hash}",
                "notes": (
                    f"block={block_number}  gas={tx.get('gas',0)}  "
                    f"nonce={tx.get('nonce',0)}  "
                    f"gasPrice_gwei={tx.get('gas_price_gwei',0.0):.1f}"
                ),
            })

        return alerts

    def _get_label(self, address: str) -> str:
        r = self._enricher.lookup(address)
        return r.get("label") or ""


# ═══════════════════════════════════════════════════════════════════
# SECTION 4 — STEP 2: FAN-IN DETECTOR
# ═══════════════════════════════════════════════════════════════════

class FanInDetector(BaseDetector):
    """
    Step 2 — Fan-in detector.

    WHAT IS FAN-IN?
    ───────────────
    Fan-in: many wallets all sending to the same address within a short
    time window. Normal exchange fan-in is excluded (all KNOWN_LABELS
    addresses are in exclude_set). What remains is:

        Drainer collection wallets  — multiple victims funneling assets
            to one aggregation address before layering begins
        Phishing aggregators        — users tricked into approve/transfer
            calls that all route to one recipient
        Structuring hubs            — multiple source wallets consolidating
            before crossing an exchange threshold
        New mixer entry points      — an unknown protocol attracting
            deposits from many wallets simultaneously

    The distinguishing features from legitimate exchange fan-in:
        ✦ Recipient is UNLABELLED (not in KNOWN_LABELS)
        ✦ Senders are also small/unlabelled wallets
        ✦ Time window is SHORT (< 2 hours)
        ✦ Amounts may be suspiciously uniform (structuring pattern)

    ALGORITHM
    ─────────
    Core data structure:
        _inbound_log: defaultdict(deque)
        _inbound_log[recipient] = deque of 5-tuples:
            (block_ts, sender, value_eth, tx_hash, block_number)
        Entries are appended in chronological order.

    Per block (Phase 1 — Ingest):
        For each qualifying tx (to not excluded, value >= min_eth):
            append to _inbound_log[to_addr]
            mark to_addr as "touched this block"

    Per block (Phase 2 — Check touched recipients):
        For each touched recipient:
            pop expired entries from deque front (O(k_expired) amortised)
            count unique senders in remaining window
            if count >= threshold AND not in cooldown: fire alert

    Per gc_interval blocks (Phase 3 — GC):
        Sweep entire _inbound_log, prune empty deques
        Prune stale cooldown entries

    COMPLEXITY
    ──────────
    Phase 1: O(B) where B = txs per block (~200 on mainnet)
    Phase 2: O(K) per touched recipient (K = entries in window)
             Amortised O(1) per entry over its lifetime
    Phase 3: O(R) where R = total unique recipients tracked

    Memory steady state (default settings, mainnet):
        ~100 qualifying txs/min → ~6,000 entries over 60-min window
        ~1,000 unique recipients active at any time
        ~150 bytes per 5-tuple entry → ~900 KB total. Well within free-tier.

    EXCLUSION LOGIC
    ───────────────
    exclude_set = frozenset of ALL KNOWN_LABELS addresses (any category).
    This ensures Uniswap, Aave, Tornado Cash, bridges etc. are never
    treated as suspicious fan-in recipients. Step 1 already handles
    the known-bad-actor case for those addresses.

    FALSE POSITIVE MANAGEMENT
    ─────────────────────────
    Common FPs and mitigations:

        NFT mint contracts   → `--fan-in-min-eth 0.05` (mints often send
                               gas + low ETH; larger mints use token transfers)
        Airdrop claims       → same min_eth tuning; claims are usually dust
        New DEX contracts    → will appear in KNOWN_LABELS quickly; accept
                               1-day window of FPs for fresh deployments
        Gas station wallets  → raise threshold to 8+ (gas stations get
                               many small deposits but usually not 5+
                               unique wallets in an hour)

    Cross-signal validation (best FP filter):
        Fan-in + Step 1 match for same address = very high confidence
        Fan-in + Step 3 (new wallet) = high confidence
        Fan-in alone = medium confidence, requires manual review
    """

    name = "FAN_IN_DETECTOR"
    _MAX_SENDERS_IN_ALERT = 20

    # Categories in KNOWN_LABELS treated as infrastructure — always excluded
    _INFRA_CATEGORIES = {"cex", "defi", "bridge", "infrastructure"}

    # High-volume auto-suppress threshold: EOAs receiving from this many unique
    # senders in one window are almost certainly protocols or exchange hot wallets.
    # Drainers rarely command 50+ victim wallets simultaneously.
    HIGH_VOLUME_THRESHOLD = 50

    def __init__(
        self,
        threshold:        int   = FAN_IN_DEFAULT_THRESHOLD,
        window_minutes:   int   = FAN_IN_DEFAULT_WINDOW_MINUTES,
        min_eth:          float = FAN_IN_DEFAULT_MIN_ETH,
        cooldown_minutes: int   = FAN_IN_DEFAULT_COOLDOWN_MINUTES,
        exclude_set:      frozenset = None,
        enricher:         LabelEnricher = None,
        rpc_url:             str   = None,
        output_dir:          str   = "./alerts",
        extra_excludes:      set   = None,
        etherscan_api_key:   str   = None,
        max_wallet_age_days: int   = FAN_IN_DEFAULT_MAX_WALLET_AGE_DAYS,
    ):
        self._threshold  = threshold
        self._window_min = window_minutes
        self._window_td  = timedelta(minutes=window_minutes)
        self._min_eth    = min_eth
        self._cooldown   = timedelta(minutes=cooldown_minutes)
        self._exclude    = exclude_set or frozenset()
        self._enricher   = enricher or LabelEnricher()
        self._output_dir = output_dir

        # ── Web3 provider for EOA classification ─────────────────
        if rpc_url:
            self._w3 = Web3(Web3.HTTPProvider(rpc_url, request_kwargs={"timeout": 10}))
        else:
            self._w3 = None
            print("  [Step 2] WARNING: rpc_url not provided — EOA filtering disabled.")

        # ── EOA classification caches ─────────────────────────────
        self._known_contracts: set  = set()
        self._eoa_cache:       dict = {}
        self._eoa_cache_ttl         = timedelta(hours=24)

        # ── Wallet age gate ───────────────────────────────────────
        # Wallets older than max_wallet_age_days are infrastructure.
        # Drainer wallets are always fresh (hours to days old).
        self._etherscan_key = etherscan_api_key or os.getenv("ETHERSCAN_API_KEY", "")
        self._max_age_days  = max_wallet_age_days
        self._age_cache: dict = {}   # addr → (first_ts: datetime, is_old: bool)
        self._age_checks = 0
        self._age_skip   = 0

        # ── Infrastructure EOA suppress set ─────────────────────
        # Holds addresses confirmed as EOA but known to be infrastructure
        # (protocol hot wallets, exchange withdrawal addresses, etc.).
        # Populated from three sources:
        #   1. extra_excludes passed at init (--fan-in-exclude CLI)
        #   2. fan_in_excludes.json persistent file (survives restarts)
        #   3. Auto-detected: addresses with HIGH_VOLUME_THRESHOLD+ senders
        #   4. KNOWN_LABELS label check at alert time
        self._infra_eoas: set = set()
        if extra_excludes:
            self._infra_eoas.update(addr.lower() for addr in extra_excludes)

        # Persistent exclude file — accumulates auto-detected infra EOAs
        self._excludes_path = os.path.join(output_dir, "fan_in_excludes.json")
        self._load_infra_excludes()

        # Alert count per address — used to auto-suppress repeat firers
        self._alert_counts: dict = {}
        self._max_alerts_per_addr = 3  # auto-suppress after this many alerts

        # ── Rolling window state ──────────────────────────────────
        self._inbound_log: dict = defaultdict(deque)

        # ── Cooldown registry ─────────────────────────────────────
        self._alerted: dict = {}

        # ── GC counter ───────────────────────────────────────────
        self._blocks_since_gc = 0
        self._gc_interval     = 500

        # ── Metrics ───────────────────────────────────────────────
        self._txs_ingested   = 0
        self._checks_run     = 0
        self._alerts_fired   = 0
        self._contracts_skip = 0
        self._infra_skip     = 0   # suppressed as infrastructure EOA
        self._eoa_rpc_calls  = 0

        eoa_status = "ON" if self._w3 else "OFF (no rpc_url)"
        age_status = (f"ON (max {max_wallet_age_days}d)"
                      if self._etherscan_key else "OFF (no ETHERSCAN_API_KEY)")
        print(f"  [Step 2] FanInDetector: "
              f"threshold={threshold}  window={window_minutes}min  "
              f"min_eth={min_eth}  cooldown={cooldown_minutes}min  "
              f"excluded={len(self._exclude)} known addrs  "
              f"infra_excludes={len(self._infra_eoas)}  "
              f"eoa_filter={eoa_status}  "
              f"age_gate={age_status}")

    # ── Infrastructure exclude file ──────────────────────────────

    def _load_infra_excludes(self):
        """
        Load the persistent infrastructure EOA exclude list.
        File: {output_dir}/fan_in_excludes.json
        Schema: {"addresses": {"0xabc...": {"reason": "...", "added": "ISO-ts"}}}
        """
        if not os.path.exists(self._excludes_path):
            return
        try:
            with open(self._excludes_path) as f:
                data = json.load(f)
            addrs = set(data.get("addresses", {}).keys())
            self._infra_eoas.update(addrs)
            if addrs:
                print(f"  [Step 2] Loaded {len(addrs)} infrastructure EOA exclusions "
                      f"from {self._excludes_path}")
        except Exception as e:
            print(f"  [Step 2] Could not load infra excludes: {e}")

    def _save_infra_exclude(self, address: str, reason: str):
        """
        Append a newly-detected infrastructure EOA to the persistent file.
        Safe to call frequently — loads + updates + saves atomically.
        """
        try:
            os.makedirs(self._output_dir, exist_ok=True)
            data: dict = {"addresses": {}}
            if os.path.exists(self._excludes_path):
                with open(self._excludes_path) as f:
                    data = json.load(f)
            data.setdefault("addresses", {})[address] = {
                "reason": reason,
                "added":  datetime.now(timezone.utc).isoformat(),
            }
            with open(self._excludes_path, "w") as f:
                json.dump(data, f, indent=2)
        except Exception as e:
            print(f"  [Step 2] Could not save infra exclude {address[:10]}...: {e}")

    def add_excludes(self, addresses: list, reason: str = "manual"):
        """
        Add addresses to the infrastructure EOA suppress set at runtime.
        Also persists them to fan_in_excludes.json.
        Called by --fan-in-exclude CLI flag.
        """
        count = 0
        for addr in addresses:
            addr = addr.lower().strip()
            if addr and addr not in self._infra_eoas:
                self._infra_eoas.add(addr)
                self._save_infra_exclude(addr, reason)
                count += 1
        if count:
            print(f"  [Step 2] Added {count} manual infrastructure exclusions "
                  f"(total: {len(self._infra_eoas)})")

    # ── BaseDetector interface ───────────────────────────────────

    def check_block(self, block_number: int, txs: list, block_ts: datetime) -> list:
        """
        Three-phase block processing.

        Phase 1: Ingest qualifying inbound transactions into rolling windows.
        Phase 2: Check every recipient touched in this block.
        Phase 3: Periodic GC (every gc_interval blocks).
        """
        touched: set = set()
        alerts:  list = []

        # ── Phase 1: Ingest ───────────────────────────────────────
        for tx in txs:
            to_addr   = tx.get("to",        "")
            from_addr = tx.get("from",       "")
            value_eth = tx.get("value_eth",  0.0)
            tx_hash   = tx.get("hash",       "")

            # Skip contract creation, self-transfers, excluded, dust
            if not to_addr or not from_addr or to_addr == from_addr:
                continue
            if to_addr in self._exclude or from_addr in self._exclude:
                continue
            if value_eth < self._min_eth:
                continue

            self._inbound_log[to_addr].append(
                (block_ts, from_addr, value_eth, tx_hash, block_number)
            )
            touched.add(to_addr)
            self._txs_ingested += 1

        # ── Phase 2: Check touched recipients ────────────────────
        for recipient in touched:
            self._checks_run += 1
            alert = self._check_fan_in(recipient, block_ts, block_number)
            if alert:
                alerts.append(alert)
                self._alerts_fired += 1

        # ── Phase 3: GC ───────────────────────────────────────────
        self._blocks_since_gc += 1
        if self._blocks_since_gc >= self._gc_interval:
            self._gc(block_ts)
            self._blocks_since_gc = 0

        return alerts

    # ── EOA classification ───────────────────────────────────────

    def _is_eoa(self, address: str, current_ts: datetime) -> bool:
        """
        Return True if `address` is an Externally Owned Account (no bytecode).

        WHY EOA-ONLY FAN-IN MATTERS
        ────────────────────────────
        Any smart contract that handles ETH — Uniswap, Aave, yield vaults,
        NFT contracts, gas stations — trivially accumulates 5+ unique senders
        in 60 minutes. That's their purpose. Alerting on them is pure noise.

        Drainer collection wallets and phishing aggregators almost always
        operate as EOAs:
            ✦ Simpler to set up (no contract deployment)
            ✦ No on-chain bytecode that can be inspected/labelled
            ✦ Private key can be rotated cheaply
            ✦ Avoids smart contract analysis tools
        Rare exceptions (smart contract drainers) are caught by Step 4
        (spoof token watcher) or Step 1 if already labelled.

        IMPLEMENTATION
        ──────────────
        eth_getCode(address) returns:
            b''      → EOA (no bytecode deployed)
            b'<bytecode>' → contract (bytecode present)

        CACHING STRATEGY (two-tier permanent/TTL)
        ──────────────────────────────────────────
        Contracts:
            Stored in self._known_contracts (plain set).
            Never expire — contracts don't un-deploy under normal conditions.
            Zero RPC cost on every subsequent threshold crossing for the
            same contract address.

        EOAs:
            Stored in self._eoa_cache {addr: cached_at datetime}.
            24-hour TTL. Why not permanent?
            CREATE2 allows a contract to be SELFDESTRUCT'd and redeployed
            at the same address. Extremely rare, but possible. A fresh
            drainer wallet would be deployed > 24h before showing up
            in your monitor, so the TTL window is safe in practice.

        CALL RATE
        ─────────
        _is_eoa is only called AFTER a recipient crosses the fan-in threshold
        AND is not already classified. In a normal session on mainnet:
            - ~60 fan-in threshold crossings per hour (from your run output)
            - Most recurring addresses are cached after the first crossing
            - Steady-state RPC calls: ~2-5 per hour
        This is negligible against your free Alchemy plan.

        ERROR HANDLING
        ──────────────
        On RPC error: return True (assume EOA).
        Rationale: better a false positive (contract alert that you dismiss)
        than a false negative (real drainer silently suppressed).
        The address will be retried on the next threshold crossing.

        GRACEFUL DEGRADATION
        ─────────────────────
        If rpc_url was not provided at init, self._w3 is None.
        In that case this method returns True for all addresses —
        EOA filtering is disabled. You'll get more FPs but no FNs.
        """
        # Tier 1: permanent contract skip-set (O(1), no RPC)
        # Checked FIRST — even in degraded mode (no w3), we honour
        # any contracts that have been classified in a prior session
        # or pre-populated externally.
        if address in self._known_contracts:
            return False

        # Tier 2: TTL EOA cache (O(1), no RPC if within TTL)
        # Checked BEFORE the w3=None guard so expired entries are
        # purged even in degraded mode (GC also handles this, but
        # cleaning inline keeps memory tighter).
        cached_at = self._eoa_cache.get(address)
        if cached_at is not None:
            if (current_ts - cached_at) < self._eoa_cache_ttl:
                return True   # confirmed EOA, still within TTL
            else:
                del self._eoa_cache[address]   # TTL expired — fall through to RPC

        # Degraded mode: no w3 provided — cannot classify via RPC.
        # Return True (assume EOA) so no legitimate alerts are suppressed.
        if self._w3 is None:
            return True

        # Tier 3: RPC call (only fires on cache miss)
        self._eoa_rpc_calls += 1
        try:
            code = self._w3.eth.get_code(
                Web3.to_checksum_address(address)
            )
            is_eoa = len(code) == 0
        except Exception as e:
            # On error, assume EOA — never suppress a potential drainer
            if self._txs_ingested % 100 == 0:   # throttle noisy logging
                print(f"  [Step 2] get_code({address[:10]}...) failed: {e} — assuming EOA")
            return True

        if is_eoa:
            self._eoa_cache[address] = current_ts
        else:
            self._known_contracts.add(address)

        return is_eoa

    # ── Wallet age gate ─────────────────────────────────────────

    # Minimum seconds between Etherscan age-check calls.
    # Free plan is 5 req/sec but we share the key with other calls,
    # so we use a conservative 0.3s = ~3 req/sec for age checks alone.
    _AGE_CHECK_RATE_LIMIT = 0.3

    def _get_first_tx_ts(self, address: str):
        """
        Fetch UTC datetime of address first-ever transaction via Etherscan.

        Returns:
            datetime  — first tx timestamp (address is established)
            None      — confirmed NO transactions (brand-new wallet → alert)
            "ERROR"   — API call failed (rate limit / network) — caller
                        should NOT cache and should retry next crossing

        Rate limiting:
            Enforces _AGE_CHECK_RATE_LIMIT seconds between calls.
            During catchup mode (many blocks scanned rapidly), this prevents
            flooding the Etherscan free-tier limit and getting silently blocked.

        Error handling philosophy:
            - Rate limit response  → return "ERROR" (explicit signal to retry)
            - Empty result list    → return None (genuine new wallet)
            - Network timeout      → return "ERROR" (retry later)
            Returning "ERROR" instead of None ensures failed calls are NOT
            cached as "new wallet" — a critical distinction.
        """
        if not self._etherscan_key:
            return None

        # Rate limit: enforce minimum gap between calls
        now_ts = time.time()
        gap    = now_ts - getattr(self, "_last_age_call", 0.0)
        if gap < self._AGE_CHECK_RATE_LIMIT:
            time.sleep(self._AGE_CHECK_RATE_LIMIT - gap)
        self._last_age_call = time.time()

        self._age_checks += 1
        try:
            import requests as _req
            # V2 endpoint — required for API keys issued after 2024
            # V1 (api.etherscan.io/api) is deprecated and rejects V2 keys
            resp = _req.get("https://api.etherscan.io/v2/api", timeout=15, params={
                "chainid": "1",     # Ethereum mainnet
                "module": "account", "action": "txlist", "address": address,
                "startblock": "0", "endblock": "99999999",
                "page": "1", "offset": "1", "sort": "asc",
                "apikey": self._etherscan_key,
            })
            data   = resp.json()
            status = data.get("status", "0")
            result = data.get("result", [])

            # ── API-level error (rate limit, invalid key, etc.) ───
            if status == "0" and isinstance(result, str):
                # Log the first few failures so the user can diagnose
                if self._age_checks <= 5 or self._age_checks % 20 == 0:
                    print(f"  [Step 2] Age-check API error for "
                          f"{address[:12]}...: {result[:80]!r}")
                return "ERROR"   # sentinel — tells caller not to cache

            # ── No transactions (genuinely new wallet) ────────────
            if not isinstance(result, list) or len(result) == 0:
                return None

            ts = int(result[0].get("timeStamp", 0))
            return datetime.fromtimestamp(ts, tz=timezone.utc) if ts else None

        except Exception as e:
            if self._age_checks <= 5 or self._age_checks % 20 == 0:
                print(f"  [Step 2] Age-check exception for "
                      f"{address[:12]}...: {type(e).__name__}: {e}")
            return "ERROR"

    def _is_old_wallet(self, address: str, current_ts: datetime) -> bool:
        """
        Return True if the wallet is older than _max_age_days.

        CACHING RULES
        ─────────────
        confirmed old   → cached permanently (is_old=True). Never re-check.
        confirmed new   → cached with 24h TTL. Re-check daily in case wallet aged out.
        API error       → NOT cached. Re-checked on every threshold crossing
                          until the API succeeds. This is the critical fix:
                          a failed API call must never be treated as "new wallet".

        RATE LIMITING
        ─────────────
        _get_first_tx_ts enforces 0.3s between calls.
        During catchup (many blocks in rapid succession), this prevents
        flooding the Etherscan free tier. In live mode (~12s per block),
        the natural cadence is already well within limits.
        """
        if not self._etherscan_key or self._max_age_days == 0:
            return False

        # Cache check: confirmed old (permanent) or confirmed new (24h TTL)
        cached = self._age_cache.get(address)
        if cached is not None:
            first_ts, is_old = cached
            if is_old:
                return True   # permanent — old wallets stay old
            # "New" classification ages out after 24h for fresh wallets
            if (current_ts - first_ts) < timedelta(hours=24):
                return False  # still within TTL

        result = self._get_first_tx_ts(address)

        # ── API error: do NOT cache, do NOT suppress ───────────────
        # The address will be re-checked on the next threshold crossing.
        # This is the key fix: a rate-limited or failed API call must
        # never cause a genuinely old wallet to be treated as new.
        if result == "ERROR":
            return False

        # ── Confirmed no transactions: brand-new wallet ───────────
        if result is None:
            self._age_cache[address] = (current_ts, False)
            return False

        # ── Got a real first-tx timestamp ─────────────────────────
        first_ts = result
        age      = current_ts - first_ts
        is_old   = age > timedelta(days=self._max_age_days)
        self._age_cache[address] = (first_ts, is_old)

        if is_old:
            self._infra_eoas.add(address)
            self._save_infra_exclude(
                address,
                f"auto_suppress:old_wallet:{age.days}d_old"
            )
            print(f"  [Step 2] Age-suppressed {address[:12]}... "
                  f"({age.days} days old > {self._max_age_days}d threshold) "
                  f"→ added to fan_in_excludes.json")

        return is_old

    # ── Fan-in analysis ──────────────────────────────────────────

    def _check_fan_in(
        self,
        recipient:    str,
        current_ts:   datetime,
        block_number: int,
    ):
        """
        Determine whether `recipient` has crossed the fan-in threshold.

        Steps:
            1. Cooldown gate — skip if within cooldown window
            2. Prune — pop expired entries from deque front (O(k_expired))
            3. Fast-exit — if fewer entries than threshold, skip unique count
            4. Count unique senders in the window
            5. If count >= threshold: record cooldown + build alert

        WHY DEQUE + POPLEFT FOR PRUNING
        ────────────────────────────────
        The deque stores entries in chronological order because we process
        blocks sequentially. To prune entries older than the window, we simply
        popleft() until the front entry is within the window. This is O(k)
        where k = number of expired entries, which amortises to O(1) per
        entry over its lifetime. Filtering the whole deque on every check
        would be O(n) per check = O(n × touched_recipients) per block.
        """
        # Gate 1: cooldown
        last_alert = self._alerted.get(recipient)
        if last_alert and (current_ts - last_alert) < self._cooldown:
            return None

        # Gate 2: prune stale entries
        cutoff = current_ts - self._window_td
        dq     = self._inbound_log[recipient]
        while dq and dq[0][0] < cutoff:
            dq.popleft()

        # Gate 3: fast exit
        if len(dq) < self._threshold:
            return None

        # Gate 4: count unique senders
        # sender → (value_eth, tx_hash, block_num) for each sender's FIRST
        # occurrence in the window. If a sender transacted multiple times,
        # we count them once but record the first occurrence for tracing.
        seen_senders: dict = {}
        for (ts, sender, value_eth, tx_hash, blk) in dq:
            if sender not in seen_senders:
                seen_senders[sender] = (value_eth, tx_hash, blk)

        if len(seen_senders) < self._threshold:
            return None

        # Gate 5: EOA classification
        # ───────────────────────────
        # Only EOAs are checked. Contracts are skipped permanently.
        #
        # IMPORTANT: this gate fires AFTER we've confirmed threshold crossing,
        # so the RPC call happens at most once per unique address per session.
        # Subsequent threshold crossings for the same contract hit the
        # _known_contracts set (O(1)) with zero RPC cost.
        #
        # We do NOT set the cooldown timer for suppressed contracts.
        # Reason: the _known_contracts set handles permanent suppression
        # with zero memory overhead vs. a growing cooldown dict.
        if not self._is_eoa(recipient, current_ts):
            self._contracts_skip += 1
            return None

        # Gate 6: Infrastructure EOA suppress set
        # ────────────────────────────────────────
        # Protocol hot wallets (Across, Roobet, Hyperunit, etc.) are EOAs —
        # they pass eth_getCode — but we've seen them before and know they're
        # infrastructure. Permanent suppress set, O(1) lookup.
        if recipient in self._infra_eoas:
            self._infra_skip += 1
            return None

        # Gate 7: KNOWN_LABELS label check
        # ─────────────────────────────────
        # If the KNOWN_LABELS database has a category for this address,
        # check whether it's infrastructure. This catches addresses added
        # to KNOWN_LABELS after the monitor started (enricher is live).
        linfo = self._enricher.lookup(recipient)
        if linfo.get("category") in self._INFRA_CATEGORIES:
            self._infra_eoas.add(recipient)
            self._save_infra_exclude(
                recipient,
                f"known_label:{linfo.get('label','?')} cat:{linfo.get('category')}"
            )
            self._infra_skip += 1
            return None

        # Gate 8: High-volume auto-suppress
        # ──────────────────────────────────
        # Any EOA receiving from HIGH_VOLUME_THRESHOLD+ unique wallets in one
        # window is almost certainly a protocol aggregator, not a drainer.
        # Real draining events rarely involve 50+ simultaneous victims.
        # Auto-suppress and persist so it won't fire on restart.
        if len(seen_senders) >= self.HIGH_VOLUME_THRESHOLD:
            self._infra_eoas.add(recipient)
            self._save_infra_exclude(
                recipient,
                f"auto_suppress:high_volume:{len(seen_senders)}_senders"
            )
            self._infra_skip += 1
            print(f"  [Step 2] Auto-suppressed {recipient[:12]}... "
                  f"({len(seen_senders)} senders ≥ {self.HIGH_VOLUME_THRESHOLD} threshold) "
                  f"→ added to fan_in_excludes.json")
            return None

        # Gate 9: Wallet age check — the definitive infrastructure filter
        # Infrastructure EOAs have months of history; drainers are always fresh.
        # 1 Etherscan call per new address, cached permanently.
        if self._is_old_wallet(recipient, current_ts):
            self._age_skip += 1
            return None

        # ── Threshold crossed — EOA confirmed new, not infra ─────
        self._alerted[recipient] = current_ts

        # Track repeated alerts for the same address.
        # After _max_alerts_per_addr, auto-suppress (persistent re-firer = protocol).
        self._alert_counts[recipient] = self._alert_counts.get(recipient, 0) + 1
        if self._alert_counts[recipient] > self._max_alerts_per_addr:
            self._infra_eoas.add(recipient)
            self._save_infra_exclude(
                recipient,
                f"auto_suppress:repeated_alerts:{self._alert_counts[recipient]}"
            )
            self._infra_skip += 1
            print(f"  [Step 2] Auto-suppressed {recipient[:12]}... "
                  f"(fired {self._alert_counts[recipient]}x — likely protocol) "
                  f"→ added to fan_in_excludes.json")
            return None

        n_senders    = len(seen_senders)
        total_eth    = sum(v for v, _, _ in seen_senders.values())
        avg_eth      = total_eth / n_senders
        sender_list  = list(seen_senders.keys())[:self._MAX_SENDERS_IN_ALERT]
        tx_hash_list = [v[1] for v in seen_senders.values()][:self._MAX_SENDERS_IN_ALERT]
        first_block  = min(v[2] for v in seen_senders.values())

        # Enrich recipient label
        linfo      = self._enricher.lookup(recipient)
        addr_label = linfo.get("label") or "Unknown"
        addr_cat   = linfo.get("category") or "unknown"

        return {
            "timestamp_utc":       current_ts.strftime("%Y-%m-%d %H:%M:%S UTC"),
            "block_number":        block_number,
            "alert_type":          "FAN_IN_DETECTED",
            "matched_address":     recipient,
            "address_label":       addr_label,
            "address_category":    addr_cat,
            "direction":           "to",
            "unique_sender_count": n_senders,
            "window_minutes":      self._window_min,
            "total_eth_received":  f"{total_eth:.5f}",
            "senders":             ",".join(sender_list),
            "tx_hashes":           ",".join(tx_hash_list),
            "first_seen_block":    first_block,
            "explorer_url":        f"https://etherscan.io/address/{recipient}",
            "notes": (
                f"{n_senders} unique senders in {self._window_min}min window | "
                f"total={total_eth:.5f} ETH | avg={avg_eth:.5f} ETH/sender | "
                f"first_block={first_block}"
            ),
        }

    # ── Memory management ────────────────────────────────────────

    def _gc(self, current_ts: datetime):
        """
        Full sweep GC: remove stale entries + empty deques + expired EOA cache.
        """
        cutoff     = current_ts - self._window_td
        stale_keys = []
        for recipient, dq in self._inbound_log.items():
            while dq and dq[0][0] < cutoff:
                dq.popleft()
            if not dq:
                stale_keys.append(recipient)
        for k in stale_keys:
            del self._inbound_log[k]

        cooldown_cutoff = current_ts - self._cooldown * 2
        stale_cd = [a for a, ts in self._alerted.items() if ts < cooldown_cutoff]
        for a in stale_cd:
            del self._alerted[a]

        # Expire TTL EOA cache entries (24h old).
        # _known_contracts is permanent — never GC'd.
        eoa_cutoff = current_ts - self._eoa_cache_ttl
        stale_eoa  = [a for a, ts in self._eoa_cache.items() if ts < eoa_cutoff]
        for a in stale_eoa:
            del self._eoa_cache[a]

    def stats(self) -> dict:
        return {
            "txs_ingested":      self._txs_ingested,
            "recipient_windows": len(self._inbound_log),
            "checks_run":        self._checks_run,
            "alerts_fired":      self._alerts_fired,
            "cooldown_active":   len(self._alerted),
            "contracts_skipped": self._contracts_skip,
            "infra_suppressed":  self._infra_skip,
            "age_suppressed":    self._age_skip,
            "age_checks":        self._age_checks,
            "eoa_rpc_calls":     self._eoa_rpc_calls,
            "eoa_cache_size":    len(self._eoa_cache),
            "contract_cache":    len(self._known_contracts),
            "infra_exclude_set": len(self._infra_eoas),
            "age_cache_size":    len(self._age_cache),
        }


# ═══════════════════════════════════════════════════════════════════
# SECTION 5 — STEP 3: VELOCITY SCORER
# ═══════════════════════════════════════════════════════════════════

class VelocityScorer(BaseDetector):
    """
    Step 3 — New wallet velocity scorer.

    WHAT DOES IT DETECT?
    ────────────────────
    Wallets that are new AND moving fast. High-velocity behaviour in a
    brand-new wallet has almost no legitimate explanation:

        Drain wallets      — 0 days old, 11 txs in 35 min, 10 ETH from victims
        Operator hubs      — 5 days old, 34 nonce, 68 ETH distributed rapidly
        Phishing deployers — deploy contract, collect approvals, forward ETH

    The key insight: legitimate new wallets rarely exceed 10 transactions
    in 30 minutes. A new DeFi user makes 1-3 transactions to set up. A
    new investor makes a handful of buys. Only bots, drainers, and
    automated scripts generate sustained high velocity from fresh wallets.

    REAL-WORLD VALIDATION (@0xUnihax0r drain case):
    ─────────────────────────────────────────────────
    Drain wallet 0xF7cFFC27...:
        - 0 days old (created same day)
        - 11 transactions in 35 minutes → VELOCITY_ALERT fires
        - 10.2 ETH retained via internal inflows → ETH_GT_5 signal
        - Internal inflow ratio > 0.6 → INTERNAL_DOMINATED signal

    Operator hub 0x62ace10c...:
        - 5 days old, nonce 34
        - 68 ETH distributed in 5 days → HIGH_TX_COUNT signal

    ALGORITHM
    ─────────
    Phase 1 — Ingest (per block, O(B)):
        For every tx in the block:
            - FROM side: update max_nonce, add ts to tx_window[from_addr]
            - TO side:   add ts to tx_window[to_addr],
                         add (ts, value_eth, is_contract_call) to eth_in_window[to_addr]
        Skip addresses in exclude_set (KNOWN_LABELS) immediately.
        Skip FROM addresses whose nonce > VEL_MAX_NONCE.

    Phase 2 — Check touched addresses (per block, O(touched × K)):
        For each address touched this block:
            Prune expired entries from both deques (O(k_expired))
            If tx count >= threshold AND not in cooldown:
                EOA check  → eth_getCode (RPC call 1, cached)
                Age check  → eth_getBlockByNumber(first_seen_block) (RPC call 2, cached)
                If EOA AND age < max_age_days: fire VELOCITY_ALERT
                    Compute extra signals if age < VEL_YOUNG_AGE_DAYS

    RPC BUDGET
    ──────────
    Exactly 2 calls per NEW flagged address at threshold-crossing:
        1. eth_getCode(address)           → EOA classification (permanent cache)
        2. eth_getBlockByNumber(first_seen_block) → wallet age (permanent cache)
    Zero calls during normal block scanning.
    Zero Etherscan API dependency.

    AGE DETERMINATION
    ─────────────────
    We record `first_seen_block` = the block number where we first observed
    the address. At threshold-crossing, we call eth_getBlockByNumber on that
    block to get its timestamp. Age = current_block_ts − first_seen_ts.

    For truly new wallets: first_seen_block ≈ creation block → age ≈ 0 days.
    For old wallets suddenly active: nonce filter catches them (nonce > 500).
    For old inactive wallets with low nonce: rare edge case; velocity
    requirement (10 txs in 30 min) makes FPs unlikely.

    INTERNAL INFLOW PROXY
    ──────────────────────
    True internal transactions require eth_getTransactionReceipt with traces —
    unavailable without extra RPC calls. We approximate via:

        is_contract_originated = (to=target AND value_eth > 0 AND is_contract_call)

    Contract calls that deliver ETH to the target closely approximate internal
    transaction inflows in drain scenarios. Drain contracts call transferFrom
    on victims' approved tokens and forward ETH to the drain wallet via
    contract calls. This proxy catches the 0xUnihax0r pattern accurately.

    EXTRA SIGNALS (age < VEL_YOUNG_AGE_DAYS = 7 days)
    ───────────────────────────────────────────────────
        ETH_GT_5           ETH received in window > VEL_ETH_RETAIN_THRESHOLD
        INTERNAL_DOMINATED contract-originated inflows / total inflows > 0.6
        HIGH_TX_COUNT      total tx count in full tracking window > 50
    These are appended to the alert's velocity_signals field.

    MEMORY
    ──────
    Only non-excluded, non-high-nonce addresses are tracked. Typical mainnet:
        ~50 qualifying new addresses per block × 30-min window ≈ a few hundred
        entries at steady state. GC runs every 200 blocks.
    """

    name = "VELOCITY_SCORER"

    def __init__(
        self,
        window_minutes:   int   = VEL_DEFAULT_WINDOW_MINUTES,
        tx_threshold:     int   = VEL_DEFAULT_TX_THRESHOLD,
        max_age_days:     int   = VEL_DEFAULT_MAX_AGE_DAYS,
        cooldown_minutes: int   = VEL_DEFAULT_COOLDOWN_MINUTES,
        exclude_set:      frozenset = None,
        enricher:         LabelEnricher = None,
        rpc_url:          str   = None,
        min_eth:          float = VEL_DEFAULT_MIN_ETH,  # NEW: [VelocityMinEth]
    ):
        self._min_eth     = min_eth  # NEW: [VelocityMinEth]
        self._window_min  = window_minutes
        self._window_td   = timedelta(minutes=window_minutes)
        self._threshold   = tx_threshold
        self._max_age_td  = timedelta(days=max_age_days)
        self._max_age_days = max_age_days
        self._cooldown    = timedelta(minutes=cooldown_minutes)
        self._exclude     = exclude_set or frozenset()
        self._enricher    = enricher or LabelEnricher()

        # ── Web3 provider (shared for EOA + block timestamp lookups) ─
        if rpc_url:
            self._w3 = Web3(Web3.HTTPProvider(rpc_url, request_kwargs={"timeout": 10}))
        else:
            self._w3 = None
            print("  [Step 3] WARNING: rpc_url not provided — age/EOA checks disabled.")

        # ── Address tracking ──────────────────────────────────────
        # first_seen_block: block number where we first saw each address.
        # Used for age estimation via eth_getBlockByNumber.
        self._first_seen:  dict = {}                # addr → block_number
        # tx_window: rolling deque of block_ts, one entry per tx participation.
        # Covers both FROM and TO roles.
        self._tx_window:   dict = defaultdict(deque)  # addr → deque[datetime]
        # eth_in_window: rolling deque of inbound ETH entries (TO side only).
        # Each entry: (block_ts, value_eth, is_contract_originated)
        self._eth_in_win:  dict = defaultdict(deque)  # addr → deque[tuple]
        # max nonce seen when address appeared as FROM
        self._max_nonce:   dict = {}                # addr → int

        # ── RPC caches (permanent — never expire) ─────────────────
        # Contract addresses never change their bytecode.
        # Block timestamps never change.
        # tx_count "established" decisions are permanent (nonces never decrease).
        self._known_contracts:  set  = set()   # confirmed contracts → skip
        self._eoa_confirmed:    set  = set()   # confirmed EOAs
        self._block_ts_cache:   dict = {}      # block_number → datetime
        self._established:      set  = set()   # addr confirmed nonce > VEL_MAX_NONCE
        self._tx_count_cache:   dict = {}      # addr → (count, cached_at datetime)
        self._tx_count_ttl           = timedelta(hours=6)  # re-check young wallets

        # ── Cooldown ─────────────────────────────────────────────
        self._alerted: dict = {}   # addr → last_alert_ts

        # ── GC ───────────────────────────────────────────────────
        self._blocks_since_gc = 0
        self._gc_interval     = 200

        # ── Metrics ──────────────────────────────────────────────
        self._addrs_tracked  = 0
        self._checks_run     = 0
        self._alerts_fired   = 0
        self._eoa_skipped    = 0
        self._nonce_skipped  = 0
        self._age_skipped    = 0
        self._rpc_calls         = 0
        self._tx_count_skipped  = 0
        self._min_eth_skipped   = 0  # NEW: [VelocityMinEth]

        print(f"  [Step 3] VelocityScorer: "
              f"threshold={tx_threshold} txs  window={window_minutes}min  "
              f"max_age={max_age_days}d  cooldown={cooldown_minutes}min  "
              f"min_eth={min_eth}  "
              f"rpc={'ON' if self._w3 else 'OFF'}")

    # ── BaseDetector interface ───────────────────────────────────

    def check_block(
        self,
        block_number: int,
        txs:          list,
        block_ts:     datetime,
    ) -> list:
        """
        Three-phase block processing.

        Phase 1: Ingest all tx participants into rolling windows.
        Phase 2: Check every address touched this block.
        Phase 3: GC every gc_interval blocks.
        """
        touched: set  = set()
        alerts:  list = []

        # ── Phase 1: Ingest ───────────────────────────────────────
        for tx in txs:
            from_addr = tx.get("from", "")
            to_addr   = tx.get("to",   "")
            value_eth = tx.get("value_eth", 0.0)
            nonce     = tx.get("nonce", 0)
            is_cc     = tx.get("is_contract_call", False)

            # FROM side: skip excluded + high-nonce
            if from_addr and from_addr not in self._exclude:
                if nonce <= VEL_MAX_NONCE:
                    self._ingest_address(from_addr, block_ts, block_number)
                    # Update nonce tracking
                    if nonce > self._max_nonce.get(from_addr, -1):
                        self._max_nonce[from_addr] = nonce
                    self._tx_window[from_addr].append(block_ts)
                    touched.add(from_addr)
                else:
                    # High nonce seen — permanently skip this address
                    self._nonce_skipped += 1
                    # Don't add to exclude (it may appear as TO legitimately)

            # TO side: skip excluded, skip contract creation (empty to_addr)
            if to_addr and to_addr not in self._exclude:
                # We don't have the nonce for the TO address from this tx.
                # We'll apply the nonce filter at check time using max_nonce.
                self._ingest_address(to_addr, block_ts, block_number)
                self._tx_window[to_addr].append(block_ts)
                # Track inbound ETH (the internal inflow proxy)
                if value_eth > 0 or is_cc:
                    self._eth_in_win[to_addr].append(
                        (block_ts, value_eth, is_cc)
                    )
                touched.add(to_addr)

        # ── Phase 2: Check touched addresses ─────────────────────
        for addr in touched:
            self._checks_run += 1
            alert = self._check_velocity(addr, block_ts, block_number)
            if alert:
                alerts.append(alert)
                self._alerts_fired += 1

        # ── Phase 3: GC ───────────────────────────────────────────
        self._blocks_since_gc += 1
        if self._blocks_since_gc >= self._gc_interval:
            self._gc(block_ts)
            self._blocks_since_gc = 0

        return alerts

    # ── Tracking helpers ─────────────────────────────────────────

    def _ingest_address(self, addr: str, block_ts: datetime, block_number: int):
        """Register first-seen block if this is the first time we see addr."""
        if addr not in self._first_seen:
            self._first_seen[addr] = block_number
            self._addrs_tracked += 1

    # ── Core velocity check ──────────────────────────────────────

    def _check_velocity(
        self,
        addr:         str,
        current_ts:   datetime,
        block_number: int,
    ) -> dict | None:
        """
        Determine whether addr has crossed the velocity threshold.

        Gates in order (cheapest first):
            1. Cooldown: skip if recently alerted
            2. Nonce:    skip if max_known_nonce > VEL_MAX_NONCE
            3. Window:   prune + count — fast exit if below threshold
            4. EOA:      eth_getCode (1 RPC, cached)
            5. Age:      eth_getBlockByNumber(first_seen) (1 RPC, cached)
            6. Fire:     build alert dict with extra signals if age < 7d
        """
        # Gate 1: cooldown
        last = self._alerted.get(addr)
        if last and (current_ts - last) < self._cooldown:
            return None

        # Gate 2: nonce filter on TO-only addresses
        # (FROM addresses are already filtered during ingest)
        # If we have a recorded nonce for this address and it's high, skip.
        if self._max_nonce.get(addr, 0) > VEL_MAX_NONCE:
            return None

        # Gate 3: prune tx_window and count
        window_cutoff = current_ts - self._window_td
        dq = self._tx_window[addr]
        while dq and dq[0] < window_cutoff:
            dq.popleft()

        if len(dq) < self._threshold:
            return None  # fast exit

        tx_count_in_window = len(dq)

        # Gate 4: EOA check (1 RPC call, permanent cache)
        if not self._is_eoa(addr):
            self._eoa_skipped += 1
            return None

        # Gate 5: on-chain tx count — the definitive "established wallet" filter
        # Replaces session-based age check (blind to pre-existing active wallets).
        tx_count = self._get_tx_count(addr, current_ts)

        if tx_count is None:
            return None   # RPC error — retry next crossing, never suppress

        if tx_count > VEL_MAX_NONCE:
            self._tx_count_skipped += 1
            return None

        # ── Threshold crossed — EOA confirmed, low on-chain tx count ─
        self._alerted[addr] = current_ts

        # Prune eth_in_window to the same window
        eth_dq = self._eth_in_win[addr]
        while eth_dq and eth_dq[0][0] < window_cutoff:
            eth_dq.popleft()

        # ETH totals
        total_eth_in = sum(e[1] for e in eth_dq)
        contract_eth = sum(e[1] for e in eth_dq if e[2])  # is_contract_originated
        direct_eth   = total_eth_in - contract_eth
        internal_ratio = (contract_eth / total_eth_in) if total_eth_in > 0 else 0.0

        # NEW: [VelocityMinEth] Suppress zero-ETH velocity alerts — these are
        # bots/minters with no funds in the window, not genuine drainers.
        # Fires after all gates pass, before the alert dict is built, so the
        # alert never reaches AlertLogger (CSV) or TriageDispatcher. The
        # cooldown set above still applies, preventing per-block re-checks.
        if total_eth_in < self._min_eth:
            self._min_eth_skipped += 1
            return None  # suppress silently

        # Extra signals (for very young wallets)
        signals: list[str] = []
        YOUNG_TX_THRESHOLD = 35   # wallets with <= 35 on-chain txs trigger enhanced signals
        if tx_count <= YOUNG_TX_THRESHOLD:
            if total_eth_in > VEL_ETH_RETAIN_THRESHOLD:
                signals.append("ETH_GT_5")
            if internal_ratio > VEL_INTERNAL_RATIO_THRESHOLD:
                signals.append("INTERNAL_DOMINATED")
            # Total tx count across full tracking window (not just rolling)
            all_txs = self._tx_window.get(addr, deque())
            if len(all_txs) > VEL_HIGH_TX_COUNT:
                signals.append("HIGH_TX_COUNT")

        # Label enrichment
        linfo      = self._enricher.lookup(addr)
        addr_label = linfo.get("label") or "Unknown"
        addr_cat   = linfo.get("category") or "unknown"
        max_nonce  = self._max_nonce.get(addr, 0)

        ts_str = current_ts.strftime("%Y-%m-%d %H:%M:%S UTC")

        return {
            "timestamp_utc":          ts_str,
            "block_number":           block_number,
            "alert_type":             "VELOCITY_ALERT",
            "matched_address":        addr,
            "address_label":          addr_label,
            "address_category":       addr_cat,
            "direction":              "both",
            "explorer_url":           f"https://etherscan.io/address/{addr}",
            "wallet_age_days":        tx_count,  # on-chain outbound tx count
            "tx_count_in_window":     tx_count_in_window,
            "velocity_window_minutes": self._window_min,
            "eth_received_window":    f"{total_eth_in:.5f}",
            "max_nonce":              max_nonce,
            "velocity_signals":       " | ".join(signals) if signals else "",
            "first_seen_block":       self._first_seen.get(addr, ""),
            "notes": (
                f"onchain_tx_count={tx_count}  nonce={max_nonce}  "
                f"tx_window={tx_count_in_window}  "
                f"eth_in={total_eth_in:.4f}  "
                f"contract_eth={contract_eth:.4f}  "
                f"internal_ratio={internal_ratio:.2f}  "
                f"first_seen={self._first_seen.get(addr,'?')}"
            ),
        }

    # ── RPC helpers (2 calls max per address, both cached) ───────

    def _is_eoa(self, address: str) -> bool:
        """
        Return True if address has no bytecode (EOA).
        False for contracts. False if w3 unavailable (degraded mode — never suppress).

        Cache: _known_contracts (permanent skip), _eoa_confirmed (permanent pass).
        """
        if self._w3 is None:
            return True   # degraded mode — never suppress

        if address in self._known_contracts:
            return False
        if address in self._eoa_confirmed:
            return True

        # RPC call
        self._rpc_calls += 1
        try:
            code   = self._w3.eth.get_code(Web3.to_checksum_address(address))
            is_eoa = len(code) == 0
        except Exception:
            return True   # on error assume EOA (never suppress)

        if is_eoa:
            self._eoa_confirmed.add(address)
        else:
            self._known_contracts.add(address)

        return is_eoa

    def _get_block_ts(self, block_number: int) -> datetime | None:
        """
        Return the UTC timestamp of a block.
        Cached permanently — block timestamps never change.
        Used to determine wallet age: age = current_ts − block_ts(first_seen_block).

        WHY eth_getBlockByNumber INSTEAD OF ETHERSCAN?
        ────────────────────────────────────────────────
        Using the RPC node directly means:
          - No Etherscan rate limit consumption
          - Sub-second response (local node / Alchemy)
          - No API key dependency for this step
          - Block timestamps are already available in our w3 instance

        The result is cached permanently because block timestamps are immutable.
        """
        if block_number in self._block_ts_cache:
            return self._block_ts_cache[block_number]

        if self._w3 is None:
            return None

        self._rpc_calls += 1
        try:
            block = self._w3.eth.get_block(block_number)
            ts    = datetime.fromtimestamp(block["timestamp"], tz=timezone.utc)
            self._block_ts_cache[block_number] = ts
            return ts
        except Exception:
            return None   # caller will retry next crossing

    def _get_tx_count(self, address: str, current_ts: datetime):
        """
        Fetch the account's outbound transaction count (nonce) via
        eth_getTransactionCount. Replaces session-based age check.

        WHY THIS REPLACES eth_getBlockByNumber(first_seen_block)
        ─────────────────────────────────────────────────────────
        The old gate tracked first_seen_block = block where WE first observed
        the address. For a wallet active 24/7 (OKX Hot Wallet 3: every 20s),
        first_seen_block ≈ our first scanned block ≈ now → fake age ≈ 0 days.

        eth_getTransactionCount returns the address's TOTAL outbound nonce
        from genesis. Works for receivers too — checked at threshold-crossing.

        OKX Hot Wallet 3: hundreds of thousands of txs → suppress
        0xF7cFFC27 drain: 11 total txs → alert

        CACHING
        ───────
        Established (count > VEL_MAX_NONCE): permanent in _established set.
        Young (count ≤ VEL_MAX_NONCE): 6-hour TTL (re-check as wallet ages).
        Returns None on error (never suppress on failure).
        """
        if self._w3 is None:
            return 0  # degraded mode — treat as young

        if address in self._established:
            return VEL_MAX_NONCE + 1

        cached = self._tx_count_cache.get(address)
        if cached is not None:
            count, cached_at = cached
            if count > VEL_MAX_NONCE:
                self._established.add(address)
                return count
            if (current_ts - cached_at) < self._tx_count_ttl:
                return count

        self._rpc_calls += 1
        try:
            count = self._w3.eth.get_transaction_count(
                Web3.to_checksum_address(address)
            )
        except Exception:
            return None  # error → don't suppress

        self._tx_count_cache[address] = (count, current_ts)
        if count > VEL_MAX_NONCE:
            self._established.add(address)

        return count

    # ── Memory management ────────────────────────────────────────

    def _gc(self, current_ts: datetime):
        """
        Prune stale tracking data. Called every gc_interval blocks.

        Removes:
          - Expired entries from tx_window and eth_in_window deques
          - Addresses with empty deques (stop tracking inactive addresses)
          - Stale cooldown entries (2x cooldown age)

        We keep _first_seen, _max_nonce, and the RPC caches permanently —
        they're small and essential for correctness on the next threshold crossing.
        """
        cutoff = current_ts - self._window_td

        stale = []
        for addr, dq in self._tx_window.items():
            while dq and dq[0] < cutoff:
                dq.popleft()
            # Prune eth_in_window in sync
            edq = self._eth_in_win.get(addr)
            if edq:
                while edq and edq[0][0] < cutoff:
                    edq.popleft()
            if not dq:
                stale.append(addr)

        for addr in stale:
            del self._tx_window[addr]
            self._eth_in_win.pop(addr, None)
            # Keep _first_seen and _max_nonce — cheap and useful for re-activation

        # tx_count TTL GC (prune young entries; established is permanent)
        tc_cutoff = current_ts - self._tx_count_ttl
        stale_tc  = [a for a, (c, ts) in self._tx_count_cache.items()
                     if ts < tc_cutoff and c <= VEL_MAX_NONCE]
        for a in stale_tc:
            del self._tx_count_cache[a]

        # Cooldown GC
        cooldown_cutoff = current_ts - self._cooldown * 3
        stale_cd = [a for a, ts in self._alerted.items() if ts < cooldown_cutoff]
        for a in stale_cd:
            del self._alerted[a]

    def stats(self) -> dict:
        return {
            "addrs_tracked":   self._addrs_tracked,
            "active_windows":  len(self._tx_window),
            "checks_run":      self._checks_run,
            "alerts_fired":    self._alerts_fired,
            "eoa_skipped":     self._eoa_skipped,
            "nonce_skipped":   self._nonce_skipped,
            "age_skipped":     self._age_skipped,
            "tx_count_skipped": self._tx_count_skipped,
            "min_eth_skipped":  self._min_eth_skipped,  # NEW: [VelocityMinEth]
            "rpc_calls":        self._rpc_calls,
            "established_set":  len(self._established),
            "tx_count_cache":   len(self._tx_count_cache),
            "cooldown_active":  len(self._alerted),
        }


# ═══════════════════════════════════════════════════════════════════
# SECTION 6 — STEP 4: SPOOF TOKEN WATCHER
# ═══════════════════════════════════════════════════════════════════

class SpoofTokenWatcher(BaseDetector):
    """
    Step 4 — Real-time spoof token detection.

    BACKGROUND
    ──────────
    Drainer operators use two spoof-token techniques:

    1. ADDRESS POISONING: Deploy a fake ERC-20 with a homoglyph symbol
       (EꓔH, ĖTḨ, UЅDT) and airdrop it to potential victims. When the
       victim's wallet UI autocompletes the recently-interacted address,
       it matches the poisoned address instead of their legitimate one.

    2. APPROVAL PHISHING: Send a spoof token to a victim, then use a
       fake UI to request an ERC-20 approval for that token. Once
       approved, the drainer contract calls transferFrom() to drain the
       victim's real tokens.

    Real case: @0xUnihax0r investigation
    ─────────────────────────────────────
    Operator hub 0x62ace10c7f2aa0e9b5a8e09cbf5d18d0f8a1ee8a was an
    ACTIVE SENDER of EꓔH and ERC20 spoof tokens — Part B catches this.
    Drain wallet 0xF7cFFC27... sent ĖTḨ — Part A catches the deployment.

    PART A — CONTRACT DEPLOYMENT WATCHER
    ─────────────────────────────────────
    Trigger: tx.to == "" (contract creation)
    Action:
        1. Compute deployed address deterministically:
           addr = keccak256(RLP([sender, nonce]))[-20:]
           Cost: 0 RPC calls (all data already in the tx)
        2. Call symbol() on the deployed address via eth_call
           Cost: 1 RPC call, result cached permanently
        3. Analyse symbol:
           - HOMOGLYPH: any non-ASCII character detected
           - SCAM_NAME: matches SPOOF_SCAM_NAMES (case-insensitive)
           - VISUAL_SIMILAR: cleaned ASCII form matches SPOOF_MAJOR_SYMBOLS
        4. If flagged → fire SPOOF_CONTRACT_DEPLOYED alert

    PART B — ACTIVE SENDER DETECTION
    ─────────────────────────────────
    Trigger: tx.input[:10] matches ERC20_TRANSFER_SEL or
             ERC20_TRANSFERFROM_SEL
    Action:
        1. Decode recipient from calldata — no RPC needed
        2. Look up token symbol — 1 RPC call, cached permanently
        3. If symbol is suspicious, track (sender, token_contract)
           → unique recipients in rolling window
        4. If recipient count ≥ min_recipients → fire SPOOF_TOKEN_SENDER

    RPC BUDGET
    ──────────
    Maximum 1 RPC call per unique contract address ever seen.
    eth_call(symbol()) result cached permanently in _symbol_cache.
    Deployment address computation: 0 RPC (deterministic from tx data).
    Recipient decoding: 0 RPC (calldata parsing only).

    SYMBOL ANALYSIS
    ───────────────
    _analyse_symbol(symbol) returns (is_suspicious, reasons, resembles):

        HOMOGLYPH:
            Any character with ord() > 127. Catches Cyrillic lookalikes
            (А=0x410 vs A=0x41), Lisu characters (ꓔ=0xa4d4), and all
            Unicode confusables regardless of script.

        SCAM_NAME:
            Case-insensitive match against SPOOF_SCAM_NAMES set.
            Catches "ERC20", "AIRDROP", "FREE", etc.

        VISUAL_SIMILAR:
            Strip non-ASCII, uppercase, compare to SPOOF_MAJOR_SYMBOLS.
            "EꓔH" → strip homoglyphs → "EH" → not in set, but
            "ETH " → strip → "ETH" → in set → VISUAL_SIMILAR.
            Also catches partial matches: length within ±1 of a major
            symbol and cleaned form is a substring.
    """

    name = "SPOOF_TOKEN_WATCHER"

    # ── Known homoglyph → ASCII substitution map ─────────────
    # Covers the most-common lookalikes used in real drainer operations.
    # Applied before NFKD decomposition in _visual_normalise().
    _HOMOGLYPH_MAP: dict = {
        # Cyrillic lookalikes (most common in crypto scams)
        "А": "A", "В": "B", "С": "C", "Е": "E", "Н": "H",
        "І": "I", "К": "K", "М": "M", "О": "O", "Р": "P",
        "Ѕ": "S", "Т": "T", "Х": "X", "Ү": "Y", "а": "a",
        "е": "e", "о": "o", "р": "p", "с": "c", "у": "y",
        # Lisu block (U+A4D0–A4FF) — commonly used in crypto spoof symbols
        "ꓔ": "T", "ꓰ": "G", "ꓤ": "R", "ꓲ": "I",
        # Greek lookalikes
        "Α": "A", "Β": "B", "Ε": "E", "Η": "H", "Ι": "I",
        "Κ": "K", "Μ": "M", "Ν": "N", "Ο": "O", "Ρ": "P",
        "Τ": "T", "Υ": "Y", "Χ": "X",
        # Latin lookalikes with diacritics → base form
        "Ė": "E", "Ẹ": "E", "Ḥ": "H", "Ṭ": "T",
        # Full-width ASCII (U+FF01–U+FF5E)
        **{chr(0xFF01 + i): chr(0x21 + i) for i in range(94)},
    }

    def __init__(
        self,
        min_recipients:   int        = SPOOF_DEFAULT_MIN_RECIPIENTS,
        window_minutes:   int        = SPOOF_DEFAULT_WINDOW_MINUTES,
        cooldown_minutes: int        = SPOOF_DEFAULT_COOLDOWN_MINUTES,
        exclude_set:      frozenset  = None,
        enricher:         LabelEnricher = None,
        rpc_url:          str        = None,
    ):
        self._min_recipients = min_recipients
        self._window_td      = timedelta(minutes=window_minutes)
        self._window_min     = window_minutes
        self._cooldown       = timedelta(minutes=cooldown_minutes)
        self._exclude        = exclude_set or frozenset()
        self._enricher       = enricher or LabelEnricher()

        if rpc_url:
            self._w3 = Web3(Web3.HTTPProvider(rpc_url, request_kwargs={"timeout": 10}))
        else:
            self._w3 = None
            print("  [Step 4] WARNING: rpc_url not provided — symbol() calls disabled.")

        # ── Permanent symbol cache ────────────────────────────────
        # Keys: lowercase contract address
        # Values: (symbol_str | None, is_suspicious, reasons, resembles)
        #   None = no symbol (not an ERC-20 or call failed)
        #   ""   = empty symbol (treat as non-suspicious)
        self._symbol_cache: dict = {}

        # ── Part B: recipient tracking ────────────────────────────
        # Key: (sender_addr, token_contract)
        # Value: deque of (block_ts, recipient_addr)
        self._sender_window: dict = defaultdict(deque)  # (sender,token) → deque[ts,addr]

        # ── Cooldown: (sender, token_contract) → last_alert_ts ───
        self._alerted: dict = {}

        # ── GC ───────────────────────────────────────────────────
        self._blocks_since_gc = 0
        self._gc_interval     = 300

        # ── Metrics ──────────────────────────────────────────────
        self._deployments_seen   = 0
        self._deployments_flagged = 0
        self._transfers_seen     = 0
        self._senders_flagged    = 0
        self._symbol_rpc_calls   = 0
        self._symbol_cache_hits  = 0

        print(f"  [Step 4] SpoofTokenWatcher: "
              f"min_recipients={min_recipients}  "
              f"window={window_minutes}min  "
              f"cooldown={cooldown_minutes}min  "
              f"rpc={'ON' if self._w3 else 'OFF'}")

    # ── BaseDetector interface ───────────────────────────────────

    def check_block(
        self,
        block_number: int,
        txs:          list,
        block_ts:     datetime,
    ) -> list:
        """
        Two-phase block scan.
        Phase A: contract creation txs → symbol() → spoof check.
        Phase B: ERC-20 transfer txs → recipient tracking → sender check.
        """
        alerts: list = []

        for tx in txs:
            from_addr = tx.get("from", "").lower()
            to_addr   = tx.get("to", "").lower()
            inp       = tx.get("input", "")
            nonce     = tx.get("nonce", 0)

            # ── Part A: contract deployment ───────────────────────
            if not to_addr:  # contract creation: to is null/empty
                self._deployments_seen += 1
                alert = self._check_deployment(
                    from_addr, nonce, block_number, block_ts, tx
                )
                if alert:
                    alerts.append(alert)
                    self._deployments_flagged += 1

            # ── Part B: ERC-20 transfer ───────────────────────────
            elif (inp and len(inp) >= 10
                  and inp[:10].lower() in (ERC20_TRANSFER_SEL, ERC20_TRANSFERFROM_SEL)):
                self._transfers_seen += 1
                if from_addr and from_addr not in self._exclude:
                    alert = self._check_transfer(
                        from_addr, to_addr, inp, block_number, block_ts
                    )
                    if alert:
                        alerts.append(alert)
                        self._senders_flagged += 1

        # GC
        self._blocks_since_gc += 1
        if self._blocks_since_gc >= self._gc_interval:
            self._gc(block_ts)
            self._blocks_since_gc = 0

        return alerts

    # ── Part A ───────────────────────────────────────────────────

    def _check_deployment(
        self,
        deployer:     str,
        nonce:        int,
        block_number: int,
        block_ts:     datetime,
        tx:           dict,
    ) -> dict | None:
        """
        Called for every contract-creation tx.

        1. Compute deployed address (no RPC)
        2. Fetch symbol() (1 RPC, cached)
        3. Analyse symbol
        4. Build alert if suspicious
        """
        if deployer in self._exclude:
            return None

        # Deployed address — deterministic from deployer + nonce.
        # Same formula used by the EVM. No extra RPC needed.
        deployed = self._compute_contract_address(deployer, nonce)
        if not deployed:
            return None

        symbol, is_suspicious, reasons, resembles = self._fetch_symbol(deployed)
        if not is_suspicious:
            return None

        linfo      = self._enricher.lookup(deployer)
        addr_label = linfo.get("label") or "Unknown"
        ts_str     = block_ts.strftime("%Y-%m-%d %H:%M:%S UTC")

        return {
            "timestamp_utc":    ts_str,
            "block_number":     block_number,
            "alert_type":       "SPOOF_CONTRACT_DEPLOYED",
            "matched_address":  deployed,   # the contract itself is the matched address
            "address_label":    addr_label,
            "address_category": linfo.get("category") or "unknown",
            "direction":        "deploy",
            "explorer_url":     f"https://etherscan.io/address/{deployed}",
            "token_symbol":     symbol,
            "token_contract":   deployed,
            "token_creator":    deployer,
            "spoof_reason":     " | ".join(reasons),
            "resembles":        resembles,
            "recipients":       "",
            "recipient_count":  "",
            "notes": (
                f"deployer={deployer}  nonce={nonce}  "
                f"contract={deployed}  symbol={symbol!r}  "
                f"reason={' | '.join(reasons)}"
            ),
        }

    def _compute_contract_address(self, sender: str, nonce: int) -> str | None:
        """
        Compute the address a CREATE deployment will land at.

        Formula: keccak256(RLP([sender_bytes, nonce]))[-20:]
        This is exactly what the EVM uses — deterministic, free.

        Why not use eth_getTransactionReceipt to get contractAddress?
        Because that requires waiting for the tx to be mined AND an
        extra RPC call. The deterministic formula gives us the address
        immediately from data already in the block tx, at zero cost.

        Edge cases:
            nonce == 0: RLP encodes as 0x80 (empty string)
            nonce < 0x80: single byte
            nonce >= 0x80: big-endian encoded with length prefix
        """
        try:
            from rlp import encode as rlp_encode  # type: ignore
            sender_bytes = bytes.fromhex(sender.lstrip("0x").zfill(40))
            encoded      = rlp_encode([sender_bytes, nonce])
            digest       = Web3.keccak(encoded)
            return "0x" + digest[-20:].hex()
        except ImportError:
            # rlp not installed — fall back to manual RLP encoding
            return self._compute_contract_address_manual(sender, nonce)
        except Exception:
            return None

    def _compute_contract_address_manual(self, sender: str, nonce: int) -> str | None:
        """
        Manual RLP encoding for CREATE address derivation.
        Used when the `rlp` library is not installed.

        RLP encoding rules used here:
            bytes (20 len): 0xd5 header isn't needed — list encoding:
            list of [addr_bytes(20), nonce_bytes]:
                addr_bytes: 0x80+20=0x94 prefix + 20 bytes
                nonce: 0x80 if 0, single byte if 1-127, prefixed if >=128
        """
        try:
            sender_bytes = bytes.fromhex(sender.lstrip("0x").zfill(40))
            # Encode nonce
            if nonce == 0:
                nonce_enc = b"\x80"
            elif nonce < 0x80:
                nonce_enc = bytes([nonce])
            else:
                # Big-endian, strip leading zeros
                nb = nonce.to_bytes((nonce.bit_length() + 7) // 8, "big")
                nonce_enc = bytes([0x80 + len(nb)]) + nb
            # Encode address: 0x94 = 0x80 + 20
            addr_enc = b"\x94" + sender_bytes
            # Encode list: total payload length
            payload  = addr_enc + nonce_enc
            list_enc = bytes([0xc0 + len(payload)]) + payload
            digest   = Web3.keccak(list_enc)
            return "0x" + digest[-20:].hex()
        except Exception:
            return None

    # ── Part B ───────────────────────────────────────────────────

    def _check_transfer(
        self,
        sender:       str,
        token_addr:   str,   # the ERC-20 contract being called
        calldata:     str,
        block_number: int,
        block_ts:     datetime,
    ) -> dict | None:
        """
        Called for every ERC-20 transfer() / transferFrom() tx.

        1. Decode recipient from calldata (0 RPC)
        2. Fetch symbol of token_addr (1 RPC, cached)
        3. Track (sender, token) → rolling window of recipients
        4. If count ≥ threshold → fire SPOOF_TOKEN_SENDER
        """
        # Decode recipient — no RPC needed, pure calldata parsing
        recipient = self._decode_recipient(calldata)
        if not recipient or recipient in self._exclude:
            return None

        # Fetch token symbol — 1 RPC per unique contract, cached
        symbol, is_suspicious, reasons, resembles = self._fetch_symbol(token_addr)
        if not is_suspicious:
            return None

        # Track recipient in rolling window
        key    = (sender, token_addr)
        window = self._sender_window[key]
        window.append((block_ts, recipient))

        # Prune expired entries
        cutoff = block_ts - self._window_td
        while window and window[0][0] < cutoff:
            window.popleft()

        unique_recipients = set(r for _, r in window)
        if len(unique_recipients) < self._min_recipients:
            return None

        # Cooldown check
        last = self._alerted.get(key)
        if last and (block_ts - last) < self._cooldown:
            return None
        self._alerted[key] = block_ts

        linfo      = self._enricher.lookup(sender)
        addr_label = linfo.get("label") or "Unknown"
        ts_str     = block_ts.strftime("%Y-%m-%d %H:%M:%S UTC")
        rec_list   = list(unique_recipients)
        rec_str    = " | ".join(rec_list[:20])  # cap at 20 for CSV

        return {
            "timestamp_utc":    ts_str,
            "block_number":     block_number,
            "alert_type":       "SPOOF_TOKEN_SENDER",
            "matched_address":  sender,
            "address_label":    addr_label,
            "address_category": linfo.get("category") or "unknown",
            "direction":        "from",
            "explorer_url":     f"https://etherscan.io/address/{sender}",
            "token_symbol":     symbol,
            "token_contract":   token_addr,
            "token_creator":    "",
            "spoof_reason":     " | ".join(reasons),
            "resembles":        resembles,
            "recipients":       rec_str,
            "recipient_count":  len(unique_recipients),
            "velocity_window_minutes": self._window_min,
            "notes": (
                f"sender={sender}  token={token_addr}  symbol={symbol!r}  "
                f"recipients={len(unique_recipients)}  "
                f"reason={' | '.join(reasons)}"
            ),
        }

    # ── Symbol helpers ───────────────────────────────────────────

    def _analyse_symbol(self, symbol: str) -> tuple:
        """
        Classify a token symbol as spoof or legitimate.

        Returns: (is_spoof: bool, reasons: list[str], resembles: str)

        Three independent checks in order:
            1. HOMOGLYPH:      any character with ord() > 127 (non-ASCII)
               Catches EꓔH (Lisu), ĖTḨ (Latin diacritics), ЕТН (Cyrillic), etc.
            2. SCAM_NAME:      symbol.lower() in SPOOF_SCAM_NAMES set
               Catches "airdrop", "erc20", "free", "claim", etc.
            3. VISUAL_SIMILAR: only if symbol contains non-ASCII chars AND
               after normalisation matches a major token symbol.
               CRITICAL: pure-ASCII "ETH", "USDT" are NOT flagged — they
               are the legitimate tokens, not spoof tokens.

        A symbol can trigger multiple reasons simultaneously.
        """
        reasons:   list = []
        resembles: str  = ""

        # Check 1: HOMOGLYPH — any non-ASCII character present
        if any(ord(ch) > 127 for ch in symbol):
            reasons.append("HOMOGLYPH")
            # Find which major token it resembles after normalisation
            normalised = self._visual_normalise(symbol)
            if normalised in SPOOF_MAJOR_SYMBOLS:
                resembles = normalised

        # Check 2: SCAM_NAME — generic drainer/phishing token names
        if symbol.strip().lower() in SPOOF_SCAM_NAMES:
            reasons.append("SCAM_NAME")

        # Check 3: VISUAL_SIMILAR — only for non-ASCII symbols not caught by Check 1
        # GUARD: the symbol must contain non-ASCII characters. Pure ASCII "ETH" or
        # "USDT" are legitimate; we must NOT flag them as VISUAL_SIMILAR.
        if not resembles and any(ord(ch) > 127 for ch in symbol):
            normalised = self._visual_normalise(symbol)
            if normalised in SPOOF_MAJOR_SYMBOLS and "HOMOGLYPH" not in reasons:
                reasons.append("VISUAL_SIMILAR")
                resembles = normalised

        return bool(reasons), reasons, resembles

    def _visual_normalise(self, symbol: str) -> str:
        """
        Normalise a token symbol to its likely ASCII equivalent.

        Steps applied in order:
            1. Character substitution via _HOMOGLYPH_MAP
               (explicit known lookalikes: Lisu ꓔ→T, Cyrillic Т→T, etc.)
            2. NFKD decomposition (decomposes accented chars like Ė→E + combining dot)
            3. Strip all non-ASCII residuals (combining diacritics, etc.)
            4. Uppercase

        Examples:
            "EꓔH"  → (ꓔ→T) → "ETH"
            "UЅDT" → (Ѕ→S) → "USDT"
            "ĖTḨ"  → NFKD → strip combining marks → "ETH"
            "ETH"  → unchanged → "ETH"  (ASCII-only, no transformation)
        """
        import unicodedata
        # Step 1: explicit homoglyph substitution
        mapped = "".join(self._HOMOGLYPH_MAP.get(ch, ch) for ch in symbol)
        # Step 2: NFKD decomposition (separates base chars from diacritics)
        decomposed = unicodedata.normalize("NFKD", mapped)
        # Step 3: keep only ASCII printable characters
        ascii_only = "".join(ch for ch in decomposed if ord(ch) < 128)
        # Step 4: uppercase
        return ascii_only.upper()

    def _fetch_symbol(self, contract_addr: str) -> tuple:
        """
        Call symbol() on an ERC-20 contract and analyse the result.

        Returns: (symbol_str, is_suspicious, reasons_list, resembles_str)

        Cached permanently — token symbols don't change.
        Cost: 1 eth_call on first encounter, 0 on every subsequent call.
        Non-ERC-20 contracts return (None, False, [], "").
        """
        key = contract_addr.lower()

        if key in self._symbol_cache:
            self._symbol_cache_hits += 1
            return self._symbol_cache[key]

        result = (None, False, [], "")

        if self._w3 is None:
            self._symbol_cache[key] = result
            return result

        self._symbol_rpc_calls += 1
        try:
            checksum = Web3.to_checksum_address(contract_addr)
            contract = self._w3.eth.contract(
                address=checksum, abi=ERC20_MINIMAL_ABI
            )
            symbol = contract.functions.symbol().call()
        except Exception:
            # Not an ERC-20 or call failed — cache as non-suspicious
            self._symbol_cache[key] = result
            return result

        if not symbol:
            self._symbol_cache[key] = result
            return result

        is_suspicious, reasons, resembles = self._analyse_symbol(symbol)
        result = (symbol, is_suspicious, reasons, resembles)
        self._symbol_cache[key] = result
        return result

    def _decode_recipient(self, calldata: str) -> str | None:
        """
        Decode the recipient address from ERC-20 calldata.
        No RPC — pure string parsing.

        transfer(address to, uint256 amount):
            selector: 0xa9059cbb  (4 bytes)
            param 0:  to          (32 bytes, address right-padded to 32)
            → recipient at bytes 4-36 (hex chars 10-74), take last 20 bytes

        transferFrom(address from, address to, uint256 amount):
            selector: 0x23b872dd  (4 bytes)
            param 0:  from        (32 bytes)
            param 1:  to          (32 bytes)
            → recipient at bytes 36-68 (hex chars 74-138), take last 20 bytes

        We identify the function by the selector prefix already matched
        upstream — both produce a clean 32-byte address slot.
        """
        try:
            sel = calldata[:10].lower()
            if sel == ERC20_TRANSFER_SEL:
                # transfer(address to, uint256): recipient is param 0
                addr_slot = calldata[10:74]      # 32 bytes = 64 hex chars
            elif sel == ERC20_TRANSFERFROM_SEL:
                # transferFrom(from, to, amount): recipient is param 1
                addr_slot = calldata[74:138]     # skip param 0 (32 bytes)
            else:
                return None

            if len(addr_slot) < 64:
                return None

            # Address is right-aligned in the 32-byte slot — take last 20 bytes
            addr = "0x" + addr_slot[-40:].lower()
            # Sanity: must be 42 chars and all hex
            if len(addr) != 42:
                return None
            int(addr, 16)  # raises ValueError if not valid hex
            return addr
        except Exception:
            return None

    # ── Memory management ────────────────────────────────────────

    def _gc(self, current_ts: datetime):
        """Prune expired recipient windows and stale cooldown entries."""
        cutoff = current_ts - self._window_td

        stale_keys = []
        for key, dq in self._sender_window.items():
            while dq and dq[0][0] < cutoff:
                dq.popleft()
            if not dq:
                stale_keys.append(key)

        for k in stale_keys:
            del self._sender_window[k]

        # Cooldown GC
        cd_cutoff = current_ts - self._cooldown * 3
        stale_cd  = [k for k, ts in self._alerted.items() if ts < cd_cutoff]
        for k in stale_cd:
            del self._alerted[k]

    def stats(self) -> dict:
        return {
            "deployments_seen":    self._deployments_seen,
            "deployments_flagged": self._deployments_flagged,
            "transfers_seen":      self._transfers_seen,
            "senders_flagged":     self._senders_flagged,
            "symbol_rpc_calls":    self._symbol_rpc_calls,
            "symbol_cache_hits":   self._symbol_cache_hits,
            "symbol_cache_size":   len(self._symbol_cache),
            "sender_windows":      len(self._sender_window),
            "cooldown_active":     len(self._alerted),
        }


# ═══════════════════════════════════════════════════════════════════
# SECTION 7 — CHAIN MONITOR ORCHESTRATOR
# ═══════════════════════════════════════════════════════════════════

class ChainMonitor:
    """
    Orchestrator: owns the block stream, normalises txs once, routes to
    all registered BaseDetector plugins, and dispatches resulting alerts.

    RESPONSIBILITIES
    ────────────────
    1. WebSocket subscription (or HTTP polling) for new block headers
    2. Fetch each block ONCE via eth_getBlockByNumber(full_transactions=True)
    3. Normalise each tx into a clean dict (no web3 types, no None)
    4. Call check_block() on every registered detector
    5. Collect returned alerts → AlertLogger + TriageDispatcher
    6. Persist state file after each block
    7. Print heartbeat every N blocks

    NORMALISED TX DICT SCHEMA
    ─────────────────────────
        hash            str    lowercase hex
        from            str    lowercase hex
        to              str    lowercase hex ("" for contract creation)
        value_eth       float  native ETH value
        gas             int
        gas_price_gwei  float
        nonce           int
        input           str    hex calldata ("0x" for ETH transfers)
        is_contract_call bool  True if input != "0x"

    WHY SEPARATE WS FOR SUBSCRIPTION + HTTP FOR BLOCK FETCH
    ─────────────────────────────────────────────────────────
    Fetching full blocks (400+ txs during congestion) via the WebSocket
    channel can cause the connection to timeout or stall other messages.
    HTTP has configurable timeouts and built-in retry semantics.
    The WebSocket is used only for lightweight newHeads notifications —
    each notification is ~300 bytes. This is the production-recommended
    pattern for Alchemy and Infura.
    """

    _WS_BACKOFF = [5, 10, 20, 40, 60]

    def __init__(
        self,
        http_url:       str,
        wss_url:        str,
        output_dir:     str,
        detectors:      list,
        catchup_blocks:  int  = 0,
        verbose:         bool = False,
        auto_triage:     bool = False,
        max_concurrent:  int  = TRIAGE_DEFAULT_MAX_CONCURRENT,
        chain:           str  = "ethereum",
    ):
        self.http_url  = http_url
        self.wss_url   = wss_url
        self.chain     = chain
        self.detectors = detectors
        self.verbose   = verbose
        # Keep a typed reference to step1 for watchlist hot-reload
        self._step1 = next(
            (d for d in detectors if isinstance(d, KnownAddressMonitor)), None
        )

        self.w3 = Web3(Web3.HTTPProvider(http_url, request_kwargs={"timeout": 30}))
        # NEW: RpcRetry — boot-time connection check retries through transient
        # network blips (1s/2s backoff) instead of dying on the first attempt.
        MAX_RPC_RETRIES = 3
        for attempt in range(MAX_RPC_RETRIES):
            try:
                if self.w3.is_connected():
                    print(f"[+] Connected to RPC (attempt {attempt + 1})")
                    break
                else:
                    raise ConnectionError("is_connected() returned False")
            except Exception as e:
                if attempt == MAX_RPC_RETRIES - 1:
                    print(f"[!] RPC connection failed after "
                          f"{MAX_RPC_RETRIES} attempts: {e}")
                    sys.exit(1)
                wait = 2 ** attempt  # 1s, 2s, 4s
                print(f"[!] RPC not ready (attempt {attempt + 1}): {e}. "
                      f"Retrying in {wait}s...")
                time.sleep(wait)

        self.logger = AlertLogger(output_dir)
        self.state  = StateManager(output_dir)
        self.triage = TriageDispatcher(
            script_dir=_SCRIPT_DIR,
            output_dir=output_dir,
            enabled=auto_triage,
            max_concurrent=max_concurrent,
            chain=chain,
        )

        self._seen_blocks     = deque(maxlen=500)
        self._catchup_start   = self._resolve_catchup(catchup_blocks)
        self._blocks_scanned  = 0
        self._alerts_total    = 0
        self._session_start   = datetime.now(timezone.utc)
        self._running         = False

        self._print_banner()

    def _resolve_catchup(self, n: int):
        if n <= 0:
            return None
        latest     = self.w3.eth.block_number
        last_saved = self.state.last_block
        if last_saved and last_saved > 0 and latest - last_saved > 0:
            start = max(last_saved + 1, latest - n)
            print(f"[+] Catchup: from block {start:,} "
                  f"(~{latest-last_saved} missed)")
            return start
        start = latest - n
        print(f"[+] Catchup: last {n} blocks (from {start:,})")
        return start

    def _print_banner(self):
        c   = _C
        ts  = self._session_start.strftime("%Y-%m-%d %H:%M:%S UTC")
        blk = self.w3.eth.block_number
        det = ", ".join(d.name for d in self.detectors)
        print(f"\n{c.BOLD}{'═'*62}{c.RESET}")
        print(f"{c.BOLD}  CHAIN MONITOR v{MONITOR_VERSION}{c.RESET}")
        print(f"{'─'*62}")
        print(f"  Started      : {ts}")
        print(f"  Latest block : {blk:,}")
        print(f"  Detectors    : {det}")
        print(f"  Alert log    : {self.logger.csv_path}")
        if self._catchup_start:
            print(f"  Catchup from : block {self._catchup_start:,}")
        triage_status = (
            f"ON  (max {self.triage._max_conc} concurrent  "
            f"thresholds: fan_in>={TRIAGE_CONF_FAN_IN_SENDERS}s/"
            f"{TRIAGE_CONF_FAN_IN_ETH}ETH  "
            f"velocity<={TRIAGE_CONF_VELOCITY_TX_COUNT}tx/"
            f"{TRIAGE_CONF_VELOCITY_ETH}ETH  "
            f"spoof>={TRIAGE_CONF_SPOOF_RECIPIENTS}r)"
        ) if self.triage._enabled else "OFF  (use --auto-triage to enable)"
        print(f"  Auto-triage  : {triage_status}")
        print(f"{c.BOLD}{'═'*62}{c.RESET}\n")

    # ── Block normalisation ───────────────────────────────────────

    @staticmethod
    def _normalise_tx(tx) -> dict:
        """
        Convert a web3.py AttributeDict transaction to a plain dict.

        Key conversions:
            HexBytes hash/input  → lowercase hex string
            None to_addr         → empty string (contract creation)
            int value (wei)      → float ETH
            Any int field        → int (guards against web3 HexInt types)
        """
        raw_hash  = tx.get("hash", b"")
        tx_hash   = (
            raw_hash.hex()
            if isinstance(raw_hash, (bytes, bytearray))
            else str(raw_hash)
        ).lower()

        from_addr = str(tx.get("from") or "").lower()
        to_addr   = str(tx.get("to")   or "").lower()

        raw_val   = tx.get("value", 0)
        value_eth = int(raw_val) / 1e18 if raw_val else 0.0

        raw_input = tx.get("input", b"")
        if isinstance(raw_input, (bytes, bytearray)):
            input_hex = "0x" + raw_input.hex()
        else:
            input_hex = str(raw_input) if raw_input else "0x"

        return {
            "hash":              tx_hash,
            "from":              from_addr,
            "to":                to_addr,
            "value_eth":         value_eth,
            "gas":               int(tx.get("gas",      0) or 0),
            "gas_price_gwei":    int(tx.get("gasPrice", 0) or 0) / 1e9,
            "nonce":             int(tx.get("nonce",    0) or 0),
            "input":             input_hex,
            "is_contract_call":  input_hex not in ("0x", "0x0", ""),
        }

    # ── Block processing ─────────────────────────────────────────

    def _process_block(self, block_number: int) -> int:
        """
        Core hot path. Called once per ~12 seconds on mainnet.

        1. Deduplication check
        2. Single RPC call: eth_getBlockByNumber(N, true)
        3. Normalise all txs → one clean list shared by all detectors
        4. Route to each detector
        5. Dispatch all returned alerts

        Returns number of alerts fired.
        """
        if block_number in self._seen_blocks:
            return 0
        self._seen_blocks.append(block_number)
        self._blocks_scanned += 1

        # Hot-reload watchlist every 30 blocks (~6 min on mainnet)
        if block_number % 30 == 0:
            changed = _watchlist.reload_if_changed()
            if changed and self._step1 is not None:
                self._step1.sync_watchlist(_watchlist)

        try:
            block = self.w3.eth.get_block(block_number, full_transactions=True)
        except Exception as e:
            print(f"  [!!] Block {block_number:,} fetch error: {e}")
            return 0

        if not block or not block.get("transactions"):
            return 0

        block_ts = datetime.fromtimestamp(block["timestamp"], tz=timezone.utc)
        txs      = [self._normalise_tx(tx) for tx in block["transactions"]]

        if self.verbose:
            print(f"  [{block_number:,}] {len(txs):3d} txs  "
                  f"{block_ts.strftime('%H:%M:%S')} UTC", end="\r")

        n_alerts = 0
        for detector in self.detectors:
            try:
                alerts = detector.check_block(block_number, txs, block_ts)
            except Exception as e:
                print(f"  [!!] {detector.name} error at block {block_number}: {e}")
                continue

            for alert in alerts:
                n_alerts          += 1
                self._alerts_total += 1
                alert["chain"] = self.chain
                alert_id           = self.logger.log(alert)
                self.logger.print_alert(alert, alert_id)
                self.triage.dispatch(alert, alert_id)

        self.triage.reap()
        return n_alerts

    def _heartbeat(self, block: int):
        elapsed = (datetime.now(timezone.utc) - self._session_start
                   ).total_seconds() / 60
        print(
            f"  {_C.DIM}[heartbeat]{_C.RESET}  block={block:,}  "
            f"scanned={self._blocks_scanned:,}  alerts={self._alerts_total}  "
            f"uptime={elapsed:.1f}min"
        )
        for det in self.detectors:
            if hasattr(det, "stats"):
                print(f"    {det.name}: {det.stats()}")
        if self.triage._enabled:
            print(f"    TRIAGE_DISPATCHER: {self.triage.stats()}")

    # ── Catchup ───────────────────────────────────────────────────

    def _run_catchup(self):
        if not self._catchup_start:
            return
        latest  = self.w3.eth.block_number
        to_scan = list(range(self._catchup_start, latest + 1))
        total   = len(to_scan)
        if not to_scan:
            return
        print(f"\n[+] Catchup: {total} blocks to process...\n")
        for i, blk in enumerate(to_scan, 1):
            self._process_block(blk)
            if i % 50 == 0:
                self.state.save(blk)
                print(f"  [catchup] {i}/{total} ({i/total*100:.0f}%)  "
                      f"alerts: {self._alerts_total}")
            if i % 10 == 0:
                time.sleep(0.15)
        self.state.save(latest)
        print(f"[+] Catchup done: {self._blocks_scanned} blocks, "
              f"{self._alerts_total} alerts.\n")

    # ── Live loop — WebSocket ─────────────────────────────────────

    async def _subscribe_new_heads(self):
        """
        Async generator: yields confirmed block numbers from Alchemy WebSocket.
        Subscribes to eth_subscription newHeads. Reconnects with exponential backoff.
        Lightweight: only receives block headers (~300 bytes each), not full blocks.
        """
        msg = json.dumps({
            "jsonrpc": "2.0", "id": 1,
            "method": "eth_subscribe", "params": ["newHeads"],
        })
        attempt = 0
        while self._running:
            try:
                async with _ws_lib.connect(
                    self.wss_url,
                    ping_interval=20, ping_timeout=10, close_timeout=5,
                ) as ws:
                    await ws.send(msg)
                    ack    = json.loads(await ws.recv())
                    sub_id = ack.get("result")
                    if not sub_id:
                        raise ConnectionError(f"No sub_id: {ack}")
                    print(f"[WS] Connected (sub_id={sub_id})")
                    attempt = 0
                    async for raw in ws:
                        if not self._running:
                            return
                        try:
                            m = json.loads(raw)
                        except Exception:
                            continue
                        if m.get("method") != "eth_subscription":
                            continue
                        params = m.get("params", {})
                        if params.get("subscription") != sub_id:
                            continue
                        try:
                            yield int(params["result"]["number"], 16)
                        except Exception:
                            continue
            except Exception as e:
                if not self._running:
                    return
                wait = self._WS_BACKOFF[min(attempt, len(self._WS_BACKOFF)-1)]
                print(f"[WS] Error (attempt {attempt+1}): {e} — retry in {wait}s")
                await asyncio.sleep(wait)
                attempt += 1

    async def _live_ws(self):
        hb_every = 100
        last_hb   = None
        async for blk in self._subscribe_new_heads():
            self._process_block(blk)
            self.state.save(blk)
            if last_hb is None or blk - last_hb >= hb_every:
                self._heartbeat(blk)
                last_hb = blk

    # ── Live loop — HTTP polling fallback ─────────────────────────

    async def _live_poll(self):
        print(f"[poll] HTTP polling every {POLL_INTERVAL_SECONDS}s")
        last_blk = self.w3.eth.block_number
        last_hb  = last_blk
        while self._running:
            await asyncio.sleep(POLL_INTERVAL_SECONDS)
            try:
                latest = self.w3.eth.block_number
            except Exception as e:
                print(f"  [!!] eth_blockNumber failed: {e}")
                continue
            for blk in range(last_blk + 1, latest + 1):
                if not self._running:
                    break
                self._process_block(blk)
            if latest > last_blk:
                self.state.save(latest)
            if latest - last_hb >= 100:
                self._heartbeat(latest)
                last_hb = latest
            last_blk = latest

    # ── Entry points ──────────────────────────────────────────────

    async def _run_async(self, use_poll: bool = False):
        self._running = True
        self._run_catchup()
        if use_poll or not _WEBSOCKETS_AVAILABLE:
            await self._live_poll()
        else:
            await self._live_ws()

    def run(self, use_poll: bool = False):
        """Blocking entry point. Ctrl-C to stop gracefully."""
        try:
            asyncio.run(self._run_async(use_poll=use_poll))
        except KeyboardInterrupt:
            self._running = False
            elapsed = (datetime.now(timezone.utc) - self._session_start
                       ).total_seconds() / 60
            print(f"\n\n[+] Monitor stopped.")
            print(f"    Session : {elapsed:.1f} min | "
                  f"Blocks : {self._blocks_scanned:,} | "
                  f"Alerts : {self._alerts_total}")
            print(f"    Log     : {self.logger.csv_path}")


# ═══════════════════════════════════════════════════════════════════
# SECTION 8 — CLI
# ═══════════════════════════════════════════════════════════════════

def _parse_args():
    p = argparse.ArgumentParser(
        description=f"chain_monitor.py v{MONITOR_VERSION}",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python chain_monitor.py                          # Step 1 + Step 2 active
  python chain_monitor.py --steps 1               # Known addresses only
  python chain_monitor.py --steps 2               # Fan-in only
  python chain_monitor.py --fan-in-threshold 3    # Alert at 3+ unique senders
  python chain_monitor.py --fan-in-window 30      # 30-minute window
  python chain_monitor.py --fan-in-min-eth 0.05   # ignore sub-0.05 ETH txs
  python chain_monitor.py --catchup-blocks 200    # scan last 200 blocks first
  python chain_monitor.py --poll                  # HTTP polling (no WebSocket)
  python chain_monitor.py --list-watchset         # print Step 1 watchset, exit
  python chain_monitor.py --auto-triage           # run wallet_investigator on hits
  python chain_monitor.py --steps 3               # Velocity scorer only
  python chain_monitor.py --velocity-threshold 8  # stricter velocity bar
  python chain_monitor.py --velocity-max-age 7    # only wallets under 7 days
        """,
    )
    p.add_argument("--steps",          nargs="+", type=int, default=[1, 2, 3, 4], metavar="N")
    p.add_argument("--watch-categories", nargs="+",
                   default=list(DEFAULT_WATCH_CATEGORIES), metavar="CAT")
    p.add_argument("--add-address",    metavar="ADDR")
    p.add_argument("--add-label",      default="Manual Watch")
    p.add_argument("--add-category",   default="high_risk")
    p.add_argument("--fan-in-threshold",  type=int,   default=FAN_IN_DEFAULT_THRESHOLD)
    p.add_argument("--fan-in-window",     type=int,   default=FAN_IN_DEFAULT_WINDOW_MINUTES)
    p.add_argument("--fan-in-min-eth",    type=float, default=FAN_IN_DEFAULT_MIN_ETH)
    p.add_argument("--fan-in-cooldown",   type=int,   default=FAN_IN_DEFAULT_COOLDOWN_MINUTES)
    p.add_argument(
        "--fan-in-exclude", nargs="+", metavar="ADDR", default=[],
        help=(
            "Addresses to permanently exclude from fan-in detection "
            "(e.g. known protocol hot wallets). Saved to fan_in_excludes.json. "
            "Example: --fan-in-exclude 0xAcross... 0xRoobet..."
        ),
    )
    p.add_argument(
        "--fan-in-auto-suppress", type=int,
        default=FanInDetector.HIGH_VOLUME_THRESHOLD,
        metavar="N",
        help=(
            f"Auto-suppress EOAs receiving from N+ unique senders in one window "
            f"(default: {FanInDetector.HIGH_VOLUME_THRESHOLD}). "
            "These are almost certainly protocol aggregators."
        ),
    )
    p.add_argument(
        "--fan-in-max-age", type=int,
        default=FAN_IN_DEFAULT_MAX_WALLET_AGE_DAYS,
        metavar="DAYS",
        help=(
            f"Suppress fan-in alerts for wallets older than N days "
            f"(default: {FAN_IN_DEFAULT_MAX_WALLET_AGE_DAYS}). "
            "Primary infrastructure filter. Set 0 to disable."
        ),
    )
    p.add_argument(
        "--velocity-threshold", type=int, default=VEL_DEFAULT_TX_THRESHOLD,
        metavar="N",
        help=f"Tx participations in window to trigger velocity alert "
             f"(default: {VEL_DEFAULT_TX_THRESHOLD}).",
    )
    p.add_argument(
        "--velocity-window", type=int, default=VEL_DEFAULT_WINDOW_MINUTES,
        metavar="MIN",
        help=f"Rolling window width in minutes for velocity scoring "
             f"(default: {VEL_DEFAULT_WINDOW_MINUTES}).",
    )
    p.add_argument(
        "--velocity-max-age", type=int, default=VEL_DEFAULT_MAX_AGE_DAYS,
        metavar="DAYS",
        help=f"Skip wallets older than N days in velocity scorer "
             f"(default: {VEL_DEFAULT_MAX_AGE_DAYS}). "
             "Set lower to focus on brand-new wallets only.",
    )
    p.add_argument(
        "--velocity-cooldown", type=int, default=VEL_DEFAULT_COOLDOWN_MINUTES,
        metavar="MIN",
        help=f"Re-alert cooldown per address for velocity scorer "
             f"(default: {VEL_DEFAULT_COOLDOWN_MINUTES}min).",
    )
    # NEW: [VelocityMinEth]
    p.add_argument(
        "--velocity-min-eth", type=float, default=VEL_DEFAULT_MIN_ETH,
        metavar="ETH",
        help=f"Suppress velocity alerts when ETH received in the window is "
             f"below this (default: {VEL_DEFAULT_MIN_ETH}). Filters zero-ETH "
             "bots/minters. Set 0 to disable.",
    )
    p.add_argument(
        "--spoof-min-recipients", type=int, default=SPOOF_DEFAULT_MIN_RECIPIENTS,
        metavar="N",
        help=f"Unique recipients in window to fire Part B alert "
             f"(default: {SPOOF_DEFAULT_MIN_RECIPIENTS}).",
    )
    p.add_argument(
        "--spoof-window", type=int, default=SPOOF_DEFAULT_WINDOW_MINUTES,
        metavar="MIN",
        help=f"Rolling window width for Part B (default: {SPOOF_DEFAULT_WINDOW_MINUTES}min).",
    )
    p.add_argument(
        "--spoof-cooldown", type=int, default=SPOOF_DEFAULT_COOLDOWN_MINUTES,
        metavar="MIN",
        help=f"Re-alert cooldown per sender+token (default: {SPOOF_DEFAULT_COOLDOWN_MINUTES}min).",
    )
    p.add_argument("--catchup-blocks", type=int, default=0, metavar="N")
    p.add_argument("--poll",           action="store_true")
    p.add_argument("--output",         default="./alerts", metavar="DIR")
    p.add_argument("--auto-triage",    action="store_true",
                   help="Enable Step 5: auto-run triage on high-confidence alerts")
    p.add_argument(
        "--triage-max-concurrent", type=int,
        default=TRIAGE_DEFAULT_MAX_CONCURRENT, metavar="N",
        help=f"Max simultaneous triage processes (default: {TRIAGE_DEFAULT_MAX_CONCURRENT}). "
             "Controls Etherscan API rate usage.",
    )
    p.add_argument(
        "--triage-threshold", type=int, default=None, metavar="N",
        help="Override FAN_IN sender threshold for auto-triage trigger "
             "(e.g. --triage-threshold 6 fires on 6+ senders instead of 8).",
    )
    p.add_argument("--verbose",        action="store_true")
    p.add_argument("--list-watchset",  action="store_true")
    return p.parse_args()


def main():
    args = _parse_args()

    http_url = os.getenv("ALCHEMY_MAINNET_URL", "")
    if not http_url:
        print("[!!] ALCHEMY_MAINNET_URL not set in .env")
        sys.exit(1)
    wss_url = os.getenv(
        "ALCHEMY_MAINNET_WSS_URL",
        http_url.replace("https://", "wss://", 1),
    )

    # ── Shared enricher ───────────────────────────────────────────
    enricher = LabelEnricher()

    # ── Exclude set for Step 2: ALL known addresses ───────────────
    # Every KNOWN_LABELS entry (cex, defi, mixer, bridge, high_risk) is
    # excluded from Step 2. Step 1 handles known-bad-actor addresses.
    # Step 2 targets UNKNOWN recipients only.
    exclude_set = frozenset(addr.lower() for addr in KNOWN_LABELS)

    # ── Build detectors ───────────────────────────────────────────
    extra = None
    if args.add_address:
        extra = {args.add_address.lower(): {
            "label": args.add_label, "category": args.add_category
        }}

    step1 = KnownAddressMonitor(
        watch_categories=set(args.watch_categories),
        extra_watchlist=extra,
        enricher=enricher,
        min_eth_value=args.velocity_min_eth,
    ) if 1 in args.steps else None

    step2 = FanInDetector(
        threshold=args.fan_in_threshold,
        window_minutes=args.fan_in_window,
        min_eth=args.fan_in_min_eth,
        cooldown_minutes=args.fan_in_cooldown,
        exclude_set=exclude_set,
        enricher=enricher,
        rpc_url=http_url,
        output_dir=args.output,
        extra_excludes=set(args.fan_in_exclude) if args.fan_in_exclude else None,
        etherscan_api_key=os.getenv("ETHERSCAN_API_KEY", ""),
        max_wallet_age_days=args.fan_in_max_age,
    ) if 2 in args.steps else None

    # Apply --fan-in-auto-suppress threshold override
    if step2 and args.fan_in_auto_suppress != FanInDetector.HIGH_VOLUME_THRESHOLD:
        step2.HIGH_VOLUME_THRESHOLD = args.fan_in_auto_suppress
        print(f"  [Step 2] Auto-suppress threshold overridden: "
              f"{args.fan_in_auto_suppress} senders")

    step3 = VelocityScorer(
        window_minutes=args.velocity_window,
        tx_threshold=args.velocity_threshold,
        max_age_days=args.velocity_max_age,
        cooldown_minutes=args.velocity_cooldown,
        min_eth=args.velocity_min_eth,  # NEW: [VelocityMinEth]
        exclude_set=exclude_set,
        enricher=enricher,
        rpc_url=http_url,
    ) if 3 in args.steps else None

    step4 = SpoofTokenWatcher(
        min_recipients=args.spoof_min_recipients,
        window_minutes=args.spoof_window,
        cooldown_minutes=args.spoof_cooldown,
        exclude_set=exclude_set,
        enricher=enricher,
        rpc_url=http_url,
    ) if 4 in args.steps else None

    if args.list_watchset:
        if not step1:
            print("[!] Step 1 not active. Pass --steps 1.")
            return
        print(f"\n{'─'*62}")
        print(f"  Step 1 watchset ({step1.watchset_size()} addresses):")
        print(f"{'─'*62}")
        for addr, info in sorted(step1._watchdict.items()):
            print(f"  {addr}  [{info.get('category','?'):12s}]  {info.get('label','')}")
        print(f"{'─'*62}\n")
        return

    step4 = SpoofTokenWatcher(
        min_recipients=args.spoof_min_recipients,
        window_minutes=args.spoof_window,
        cooldown_minutes=args.spoof_cooldown,
        exclude_set=exclude_set,
        enricher=enricher,
        rpc_url=http_url,
    ) if 4 in args.steps else None

    detectors = [d for d in [step1, step2, step3, step4] if d is not None]
    if not detectors:
        print("[!!] No detectors active. Use --steps 1 2 3 4.")
        sys.exit(1)

    # Apply optional triage threshold override
    if args.triage_threshold is not None:
        import chain_monitor as _cm_self
        _cm_self.TRIAGE_CONF_FAN_IN_SENDERS = args.triage_threshold
        print(f"  [Step 5] Triage threshold overridden: "
              f"fan_in senders >= {args.triage_threshold}")

    ChainMonitor(
        http_url=http_url, wss_url=wss_url,
        output_dir=args.output,
        detectors=detectors,
        catchup_blocks=args.catchup_blocks,
        verbose=args.verbose,
        auto_triage=args.auto_triage,
        max_concurrent=args.triage_max_concurrent,
    ).run(use_poll=args.poll)


if __name__ == "__main__":
    main()


# =============================================================================
# ANALYST NOTES — STEP 2 INVESTIGATION WORKFLOW
# =============================================================================
#
# INTERPRETING A FAN-IN ALERT
# ────────────────────────────
# "Address 0xNEW received ETH from N unique wallets in the last W minutes."
#
# IMMEDIATE TRIAGE (first 5 minutes):
#
#   1. Address age check:
#        etherscan.io/address/0xNEW → "First Transaction" timestamp
#        < 30 days old AND fan-in = very high signal (Step 3 will confirm)
#
#   2. Sender profile:
#        Open the "senders" column in the alert CSV.
#        All fresh wallets (< 100 txs each)?  → drainer victim pattern
#        All from same exchange?              → probably one user, multiple withdrawals
#        Labelled as known DeFi contracts?    → yield aggregator (FP likely)
#
#   3. Recipient activity after alert:
#        Did 0xNEW immediately forward to another address?  → PASSTHROUGH_PATTERN
#        Did it deposit to Tornado Cash?                    → Step 1 fires too
#        Did it bridge to another chain?                    → multi_hop_tracer.py
#
#   4. Run toolkit:
#        python multi_hop_tracer.py 0xNEW ethereum 3
#        python wallet_investigator.py  0xNEW ethereum
#
# CROSS-SIGNAL ANALYSIS (best FP filter)
# ────────────────────────────────────────
# Load the alert CSV in pandas and find addresses with MULTIPLE signal types:
#
#   import pandas as pd
#   df = pd.read_csv("alerts/chain_monitor_alerts.csv")
#
#   # Addresses that hit BOTH Step 1 and Step 2
#   fi_recipients = set(df[df.alert_type=="FAN_IN_DETECTED"]["matched_address"])
#   s1_counterpts = set(df[df.alert_type=="KNOWN_ADDRESS_TRANSACTION"]["counterparty_address"])
#   overlap = fi_recipients & s1_counterpts
#   # → overlap = drainers that collected funds AND then touched a mixer/known bad addr
#
#   # All FAN_IN alerts with > 10 unique senders
#   high_conf = df[(df.alert_type=="FAN_IN_DETECTED") & (df.unique_sender_count > 10)]
#
# TUNING FOR MAINNET NOISE LEVELS
# ─────────────────────────────────
#   High noise (too many FPs):
#     python chain_monitor.py --fan-in-threshold 8 --fan-in-min-eth 0.05
#
#   Missing events (need more sensitivity):
#     python chain_monitor.py --fan-in-threshold 3 --fan-in-window 30
#
#   NFT mint day:
#     python chain_monitor.py --fan-in-min-eth 0.1
#
# NEXT STEPS
# ──────────
# Step 3 — New wallet velocity scorer
# Step 4 — Spoof token watcher
# Step 5 — Automated triage (implement TriageDispatcher fully)
# Step 4 — Spoof token watcher: Part A detects ERC-20 deployments with
#           homoglyph/scam/lookalike symbols (HOMOGLYPH | SCAM_NAME |
#           VISUAL_SIMILAR). Part B tracks active senders distributing
#           spoof tokens to 3+ unique recipients in a 30-min rolling window.
#           Zero Etherscan dependency. symbol() via eth_call, cached forever.
#           Validated: 0x62ace10c (EꓔH sender), 0xF7cFFC27 (ĖTḨ sender).
# =============================================================================