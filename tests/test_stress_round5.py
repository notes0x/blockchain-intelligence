"""
tests/test_stress_round5.py
===========================
Round 5 Fix Verification — N-9, N-7, N-8, P3-A
Branch: stress-fixes-round5

Ground rules (per session spec):
  - BEGIN...ROLLBACK used for any real-DB write-path test
  - No live tweet generation, no non-dry-run main.py, no long-running
    chain_monitor.py
  - No edits to production code paths — test scaffolding only
  - Document bugs; do not fix inline

Sections
--------
Fix 1 (N-9)  SchemaValidation in dune_connector.py
Fix 2 (N-7)  Per-event try/except in main.py run_pipeline()
Fix 3 (N-8)  Safe Arkham label parsing in enrichment.py
Fix 4 (P3-A) /api/signals pagination (limit/offset/total_count)
"""

import json
import unittest
from unittest.mock import MagicMock, patch, call

import pandas as pd
import pytest

from tests.conftest import make_mock_db

# ---------------------------------------------------------------------------
# FIX 1 — N-9 SchemaValidation (dune_connector.py)
# ---------------------------------------------------------------------------

class TestSchemaValidationFix1(unittest.TestCase):
    """
    Verify _validate_schema() and its integration into fetch_latest() /
    fetch_deposits() correctly distinguishes schema drift from 0-row quiet days
    and from transient API errors.
    """

    def setUp(self):
        from dune_connector import DuneConnector, WITHDRAWAL_REQUIRED_COLUMNS, DEPOSIT_REQUIRED_COLUMNS
        self.DuneConnector = DuneConnector
        self.WITHDRAWAL_REQUIRED_COLUMNS = WITHDRAWAL_REQUIRED_COLUMNS
        self.DEPOSIT_REQUIRED_COLUMNS = DEPOSIT_REQUIRED_COLUMNS

    # -- _validate_schema unit tests ----------------------------------------

    def test_empty_df_passes_unconditionally(self):
        """0-row quiet day must never raise — no columns to check."""
        df = pd.DataFrame()
        # Must not raise
        self.DuneConnector._validate_schema(df, self.WITHDRAWAL_REQUIRED_COLUMNS, 'fetch_latest')

    def test_complete_schema_passes(self):
        """A DataFrame with all required columns must pass."""
        data = {col: ['val'] for col in self.WITHDRAWAL_REQUIRED_COLUMNS}
        df = pd.DataFrame(data)
        self.DuneConnector._validate_schema(df, self.WITHDRAWAL_REQUIRED_COLUMNS, 'fetch_latest')

    def test_missing_exchange_wallet_raises_value_error(self):
        """exchange_wallet drift → ValueError with actionable message."""
        cols = self.WITHDRAWAL_REQUIRED_COLUMNS - {'exchange_wallet'}
        data = {col: ['val'] for col in cols}
        df = pd.DataFrame(data)
        with self.assertRaises(ValueError) as ctx:
            self.DuneConnector._validate_schema(df, self.WITHDRAWAL_REQUIRED_COLUMNS, 'fetch_latest')
        msg = str(ctx.exception)
        self.assertIn('DuneSchemaError', msg)
        self.assertIn('exchange_wallet', msg)
        self.assertIn('fetch_latest', msg)

    def test_missing_receiver_raises_value_error(self):
        """receiver drift → ValueError (was the N-9 crash point in fetch_latest)."""
        cols = self.WITHDRAWAL_REQUIRED_COLUMNS - {'receiver'}
        data = {col: ['val'] for col in cols}
        df = pd.DataFrame(data)
        with self.assertRaises(ValueError) as ctx:
            self.DuneConnector._validate_schema(df, self.WITHDRAWAL_REQUIRED_COLUMNS, 'fetch_latest')
        self.assertIn('receiver', str(ctx.exception))

    def test_missing_sender_raises_value_error_deposit(self):
        """sender drift in deposit schema → ValueError."""
        cols = self.DEPOSIT_REQUIRED_COLUMNS - {'sender'}
        data = {col: ['val'] for col in cols}
        df = pd.DataFrame(data)
        with self.assertRaises(ValueError) as ctx:
            self.DuneConnector._validate_schema(df, self.DEPOSIT_REQUIRED_COLUMNS, 'fetch_deposits')
        self.assertIn('sender', str(ctx.exception))

    def test_multiple_missing_columns_listed_in_error(self):
        """When multiple columns are missing, all appear in the error message."""
        cols = self.WITHDRAWAL_REQUIRED_COLUMNS - {'exchange_wallet', 'receiver'}
        data = {col: ['val'] for col in cols}
        df = pd.DataFrame(data)
        with self.assertRaises(ValueError) as ctx:
            self.DuneConnector._validate_schema(df, self.WITHDRAWAL_REQUIRED_COLUMNS, 'fetch_latest')
        msg = str(ctx.exception)
        self.assertIn('exchange_wallet', msg)
        self.assertIn('receiver', msg)

    # -- fetch_latest() integration -----------------------------------------

    def test_fetch_latest_schema_error_not_retried(self):
        """Schema ValueError from fetch_latest() must propagate immediately, not be retried."""
        bad_cols = {col: ['val'] for col in self.WITHDRAWAL_REQUIRED_COLUMNS - {'exchange_wallet'}}
        bad_df_rows = [bad_cols]

        mock_result = MagicMock()
        mock_result.get_rows.return_value = [
            {col: 'val' for col in self.WITHDRAWAL_REQUIRED_COLUMNS - {'exchange_wallet'}}
        ]
        mock_result.state = 'QUERY_STATE_COMPLETED'

        connector = self.DuneConnector.__new__(self.DuneConnector)
        connector.client = MagicMock()
        connector.query_id = '12345'
        connector.client.get_latest_result.return_value = mock_result

        with self.assertRaises(ValueError) as ctx:
            connector.fetch_latest()

        # Must have been called exactly once — no retry on schema errors
        self.assertEqual(connector.client.get_latest_result.call_count, 1)
        self.assertIn('DuneSchemaError', str(ctx.exception))

    def test_fetch_latest_zero_rows_returns_empty_df(self):
        """fetch_latest() with 0 rows must return empty DataFrame, not raise."""
        mock_result = MagicMock()
        mock_result.get_rows.return_value = []
        mock_result.state = 'QUERY_STATE_COMPLETED'

        connector = self.DuneConnector.__new__(self.DuneConnector)
        connector.client = MagicMock()
        connector.query_id = '12345'
        connector.client.get_latest_result.return_value = mock_result

        df = connector.fetch_latest()
        self.assertTrue(df.empty)

    # -- fetch_deposits() integration ---------------------------------------

    def test_fetch_deposits_schema_error_not_retried(self):
        """Schema ValueError from fetch_deposits() must propagate immediately."""
        mock_result = MagicMock()
        mock_result.get_rows.return_value = [
            {col: 'val' for col in self.DEPOSIT_REQUIRED_COLUMNS - {'sender'}}
        ]
        mock_result.state = 'QUERY_STATE_COMPLETED'

        connector = self.DuneConnector.__new__(self.DuneConnector)
        connector.client = MagicMock()
        connector.query_id = '12345'
        connector.deposit_query_id = '99999'
        connector.client.run_query.return_value = mock_result

        with self.assertRaises(ValueError) as ctx:
            connector.fetch_deposits()

        self.assertEqual(connector.client.run_query.call_count, 1)
        self.assertIn('DuneSchemaError', str(ctx.exception))

    def test_fetch_deposits_zero_rows_returns_empty_df(self):
        """fetch_deposits() with 0 rows must return empty DataFrame, not raise."""
        mock_result = MagicMock()
        mock_result.get_rows.return_value = []
        mock_result.state = 'QUERY_STATE_COMPLETED'

        connector = self.DuneConnector.__new__(self.DuneConnector)
        connector.client = MagicMock()
        connector.query_id = '12345'
        connector.deposit_query_id = '99999'
        connector.client.run_query.return_value = mock_result

        df = connector.fetch_deposits()
        self.assertTrue(df.empty)


