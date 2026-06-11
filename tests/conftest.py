"""
tests/conftest.py
=================
Shared pytest fixtures for the Blockchain Intelligence Toolkit test suite.

CRITICAL ORDERING CONSTRAINT
────────────────────────────
core/database.py instantiates `db = Database()` at import time, which opens
a real psycopg2 ThreadedConnectionPool against PostgreSQL. core/config.py
calls `config.validate()` at import time, which raises EnvironmentError when
required env vars are missing.

This conftest is imported by pytest BEFORE any test module, so the
module-level code below:
  1. injects safe test env-var defaults (real .env values win if present)
  2. replaces psycopg2.pool.ThreadedConnectionPool with a MagicMock

…both BEFORE the first `import core.database` anywhere in the suite.
Result: the whole suite runs with PostgreSQL stopped or absent.
"""

import os
import sys
from datetime import datetime, timezone
from unittest.mock import MagicMock

import pytest

# ── 1. Paths ────────────────────────────────────────────────────────
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

# entity_manager attaches logging.FileHandler(config.log_file) at import
# time; make sure the directory exists no matter where pytest runs from.
os.makedirs(os.path.join(PROJECT_ROOT, "logs"), exist_ok=True)

# ── 2. Test env defaults (before core.config import) ───────────────
# setdefault → values from a real .env / shell env take precedence;
# these only guarantee config.validate() never crashes the test run.
_TEST_ENV = {
    "DB_HOST": "localhost",
    "DB_PORT": "5432",
    "DB_NAME": "test_onchain_intel",
    "DB_USER": "test_user",
    "DB_PASSWORD": "test_password",
    "DUNE_API_KEY": "test-dune-key",
    "ETHERSCAN_API_KEY": "test-etherscan-key",
    "ANTHROPIC_API_KEY": "test-anthropic-key",
    "DUNE_QUERY_ID_CEX_WITHDRAWALS": "12345",
    "LOG_FILE": os.path.join(PROJECT_ROOT, "logs", "test_onchain_intel.log"),
}
for _k, _v in _TEST_ENV.items():
    os.environ.setdefault(_k, _v)

# ── 3. Kill the real connection pool (before core.database import) ──
if "core.database" in sys.modules:
    raise RuntimeError(
        "core.database was imported before tests/conftest.py — the mock "
        "connection pool cannot be installed. Run tests via "
        "`python -m pytest tests/` from the project root."
    )

import psycopg2.pool as _pgpool  # noqa: E402

_pgpool.ThreadedConnectionPool = MagicMock(name="MockThreadedConnectionPool")


# ── Mock DB factory ─────────────────────────────────────────────────

def make_mock_db(fetch_one=None, fetch_all=None,
                 cursor_fetchone=None, cursor_fetchall=None):
    """
    Build a MagicMock that mimics core.database.Database.

    fetch_one / fetch_all      → return values (or side_effect if a list
                                 is wrapped in `iter(...)` by the caller)
    cursor_fetchone            → value (or list of values for side_effect)
                                 returned by cursor.fetchone() inside
                                 `with db.get_connection() as conn:` blocks
    cursor_fetchall            → value returned by cursor.fetchall()
    """
    mdb = MagicMock(name="mock_db")
    mdb.fetch_one.return_value = fetch_one
    mdb.fetch_all.return_value = fetch_all if fetch_all is not None else []
    mdb.execute.return_value = 1

    cur = MagicMock(name="mock_cursor")
    if isinstance(cursor_fetchone, list):
        cur.fetchone.side_effect = cursor_fetchone
    else:
        cur.fetchone.return_value = cursor_fetchone
    cur.fetchall.return_value = (
        cursor_fetchall if cursor_fetchall is not None else []
    )

    conn = MagicMock(name="mock_conn")
    conn.cursor.return_value.__enter__.return_value = cur
    conn.cursor.return_value.__exit__.return_value = False

    cm = MagicMock(name="mock_conn_cm")
    cm.__enter__.return_value = conn
    cm.__exit__.return_value = False
    mdb.get_connection.return_value = cm

    # expose internals so tests can assert on executed SQL/params
    mdb.mock_cursor = cur
    mdb.mock_conn = conn
    return mdb


