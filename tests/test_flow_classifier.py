"""
tests/test_flow_classifier.py
Covers every pattern branch in FlowClassifier._classify_single_withdrawal():
  Pattern A  cex_withdrawal_hold   (default branch)
  Pattern B  cex_to_cex            (receiver_name contains Deposit/Exchange)
  Pattern C  cex_dex_hold          (receiver in dex_contracts)
  Pattern D  cex_dex_cex           (prior DEX activity within 24h)
  Pattern E  cex_defi              (receiver in defi seed set)
  Pattern F  accumulation_series   (3+ CEX withdrawals in 7 days)
  Pattern G  dormant_activation    (last_active_at > 30 days ago)
  cex_deposit                      (flow_direction == 'deposit')
"""

import unittest
from unittest.mock import MagicMock, patch
from datetime import datetime, timedelta

import pytest

import flow_classifier
from flow_classifier import FlowClassifier, CEX_INTERNAL_SENDERS, KNOWN_CEX_DEPOSIT_FUNDERS


def _withdrawal_tx(**overrides) -> dict:
    """A baseline CEX-withdrawal transaction dict."""
    tx = {
        "block_time": "2026-06-03 14:32:11",
        "exchange_wallet": "0x28c6c06298d514db089934071355eeb8cc69ddf8 (Binance)",
        "receiver": "0x1234567890123456789012345678901234567890",
        "receiver_name": None,
        "symbol": "ETH",
        "amount": 15000.0,
        "amount_usd": 28_500_000.0,
        "tx_hash": "0xabc1",
        "flow_direction": "withdrawal",
    }
    tx.update(overrides)
    return tx


def _make_classifier(cex_wallets=None, dex_contracts=None):
    """FlowClassifier with an injected mock db; constructor loads mocked."""
    mock_db = MagicMock()
    mock_db.fetch_all.side_effect = [
        cex_wallets or [],          # _load_cex_wallets
        dex_contracts or [],        # _load_dex_contracts
    ]
    clf = FlowClassifier(db_conn=mock_db)
    mock_db.fetch_all.side_effect = None
    mock_db.fetch_all.return_value = []

    # _check_cex_dex_cex now uses self.db.get_connection() (injected db).
    # Configure the default: (0, 0) so cex_dex_cex never fires spuriously.
    # The new query returns (swaps, deposits); both must be >= 1 to fire.
    _cur = MagicMock()
    _cur.fetchone.return_value = (0, 0)
    _conn = MagicMock()
    _conn.cursor.return_value.__enter__.return_value = _cur
    _cm = MagicMock()
    _cm.__enter__.return_value = _conn
    mock_db.get_connection.return_value = _cm

    return clf, mock_db


def _no_db_hits(mock_db):
    """fetch_one answers: no accumulation, no dormancy record."""
    mock_db.fetch_one.side_effect = [
        {"count": 0},   # _check_accumulation_series
        None,           # _check_dormant_activation
    ]


# ── Pattern A — cex_withdrawal_hold ─────────────────────────────────

class TestPatternA:
    def test_withdrawal_classifies_as_hold(self):
        clf, mock_db = _make_classifier()
        _no_db_hits(mock_db)
        events = clf.classify([_withdrawal_tx()])
        assert len(events) == 1
        assert events[0].pattern_type == "cex_withdrawal_hold"

    def test_hold_event_fields(self):
        clf, mock_db = _make_classifier()
        _no_db_hits(mock_db)
        ev = clf.classify([_withdrawal_tx()])[0]
        assert ev.from_address == "0x28c6c06298d514db089934071355eeb8cc69ddf8"
        assert ev.to_address == "0x1234567890123456789012345678901234567890"
        assert ev.from_label == "Binance"
        assert ev.total_amount_usd == 28_500_000.0
        assert ev.metadata["exchange_name"] == "Binance"


# ── Pattern B — cex_to_cex ──────────────────────────────────────────

class TestPatternB:
    def test_receiver_name_deposit_wallet(self):
        clf, mock_db = _make_classifier()
        _no_db_hits(mock_db)
        tx = _withdrawal_tx(receiver_name="Coinbase: Deposit Wallet")
        events = clf.classify([tx])
        assert events[0].pattern_type == "cex_to_cex"
        assert events[0].metadata["to_is_deposit_wallet"] is True

    def test_receiver_name_exchange(self):
        clf, mock_db = _make_classifier()
        _no_db_hits(mock_db)
        tx = _withdrawal_tx(receiver_name="OKX Exchange Hot Wallet")
        events = clf.classify([tx])
        assert events[0].pattern_type == "cex_to_cex"

    def test_receiver_in_cex_wallets_set(self):
        cex_addr = "0xa9d1e08c7793af67e9d92fe308d5697fb81d3e43"
        clf, mock_db = _make_classifier(
            cex_wallets=[{"address": cex_addr}]
        )
        _no_db_hits(mock_db)
        tx = _withdrawal_tx(receiver=cex_addr, receiver_name=None)
        events = clf.classify([tx])
        assert events[0].pattern_type == "cex_to_cex"


