import unittest
from unittest.mock import MagicMock, patch
from enrichment import Enricher

class TestEnricher(unittest.TestCase):

    def setUp(self):
        # Patch config before initializing Enricher
        self.config_patcher = patch('enrichment.config')
        self.mock_config = self.config_patcher.start()
        self.mock_config.etherscan_api_key = 'fake_key'
        self.mock_config.arkham_api_key = 'fake_key'
        
        # Patch db to avoid connection issues
        self.db_patcher = patch('enrichment.db')
        self.mock_db = self.db_patcher.start()

        self.enricher = Enricher()
        # Mock the client instance
        self.enricher.http_client = MagicMock()

    def tearDown(self):
        self.config_patcher.stop()
        self.db_patcher.stop()

    def test_etherscan_lookup_success(self):
        mock_response = MagicMock()
        mock_response.json.return_value = {
            'status': '1',
            'result': [{'ContractName': 'Uniswap V3'}]
        }
        self.enricher.http_client.get.return_value = mock_response

        result = self.enricher._etherscan_lookup("0x123")

        self.assertIsNotNone(result)
        self.assertEqual(result['label'], 'Uniswap V3')
        self.assertEqual(result['source'], 'etherscan')

    def test_arkham_lookup_success(self):
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            'arkhamEntity': {'id': 'jump-trading', 'name': 'Jump Trading', 'type': 'market_maker'},
            'arkhamLabel': {'name': 'Jump Trading: Hot Wallet'}
        }
        self.enricher.http_client.get.return_value = mock_response

        result = self.enricher._arkham_lookup("0xabc")

        self.assertIsNotNone(result)
        self.assertEqual(result['label'], 'Jump Trading: Hot Wallet')
        self.assertEqual(result['arkham_entity_id'], 'jump-trading')

    def test_resolve_best_label_priority(self):
        findings = [
            {'source': 'arkham', 'label': 'Arkham Label', 'confidence': 0.85, 'category': 'whale'},
            {'source': 'etherscan', 'label': 'Etherscan Label', 'confidence': 0.90, 'category': 'contract'}
        ]
        # Priority: investigator > etherscan > arkham > dune > inferred
        # etherscan (index 1) vs arkham (index 2)
        best = self.enricher._resolve_best_label(findings)
        self.assertEqual(best['source'], 'etherscan')

    def test_get_or_create_entity_exists(self):
        self.mock_db.fetch_one.side_effect = [{'id': 5}, None] # Found by Arkham ID
        
        entity_id = self.enricher._get_or_create_entity("Jump", "market_maker", "jump-trading")
        self.assertEqual(entity_id, 5)
        self.mock_db.fetch_one.assert_called_with("SELECT id FROM entities WHERE arkham_entity_id = %s", ("jump-trading",))

if __name__ == '__main__':
    unittest.main()