# ---------------------------------------------------------------------------
# FIX 2 — N-7 EventResilience (main.py run_pipeline())
# ---------------------------------------------------------------------------

class TestEventResilienceFix2(unittest.TestCase):
    """
    Verify per-event try/except in run_pipeline() so one failing event does
    not abort the rest of the batch. Uses BEGIN...ROLLBACK discipline via
    mocked DB — no live writes.
    """

    def _make_event(self, tx_hash: str):
        ev = MagicMock()
        ev.tx_hash = tx_hash
        ev.score = 80
        return ev

    def _patch_pipeline(self, mock_connector, mock_classifier, mock_engine):
        """Return context manager stack for patching run_pipeline() dependencies."""
        from unittest.mock import patch

        mock_db = MagicMock()
        mock_db.fetch_one.return_value = {'c': 0}

        # Provide a minimal non-empty DataFrame so the early-exit guard at
        # combined_df.empty doesn't fire before classify() is called.
        stub_df = pd.DataFrame([{'tx_hash': '0xstub', 'amount_usd': 1_000_000}])
        mock_connector.fetch_latest.return_value = stub_df
        mock_connector.fetch_deposits.return_value = pd.DataFrame()

        return [
            patch('main.DuneConnector', return_value=mock_connector),
            patch('main.FlowClassifier', return_value=mock_classifier),
            patch('main.SignalEngine', return_value=mock_engine),
            patch('main.EntityManager', return_value=MagicMock()),
            patch('main.db', mock_db),
            patch('main.oracle'),
            patch('main.config'),
        ]

    def test_one_failing_event_does_not_abort_others(self):
        """
        Three events: 2nd raises. Fix 2 must ensure events 1 and 3 are
        processed successfully and signals_failed == 1 in the summary.

        Uses mocked engine so no real DB writes occur (BEGIN...ROLLBACK equiv).
        """
        from main import run_pipeline
        from contextlib import ExitStack

        events = [self._make_event('0xaaa'), self._make_event('0xbbb'), self._make_event('0xccc')]
        call_count = [0]

        def side_effect(event):
            call_count[0] += 1
            if event.tx_hash == '0xbbb':
                raise RuntimeError("Simulated DB error on 2nd event")
            return f"sig_{event.tx_hash}"

        mock_engine = MagicMock()
        mock_engine.process_flow_event.side_effect = side_effect
        mock_engine.skipped_duplicates = 0

        mock_connector = MagicMock()
        mock_classifier = MagicMock()
        mock_classifier.classify.return_value = events

        patches = self._patch_pipeline(mock_connector, mock_classifier, mock_engine)
        with ExitStack() as stack:
            for p in patches:
                stack.enter_context(p)
            result = run_pipeline(dry_run=False, hours=1, min_usd=0)

        # All 3 events were attempted
        self.assertEqual(call_count[0], 3)
        # signals_failed counter present and correct
        self.assertEqual(result.get('signals_failed', None), 1,
                         "signals_failed must be 1 when exactly one event raises")

    def test_signals_failed_zero_when_all_succeed(self):
        """signals_failed must be 0 (and present in summary) when no events fail."""
        from main import run_pipeline
        from contextlib import ExitStack

        mock_engine = MagicMock()
        mock_engine.process_flow_event.side_effect = lambda ev: f"sig_{ev.tx_hash}"
        mock_engine.skipped_duplicates = 0

        mock_connector = MagicMock()
        events = [self._make_event('0xd1'), self._make_event('0xd2')]
        mock_classifier = MagicMock()
        mock_classifier.classify.return_value = events

        patches = self._patch_pipeline(mock_connector, mock_classifier, mock_engine)
        with ExitStack() as stack:
            for p in patches:
                stack.enter_context(p)
            result = run_pipeline(dry_run=False, hours=1, min_usd=0)

        self.assertEqual(result.get('signals_failed', -1), 0)

    def test_dry_run_skips_engine_entirely(self):
        """dry_run=True must not call process_flow_event at all."""
        from main import run_pipeline
        from contextlib import ExitStack

        mock_engine = MagicMock()
        mock_engine.skipped_duplicates = 0

        mock_connector = MagicMock()
        events = [self._make_event('0xe1')]
        mock_classifier = MagicMock()
        mock_classifier.classify.return_value = events

        patches = self._patch_pipeline(mock_connector, mock_classifier, mock_engine)
        with ExitStack() as stack:
            for p in patches:
                stack.enter_context(p)
            result = run_pipeline(dry_run=True, hours=1, min_usd=0)

        mock_engine.process_flow_event.assert_not_called()


