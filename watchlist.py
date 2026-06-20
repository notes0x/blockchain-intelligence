"""
watchlist.py
============
Thread-safe watchlist manager backed by watchlist.json.

Both Layer 1 (chain_monitor.py) and Layer 2 (signal_engine.py) import the
module-level `watchlist` singleton. The file is the single source of truth.

Hot-reload contract:
  chain_monitor  → calls watchlist.reload_if_changed() every 30 blocks
  signal_engine  → calls watchlist.contains() which does a throttled mtime check
"""

import json
import os
import threading
import logging
from datetime import datetime, timezone
from typing import Dict, Optional

logger = logging.getLogger("watchlist")

WATCHLIST_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "watchlist.json")

_EMPTY_TEMPLATE = {
    "version": 1,
    "updated_at": None,
    "addresses": {}
}


class WatchlistManager:

    RELOAD_INTERVAL_SECONDS = 15  # minimum gap between disk reads in contains()

    def __init__(self, path: str = WATCHLIST_PATH):
        self._path        = path
        self._lock        = threading.RLock()
        self._data: dict  = {"version": 1, "updated_at": None, "addresses": {}}
        self._mtime       = 0.0
        self._last_check  = 0.0   # epoch seconds — throttle contains() disk checks
        self._ensure_file()
        self._load()

    # ── Public write API ─────────────────────────────────────────────

    def add(
        self,
        address:  str,
        label:    str = "Watched",
        category: str = "high_risk",
        notes:    str = "",
        added_by: str = "investigator",
    ) -> bool:
        """Add address to watchlist. Returns True if newly added, False if already present."""
        addr = address.lower().strip()
        with self._lock:
            self._load()
            if addr in self._data["addresses"]:
                return False
            self._data["addresses"][addr] = {
                "label":    label,
                "category": category,
                "notes":    notes,
                "added_by": added_by,
                "added_at": datetime.now(timezone.utc).isoformat(),
            }
            self._save()
            logger.info(f"[Watchlist] Added {addr} | label={label} | by={added_by}")
            return True

    def remove(self, address: str) -> bool:
        """Remove address. Returns True if removed, False if not found."""
        addr = address.lower().strip()
        with self._lock:
            self._load()
            if addr not in self._data["addresses"]:
                return False
            del self._data["addresses"][addr]
            self._save()
            logger.info(f"[Watchlist] Removed {addr}")
            return True

    def update(self, address: str, **kwargs) -> bool:
        """Update label/category/notes for an existing entry. Returns True if updated."""
        addr = address.lower().strip()
        with self._lock:
            self._load()
            if addr not in self._data["addresses"]:
                return False
            for k, v in kwargs.items():
                if k in ("label", "category", "notes"):
                    self._data["addresses"][addr][k] = v
            self._save()
            return True

    # ── Public read API ──────────────────────────────────────────────

    def contains(self, address: str) -> bool:
        """
        O(1) membership test with throttled disk reload.
        Safe to call in hot paths (signal_engine per-event check).
        """
        import time
        addr = address.lower().strip()
        with self._lock:
            now = time.monotonic()
            if now - self._last_check >= self.RELOAD_INTERVAL_SECONDS:
                self._reload_if_changed()
                self._last_check = now
            return addr in self._data["addresses"]

    def get_entry(self, address: str) -> Optional[dict]:
        """Return metadata dict for a watched address, or None."""
        addr = address.lower().strip()
        with self._lock:
            return dict(self._data["addresses"].get(addr, {})) or None

    def get_all(self) -> Dict[str, dict]:
        """Return a shallow copy of the full addresses dict."""
        with self._lock:
            self._reload_if_changed()
            return dict(self._data["addresses"])

    def get_address_set(self) -> frozenset:
        """frozenset of all watched addresses (lowercase). Used by chain_monitor."""
        with self._lock:
            self._reload_if_changed()
            return frozenset(self._data["addresses"].keys())

    def reload_if_changed(self) -> bool:
        """
        Explicit reload check. Returns True if file changed and was reloaded.
        Call this from chain_monitor's main loop every N blocks.
        """
        with self._lock:
            return self._reload_if_changed()

    def __len__(self) -> int:
        with self._lock:
            return len(self._data["addresses"])

    def __contains__(self, address: str) -> bool:
        return self.contains(address)

    def __repr__(self) -> str:
        return f"WatchlistManager(path={self._path!r}, size={len(self)})"

    # ── Internal ──────────────────────────────────────────────────────

    def _ensure_file(self):
        if not os.path.exists(self._path):
            with open(self._path, "w") as f:
                json.dump(_EMPTY_TEMPLATE, f, indent=2)
            logger.info(f"[Watchlist] Initialised empty watchlist at {self._path}")

    def _load(self):
        """Full load from disk. Caller must hold _lock."""
        try:
            with open(self._path) as f:
                raw = json.load(f)
            # Normalize addresses to lowercase
            raw["addresses"] = {
                k.lower(): v for k, v in raw.get("addresses", {}).items()
            }
            self._data  = raw
            self._mtime = os.path.getmtime(self._path)
        except Exception as e:
            logger.warning(f"[Watchlist] Load error: {e}")

    def _reload_if_changed(self) -> bool:
        """mtime-based reload. Caller must hold _lock. Returns True if reloaded."""
        try:
            mtime = os.path.getmtime(self._path)
            if mtime > self._mtime:
                self._load()
                count = len(self._data["addresses"])
                logger.info(f"[Watchlist] Hot-reloaded — {count} addresses")
                return True
        except FileNotFoundError:
            pass
        return False

    def _save(self):
        """Write to disk. Caller must hold _lock."""
        self._data["updated_at"] = datetime.now(timezone.utc).isoformat()
        with open(self._path, "w") as f:
            json.dump(self._data, f, indent=2)
        self._mtime = os.path.getmtime(self._path)


# Module-level singleton — import this everywhere
watchlist = WatchlistManager()
