"""
tests/test_signal_engine.py
Tests SignalEngine.score(): entity factors, USD size bands, pattern
bonuses/penalties, deposit-specific scoring, and the 0-100 clamp.
"""

import unittest
from dataclasses import replace
from unittest.mock import MagicMock
from datetime import datetime

import pytest

from signal_engine import SignalEngine, INFRASTRUCTURE_ADDRESSES
from core.models import FlowEvent, Entity
from tests.conftest import make_mock_db


def _entity(confirmed=True, name="Jump Trading"):
    return Entity(id=1, name=name, entity_type="market_maker",
                  is_confirmed=confirmed)


def _engine(cursor_fetchone=(0,)):
    """SignalEngine with injected mock db and entity manager.
    cursor_fetchone controls the deposit prior-withdrawal COUNT(*)."""
    mdb = make_mock_db(cursor_fetchone=cursor_fetchone)
    return SignalEngine(db_conn=mdb, entity_manager=MagicMock()), mdb


def _event(sample_flow_event, **overrides):
    return replace(sample_flow_event, **overrides)


class TestScoreEntityAndSize:
    def test_confirmed_entity_50m_scores_90(self, sample_flow_event):
        """45 (confirmed) + 45 (>$20M) = 90"""
        engine, _ = _engine()
        score, factors = engine.score(sample_flow_event, _entity(), None)
        assert score == 90

    def test_unknown_entity_50m_scores_25(self, sample_flow_event):
        """-20 (unknown penalty) + 45 (>$20M) = 25"""
        engine, _ = _engine()
        score, factors = engine.score(sample_flow_event, None, None)
        assert score == 25
        assert any("unknown entity" in f for f in factors)

    def test_both_entities_known_bonus(self, sample_flow_event):
        """45 + 10 (both known) + 45 = 100"""
        engine, _ = _engine()
        score, _ = engine.score(sample_flow_event, _entity(),
                                _entity(name="Binance"))
        assert score == 100

    def test_inferred_entity_weight(self, sample_flow_event):
        """25 (inferred) + 45 (>$20M) = 70"""
        engine, _ = _engine()
        score, _ = engine.score(
            sample_flow_event, _entity(confirmed=False), None)
        assert score == 70

    @pytest.mark.parametrize("usd,expected_size_points", [
        (50_000_000, 45),   # >$20M
        (10_000_000, 30),   # $5M–$20M
        (2_000_000, 20),    # $1M–$5M
        (600_000, 10),      # $500K–$1M
        (100_000, 0),       # below all bands
    ])
    def test_usd_size_bands(self, sample_flow_event, usd,
                            expected_size_points):
        engine, _ = _engine()
        ev = _event(sample_flow_event, total_amount_usd=usd)
        score, _ = engine.score(ev, _entity(), None)
        assert score == 45 + expected_size_points


class TestScoreClamping:
    def test_never_negative(self, sample_flow_event):
        """unknown(-20) + routine cex_to_cex(-25) + deposit wallet(-30)
        with no USD points = -75 → clamped to 0"""
        engine, _ = _engine()
        ev = _event(sample_flow_event,
                    pattern_type="cex_to_cex",
                    total_amount_usd=5_000.0,
                    metadata={"to_is_deposit_wallet": True})
        score, _ = engine.score(ev, None, None)
        assert score == 0

    def test_never_above_100(self, sample_flow_event):
        """confirmed(45) + both(10) + >$20M(45) + dormant(35) = 135 → 100"""
        engine, _ = _engine()
        ev = _event(sample_flow_event, pattern_type="dormant_activation")
        score, _ = engine.score(ev, _entity(), _entity(name="Binance"))
        assert score == 100

    @pytest.mark.parametrize("usd", [0, 1, 600_000, 50_000_000])
    @pytest.mark.parametrize("pattern", [
        "cex_withdrawal_hold", "cex_to_cex", "dormant_activation",
        "accumulation_series", "cex_deposit",
    ])
    def test_clamp_holds_across_grid(self, sample_flow_event, usd, pattern):
        engine, _ = _engine()
        ev = _event(sample_flow_event, pattern_type=pattern,
                    total_amount_usd=usd)
        for from_ent in (None, _entity(), _entity(confirmed=False)):
            score, _ = engine.score(ev, from_ent, None)
            assert 0 <= score <= 100


