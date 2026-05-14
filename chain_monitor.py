"""
chain_monitor.py
================
Near real-time Ethereum monitoring for blockchain intelligence.
Detects suspected drainer and phishing wallets before they become publicly known.

STEP 1 — Known Address Monitor
    Alert when any address in KNOWN_LABELS (or an ad-hoc watchlist) matching
    the configured watch-categories transacts on-chain.

Part of the blockchain-intelligence toolkit.
Imports KNOWN_LABELS and LabelEnricher from wallet_investigator.py.
Does NOT duplicate code.

Architecture
────────────
    Alchemy WebSocket (newHeads)
        │
        ▼
    KnownAddressMonitor._subscribe_new_heads()   ← yields block numbers
        │
        ▼
    ._scan_block(block_number)                   ← full block + txs via HTTP
        │  iterates every tx in block
        ▼
    match against self._watchset (O(1) set lookup)
        │  on hit
        ▼
    AlertLogger.log()      → appends row to alert CSV
    AlertLogger.print_alert()  → ANSI terminal notification
        │  if --auto-triage
        ▼
    TriageDispatcher.run_wallet_investigator()   ← Step 5 (stub here)

Transports
──────────
    Primary   : Alchemy WebSocket eth_subscribe newHeads   (real-time, ~12s lag)
    Fallback  : HTTP polling every POLL_INTERVAL seconds   (--poll flag)

Rate limits
───────────
    WebSocket : 1 eth_getBlockByNumber call per block (~12 s)
                → well within free Alchemy plan
    HTTP poll : same; polling mode adds 1 call per POLL_INTERVAL
    Etherscan : not used in Step 1 (reserved for triage in Step 5)

Usage
─────
    # Default: watch high_risk + mixer categories
    python chain_monitor.py

    # Watch only high_risk
    python chain_monitor.py --watch-categories high_risk

    # Add an ad-hoc address (not in KNOWN_LABELS)
    python chain_monitor.py --add-address 0xDEAD... --add-label "Suspected Drainer"

    # Scan the last 50 blocks on startup before going live (catchup mode)
    python chain_monitor.py --catchup-blocks 50

    # Use HTTP polling fallback instead of WebSocket
    python chain_monitor.py --poll

    # Custom output directory
    python chain_monitor.py --output ./alerts --verbose

Dependencies
────────────
    pip install websockets web3 python-dotenv pandas requests
"""

# =============================================================================
# CHANGE LOG
# Step 1 — Known address monitor: newHeads WebSocket block scan
# =============================================================================

import os
import sys
import json
import time
import asyncio
import argparse
import subprocess
from collections import deque
from datetime import datetime, timezone

import pandas as pd
import requests
from dotenv import load_dotenv
from web3 import Web3

load_dotenv()

# ─────────────────────────────────────────────────────────────────
# PATH SETUP — allow import of wallet_investigator from same directory
# regardless of where this script is launched from.
# ─────────────────────────────────────────────────────────────────

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

# ─────────────────────────────────────────────────────────────────
# IMPORT FROM WALLET_INVESTIGATOR — no code duplication
# Only import what Step 1 needs:
#   KNOWN_LABELS   — the address → label/category database
#   LabelEnricher  — label lookup for counterparty addresses
# We do NOT import WalletInvestigator at the top level because its
# __init__ connects to RPC and Etherscan (slow). It is lazily
# imported in TriageDispatcher only when --auto-triage is active.
# ─────────────────────────────────────────────────────────────────

try:
    from wallet_investigator import KNOWN_LABELS, LabelEnricher
except ImportError as e:
    print(f"[!!] Could not import from wallet_investigator.py: {e}")
    print(f"     Expected location: {_SCRIPT_DIR}/wallet_investigator.py")
    sys.exit(1)

# ─────────────────────────────────────────────────────────────────
# WEBSOCKETS — optional; graceful fallback to HTTP polling
# ─────────────────────────────────────────────────────────────────

try:
    import websockets
    _WEBSOCKETS_AVAILABLE = True
except ImportError:
    _WEBSOCKETS_AVAILABLE = False
    print("[!] websockets not installed. Falling back to HTTP polling.")
    print("    Install with: pip install websockets")

# ─────────────────────────────────────────────────────────────────
# CONSTANTS
# ─────────────────────────────────────────────────────────────────

MONITOR_VERSION = "1.0.0-step1"

# ── Categories from KNOWN_LABELS that trigger alerts by default ──
#    high_risk : known bad actors, investigation targets
#    mixer     : Tornado Cash, Railgun, Privacy Pools etc.
#    Add "cex" or "bridge" here to widen the net (expect noise).
DEFAULT_WATCH_CATEGORIES = {"high_risk", "mixer"}

# ── Alert CSV ────────────────────────────────────────────────────
ALERT_LOG_FILENAME = "chain_monitor_alerts.csv"

ALERT_COLUMNS = [
    "alert_id",           # ALERT-000001
    "timestamp_utc",      # 2025-05-14 12:00:00 UTC
    "block_number",       # 21_900_000
    "alert_type",         # KNOWN_ADDRESS_TRANSACTION
    "matched_address",    # 0x...
    "address_label",      # "Tornado Cash 100 ETH"
    "address_category",   # mixer | high_risk | ...
    "direction",          # "from" (watched addr sent) | "to" (received)
    "counterparty_address",
    "counterparty_label", # from KNOWN_LABELS if recognised
    "value_eth",          # 0.12345
    "tx_hash",
    "explorer_url",       # https://etherscan.io/tx/0x...
    "notes",
]