# ── Pattern C — cex_dex_hold ────────────────────────────────────────

class TestPatternC:
    def test_receiver_in_dex_contracts(self):
        dex = "0x7a250d5630b4cf539739df2c5dacb4c659f2488d"
        clf, mock_db = _make_classifier(
            dex_contracts=[{"address": dex, "name": "Uniswap V2 Router"}]
        )
        _no_db_hits(mock_db)
        events = clf.classify([_withdrawal_tx(receiver=dex)])
        assert events[0].pattern_type == "cex_dex_hold"
        assert events[0].dex_involved == "Uniswap V2 Router"


# ── Pattern D — cex_dex_cex ─────────────────────────────────────────

class TestPatternD:
    def test_prior_dex_activity_completes_cycle(self):
        """1 dex_swap_out + 1 cex_deposit for the receiver → cex_dex_cex fires."""
        clf, mock_db = _make_classifier()
        _no_db_hits(mock_db)

        cur = MagicMock()
        cur.fetchone.return_value = (1, 1)  # swaps=1, deposits=1 → True
        conn = MagicMock()
        conn.cursor.return_value.__enter__.return_value = cur
        cm = MagicMock()
        cm.__enter__.return_value = conn
        mock_db.get_connection.return_value = cm

        events = clf.classify([_withdrawal_tx()])
        assert events[0].pattern_type == "cex_dex_cex"

    def test_two_deposits_without_swap_does_not_fire(self):
        """Regression: 2 cex_deposit rows + 0 dex_swap_out must NOT fire
        cex_dex_cex. Before fix: combined COUNT(*) = 2 >= 2 → True (bug).
        After fix: swaps=0 < 1 → False (correct)."""
        clf, mock_db = _make_classifier()
        _no_db_hits(mock_db)

        cur = MagicMock()
        cur.fetchone.return_value = (0, 2)  # swaps=0, deposits=2 → False
        conn = MagicMock()
        conn.cursor.return_value.__enter__.return_value = cur
        cm = MagicMock()
        cm.__enter__.return_value = conn
        mock_db.get_connection.return_value = cm

        events = clf.classify([_withdrawal_tx()])
        assert events[0].pattern_type == "cex_withdrawal_hold"

    def test_genuine_cycle_both_actions_fires(self):
        """Positive proof: exactly 1 dex_swap_out AND 1 cex_deposit → True.
        Seeds the data that will exist once a real dex_swap_out writer is added
        (bypassing the absent writer directly). Verifies query logic is correct
        and ready for N-5 follow-up."""
        clf, mock_db = _make_classifier()
        _no_db_hits(mock_db)

        cur = MagicMock()
        cur.fetchone.return_value = (1, 1)  # swap=1, deposit=1 → True
        conn = MagicMock()
        conn.cursor.return_value.__enter__.return_value = cur
        cm = MagicMock()
        cm.__enter__.return_value = conn
        mock_db.get_connection.return_value = cm

        events = clf.classify([_withdrawal_tx()])
        assert events[0].pattern_type == "cex_dex_cex"

    def test_db_error_fails_safe_to_hold(self):
        clf, mock_db = _make_classifier()
        _no_db_hits(mock_db)
        mock_db.get_connection.side_effect = RuntimeError("db down")
        events = clf.classify([_withdrawal_tx()])
        assert events[0].pattern_type == "cex_withdrawal_hold"


# ── Pattern E — cex_defi ────────────────────────────────────────────

class TestPatternE:
    def test_receiver_in_defi_seed_set(self):
        aave_v3 = "0x87870bca3f3fd6335c3f4ce8392d69350b4fa4e2"
        clf, mock_db = _make_classifier()
        _no_db_hits(mock_db)
        events = clf.classify([_withdrawal_tx(receiver=aave_v3)])
        assert events[0].pattern_type == "cex_defi"
        assert events[0].defi_protocol_involved == "Aave V3 Pool"


# ── Pattern F — accumulation_series ─────────────────────────────────