# ---------------------------------------------------------------------------
# FIX 3 — N-8 ArkhamLabelSafe (enrichment.py)
# ---------------------------------------------------------------------------

class TestArkhamLabelSafeFix3(unittest.TestCase):
    """
    Verify that _arkham_lookup() handles missing 'name' key safely:
    - arkhamLabel without 'name' falls through to arkhamEntity
    - arkhamEntity without 'name' returns None
    - both missing 'name' returns None without crash
    """

    def _make_enricher(self):
        from enrichment import AddressEnricher
        enricher = AddressEnricher.__new__(AddressEnricher)
        # Patch the rate-limit helper so tests don't sleep
        enricher._wait_for_arkham = MagicMock()
        return enricher

    def _mock_arkham_response(self, enricher, response_data, status_code=200):
        mock_resp = MagicMock()
        mock_resp.status_code = status_code
        mock_resp.json.return_value = response_data
        mock_client = MagicMock()
        mock_client.get.return_value = mock_resp
        enricher.http_client = mock_client
        return mock_client

    def test_arkham_label_missing_name_falls_through_to_entity(self):
        """
        arkhamLabel present but no 'name' key → must use arkhamEntity.name
        (was: KeyError on arkham_label['name'], silently dropped entity fallback)
        """
        enricher = self._make_enricher()
        self._mock_arkham_response(enricher, {
            'arkhamLabel': {'type': 'exchange'},   # no 'name' key
            'arkhamEntity': {'name': 'Coinbase', 'type': 'cex'},
        })

        result = enricher._arkham_lookup('0xdeadbeef')
        self.assertIsNotNone(result, "Should return a result using arkhamEntity.name fallback")
        self.assertEqual(result.get('label'), 'Coinbase',
                         "Should fall through to arkhamEntity.name when arkhamLabel has no 'name'")

    def test_arkham_entity_missing_name_returns_none(self):
        """arkhamEntity without 'name' must return None, not raise KeyError."""
        enricher = self._make_enricher()
        self._mock_arkham_response(enricher, {
            'arkhamLabel': None,
            'arkhamEntity': {'type': 'cex'},  # no 'name' key
        })

        result = enricher._arkham_lookup('0xdeadbeef')
        self.assertIsNone(result)

    def test_both_label_and_entity_missing_name_returns_none(self):
        """Both label and entity without 'name' → None (no crash)."""
        enricher = self._make_enricher()
        self._mock_arkham_response(enricher, {
            'arkhamLabel': {'type': 'exchange'},  # no name
            'arkhamEntity': {'type': 'cex'},      # no name
        })

        result = enricher._arkham_lookup('0xdeadbeef')
        self.assertIsNone(result)

    def test_valid_label_with_name_still_returns_label_name(self):
        """Regression: valid arkhamLabel.name must still be preferred over entity.name."""
        enricher = self._make_enricher()
        self._mock_arkham_response(enricher, {
            'arkhamLabel': {'name': 'Binance Hot Wallet 7', 'type': 'exchange'},
            'arkhamEntity': {'name': 'Binance', 'type': 'cex'},
        })

        result = enricher._arkham_lookup('0xdeadbeef')
        self.assertIsNotNone(result)
        self.assertEqual(result.get('label'), 'Binance Hot Wallet 7')