# ── Block polling fallback ───────────────────────────────────────
POLL_INTERVAL = 13          # seconds (approximate Ethereum block time)
CATCHUP_BATCH  = 20         # max blocks to fetch in parallel during catchup

# ── State file (tracks last processed block across restarts) ─────
STATE_FILENAME = "chain_monitor_state.json"

# ─────────────────────────────────────────────────────────────────
# TERMINAL COLORS (ANSI escape codes — no external dependency)
# ─────────────────────────────────────────────────────────────────

class _C:
    """ANSI color constants."""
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


# ─────────────────────────────────────────────────────────────────
# ALERT LOGGER
# Handles: CSV persistence + ANSI terminal output
# ─────────────────────────────────────────────────────────────────

class AlertLogger:
    """
    Thread-safe (append-mode CSV writes are atomic on Linux/macOS)
    alert logger with formatted terminal output.
    """

    # Map category → (ANSI color, emoji icon)
    _ALERT_STYLE: dict[str, tuple[str, str]] = {
        "high_risk":  (_C.RED,     "🚨"),
        "mixer":      (_C.MAGENTA, "🌀"),
        "sanctioned": (_C.RED,     "⛔"),
        "cex":        (_C.BLUE,    "🏦"),
        "bridge":     (_C.CYAN,    "🌉"),
    }
    _DEFAULT_STYLE = (_C.YELLOW, "⚠️ ")

    def __init__(self, output_dir: str):
        os.makedirs(output_dir, exist_ok=True)
        self.output_dir  = output_dir
        self.csv_path    = os.path.join(output_dir, ALERT_LOG_FILENAME)
        self._alert_seq  = 0
        self._init_csv()

    def _init_csv(self):
        """Create or resume the alert CSV."""
        if not os.path.exists(self.csv_path) or os.path.getsize(self.csv_path) == 0:
            pd.DataFrame(columns=ALERT_COLUMNS).to_csv(self.csv_path, index=False)
            print(f"[+] Alert log created  : {self.csv_path}")
        else:
            try:
                existing = pd.read_csv(self.csv_path)
                self._alert_seq = len(existing)
                print(f"[+] Alert log resumed  : {self.csv_path} "
                      f"({self._alert_seq} existing alerts)")
            except Exception:
                # Corrupted CSV — start fresh
                pd.DataFrame(columns=ALERT_COLUMNS).to_csv(self.csv_path, index=False)

    def log(self, alert: dict) -> str:
        """
        Append an alert to the CSV. Returns the generated alert_id.

        Uses append mode (mode="a") — safe for long-running processes.
        No file locking needed because Python's csv write + OS append
        are atomic on POSIX systems for rows < 4096 bytes.
        """
        self._alert_seq += 1
        alert_id          = f"ALERT-{self._alert_seq:06d}"
        alert["alert_id"] = alert_id

        # Build row with all ALERT_COLUMNS in order; missing keys → ""
        row = {col: alert.get(col, "") for col in ALERT_COLUMNS}
        pd.DataFrame([row]).to_csv(
            self.csv_path, mode="a", header=False, index=False
        )
        return alert_id

    def print_alert(self, alert: dict, alert_id: str):
        """
        Print a formatted terminal notification.

        Layout:
        ──────────────────────────────────────────────────────────
        🚨  [KNOWN ADDRESS ALERT]  2025-05-14 12:34:56 UTC
          Alert ID   : ALERT-000001
          Block      : 21,900,000  (https://etherscan.io/block/...)
          Address    : 0x910cbd5...  ← the watched address
          Label      : Tornado Cash 100 ETH
          Category   : MIXER
          Direction  : FROM  ← watched addr SENT the tx
          Counterpty : 0xABCD...  (Unknown)
          Value      : 0.10000 ETH
          Tx Hash    : 0x1234...
          Explorer   : https://etherscan.io/tx/0x1234...
          Notes      : Block 21900000 | gas=21000 | nonce=42
        ──────────────────────────────────────────────────────────
        """
        c    = _C
        cat  = alert.get("address_category", "")
        color, icon = self._ALERT_STYLE.get(cat, self._DEFAULT_STYLE)
        sep  = f"{color}{c.BOLD}{'─'*62}{c.RESET}"

        ts       = alert.get("timestamp_utc", "")
        blk      = alert.get("block_number", "")
        direction = alert.get("direction", "")
        # Annotate direction in plain English
        dir_str = f"{direction.upper()}  ← watched addr {'SENT' if direction == 'from' else 'RECEIVED'}"

        print(sep)
        print(f"{icon} {color}{c.BOLD} [KNOWN ADDRESS ALERT]{c.RESET}  "
              f"{c.DIM}{ts}{c.RESET}")
        print(f"  {c.BOLD}Alert ID   :{c.RESET} {c.WHITE}{alert_id}{c.RESET}")
        print(f"  {c.BOLD}Block      :{c.RESET} "
              f"{c.CYAN}{blk:,}{c.RESET}  "
              f"{c.DIM}https://etherscan.io/block/{blk}{c.RESET}")
        print(f"  {c.BOLD}Address    :{c.RESET} {color}{alert.get('matched_address', '')}{c.RESET}")
        print(f"  {c.BOLD}Label      :{c.RESET} {c.BOLD}{alert.get('address_label', 'Unknown')}{c.RESET}")
        print(f"  {c.BOLD}Category   :{c.RESET} {color}{cat.upper()}{c.RESET}")
        print(f"  {c.BOLD}Direction  :{c.RESET} {c.YELLOW}{dir_str}{c.RESET}")
        print(f"  {c.BOLD}Counterpty :{c.RESET} {alert.get('counterparty_address', '')}  "
              f"{c.DIM}({alert.get('counterparty_label', 'Unknown')}){c.RESET}")
        print(f"  {c.BOLD}Value      :{c.RESET} {c.GREEN}"
              f"{float(alert.get('value_eth', 0)):.5f} ETH{c.RESET}")
        print(f"  {c.BOLD}Tx Hash    :{c.RESET} {alert.get('tx_hash', '')}")
        print(f"  {c.BOLD}Explorer   :{c.RESET} {c.CYAN}"
              f"{alert.get('explorer_url', '')}{c.RESET}")
        if alert.get("notes"):
            print(f"  {c.BOLD}Notes      :{c.RESET} {c.DIM}{alert.get('notes', '')}{c.RESET}")
        print(sep)