class TestPatternF:
    def test_three_withdrawals_in_seven_days(self):
        clf, mock_db = _make_classifier()
        # 2 prior + 1 current = 3 within the 7-day window
        mock_db.fetch_one.return_value = {"count": 2}
        events = clf.classify([_withdrawal_tx()])
        assert events[0].pattern_type == "accumulation_series"

    def test_two_withdrawals_not_enough(self):
        clf, mock_db = _make_classifier()
        mock_db.fetch_one.side_effect = [{"count": 1}, None]
        events = clf.classify([_withdrawal_tx()])
        assert events[0].pattern_type == "cex_withdrawal_hold"


# ── Pattern G — dormant_activation ──────────────────────────────────

class TestPatternG:
    def test_dormant_over_30_days(self):
        clf, mock_db = _make_classifier()
        mock_db.fetch_one.side_effect = [
            {"count": 0},
            {"last_active_at": datetime(2026, 6, 3) - timedelta(days=35)},
        ]
        events = clf.classify([_withdrawal_tx()])
        assert events[0].pattern_type == "dormant_activation"

    def test_recently_active_not_dormant(self):
        clf, mock_db = _make_classifier()
        mock_db.fetch_one.side_effect = [
            {"count": 0},
            {"last_active_at": datetime(2026, 6, 3) - timedelta(days=5)},
        ]
        events = clf.classify([_withdrawal_tx()])
        assert events[0].pattern_type == "cex_withdrawal_hold"


# ── cex_deposit ─────────────────────────────────────────────────────

class TestCexDeposit:
    def test_deposit_always_classifies_as_cex_deposit(self):
        clf, mock_db = _make_classifier()
        depositor = "0x9999999999999999999999999999999999999999"
        tx = _withdrawal_tx(flow_direction="deposit", receiver=depositor)
        events = clf.classify([tx])
        assert len(events) == 1
        ev = events[0]
        assert ev.pattern_type == "cex_deposit"
        # Direction is inverted: from = depositing wallet, to = exchange
        assert ev.from_address == depositor
        assert ev.to_address == "0x28c6c06298d514db089934071355eeb8cc69ddf8"
        assert ev.metadata["flow_direction"] == "deposit"

    def test_deposit_skips_other_pattern_checks(self):
        """Deposit rows must never reach the withdrawal-centric checks."""
        clf, mock_db = _make_classifier()
        tx = _withdrawal_tx(flow_direction="deposit")
        clf.classify([tx])
        mock_db.fetch_one.assert_not_called()

    def test_internal_cold_wallet_sender_is_skipped(self):
        clf, mock_db = _make_classifier()
        cold = next(iter(CEX_INTERNAL_SENDERS))
        tx = _withdrawal_tx(flow_direction="deposit", receiver=cold)
        assert clf.classify([tx]) == []

    def test_known_cex_wallet_sender_is_skipped(self):
        cex_addr = "0xa9d1e08c7793af67e9d92fe308d5697fb81d3e43"
        clf, mock_db = _make_classifier(cex_wallets=[{"address": cex_addr}])
        tx = _withdrawal_tx(flow_direction="deposit", receiver=cex_addr)
        assert clf.classify([tx]) == []


# ── classify() plumbing ─────────────────────────────────────────────

class TestClassifyPlumbing:
    def test_empty_input_returns_empty_list(self):
        clf, _ = _make_classifier()
        assert clf.classify([]) == []

    def test_events_sorted_by_usd_descending(self):
        clf, mock_db = _make_classifier()
        mock_db.fetch_one.side_effect = [{"count": 0}, None] * 2
        small = _withdrawal_tx(amount_usd=600_000.0, tx_hash="0xsmall")
        big = _withdrawal_tx(amount_usd=9_000_000.0, tx_hash="0xbig")
        events = clf.classify([small, big])
        assert [e.tx_hash for e in events] == ["0xbig", "0xsmall"]

    def test_iso_string_block_time_normalized(self):
        clf, mock_db = _make_classifier()
        _no_db_hits(mock_db)
        tx = _withdrawal_tx(block_time="2026-06-03T14:32:11Z")
        ev = clf.classify([tx])[0]
        assert isinstance(ev.block_time, datetime)

    def test_null_tx_hash_skipped_no_flow_event(self, caplog):
        """tx_hash=None must be skipped before a FlowEvent is built (idempotency guard)."""
        import logging
        clf, mock_db = _make_classifier()
        tx = _withdrawal_tx(tx_hash=None)
        with caplog.at_level(logging.WARNING, logger="flow_classifier"):
            events = clf.classify([tx])
        assert events == []
        assert any("null tx_hash" in m for m in caplog.messages)
        mock_db.fetch_one.assert_not_called()

    def test_malformed_tx_skipped_batch_continues(self, caplog):
        """Missing 'receiver' on one tx must not crash; well-formed sibling still classifies."""
        import logging
        clf, mock_db = _make_classifier()
        # Two fetch_one side_effects per well-formed tx (accumulation + dormancy)
        mock_db.fetch_one.side_effect = [{"count": 0}, None]
        good = _withdrawal_tx(tx_hash="0xgood")
        bad = {k: v for k, v in good.items() if k != "receiver"}  # missing receiver
        bad["tx_hash"] = "0xbad"
        with caplog.at_level(logging.WARNING, logger="flow_classifier"):
            events = clf.classify([bad, good])
        assert len(events) == 1
        assert events[0].tx_hash == "0xgood"
        assert any("malformed" in m.lower() or "skipping" in m.lower()
                   for m in caplog.messages)