# ---------------------------------------------------------------------------
# FIX 4 — P3-A SignalsPagination (/api/signals)
# ---------------------------------------------------------------------------

class TestSignalsPaginationFix4(unittest.TestCase):
    """
    Verify /api/signals supports limit/offset params and returns total_count.
    Tests use Flask test client — no live DB.
    """

    def setUp(self):
        from dashboard.app import app
        app.config['TESTING'] = True
        self.client = app.test_client()
        self.app = app

    def _make_fake_signal_row(self, i):
        m = MagicMock()
        m.__iter__ = MagicMock(return_value=iter({
            'id': i, 'tx_hash': f'0x{i:064x}', 'pattern_type': 'cex_deposit',
            'severity': 'high', 'score': 90 - i, 'block_time': None,
            'from_address': f'0x{i:040x}', 'to_address': f'0x{i:040x}',
            'token_symbol': 'ETH', 'amount': 1.0, 'amount_usd': 1000000.0,
            'from_entity_name': None, 'to_entity_name': None,
            'tweet_status': 'pending', 'tweet_draft': None,
            'created_at': None, 'context_json': None,
            'flow_direction': 'withdrawal', 'receiver_label': None,
            'is_cex_wallet': False, 'from_entity_name_full': None,
            'from_entity_confidence': None,
        }.items()))
        m.keys = MagicMock(return_value=[
            'id', 'tx_hash', 'pattern_type', 'severity', 'score', 'block_time',
            'from_address', 'to_address', 'token_symbol', 'amount', 'amount_usd',
            'from_entity_name', 'to_entity_name', 'tweet_status', 'tweet_draft',
            'created_at', 'context_json', 'flow_direction', 'receiver_label',
            'is_cex_wallet', 'from_entity_name_full', 'from_entity_confidence',
        ])
        # Make dict(row) work
        m.__class__ = dict
        return {
            'id': i, 'tx_hash': f'0x{i:064x}', 'pattern_type': 'cex_deposit',
            'severity': 'high', 'score': 90 - i, 'block_time': None,
            'from_address': f'0x{i:040x}', 'to_address': f'0x{i:040x}',
            'token_symbol': 'ETH', 'amount': 1.0, 'amount_usd': 1000000.0,
            'from_entity_name': None, 'to_entity_name': None,
            'tweet_status': 'pending', 'tweet_draft': None,
            'created_at': None, 'context_json': None,
            'flow_direction': 'withdrawal', 'receiver_label': None,
            'is_cex_wallet': False, 'from_entity_name_full': None,
            'from_entity_confidence': None,
        }

    def test_total_count_field_present(self):
        """Response must include total_count regardless of limit/offset."""
        fake_rows = [self._make_fake_signal_row(i) for i in range(5)]

        mock_db = MagicMock()
        mock_db.fetch_one.return_value = {'total_count': 300}
        mock_db.fetch_all.return_value = fake_rows

        with patch('dashboard.app.l2_db', mock_db), \
             patch('dashboard.app.L2_AVAILABLE', True):
            resp = self.client.get('/api/signals')

        self.assertEqual(resp.status_code, 200)
        data = json.loads(resp.data)
        self.assertIn('total_count', data,
                      "Response must include total_count field")
        self.assertEqual(data['total_count'], 300)

    def test_default_limit_200_backward_compatible(self):
        """GET /api/signals with no params must use limit=200 (backward compat)."""
        mock_db = MagicMock()
        mock_db.fetch_one.return_value = {'total_count': 300}
        mock_db.fetch_all.return_value = []

        with patch('dashboard.app.l2_db', mock_db), \
             patch('dashboard.app.L2_AVAILABLE', True):
            resp = self.client.get('/api/signals')

        self.assertEqual(resp.status_code, 200)
        # fetch_all must have been called with (200, 0) as limit/offset params
        call_args = mock_db.fetch_all.call_args
        params = call_args[0][1] if len(call_args[0]) > 1 else call_args[1].get('params')
        self.assertIsNotNone(params, "fetch_all must be called with params tuple")
        self.assertEqual(params[0], 200, "Default limit must be 200")
        self.assertEqual(params[1], 0, "Default offset must be 0")

    def test_limit_offset_params_respected(self):
        """GET /api/signals?limit=50&offset=100 must pass those values to the query."""
        mock_db = MagicMock()
        mock_db.fetch_one.return_value = {'total_count': 300}
        mock_db.fetch_all.return_value = []

        with patch('dashboard.app.l2_db', mock_db), \
             patch('dashboard.app.L2_AVAILABLE', True):
            resp = self.client.get('/api/signals?limit=50&offset=100')

        self.assertEqual(resp.status_code, 200)
        call_args = mock_db.fetch_all.call_args
        params = call_args[0][1] if len(call_args[0]) > 1 else call_args[1].get('params')
        self.assertIsNotNone(params)
        self.assertEqual(params[0], 50, "limit=50 must be forwarded to DB query")
        self.assertEqual(params[1], 100, "offset=100 must be forwarded to DB query")


if __name__ == '__main__':
    unittest.main()
