import unittest
from unittest.mock import MagicMock, patch
from datetime import datetime
from tweet_generator import TweetGenerator
from core.models import SignalEvent

class TestTweetGenerator(unittest.TestCase):

    def setUp(self):
        # Mock config to avoid missing API key error
        self.config_patcher = patch('tweet_generator.config')
        self.mock_config = self.config_patcher.start()
        self.mock_config.anthropic_key = 'fake_key'

    def tearDown(self):
        self.config_patcher.stop()

    @patch('anthropic.Anthropic')
    def test_generate_success(self, mock_anthropic_class):
        # Mock Claude response
        mock_client = mock_anthropic_class.return_value
        mock_message = MagicMock()
        mock_message.content = [MagicMock(type='text', text="Jump Trading withdrew 15,000 $ETH ($28.5M) from #Binance. https://etherscan.io/tx/0xhash")]
        mock_client.messages.create.return_value = mock_message

        # Now initialize the generator AFTER patching Anthropic
        generator = TweetGenerator()

        # Mock DB
        with patch('tweet_generator.db') as mock_db:
            signal = SignalEvent(
                id=1,
                pattern_type='cex_withdrawal_hold',
                context_json={
                    'exchange_name': 'Binance',
                    'to_entity_name': 'Jump Trading',
                    'token_symbol': 'ETH',
                    'formatted_amount': '15,000 $ETH',
                    'formatted_usd': '$28.5M',
                    'block_time_human': '2 hours ago',
                    'etherscan_tx_url': 'https://etherscan.io/tx/0xhash',
                    'position_context': None,
                    'pnl_context': None,
                    'history_summary': None,
                    'last_active_human': None
                }
            )

            draft = generator.generate(signal)

            self.assertIsNotNone(draft)
            self.assertIn("Jump Trading", draft)
            self.assertIn("$ETH", draft)
            self.assertIn("#Binance", draft)
            mock_db.execute.assert_called_once()
            # The second argument to execute is the tuple of params
            self.assertEqual(mock_db.execute.call_args[0][1][0], draft)

    def test_validate_draft_length(self):
        generator = TweetGenerator()
        # Short valid tweet
        ctx = {'token_symbol': 'ETH'}
        is_valid, reason = generator._validate_draft("Short tweet $ETH", ctx)
        self.assertTrue(is_valid)

        # Long tweet (>280 chars)
        long_tweet = "A" * 281 + " $ETH"
        is_valid, reason = generator._validate_draft(long_tweet, ctx)
        self.assertFalse(is_valid)
        self.assertIn("exceeds 280 characters", reason)

    def test_validate_draft_missing_cashtag(self):
        generator = TweetGenerator()
        ctx = {'token_symbol': 'ETH'}
        is_valid, reason = generator._validate_draft("Missing tag for ETH", ctx)
        self.assertFalse(is_valid)
        self.assertIn("Missing cashtag", reason)

    def test_build_user_prompt_handles_missing_keys(self):
        generator = TweetGenerator()
        # Pattern c has {dex_name} among others
        context = {
            'formatted_amount': '100',
            'token_symbol': 'ETH',
            'formatted_usd': '$200K',
            'exchange_name': 'Binance',
            'dex_name': 'Uniswap',
            'swap_in_amount': '100',
            'swap_in_token': 'ETH',
            'swap_out_amount': '200000',
            'swap_out_token': 'USDC',
            'to_entity_name': '0x1234',
            'block_time_human': 'now',
            'etherscan_tx_url': 'url'
        }
        
        # Ensure it doesn't crash if a key is missing from context but in template
        incomplete_context = {'formatted_amount': '100'}
        prompt = generator._build_user_prompt('cex_dex_hold', incomplete_context)
        self.assertIn("None", prompt)
        self.assertIn("100", prompt)

if __name__ == '__main__':
    unittest.main()