class TestDepositScoring:
    def test_cex_deposit_adds_15(self, sample_flow_event):
        """confirmed(45) + cex_deposit(15) = 60 — no prior withdrawals,
        USD below every size band."""
        engine, _ = _engine(cursor_fetchone=(0,))
        ev = _event(sample_flow_event, pattern_type="cex_deposit",
                    total_amount_usd=100_000.0)
        score, factors = engine.score(ev, _entity(), None)
        assert score == 60
        assert any("cex_deposit" in f for f in factors)

    def test_deposit_after_withdrawal_adds_25(self, sample_flow_event):
        """confirmed(45) + cex_deposit(15) + deposit_after_withdrawal(25)
        = 85 when a prior withdrawal signal exists."""
        engine, _ = _engine(cursor_fetchone=(1,))
        ev = _event(sample_flow_event, pattern_type="cex_deposit",
                    total_amount_usd=100_000.0)
        score, factors = engine.score(ev, _entity(), None)
        assert score == 85
        assert any("deposit_after_withdrawal" in f for f in factors)

    def test_large_deposit_exit_bonus(self, sample_flow_event):
        """confirmed(45) + >$20M(45) + cex_deposit(15) +
        large_deposit_exit(20) = 125 → clamped to 100; factor present."""
        engine, _ = _engine(cursor_fetchone=(0,))
        ev = _event(sample_flow_event, pattern_type="cex_deposit",
                    total_amount_usd=50_000_000.0)
        score, factors = engine.score(ev, _entity(), None)
        assert score == 100
        assert any("large_deposit_exit" in f for f in factors)

    def test_deposit_db_error_fails_safe(self, sample_flow_event):
        """Prior-withdrawal lookup failure must not crash score()."""
        mdb = make_mock_db()
        mdb.get_connection.side_effect = RuntimeError("db down")
        engine = SignalEngine(db_conn=mdb, entity_manager=MagicMock())
        ev = _event(sample_flow_event, pattern_type="cex_deposit",
                    total_amount_usd=100_000.0)
        score, _ = engine.score(ev, _entity(), None)
        assert score == 60  # 45 + 15, no bonus


class TestScoreWeights:
    REQUIRED_KEYS = {
        "known_entity_confirmed", "known_entity_inferred",
        "both_entities_known", "dormant_activation",
        "accumulation_series_3", "accumulation_series_5+",
        "dex_then_cex", "multi_hop_pattern", "defi_deployment",
        "usd_500k_1m", "usd_1m_5m", "usd_5m_20m", "usd_over_20m",
        "unknown_entity", "routine_cex_to_cex",
        "deposit_wallet_receiver", "low_confidence_label",
        "cex_deposit", "deposit_after_withdrawal", "large_deposit_exit",
    }

    def test_all_score_weight_keys_present(self):
        engine, _ = _engine()
        missing = self.REQUIRED_KEYS - set(engine.weights.keys())
        assert not missing, f"missing weight keys: {missing}"

    def test_key_weight_values(self):
        engine, _ = _engine()
        assert engine.weights["known_entity_confirmed"] == 45
        assert engine.weights["unknown_entity"] == -20
        assert engine.weights["usd_over_20m"] == 45
        assert engine.weights["cex_deposit"] == 15
        assert engine.weights["deposit_after_withdrawal"] == 25


class TestPatternFactors:
    def test_dormant_activation_bonus(self, sample_flow_event):
        engine, _ = _engine()
        ev = _event(sample_flow_event, pattern_type="dormant_activation",
                    total_amount_usd=100_000.0)
        score, _ = engine.score(ev, None, None)
        assert score == max(0, -20 + 35)  # 15

    def test_accumulation_series_bonus(self, sample_flow_event):
        engine, _ = _engine()
        ev = _event(sample_flow_event, pattern_type="accumulation_series",
                    total_amount_usd=100_000.0)
        score, _ = engine.score(ev, None, None)
        assert score == max(0, -20 + 20)  # 0


class TestInfrastructureFilter:
    def test_infrastructure_address_returns_none(self, sample_flow_event):
        engine, _ = _engine()
        infra = next(iter(INFRASTRUCTURE_ADDRESSES))
        ev = _event(sample_flow_event, to_address=infra)
        assert engine.process_flow_event(ev) is None


