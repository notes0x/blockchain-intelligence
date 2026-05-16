"""
chain_monitor.py
================
Near real-time Ethereum monitoring for blockchain intelligence.
Detects suspected drainer and phishing wallets before they become publicly known.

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
               ┌──────────┴──────────┐
               ▼                     ▼
    KnownAddressMonitor        FanInDetector
    (Step 1 — BaseDetector)    (Step 2 — BaseDetector)
    .check_block(...)          .check_block(...)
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
    python chain_monitor.py --add-address 0xDEAD... --add-label "New Target"
    python chain_monitor.py --catchup-blocks 200
    python chain_monitor.py --poll                      # HTTP polling fallback
    python chain_monitor.py --auto-triage               # run wallet_investigator.py on hits
    python chain_monitor.py --list-watchset             # print Step 1 watchset and exit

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
# =============================================================================

import os
import sys
import json
import time
import asyncio
import argparse
import subprocess
from abc import ABC, abstractmethod
from collections import deque, defaultdict
from datetime import datetime, timedelta, timezone

import pandas as pd
from dotenv import load_dotenv
from web3 import Web3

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

MONITOR_VERSION = "2.0.0-step2"

# ── Step 1 defaults ──────────────────────────────────────────────
DEFAULT_WATCH_CATEGORIES = {"high_risk", "mixer"}

# ── Step 2 defaults ──────────────────────────────────────────────
FAN_IN_DEFAULT_THRESHOLD        = 5
FAN_IN_DEFAULT_WINDOW_MINUTES   = 60
FAN_IN_DEFAULT_MIN_ETH          = 0.01
FAN_IN_DEFAULT_COOLDOWN_MINUTES  = 120
FAN_IN_DEFAULT_MAX_WALLET_AGE_DAYS = 90    # wallets older than this are infrastructure

# ── Alert CSV ────────────────────────────────────────────────────
ALERT_LOG_FILENAME = "chain_monitor_alerts.csv"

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
        self._init_csv()

    def _init_csv(self):
        if not os.path.exists(self.csv_path) or os.path.getsize(self.csv_path) == 0:
            pd.DataFrame(columns=ALERT_COLUMNS).to_csv(self.csv_path, index=False)
            print(f"[+] Alert log created  : {self.csv_path}")
        else:
            try:
                existing  = pd.read_csv(self.csv_path)
                self._seq = len(existing)
                print(f"[+] Alert log resumed  : {self.csv_path} ({self._seq} existing)")
            except Exception:
                pd.DataFrame(columns=ALERT_COLUMNS).to_csv(self.csv_path, index=False)

    def log(self, alert: dict) -> str:
        """Write one alert row to CSV. Returns the generated alert_id."""
        self._seq         += 1
        alert_id           = f"ALERT-{self._seq:06d}"
        alert["alert_id"]  = alert_id
        row = {col: alert.get(col, "") for col in ALERT_COLUMNS}
        pd.DataFrame([row]).to_csv(self.csv_path, mode="a", header=False, index=False)
        return alert_id

    def print_alert(self, alert: dict, alert_id: str):
        """Route to the correct print method based on alert_type."""
        if alert.get("alert_type") == "FAN_IN_DETECTED":
            self._print_fan_in(alert, alert_id)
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


class TriageDispatcher:
    """
    Step 5 stub — fire-and-forget subprocess call to wallet_investigator.py.
    Deduplicates by address: one investigation per address per session.
    """

    def __init__(self, script_dir: str, enabled: bool = False):
        self._script  = os.path.join(script_dir, "wallet_investigator.py")
        self._enabled = enabled
        self._queued: set = set()

    def dispatch(self, address: str, alert_id: str):
        if not self._enabled or address in self._queued:
            return
        self._queued.add(address)
        print(f"\n  {_C.CYAN}[TRIAGE]{_C.RESET} Dispatching → {address}  ({alert_id})")
        try:
            subprocess.Popen(
                [sys.executable, self._script, address, "ethereum"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                cwd=_SCRIPT_DIR,
            )
        except Exception as e:
            print(f"  [!!] Triage failed: {e}")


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
    ):
        self.watch_categories = watch_categories or DEFAULT_WATCH_CATEGORIES
        self._watchdict       = self._build_watchdict(extra_watchlist)
        self._watchset        = frozenset(self._watchdict.keys())
        self._enricher        = enricher or LabelEnricher()
        self._seen_txhashes   = deque(maxlen=10_000)

    def _build_watchdict(self, extra):
        wdict = {
            addr.lower(): info
            for addr, info in KNOWN_LABELS.items()
            if info.get("category") in self.watch_categories
        }
        if extra:
            for addr, info in extra.items():
                wdict[addr.lower()] = info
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
            if to_addr in self._exclude:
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
# SECTION 5 — CHAIN MONITOR ORCHESTRATOR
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
        catchup_blocks: int  = 0,
        verbose:        bool = False,
        auto_triage:    bool = False,
    ):
        self.http_url  = http_url
        self.wss_url   = wss_url
        self.detectors = detectors
        self.verbose   = verbose

        self.w3 = Web3(Web3.HTTPProvider(http_url, request_kwargs={"timeout": 30}))
        if not self.w3.is_connected():
            raise ConnectionError(f"Cannot connect to RPC: {http_url}")

        self.logger = AlertLogger(output_dir)
        self.state  = StateManager(output_dir)
        self.triage = TriageDispatcher(_SCRIPT_DIR, enabled=auto_triage)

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
        print(f"  Auto-triage  : {'ON' if self.triage._enabled else 'OFF'}")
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
                alert_id           = self.logger.log(alert)
                self.logger.print_alert(alert, alert_id)
                self.triage.dispatch(alert.get("matched_address", ""), alert_id)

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
# SECTION 6 — CLI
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
        """,
    )
    p.add_argument("--steps",          nargs="+", type=int, default=[1, 2], metavar="N")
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
    p.add_argument("--catchup-blocks", type=int, default=0, metavar="N")
    p.add_argument("--poll",           action="store_true")
    p.add_argument("--output",         default="./alerts", metavar="DIR")
    p.add_argument("--auto-triage",    action="store_true")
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

    detectors = [d for d in [step1, step2] if d is not None]
    if not detectors:
        print("[!!] No detectors active. Use --steps 1 2.")
        sys.exit(1)

    ChainMonitor(
        http_url=http_url, wss_url=wss_url,
        output_dir=args.output,
        detectors=detectors,
        catchup_blocks=args.catchup_blocks,
        verbose=args.verbose,
        auto_triage=args.auto_triage,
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
# =============================================================================