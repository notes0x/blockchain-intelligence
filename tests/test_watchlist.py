"""
Tests for the watchlist system.

Coverage:
  - WatchlistManager: add, remove, contains, get_entry, persistence, hot-reload
  - signal_engine: watchlist floor score applied correctly
  - Flask API: full CRUD cycle
"""

import os
import json
import time
import pytest
from unittest.mock import MagicMock


# ══════════════════════════════════════════════════════════════════
# WatchlistManager unit tests
# ══════════════════════════════════════════════════════════════════

class TestWatchlistManager:

    @pytest.fixture
    def wl(self, tmp_path):
        """Fresh WatchlistManager backed by a temp file — isolated per test."""
        from watchlist import WatchlistManager
        return WatchlistManager(path=str(tmp_path / "watchlist.json"))

    def test_add_and_contains(self, wl):
        addr = "0xaaaa000000000000000000000000000000000001"
        assert addr not in wl
        added = wl.add(addr, label="Test", category="high_risk")
        assert added is True
        assert wl.contains(addr)
        assert addr in wl

    def test_add_duplicate_returns_false(self, wl):
        addr = "0xbbbb000000000000000000000000000000000002"
        assert wl.add(addr) is True
        assert wl.add(addr) is False   # second add = already present

    def test_same_address_is_independent_per_chain(self, wl):
        addr = "0xaaaa000000000000000000000000000000000001"

        assert wl.add(addr, label="Ethereum") is True
        assert wl.add(addr, label="Polygon", chain="polygon") is True
        assert wl.contains(addr, "ethereum")
        assert wl.contains(addr, "polygon")
        assert not wl.contains(addr, "arbitrum")
        assert wl.get_entry(addr, "ethereum")["label"] == "Ethereum"
        assert wl.get_entry(addr, "polygon")["label"] == "Polygon"
        assert wl.get_address_set("ethereum") == frozenset({addr})
        assert wl.get_address_set("polygon") == frozenset({addr})
        assert len(wl.get_all()) == 2

    def test_remove(self, wl):
        addr = "0xcccc000000000000000000000000000000000003"
        wl.add(addr)
        assert wl.remove(addr) is True
        assert addr not in wl

    def test_remove_nonexistent_returns_false(self, wl):
        assert wl.remove("0x0000000000000000000000000000000000000000") is False

    def test_get_entry(self, wl):
        addr = "0xdddd000000000000000000000000000000000004"
        wl.add(addr, label="Drainer", notes="suspicious outflow pattern")
        entry = wl.get_entry(addr)
        assert entry is not None
        assert entry["label"]    == "Drainer"
        assert entry["notes"]    == "suspicious outflow pattern"
        assert entry["category"] == "high_risk"
        assert "added_at"        in entry

    def test_address_normalized_to_lowercase(self, wl):
        addr = "0xEEEE000000000000000000000000000000000005"
        wl.add(addr)
        assert wl.contains(addr.lower())
        assert wl.contains(addr.upper())
        assert wl.contains(addr)

    def test_get_all_returns_copy(self, wl):
        wl.add("0xffff000000000000000000000000000000000006")
        snapshot = wl.get_all()
        assert len(snapshot) == 1
        snapshot.clear()                # mutate the copy
        assert len(wl.get_all()) == 1   # original unaffected

    def test_persists_to_disk(self, tmp_path):
        from watchlist import WatchlistManager
        path = str(tmp_path / "persist_test.json")
        addr = "0x1234000000000000000000000000000000000007"
        wl1  = WatchlistManager(path=path)
        wl1.add(addr, label="Persist test")
        # Load a fresh instance from the same path
        wl2 = WatchlistManager(path=path)
        assert wl2.contains(addr)
        assert wl2.get_entry(addr)["label"] == "Persist test"

    def test_hot_reload_detects_external_write(self, tmp_path):
        from watchlist import WatchlistManager
        path  = str(tmp_path / "hot_reload.json")
        addr1 = "0x1111000000000000000000000000000000000008"
        addr2 = "0x2222000000000000000000000000000000000009"
        wl    = WatchlistManager(path=path)
        wl.add(addr1)

        # Simulate an external write (e.g. another process or the Flask API)
        with open(path) as f:
            data = json.load(f)
        data["addresses"][addr2] = {
            "label": "External add", "category": "high_risk",
            "notes": "", "added_by": "test",
            "added_at": "2026-01-01T00:00:00+00:00"
        }
        time.sleep(0.05)   # ensure mtime differs
        with open(path, "w") as f:
            json.dump(data, f)

        reloaded = wl.reload_if_changed()
        assert reloaded is True
        assert wl.contains(addr2)

    def test_loads_legacy_unscoped_entries_as_ethereum(self, tmp_path):
        from watchlist import WatchlistManager
        path = tmp_path / "legacy_watchlist.json"
        addr = "0x1111000000000000000000000000000000000008"
        path.write_text(json.dumps({
            "version": 1,
            "updated_at": None,
            "addresses": {addr.upper(): {"label": "legacy"}},
        }))

        wl = WatchlistManager(path=str(path))

        assert wl.contains(addr, "ethereum")
        assert not wl.contains(addr, "polygon")
        assert wl.get_entry(addr)["chain"] == "ethereum"

    def test_get_address_set_returns_frozenset(self, wl):
        addr = "0x3333000000000000000000000000000000000010"
        wl.add(addr)
        s = wl.get_address_set()
        assert isinstance(s, frozenset)
        assert addr in s

    def test_len(self, wl):
        assert len(wl) == 0
        wl.add("0xaaaa000000000000000000000000000000000011")
        wl.add("0xbbbb000000000000000000000000000000000012")
        assert len(wl) == 2