# ── Fixtures ────────────────────────────────────────────────────────

@pytest.fixture
def mock_db(monkeypatch):
    """
    Patch the shared core.database.db singleton so every module that did
    `from core.database import db` (flow_classifier, signal_engine,
    entity_manager, enrichment, dune_connector, dashboard/app.py) talks to
    a MagicMock instead of PostgreSQL.
    """
    from core.database import db as real_db

    mdb = make_mock_db()
    for attr in ("get_connection", "execute", "fetch_one",
                 "fetch_all", "fetch_df"):
        monkeypatch.setattr(real_db, attr, getattr(mdb, attr))
    return mdb


@pytest.fixture
def mock_config(monkeypatch):
    """Patch core.config.config with deterministic test values."""
    from core.config import config

    monkeypatch.setattr(config, "dune_api_key", "test-dune-key")
    monkeypatch.setattr(config, "etherscan_api_key", "test-etherscan-key")
    monkeypatch.setattr(config, "arkham_api_key", "")
    monkeypatch.setattr(config, "anthropic_key", "test-anthropic-key")
    monkeypatch.setattr(config, "dune_query_id_cex_withdrawals", "12345")
    monkeypatch.setattr(config, "dune_query_id_cex_deposits", 0)
    monkeypatch.setattr(config, "db_host", "localhost")
    monkeypatch.setattr(config, "db_name", "test_onchain_intel")
    monkeypatch.setattr(config, "db_user", "test_user")
    monkeypatch.setattr(config, "db_password", "test_password")
    monkeypatch.setattr(config, "publish_threshold", 40)
    return config


@pytest.fixture
def sample_flow_event():
    """A FlowEvent with known values for signal_engine tests."""
    from core.models import FlowEvent

    return FlowEvent(
        pattern_type="cex_withdrawal_hold",
        transactions=[{
            "block_time": datetime(2026, 6, 10, 12, 0, 0, tzinfo=timezone.utc),
            "exchange_wallet": "0x28c6c06298d514db089934071355eeb8cc69ddf8 (Binance)",
            "receiver": "0x1234567890123456789012345678901234567890",
            "symbol": "ETH",
            "amount": 20000.0,
            "amount_usd": 50_000_000.0,
            "tx_hash": "0xdeadbeef",
        }],
        from_address="0x28c6c06298d514db089934071355eeb8cc69ddf8",
        to_address="0x1234567890123456789012345678901234567890",
        from_label="Binance",
        to_label=None,
        token_symbol="ETH",
        total_amount=20000.0,
        total_amount_usd=50_000_000.0,
        block_time=datetime(2026, 6, 10, 12, 0, 0, tzinfo=timezone.utc),
        tx_hash="0xdeadbeef",
        metadata={"exchange_name": "Binance"},
    )


@pytest.fixture
def sample_report_dict():
    """
    Minimal WalletInvestigator.investigate() report with every key that
    write_investigation_to_db() and score_address() read.
    """
    return {
        "address": "0xABCDEF1234567890ABCDEF1234567890ABCDEF12",
        "identity": {
            "label": "Test Wallet",
            "ens": None,
            "category": "unknown",
            "nonce": 5,
            "balance_eth": 12.5,
            "is_contract": False,
        },
        "volume": {
            "eth_in": 100.0,
            "eth_out": 80.0,
            "active_days": 45,
            "unique_tokens": 3,
        },
        "balance_sheet": {
            "total_received": 100.0,
            "to_known_cex": 40.0,
            "to_known_defi": 10.0,
            "to_known_bridge": 0.0,
            "to_known_mixer": 0.0,
            "to_unknown": 30.0,
            "current_balance": 12.5,
            "accounted_pct": 80.0,
        },
        "risk_flags": [
            {"rule": "LOW_NONCE", "severity": "medium",
             "detail": "only 5 outbound txs"},
        ],
    }
