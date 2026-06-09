import unittest
from unittest.mock import MagicMock
from datetime import datetime, timedelta
from flow_classifier import FlowClassifier

class TestFlowClassifier(unittest.TestCase):

    def setUp(self):
        self.mock_db = MagicMock()
        # Mock initial loads
        self.mock_db.fetch_all.side_effect = [
            [], # cex_wallets
            [{'address': '0x7a250d5630b4cf539739df2c5dacb4c659f2488d', 'name': 'Uniswap V2 Router'}], # dex_contracts
            []  # defi_contracts
        ]
        self.classifier = FlowClassifier(db_conn=self.mock_db)
        
        # Reset side_effect for later usage
        self.mock_db.fetch_all.side_effect = None

    def test_cex_withdrawal_hold(self):
        tx = {
            'block_time': '2026-06-03 14:32:11',
            'exchange_wallet': '0x28c6c06298d514db089934071355eeb8cc69ddf8 (Binance)',
            'receiver': '0x1234567890123456789012345678901234567890',
            'receiver_name': None,
            'symbol': 'ETH',
            'amount': 15000.0,
            'amount_usd': 28500000.0,
            'tx_hash': '0xabc1'
        }
        
        # Mock no accumulation, no dormancy
        self.mock_db.fetch_one.side_effect = [
            {'count': 0}, # accumulation
            None          # dormancy
        ]
        
        events = self.classifier.classify([tx])
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].pattern_type, 'cex_withdrawal_hold')
        self.assertEqual(events[0].from_label, 'Binance')

    def test_accumulation_series(self):
        tx = {
            'block_time': '2026-06-03 14:32:11',
            'exchange_wallet': '0x28c6c06298d514db089934071355eeb8cc69ddf8 (Binance)',
            'receiver': '0x1234',
            'symbol': 'ETH',
            'amount': 1.0,
            'amount_usd': 2000.0,
            'tx_hash': '0xabc1'
        }
        
        # Mock accumulation detected
        self.mock_db.fetch_one.return_value = {'count': 2}
        
        events = self.classifier.classify([tx])
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].pattern_type, 'accumulation_series')

    def test_dormant_activation(self):
        tx = {
            'block_time': '2026-06-03 14:32:11',
            'exchange_wallet': '0x28c6c (Binance)',
            'receiver': '0x1234',
            'symbol': 'ETH',
            'amount': 1.0,
            'amount_usd': 2000.0,
            'tx_hash': '0xabc1'
        }
        
        # Mock no accumulation, but dormant activation
        self.mock_db.fetch_one.side_effect = [
            {'count': 0}, # accumulation
            {'last_active_at': datetime.now() - timedelta(days=35)} # dormancy
        ]
        
        events = self.classifier.classify([tx])
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].pattern_type, 'dormant_activation')

    def test_cex_to_cex(self):
        tx = {
            'block_time': '2026-06-03 14:32:11',
            'exchange_wallet': '0x28c6c (Binance)',
            'receiver': '0xa9d1',
            'receiver_name': 'Coinbase: Deposit Wallet',
            'symbol': 'ETH',
            'amount': 1.0,
            'amount_usd': 2000.0,
            'tx_hash': '0xabc1'
        }
        
        # Mock no accumulation, no dormancy
        self.mock_db.fetch_one.side_effect = [
            {'count': 0},
            None
        ]
        
        events = self.classifier.classify([tx])
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].pattern_type, 'cex_to_cex')

    def test_cex_dex_hold(self):
        tx = {
            'block_time': '2026-06-03 14:32:11',
            'exchange_wallet': '0x28c6c (Binance)',
            'receiver': '0x7a250d5630b4cf539739df2c5dacb4c659f2488d', # Uniswap
            'symbol': 'ETH',
            'amount': 1.0,
            'amount_usd': 2000.0,
            'tx_hash': '0xabc1'
        }
        
        # Mock no accumulation, no dormancy
        self.mock_db.fetch_one.side_effect = [
            {'count': 0},
            None
        ]
        
        events = self.classifier.classify([tx])
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].pattern_type, 'cex_dex_hold')
        self.assertEqual(events[0].dex_involved, 'Uniswap V2 Router')

if __name__ == '__main__':
    unittest.main()