# ─────────────────────────────────────────────────────────────────
# STATE MANAGER
# Persists the last processed block number across restarts.
# Enables catchup mode: scan missed blocks before going live.
# ─────────────────────────────────────────────────────────────────

class StateManager:
    """
    Reads/writes chain_monitor_state.json.
    Schema:
        {
            "last_processed_block": 21900000,
            "last_updated": "2025-05-14T12:00:00+00:00"
        }
    """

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
        data = {
            "last_processed_block": last_block,
            "last_updated": datetime.now(timezone.utc).isoformat(),
        }
        with open(self._path, "w") as f:
            json.dump(data, f, indent=2)

    @property
    def last_block(self) -> int | None:
        return self.load().get("last_processed_block")


# ─────────────────────────────────────────────────────────────────
# TRIAGE DISPATCHER (Step 5 stub)
# Will be filled in at Step 5. Placed here so Step 1 can reference
# the interface without errors when --auto-triage is passed.
# ─────────────────────────────────────────────────────────────────

class TriageDispatcher:
    """
    Step 5 stub — automated triage of flagged addresses.
    Triggers wallet_investigator.py as a subprocess on each alert
    so the monitor loop is never blocked by a long investigation.

    Running as a subprocess (rather than importing WalletInvestigator
    in-process) has three advantages:
        1. No blocking — the monitor loop keeps processing blocks
        2. No state pollution — each investigation is isolated
        3. Output files land in the standard per-address output dirs

    Full implementation added in Step 5.
    """

    def __init__(self, script_dir: str, enabled: bool = False):
        self._script  = os.path.join(script_dir, "wallet_investigator.py")
        self._enabled = enabled
        self._queued: set[str] = set()   # deduplicate — one triage per address per session

    def dispatch(self, address: str, alert_id: str):
        """
        Fire-and-forget subprocess call to wallet_investigator.py.
        Deduplicates by address within a single monitor session.
        """
        if not self._enabled:
            return
        if address in self._queued:
            if True:  # verbose logging can be hooked here
                print(f"  [triage] {address[:10]}... already queued — skipping")
            return

        self._queued.add(address)
        print(f"\n  {_C.CYAN}[TRIAGE]{_C.RESET} Dispatching wallet_investigator.py "
              f"on {address}  (alert: {alert_id})")

        # Run in background — don't wait for it to finish
        try:
            subprocess.Popen(
                [sys.executable, self._script, address, "ethereum"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                cwd=_SCRIPT_DIR,
            )
        except FileNotFoundError:
            print(f"  [!!] wallet_investigator.py not found at {self._script}")
        except Exception as e:
            print(f"  [!!] Triage dispatch failed: {e}")


# ─────────────────────────────────────────────────────────────────
# KNOWN ADDRESS MONITOR — CORE CLASS
# ─────────────────────────────────────────────────────────────────

class KnownAddressMonitor:
    """
    Step 1: Monitors confirmed Ethereum blocks for transactions
    involving any address in KNOWN_LABELS that matches the
    configured watch-categories.

    Data flow
    ─────────
    WebSocket newHeads → block_number → eth_getBlockByNumber (full=True)
    → iterate tx list → O(1) set lookup against watchset
    → on match → AlertLogger + TriageDispatcher

    Why confirmed blocks, not mempool?
    ───────────────────────────────────
    MempoolWatcher in wallet_investigator.py already covers pending tx
    monitoring. For known bad actors:
        - Confirmed transactions give us definitive direction, value, and
          the actual recipient — pending txs can be replaced (EIP-1559 tips,
          sandwich bots can front-run the replacement).
        - Known drainer/phishing wallets typically execute fast multi-step
          drains within 1–3 blocks anyway. A ~12s lag is acceptable.
        - For ultra-low-latency mempool monitoring of these addresses,
          combine with MempoolWatcher in a separate thread.
    """

    # WebSocket reconnect backoff sequence (seconds)
    _BACKOFF = [5, 10, 20, 40, 60]

    def __init__(
        self,
        wss_url:          str,
        http_url:         str,
        output_dir:       str  = "./alerts",
        watch_categories: set  = None,
        extra_watchlist:  dict = None,   # {addr: {"label": ..., "category": ...}}
        catchup_blocks:   int  = 0,
        verbose:          bool = False,
        auto_triage:      bool = False,
    ):
        self.wss_url     = wss_url
        self.http_url    = http_url
        self.verbose     = verbose
        self.output_dir  = output_dir

        # ── Watchset ─────────────────────────────────────────────
        self.watch_categories = watch_categories or DEFAULT_WATCH_CATEGORIES
        self._watchdict       = self._build_watchdict(extra_watchlist)
        self._watchset        = frozenset(self._watchdict.keys())  # immutable O(1)

        # ── Web3 HTTP provider ────────────────────────────────────
        # Used for eth_getBlockByNumber on each new head.
        # WebSocket is for the subscription only.
        self.w3 = Web3(Web3.HTTPProvider(
            http_url, request_kwargs={"timeout": 30}
        ))
        if not self.w3.is_connected():
            raise ConnectionError(f"Cannot connect to HTTP provider: {http_url}")

        # ── Label enricher (no web3 needed — KNOWN_LABELS only) ──
        self._enricher = LabelEnricher()   # no w3 → no ENS lookups (keep fast)

        # ── Alert logger ─────────────────────────────────────────
        self.logger = AlertLogger(output_dir)

        # ── State / deduplication ─────────────────────────────────
        self._state        = StateManager(output_dir)
        self._seen_blocks  = deque(maxlen=500)   # last 500 block numbers
        self._seen_txhashes = deque(maxlen=10000) # last 10k tx hashes
        self._catchup_from = self._compute_catchup_start(catchup_blocks)

        # ── Triage ───────────────────────────────────────────────
        self._triage = TriageDispatcher(
            script_dir=_SCRIPT_DIR, enabled=auto_triage
        )

        # ── Metrics ──────────────────────────────────────────────
        self._blocks_scanned  = 0
        self._alerts_fired    = 0
        self._session_start   = datetime.now(timezone.utc)
        self._running         = False

        self._print_startup_banner()

    # ── INITIALISATION HELPERS ──────────────────────────────────

    def _build_watchdict(self, extra: dict | None) -> dict:
        """
        Filter KNOWN_LABELS to only the configured categories.
        Merge in any extra addresses (ad-hoc watchlist).

        Returns a lowercase-keyed dict:
            { "0xabc...": {"label": "...", "category": "..."} }
        """
        watchdict = {
            addr.lower(): info
            for addr, info in KNOWN_LABELS.items()
            if info.get("category") in self.watch_categories
        }
        if extra:
            for addr, info in extra.items():
                watchdict[addr.lower()] = info

        # ── Sanity check: print the watchset breakdown ────────────
        counts = {}
        for info in watchdict.values():
            cat = info.get("category", "unknown")
            counts[cat] = counts.get(cat, 0) + 1
        print(f"[+] Watchset built: {len(watchdict)} addresses")
        for cat, n in sorted(counts.items()):
            print(f"    {cat:15s} : {n}")

        return watchdict

    def _compute_catchup_start(self, catchup_blocks: int) -> int | None:
        """
        Determine the first block to scan during catchup mode.
        Returns None if no catchup requested.
        """
        if catchup_blocks <= 0:
            return None

        latest = self.w3.eth.block_number
        state_block = self._state.last_block

        if state_block and state_block > 0:
            # Resume from last processed block if it's within catchup_blocks
            missed = latest - state_block
            if missed > 0:
                start  = max(state_block + 1, latest - catchup_blocks)
                print(f"[+] Catchup mode: resuming from block {start:,} "
                      f"(missed ~{missed} blocks)")
                return start

        # No state file — scan back catchup_blocks from current tip
        start = latest - catchup_blocks
        print(f"[+] Catchup mode: scanning back {catchup_blocks} blocks "
              f"from {latest:,} → starting at {start:,}")
        return start

    def _print_startup_banner(self):
        c    = _C
        ts   = self._session_start.strftime("%Y-%m-%d %H:%M:%S UTC")
        blk  = self.w3.eth.block_number

        print(f"\n{c.BOLD}{'═'*62}{c.RESET}")
        print(f"{c.BOLD}  CHAIN MONITOR v{MONITOR_VERSION}{c.RESET}")
        print(f"  Step 1 — Known Address Monitor")
        print(f"{'─'*62}")
        print(f"  Started        : {ts}")
        print(f"  Watch cats     : {', '.join(sorted(self.watch_categories))}")
        print(f"  Watchset size  : {len(self._watchset)} addresses")
        print(f"  Latest block   : {blk:,}")
        print(f"  Alert log      : {self.logger.csv_path}")
        if self._catchup_from:
            print(f"  Catchup from   : block {self._catchup_from:,}")
        print(f"  Auto-triage    : {'ON ← wallet_investigator.py will run on each alert' if self._triage._enabled else 'OFF (pass --auto-triage to enable)'}")
        print(f"{c.BOLD}{'═'*62}{c.RESET}\n")

    # ── WATCHSET MANAGEMENT ─────────────────────────────────────

    def add_address(
        self, address: str,
        label:    str = "Manual Watch",
        category: str = "high_risk"
    ):
        """
        Add an address to the watchset at runtime.
        Useful for scripted addition of addresses discovered mid-investigation.

        Example:
            monitor.add_address("0xDEAD...", label="New Phishing Wallet", category="high_risk")
        """
        addr = address.lower()
        self._watchdict[addr] = {"label": label, "category": category}
        # Rebuild frozenset (cheap — watchset is small)
        self._watchset = frozenset(self._watchdict.keys())
        print(f"[+] Watchset updated: +{addr}  label={label}  cat={category}  "
              f"(total: {len(self._watchset)})")

    def remove_address(self, address: str):
        """Remove an address from the watchset at runtime."""
        addr = address.lower()
        if addr in self._watchdict:
            del self._watchdict[addr]
            self._watchset = frozenset(self._watchdict.keys())
            print(f"[-] Watchset updated: -{addr}  (total: {len(self._watchset)})")

    # ── BLOCK SCANNING ──────────────────────────────────────────

    def _get_label(self, address: str) -> str:
        """
        Look up a label for any address.
        Uses LabelEnricher (which checks KNOWN_LABELS).
        Returns empty string if unknown.
        """
        result = self._enricher.lookup(address)
        return result.get("label") or ""

    def _scan_block(self, block_number: int) -> list[dict]:
        """
        Fetch a full block and scan every transaction against the watchset.

        Why full_transactions=True?
        ───────────────────────────
        eth_getBlockByNumber with full=True returns complete tx objects
        in a single RPC call. The alternative — fetching hashes only then
        calling eth_getTransactionByHash for each — would cost O(n) calls
        per block (typical block has 200–400 txs). At 5 calls/sec that
        would be 40–80 seconds per block. Full block = 1 call, ~12s budget.

        Deduplication
        ─────────────
        _seen_blocks  : prevents re-scanning if the same block number arrives
                        twice (e.g. WebSocket reconnect mid-block)
        _seen_txhashes: prevents double-alerting on tx hashes seen across
                        overlapping catchup and live ranges

        Returns
        ───────
        List of alert dicts, one per matching transaction.
        Empty list if no matches or block fetch failed.
        """
        if block_number in self._seen_blocks:
            return []
        self._seen_blocks.append(block_number)
        self._blocks_scanned += 1

        try:
            block = self.w3.eth.get_block(block_number, full_transactions=True)
        except Exception as e:
            print(f"  [!!] Failed to fetch block {block_number:,}: {e}")
            return []

        if not block or not block.get("transactions"):
            return []

        # Block timestamp → UTC datetime
        block_ts_utc = datetime.fromtimestamp(
            block["timestamp"], tz=timezone.utc
        )

        alerts = []

        for tx in block["transactions"]:
            # ── Normalise hash ────────────────────────────────────
            raw_hash = tx.get("hash", b"")
            tx_hash  = (
                raw_hash.hex()
                if isinstance(raw_hash, (bytes, bytearray))
                else str(raw_hash)
            ).lower()

            if not tx_hash or tx_hash in self._seen_txhashes:
                continue

            # ── Extract addresses ─────────────────────────────────
            from_addr = (tx.get("from") or "").lower()
            to_addr   = (tx.get("to")   or "").lower()   # "" for contract creation

            # ── Watchset lookup (O(1)) ────────────────────────────
            # Priority: "from" match > "to" match
            # (a watched addr sending is higher-signal than receiving)
            matched_addr = None
            direction    = None
            counterparty = None

            if from_addr in self._watchset:
                matched_addr = from_addr
                direction    = "from"      # watched address is the SENDER
                counterparty = to_addr
            elif to_addr in self._watchset:
                matched_addr = to_addr
                direction    = "to"        # watched address is the RECIPIENT
                counterparty = from_addr

            if not matched_addr:
                continue  # this tx doesn't involve any watched address

            # ── Mark tx as seen ───────────────────────────────────
            self._seen_txhashes.append(tx_hash)

            # ── Build alert dict ──────────────────────────────────
            info      = self._watchdict[matched_addr]
            raw_value = tx.get("value", 0)
            value_eth = (
                int(raw_value) / 1e18
                if isinstance(raw_value, (int, str)) and str(raw_value).isdigit()
                else 0.0
            )

            alert = {
                "timestamp_utc":        block_ts_utc.strftime("%Y-%m-%d %H:%M:%S UTC"),
                "block_number":         block_number,
                "alert_type":           "KNOWN_ADDRESS_TRANSACTION",
                "matched_address":      matched_addr,
                "address_label":        info.get("label", "Unknown"),
                "address_category":     info.get("category", "unknown"),
                "direction":            direction,
                "counterparty_address": counterparty,
                "counterparty_label":   self._get_label(counterparty),
                "value_eth":            f"{value_eth:.5f}",
                "tx_hash":              tx_hash,
                "explorer_url":         f"https://etherscan.io/tx/{tx_hash}",
                "notes": (
                    f"block={block_number}  "
                    f"gas={tx.get('gas', 0)}  "
                    f"nonce={tx.get('nonce', 0)}  "
                    f"gasPrice_gwei={int(tx.get('gasPrice', 0) or 0) / 1e9:.1f}"
                ),
            }
            alerts.append(alert)

        return alerts

    def _process_alerts(self, alerts: list[dict]):
        """
        Log, print, and optionally triage a list of alerts.
        Called after every block scan that produces hits.
        """
        for alert in alerts:
            self._alerts_fired += 1
            alert_id = self.logger.log(alert)
            self.logger.print_alert(alert, alert_id)
            # Step 5 triage hook — no-op until --auto-triage is passed
            self._triage.dispatch(alert["matched_address"], alert_id)

    def _print_heartbeat(self, latest_block: int):
        """Print a periodic status line to confirm the monitor is alive."""
        elapsed_min = (
            datetime.now(timezone.utc) - self._session_start
        ).total_seconds() / 60
        print(
            f"  {_C.DIM}[heartbeat]{_C.RESET}  "
            f"block={latest_block:,}  "
            f"scanned={self._blocks_scanned:,}  "
            f"alerts={self._alerts_fired}  "
            f"uptime={elapsed_min:.1f}min  "
            f"watchset={len(self._watchset)}"
        )

    # ── CATCHUP MODE ─────────────────────────────────────────────

    def _run_catchup(self):
        """
        Synchronously scan missed blocks before entering the live loop.
        Processes blocks in ascending order so the state file advances
        monotonically.
        """
        if not self._catchup_from:
            return

        latest    = self.w3.eth.block_number
        to_scan   = list(range(self._catchup_from, latest + 1))
        total     = len(to_scan)

        print(f"\n[+] Catchup: scanning {total} blocks "
              f"({self._catchup_from:,} → {latest:,})...\n")

        for i, blk in enumerate(to_scan, 1):
            alerts = self._scan_block(blk)
            if alerts:
                self._process_alerts(alerts)
            # Save state every 50 blocks during catchup
            if i % 50 == 0:
                self._state.save(blk)
                pct = i / total * 100
                print(f"  [catchup] {i}/{total} ({pct:.0f}%)  "
                      f"alerts so far: {self._alerts_fired}")
            # Small throttle — eth_getBlockByNumber is free-tier safe
            # but avoid hammering the endpoint during deep catchups
            if i % 10 == 0:
                time.sleep(0.2)

        self._state.save(latest)
        print(f"\n[+] Catchup complete. {self._blocks_scanned} blocks scanned, "
              f"{self._alerts_fired} alerts.\n")

    # ── LIVE MONITOR — WEBSOCKET ─────────────────────────────────

    async def _subscribe_new_heads(self):
        """
        Subscribe to Ethereum newHeads via Alchemy WebSocket.

        Protocol
        ────────
        1. Send eth_subscribe {"params": ["newHeads"]}
        2. Receive subscription ID
        3. Receive eth_subscription notifications as new blocks arrive
        4. Yield each block number as int to the caller
        5. On disconnect: exponential backoff + reconnect

        Why not web3.py's built-in WebSocket?
        ──────────────────────────────────────
        web3.py's WebsocketProvider wraps a sync connection and doesn't
        natively expose async event subscriptions cleanly. The raw
        websockets library gives us a proper async generator, clean
        reconnect control, and explicit ping/timeout management.
        """
        subscribe_payload = json.dumps({
            "jsonrpc": "2.0",
            "id":      1,
            "method":  "eth_subscribe",
            "params":  ["newHeads"],
        })

        attempt = 0

        while self._running:
            try:
                async with websockets.connect(
                    self.wss_url,
                    ping_interval = 20,   # send WS ping every 20s
                    ping_timeout  = 10,   # close if pong not received in 10s
                    close_timeout = 5,
                ) as ws:
                    await ws.send(subscribe_payload)
                    ack     = json.loads(await ws.recv())
                    sub_id  = ack.get("result")

                    if not sub_id:
                        print(f"[WS] Subscription failed: {ack}")
                        raise ConnectionError("No subscription ID returned")

                    print(f"[WS] Connected. Subscribed to newHeads (sub_id={sub_id})")
                    attempt = 0  # reset backoff counter on successful connect

                    async for raw_msg in ws:
                        if not self._running:
                            return

                        try:
                            msg = json.loads(raw_msg)
                        except json.JSONDecodeError:
                            continue

                        # Filter to newHeads events only (ignore subscription acks)
                        if msg.get("method") != "eth_subscription":
                            continue

                        params = msg.get("params", {})
                        if params.get("subscription") != sub_id:
                            continue

                        result    = params.get("result", {})
                        block_hex = result.get("number", "0x0")

                        try:
                            block_num = int(block_hex, 16)
                        except ValueError:
                            continue

                        yield block_num

            except Exception as e:
                if not self._running:
                    return
                wait = self._BACKOFF[min(attempt, len(self._BACKOFF) - 1)]
                print(f"[WS] Error (attempt {attempt+1}): {e}")
                print(f"[WS] Reconnecting in {wait}s...")
                await asyncio.sleep(wait)
                attempt += 1

    async def _live_loop_ws(self):
        """
        Async live monitoring loop using WebSocket newHeads.
        Calls _scan_block on every new block header received.
        """
        heartbeat_interval = 100  # print heartbeat every N blocks
        last_heartbeat_blk = None

        async for block_number in self._subscribe_new_heads():
            if self.verbose:
                print(f"  [Block {block_number:,}] scanning {len(self._watchset)} addrs...",
                      end="\r")

            alerts = self._scan_block(block_number)

            if alerts:
                self._process_alerts(alerts)

            # Persist state every block
            self._state.save(block_number)

            # Heartbeat every 100 blocks (~20 min)
            if (last_heartbeat_blk is None or
                    block_number - last_heartbeat_blk >= heartbeat_interval):
                self._print_heartbeat(block_number)
                last_heartbeat_blk = block_number

    # ── LIVE MONITOR — HTTP POLLING FALLBACK ─────────────────────

    async def _live_loop_poll(self):
        """
        HTTP polling fallback for environments where WebSocket is
        unavailable or blocked. Polls eth_blockNumber every
        POLL_INTERVAL seconds and scans any new blocks.
        """
        print(f"[poll] HTTP polling mode — interval={POLL_INTERVAL}s")
        last_seen_block = self.w3.eth.block_number
        heartbeat_interval = 100
        last_heartbeat_blk = last_seen_block

        while self._running:
            await asyncio.sleep(POLL_INTERVAL)

            try:
                latest = self.w3.eth.block_number
            except Exception as e:
                print(f"  [!!] Could not fetch latest block: {e}")
                continue

            if latest <= last_seen_block:
                continue   # no new blocks yet

            # Scan all new blocks in order
            for blk in range(last_seen_block + 1, latest + 1):
                if not self._running:
                    break
                if self.verbose:
                    print(f"  [Block {blk:,}] scanning...", end="\r")
                alerts = self._scan_block(blk)
                if alerts:
                    self._process_alerts(alerts)

            self._state.save(latest)
            last_seen_block = latest

            if latest - last_heartbeat_blk >= heartbeat_interval:
                self._print_heartbeat(latest)
                last_heartbeat_blk = latest

    # ── ENTRY POINTS ─────────────────────────────────────────────

    async def run_async(self, use_poll: bool = False):
        """
        Full async run: catchup → live loop.
        Called by run() via asyncio.run().
        """
        self._running = True

        # Phase 1 — catchup (synchronous, blocks until complete)
        self._run_catchup()

        # Phase 2 — live monitoring
        if use_poll or not _WEBSOCKETS_AVAILABLE:
            await self._live_loop_poll()
        else:
            await self._live_loop_ws()

    def run(self, use_poll: bool = False):
        """
        Synchronous entry point. Sets up asyncio event loop.
        Handles Ctrl-C gracefully.
        """
        try:
            asyncio.run(self.run_async(use_poll=use_poll))
        except KeyboardInterrupt:
            self._running = False
            elapsed = (
                datetime.now(timezone.utc) - self._session_start
            ).total_seconds() / 60
            print(f"\n\n[+] Monitor stopped by user.")
            print(f"    Session : {elapsed:.1f} min")
            print(f"    Blocks  : {self._blocks_scanned:,}")
            print(f"    Alerts  : {self._alerts_fired}")
            print(f"    Log     : {self.logger.csv_path}")


# ─────────────────────────────────────────────────────────────────
# CLI ENTRY POINT
# ─────────────────────────────────────────────────────────────────

def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=f"chain_monitor.py v{MONITOR_VERSION} — "
                    "Real-time Ethereum intelligence monitor",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Default: watch high_risk + mixer categories
  python chain_monitor.py

  # Watch only high_risk (quieter)
  python chain_monitor.py --watch-categories high_risk

  # Watch only mixers
  python chain_monitor.py --watch-categories mixer

  # Add a custom ad-hoc address not in KNOWN_LABELS
  python chain_monitor.py --add-address 0xDEAD... --add-label "Suspected Drainer"

  # Scan the last 200 confirmed blocks before going live
  python chain_monitor.py --catchup-blocks 200

  # Use HTTP polling (no WebSocket — safer behind firewalls)
  python chain_monitor.py --poll

  # Enable automated triage (runs wallet_investigator.py on each hit)
  python chain_monitor.py --auto-triage

  # Full options
  python chain_monitor.py \\
    --watch-categories high_risk mixer \\
    --add-address 0xDEAD... --add-label "New Target" \\
    --catchup-blocks 50 \\
    --output ./alerts \\
    --auto-triage \\
    --verbose
        """,
    )

    parser.add_argument(
        "--watch-categories",
        nargs="+",
        default=list(DEFAULT_WATCH_CATEGORIES),
        metavar="CAT",
        help=(
            "KNOWN_LABELS categories to watch. "
            f"Default: {sorted(DEFAULT_WATCH_CATEGORIES)}. "
            "Available: high_risk, mixer, cex, defi, bridge"
        ),
    )
    parser.add_argument(
        "--add-address",
        metavar="ADDR",
        help="Additional address to watch (not in KNOWN_LABELS). "
             "Pair with --add-label.",
    )
    parser.add_argument(
        "--add-label",
        metavar="LABEL",
        default="Manual Watch",
        help="Label for --add-address (default: 'Manual Watch')",
    )
    parser.add_argument(
        "--add-category",
        metavar="CAT",
        default="high_risk",
        help="Category for --add-address (default: 'high_risk')",
    )
    parser.add_argument(
        "--catchup-blocks",
        type=int,
        default=0,
        metavar="N",
        help="Scan the last N confirmed blocks before going live. "
             "0 = live-only. Use when resuming after downtime. "
             "State file auto-detects missed blocks if it exists.",
    )
    parser.add_argument(
        "--poll",
        action="store_true",
        help="Use HTTP polling instead of WebSocket (fallback mode). "
             "Use if WebSocket is blocked or unstable.",
    )
    parser.add_argument(
        "--output",
        default="./alerts",
        metavar="DIR",
        help="Output directory for alert CSV and state file. "
             "Default: ./alerts",
    )
    parser.add_argument(
        "--auto-triage",
        action="store_true",
        help="Automatically run wallet_investigator.py on each flagged address "
             "(fire-and-forget subprocess). Step 5 feature — stub in Step 1.",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Print block-by-block progress (noisy but useful for debugging).",
    )
    parser.add_argument(
        "--list-watchset",
        action="store_true",
        help="Print all addresses in the computed watchset and exit.",
    )

    return parser.parse_args()


def main():
    args = _parse_args()

    # ── Resolve RPC URLs from environment ────────────────────────
    http_url = os.getenv("ALCHEMY_MAINNET_URL", "")
    if not http_url:
        print("[!!] ALCHEMY_MAINNET_URL not set in .env")
        sys.exit(1)

    # Derive WebSocket URL: https:// → wss://
    # Alchemy HTTP and WSS endpoints share the same path.
    wss_url = os.getenv(
        "ALCHEMY_MAINNET_WSS_URL",
        http_url.replace("https://", "wss://", 1)
    )

    # ── Build extra watchlist from CLI ────────────────────────────
    extra_watchlist = None
    if args.add_address:
        extra_watchlist = {
            args.add_address.lower(): {
                "label":    args.add_label,
                "category": args.add_category,
            }
        }

    # ── Instantiate monitor ───────────────────────────────────────
    monitor = KnownAddressMonitor(
        wss_url          = wss_url,
        http_url         = http_url,
        output_dir       = args.output,
        watch_categories = set(args.watch_categories),
        extra_watchlist  = extra_watchlist,
        catchup_blocks   = args.catchup_blocks,
        verbose          = args.verbose,
        auto_triage      = args.auto_triage,
    )

    # ── --list-watchset: print and exit ───────────────────────────
    if args.list_watchset:
        print(f"\n{'─'*62}")
        print(f"  Watchset ({len(monitor._watchset)} addresses):")
        print(f"{'─'*62}")
        for addr, info in sorted(monitor._watchdict.items()):
            print(f"  {addr}  [{info.get('category','?'):12s}]  {info.get('label','')}")
        print(f"{'─'*62}\n")
        return

    # ── Start monitoring ──────────────────────────────────────────
    monitor.run(use_poll=args.poll)


if __name__ == "__main__":
    main()


# =============================================================================
# ANALYST NOTES — HOW STEP 1 FITS INTO THE TOOLKIT
# =============================================================================
#
# SIGNAL QUALITY
# ──────────────
# Step 1 is HIGH PRECISION, LOW RECALL by design.
# You will only alert on addresses already in KNOWN_LABELS.
# This catches:
#   - Tornado Cash interactions from wallets not yet investigated
#   - Reactivation of known drainer addresses (John Daghita, MEXC feeders)
#   - Mixer withdrawals that precede a new phishing campaign
#
# You WILL NOT catch:
#   - Brand-new drainer addresses (no entry in KNOWN_LABELS yet)
#   - That's what Steps 2–4 are for (fan-in, velocity, spoof token)
#
# ENRICHING KNOWN_LABELS
# ──────────────────────
# The most impactful thing you can do after Step 1 is running is to
# continuously add newly discovered bad actors to KNOWN_LABELS.
# Sources:
#   - ZachXBT Telegram / Twitter for fresh drainer addresses
#   - Etherscan phishing flagged addresses (scrape /accounts/label/phish)
#   - DeFi Security Alliance alerts
#   - Your own multi_hop_tracer.py outputs — any new cluster wallet
#
# FALSE POSITIVE MANAGEMENT
# ──────────────────────────
# The mixer category will fire frequently — any wallet that has ever
# interacted with Tornado Cash. That's expected. To reduce noise:
#   1. Set --watch-categories high_risk (only known bad actors)
#   2. Or filter the alert CSV post-hoc on address_category
#
# COMBINING WITH MEMPOOL WATCHER
# ──────────────────────────────
# For sub-block alerting on known addresses, combine this script with
# MempoolWatcher from wallet_investigator.py in a daemon thread:
#
#   from wallet_investigator import MempoolWatcher
#   watcher = MempoolWatcher(wss_url=wss_url, watchlist=list(monitor._watchset))
#   import threading
#   t = threading.Thread(target=watcher.start, daemon=True)
#   t.start()
#
# MempoolWatcher catches PENDING txs from your watchset.
# KnownAddressMonitor catches CONFIRMED txs.
# Together: full coverage.
#
# NEXT STEPS IN THE CURRICULUM
# ─────────────────────────────
# Step 2 — Fan-in detector: flag any NEW address receiving from 5+
#           unique wallets within a rolling 1-hour window
# Step 3 — Velocity scorer: flag wallets <30 days old that cross
#           a transaction velocity threshold
# Step 4 — Spoof token watcher: flag new ERC-20 contracts with
#           non-ASCII symbols sending to multiple addresses
# Step 5 — Auto-triage: wire alerts to wallet_investigator.py
# =============================================================================