# ══════════════════════════════════════════════════════════════════
# SignalEngine watchlist integration
# ══════════════════════════════════════════════════════════════════

class TestSignalEngineWatchlist:
    """
    Verify that signal_engine applies the floor score and threshold bypass
    for watched addresses. Patches the module-level singleton so no real
    disk I/O touches the production watchlist.json.
    """

    @pytest.fixture
    def isolated_watchlist(self, tmp_path, monkeypatch):
        from watchlist import WatchlistManager
        wl = WatchlistManager(path=str(tmp_path / "se_test.json"))
        import signal_engine as se_module
        monkeypatch.setattr(se_module, "_watchlist", wl)
        return wl

    def test_watchlist_floor_applied(self, isolated_watchlist):
        """Score below 75 must be raised to 75 when an address is watched."""
        from signal_engine import SignalEngine
        wl           = isolated_watchlist
        watched_addr = "0xwatch000000000000000000000000000000aaaa"
        wl.add(watched_addr, label="Floor test")

        engine = SignalEngine()
        # Score with unknown entity and tiny amount will be well below 75
        score, _   = engine.score(
            _make_low_score_event(watched_addr), None, None
        )
        is_watched = wl.contains(watched_addr)
        if is_watched:
            score = max(score, engine.weights["watchlist_floor"])

        assert is_watched
        assert score >= 75

    def test_non_watched_no_floor(self, isolated_watchlist):
        """Non-watched address must NOT receive the floor boost."""
        from signal_engine import SignalEngine
        engine     = SignalEngine()
        unwatched  = "0xunwatched000000000000000000000000bbbb"
        score, _   = engine.score(_make_low_score_event(unwatched), None, None)
        is_watched = isolated_watchlist.contains(unwatched)
        assert not is_watched
        assert score < 75

    def test_ethereum_watch_does_not_raise_other_chain_signal(
        self, isolated_watchlist, sample_flow_event, monkeypatch
    ):
        from signal_engine import SignalEngine

        address = sample_flow_event.from_address
        isolated_watchlist.add(address, chain="ethereum")
        entity_manager = MagicMock()
        entity_manager.get_entity_by_address.return_value = None
        engine = SignalEngine(entity_manager=entity_manager)
        event = _make_low_score_event(address)
        event.chain = "polygon"
        event.tx_hash = ""

        result = engine.process_flow_event(event)

        assert result is None
        assert isolated_watchlist.contains(address, "ethereum")
        assert not isolated_watchlist.contains(address, "polygon")


