import unittest
from unittest.mock import MagicMock
from datetime import datetime, timezone
from signal_engine import SignalEngine
from core.models import FlowEvent, Entity

class TestSignalEngine(unittest.TestCase):

    def setUp(self):
        self.mock_db = MagicMock()
        self.mock_em = MagicMock()
        self.engine = SignalEngine(db_conn=self.mock_db, entity_manager=self.mock_em)

    def test_score_confirmed_whale(self):
        # Case: Confirmed entity, $28.5M withdrawal
        event = FlowEvent(
            pattern_type='cex_withdrawal_hold',
            transactions=[],
            from_address='0xfrom',
            to_address='0xto',
            from_label='Binance',
            to_label='Jump Trading',
            token_symbol='ETH',
            total_amount=15000,
            total_amount_usd=28500000.0,
            block_time=datetime.now(),
            tx_hash='0xhash'
        )
        
        from_ent = Entity(id=1, name='Binance', entity_type='exchange', is_confirmed=True)
        to_ent = Entity(id=2, name='Jump Trading', entity_type='market_maker', is_confirmed=True)
        
        score, factors = self.engine.score(event, from_ent, to_ent)
        
        # Expected: 45 (confirmed) + 10 (both known) + 45 (>20M) = 100
        self.assertEqual(score, 100)
        self.assertTrue(any("confirmed entity" in f for f in factors))

    def test_score_unknown_routine(self):
        # Case: Unknown entity, $5k transfer (low value), CEX to CEX
        event = FlowEvent(
            pattern_type='cex_to_cex',
            transactions=[],
            from_address='0xfrom',
            to_address='0xto',
            from_label='Binance',
            to_label='Coinbase',
            token_symbol='USDT',
            total_amount=5000,
            total_amount_usd=5000.0,
            block_time=datetime.now(),
            tx_hash='0xhash',
            metadata={'to_is_deposit_wallet': True}
        )
        
        score, factors = self.engine.score(event, None, None)
        
        # Expected: -20 (unknown) - 25 (routine) - 30 (deposit) = -75 -> clamped to 0
        self.assertEqual(score, 0)

    def test_assemble_context_keys(self):
        event = FlowEvent(
            pattern_type='cex_withdrawal_hold',
            transactions=[],
            from_address='0x123456789',
            to_address='0x987654321',
            from_label='Binance',
            to_label=None,
            token_symbol='ETH',
            total_amount=100,
            total_amount_usd=200000,
            block_time=datetime(2026, 6, 3, 12, 0, 0),
            tx_hash='0xhash',
            metadata={'exchange_name': 'Binance'}
        )
        
        ctx = self.engine.assemble_context(event, None, None, 50, ["factor 1"])
        
        required_keys = [
            'pattern_type', 'score', 'from_entity_name', 'to_entity_name',
            'token_symbol', 'formatted_amount', 'formatted_usd', 'block_time_human',
            'etherscan_tx_url'
        ]
        for key in required_keys:
            self.assertIn(key, ctx)
        
        self.assertEqual(ctx['from_entity_name'], '0x1234')
        self.assertEqual(ctx['formatted_usd'], '$200K')

if __name__ == '__main__':
    unittest.main()