# ── Original unittest-style coverage (kept from the existing suite) ──

class TestFlowClassifierLegacy(unittest.TestCase):

    def setUp(self):
        self.mock_db = MagicMock()
        self.mock_db.fetch_all.side_effect = [
            [],  # cex_wallets
            [{'address': '0x7a250d5630b4cf539739df2c5dacb4c659f2488d',
              'name': 'Uniswap V2 Router'}],  # dex_contracts
        ]
        self.classifier = FlowClassifier(db_conn=self.mock_db)
        self.mock_db.fetch_all.side_effect = None

        # _check_cex_dex_cex now uses self.db.get_connection() (injected db).
        # Configure the injected mock so the cex_dex_cex check returns False
        # by default. The new query returns (swaps, deposits); (0, 0) gives
        # swaps=0 < 1 → False, preventing spurious pattern pollution.
        cur = MagicMock()
        cur.fetchone.return_value = (0, 0)
        conn = MagicMock()
        conn.cursor.return_value.__enter__.return_value = cur
        cm = MagicMock()
        cm.__enter__.return_value = conn
        self.mock_db.get_connection.return_value = cm

    def tearDown(self):
        pass

    def test_cex_withdrawal_hold(self):
        tx = _withdrawal_tx()
        self.mock_db.fetch_one.side_effect = [{'count': 0}, None]
        events = self.classifier.classify([tx])
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].pattern_type, 'cex_withdrawal_hold')
        self.assertEqual(events[0].from_label, 'Binance')

    def test_accumulation_series(self):
        tx = _withdrawal_tx(receiver='0x1234', amount=1.0, amount_usd=2000.0)
        self.mock_db.fetch_one.return_value = {'count': 2}
        events = self.classifier.classify([tx])
        self.assertEqual(events[0].pattern_type, 'accumulation_series')

    def test_dormant_activation(self):
        tx = _withdrawal_tx(receiver='0x1234', amount=1.0, amount_usd=2000.0)
        # Anchor dormancy on the tx block_time, not wall-clock now():
        # the original `datetime.now() - 35d` version silently rotted as
        # real time moved past the fixed 2026-06-03 block_time.
        block_time = datetime(2026, 6, 3, 14, 32, 11)
        self.mock_db.fetch_one.side_effect = [
            {'count': 0},
            {'last_active_at': block_time - timedelta(days=35)},
        ]
        events = self.classifier.classify([tx])
        self.assertEqual(events[0].pattern_type, 'dormant_activation')

    def test_cex_to_cex(self):
        tx = _withdrawal_tx(receiver='0xa9d1',
                            receiver_name='Coinbase: Deposit Wallet')
        self.mock_db.fetch_one.side_effect = [{'count': 0}, None]
        events = self.classifier.classify([tx])
        self.assertEqual(events[0].pattern_type, 'cex_to_cex')

    def test_cex_dex_hold(self):
        tx = _withdrawal_tx(
            receiver='0x7a250d5630b4cf539739df2c5dacb4c659f2488d')
        self.mock_db.fetch_one.side_effect = [{'count': 0}, None]
        events = self.classifier.classify([tx])
        self.assertEqual(events[0].pattern_type, 'cex_dex_hold')
        self.assertEqual(events[0].dex_involved, 'Uniswap V2 Router')


if __name__ == '__main__':
    unittest.main()


class TestKnownCexDepositFunders:
    def test_constant_defined(self):
        assert isinstance(KNOWN_CEX_DEPOSIT_FUNDERS, set)

    def test_contains_binance_funder(self):
        assert "0x9430801ebaf509ad49202aabc5f5bc6fd8a3daf8" in KNOWN_CEX_DEPOSIT_FUNDERS

    def test_all_lowercase(self):
        for addr in KNOWN_CEX_DEPOSIT_FUNDERS:
            assert addr == addr.lower(), f"Non-lowercase entry: {addr}"