class TestActivityLogWrite:
    """Entity_activity_log is written for every qualifying FlowEvent
    (post-infrastructure-filter, before score gate). A logging failure
    must not prevent the signal_events save (separate transactions —
    intentional design; see FIXES_ROUND3.md)."""

    def test_withdrawal_event_writes_activity_log(
        self, sample_flow_event, mock_config
    ):
        """process_flow_event() must execute an entity_activity_log INSERT
        for withdrawal-pattern events."""
        mdb = make_mock_db(cursor_fetchone={'id': 42})
        em = MagicMock()
        em.get_entity_by_address.return_value = _entity()
        engine = SignalEngine(db_conn=mdb, entity_manager=em)
        engine.process_flow_event(sample_flow_event)
        all_sql = [str(c) for c in mdb.mock_cursor.execute.call_args_list]
        assert any('entity_activity_log' in s for s in all_sql)

    def test_deposit_event_uses_from_address_and_cex_deposit_action(
        self, sample_flow_event, mock_config
    ):
        """For cex_deposit FlowEvents, act_address=from_address and
        act_action_type='cex_deposit' — the depositor is the interesting party."""
        mdb = make_mock_db(cursor_fetchone={'id': 99})
        depositor = '0x9999999999999999999999999999999999999999'
        exchange  = '0x28c6c06298d514db089934071355eeb8cc69ddf8'
        ev = _event(
            sample_flow_event,
            pattern_type='cex_deposit',
            from_address=depositor,
            to_address=exchange,
            metadata={'exchange_name': 'Binance'},
        )
        em = MagicMock()
        em.get_entity_by_address.return_value = _entity()
        engine = SignalEngine(db_conn=mdb, entity_manager=em)
        engine.process_flow_event(ev)
        all_sql = [str(c) for c in mdb.mock_cursor.execute.call_args_list]
        log_call = next((s for s in all_sql if 'entity_activity_log' in s), None)
        assert log_call is not None
        assert 'cex_deposit' in log_call
        assert depositor in log_call

    def test_activity_log_failure_does_not_prevent_signal_save(
        self, sample_flow_event, mock_config
    ):
        """If the entity_activity_log INSERT raises, the signal_events save
        must still succeed and return the new signal id. This is the
        transaction-semantics proof: two separate connections, the first
        failure is caught and warned, the second proceeds independently."""
        mdb = make_mock_db(cursor_fetchone={'id': 42})
        cm = mdb.get_connection.return_value
        # First get_connection() call: activity_log write fails.
        # Second and third calls: signal_events INSERT + enrichment_jobs enqueue.
        mdb.get_connection.side_effect = [RuntimeError("log db down"), cm, cm]
        em = MagicMock()
        em.get_entity_by_address.return_value = _entity()
        engine = SignalEngine(db_conn=mdb, entity_manager=em)
        result = engine.process_flow_event(sample_flow_event)
        assert result == 42  # signal was saved despite activity_log failure


# ── Original unittest-style coverage (kept from the existing suite) ──

class TestSignalEngineLegacy(unittest.TestCase):

    def setUp(self):
        self.mock_db = make_mock_db(cursor_fetchone=(0,))
        self.mock_em = MagicMock()
        self.engine = SignalEngine(db_conn=self.mock_db,
                                   entity_manager=self.mock_em)

    def test_score_confirmed_whale(self):
        event = FlowEvent(
            pattern_type='cex_withdrawal_hold', transactions=[],
            from_address='0xfrom', to_address='0xto',
            from_label='Binance', to_label='Jump Trading',
            token_symbol='ETH', total_amount=15000,
            total_amount_usd=28500000.0,
            block_time=datetime.now(), tx_hash='0xhash')
        from_ent = Entity(id=1, name='Binance', entity_type='exchange',
                          is_confirmed=True)
        to_ent = Entity(id=2, name='Jump Trading',
                        entity_type='market_maker', is_confirmed=True)
        score, factors = self.engine.score(event, from_ent, to_ent)
        # 45 (confirmed) + 10 (both known) + 45 (>20M) = 100
        self.assertEqual(score, 100)
        self.assertTrue(any("confirmed entity" in f for f in factors))

    def test_score_unknown_routine(self):
        event = FlowEvent(
            pattern_type='cex_to_cex', transactions=[],
            from_address='0xfrom', to_address='0xto',
            from_label='Binance', to_label='Coinbase',
            token_symbol='USDT', total_amount=5000,
            total_amount_usd=5000.0, block_time=datetime.now(),
            tx_hash='0xhash', metadata={'to_is_deposit_wallet': True})
        score, factors = self.engine.score(event, None, None)
        # -20 - 25 - 30 = -75 → clamped to 0
        self.assertEqual(score, 0)

    def test_assemble_context_keys(self):
        event = FlowEvent(
            pattern_type='cex_withdrawal_hold', transactions=[],
            from_address='0x123456789', to_address='0x987654321',
            from_label='Binance', to_label=None,
            token_symbol='ETH', total_amount=100,
            total_amount_usd=200000,
            block_time=datetime(2026, 6, 3, 12, 0, 0), tx_hash='0xhash',
            metadata={'exchange_name': 'Binance'})
        ctx = self.engine.assemble_context(event, None, None, 50,
                                           ["factor 1"])
        required_keys = [
            'pattern_type', 'score', 'from_entity_name', 'to_entity_name',
            'token_symbol', 'formatted_amount', 'formatted_usd',
            'block_time_human', 'etherscan_tx_url',
        ]
        for key in required_keys:
            self.assertIn(key, ctx)
        self.assertEqual(ctx['from_entity_name'], '0x1234')
        self.assertEqual(ctx['formatted_usd'], '$200K')


if __name__ == '__main__':
    unittest.main()