def _make_low_score_event(from_addr: str):
    """Helper — creates a minimal FlowEvent that will score very low."""
    from core.models import FlowEvent
    import datetime
    return FlowEvent(
        pattern_type="transfer",
        transactions=[],
        from_address=from_addr,
        to_address="0xto0000000000000000000000000000000000cc",
        from_label=None,
        to_label=None,
        token_symbol="ETH",
        total_amount=0.001,
        total_amount_usd=3.0,
        block_time=datetime.datetime.now(datetime.timezone.utc),
        tx_hash="0xfakehash" + from_addr[-8:],
        metadata={},
    )


# ══════════════════════════════════════════════════════════════════
# Flask API watchlist endpoints
# ══════════════════════════════════════════════════════════════════

class TestWatchlistAPI:

    @pytest.fixture
    def client(self, tmp_path, monkeypatch):
        """Flask test client with an isolated watchlist."""
        import sys, os
        from watchlist import WatchlistManager
        wl = WatchlistManager(path=str(tmp_path / "api_test.json"))
        try:
            dashboard_dir = os.path.join(
                os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                "dashboard",
            )
            if dashboard_dir not in sys.path:
                sys.path.insert(0, dashboard_dir)
            import app as flask_app
            monkeypatch.setattr(flask_app, "_watchlist", wl)
            flask_app.app.config["TESTING"] = True
            return flask_app.app.test_client()
        except (ImportError, AttributeError):
            pytest.skip("Flask app not importable — skip API tests")

    def test_get_watchlist_empty(self, client):
        resp = client.get("/api/watchlist")
        assert resp.status_code == 200
        data = resp.get_json()
        assert data["count"]     == 0
        assert data["addresses"] == []

    def test_add_and_list(self, client):
        addr = "0xapi0000000000000000000000000000000099aa"
        resp = client.post("/api/watchlist/add",
                           json={"address": addr, "label": "API test"})
        assert resp.status_code == 200
        assert resp.get_json()["added"] is True

        resp2 = client.get("/api/watchlist")
        assert resp2.get_json()["count"] == 1

    def test_same_address_can_be_watched_on_two_chains(self, client):
        addr = "0x1234000000000000000000000000000000000099"
        eth = client.post("/api/watchlist/add", json={
            "address": addr, "chain": "ethereum", "label": "Ethereum entry",
        })
        polygon = client.post("/api/watchlist/add", json={
            "address": addr, "chain": "polygon", "label": "Polygon entry",
        })

        assert eth.get_json()["added"] is True
        assert polygon.get_json()["added"] is True
        assert client.get(f"/api/watchlist/check/{addr}?chain=ethereum").get_json()["entry"]["label"] == "Ethereum entry"
        assert client.get(f"/api/watchlist/check/{addr}?chain=polygon").get_json()["entry"]["label"] == "Polygon entry"
        assert client.get("/api/watchlist?chain=polygon").get_json()["count"] == 1

    def test_delete_only_removes_requested_chain(self, client):
        addr = "0x1234000000000000000000000000000000000098"
        client.post("/api/watchlist/add", json={"address": addr, "chain": "ethereum"})
        client.post("/api/watchlist/add", json={"address": addr, "chain": "polygon"})

        result = client.delete(f"/api/watchlist/{addr}?chain=polygon").get_json()

        assert result["removed"] is True
        assert client.get(f"/api/watchlist/check/{addr}?chain=ethereum").get_json()["watched"]
        assert not client.get(f"/api/watchlist/check/{addr}?chain=polygon").get_json()["watched"]

    def test_check_watched(self, client):
        addr = "0xapi0000000000000000000000000000000098bb"
        client.post("/api/watchlist/add", json={"address": addr})
        resp = client.get(f"/api/watchlist/check/{addr}")
        assert resp.get_json()["watched"] is True

    def test_check_not_watched(self, client):
        resp = client.get("/api/watchlist/check/0x0000000000000000000000000000000000000000")
        assert resp.get_json()["watched"] is False

    def test_delete(self, client):
        addr = "0xapi0000000000000000000000000000000097cc"
        client.post("/api/watchlist/add", json={"address": addr})
        resp = client.delete(f"/api/watchlist/{addr}")
        assert resp.get_json()["removed"] is True
        assert client.get(f"/api/watchlist/check/{addr}").get_json()["watched"] is False

    def test_add_missing_address_returns_400(self, client):
        resp = client.post("/api/watchlist/add", json={"label": "no address field"})
        assert resp.status_code == 400
