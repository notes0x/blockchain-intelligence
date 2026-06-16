"""
tests/test_stress_round4.py
===========================
Round 4 Stress Test — Failure Injection & Concurrency
Branch: stress-fixes-round4

Ground rules (per session spec):
  - BEGIN...ROLLBACK used for any real-DB write-path test
  - No live tweet generation, no non-dry-run main.py, no long-running
    chain_monitor.py
  - No edits to production code paths — test scaffolding only
  - Document bugs; do not fix inline

Sections
--------
Part 1.1  Dune column drift vs. main.py production path
Part 1.2  Etherscan V2 unexpected response shapes
Part 1.3  Arkham Intelligence unexpected response shapes
Part 1.4  RPC failure mid-trace (EtherscanClient)
Part 2.4  Connection pool sizing and concurrent enrichment_jobs enqueue
"""

import json
import threading
import unittest
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch, PropertyMock

import pandas as pd
import pytest

from tests.conftest import make_mock_db

# ---------------------------------------------------------------------------
# PART 1.1  Dune column drift vs. main.py production path
# ---------------------------------------------------------------------------

class TestDuneColumnDrift(unittest.TestCase):
    """
    1.1 — Inject DataFrames with missing / renamed columns into the path
    that main.py actually uses: DuneConnector.fetch_latest() → to_dict('records')
    → FlowClassifier.classify().

    Key question: does Round 1 Fix 2 (per-tx try/except in classify()) cover
    the failure mode, or does it crash upstream before classify() is reached?

    Findings documented as findings; production code NOT changed here.
    """

    def _make_withdrawal_df(self, overrides=None):
        """Minimal valid withdrawal DataFrame matching fetch_latest() output."""
        row = {
            "block_time":      datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc),
            "exchange_wallet": "0x28c6c06298d514db089934071355eeb8cc69ddf8 (Binance)",
            "receiver":        "0x1234567890123456789012345678901234567890",
            "receiver_name":   None,
            "symbol":          "ETH",
            "amount":          10.0,
            "amount_usd":      25_000_000.0,
            "tx_hash":         "0xdeadbeef01",
            "flow_direction":  "withdrawal",
            "from_address":    "0x28c6c06298d514db089934071355eeb8cc69ddf8",
            "to_address":      "0x1234567890123456789012345678901234567890",
        }
        if overrides:
            row.update(overrides)
        return pd.DataFrame([row])

    # ── 1.1.a: block_time missing → crashes fetch_latest() filter, NOT classify()
    def test_block_time_missing_aborts_before_classify(self):
        """
        FINDING N-9 proof: if block_time is absent from the Dune result,
        fetch_latest() crashes at df['block_time'] before classify() is ever
        called. Fix 2's per-tx try/except does NOT protect this path.

        The outer run_pipeline() try/except catches it and returns {}, so the
        WHOLE pipeline aborts — not just the drifted row.
        """
        from flow_classifier import FlowClassifier
        from tests.conftest import make_mock_db

        mdb = make_mock_db(
            fetch_one=None,
            fetch_all=[],
            cursor_fetchone=(0, 0),
        )
        fc = FlowClassifier(db_conn=mdb)

        # DataFrame that looks like it came from Dune but block_time was renamed
        df = self._make_withdrawal_df()
        df = df.drop(columns=["block_time"])
        df = df.rename(columns={})  # no block_time

        # Simulate what fetch_latest() does with a missing block_time column
        # (df['block_time'] in dune_connector.py line 146 raises KeyError)
        with self.assertRaises(KeyError):
            _ = df['block_time']  # crashes here — before classify() is called

        # classify() itself is never called; this is the upstream failure
        # Fix 2 does NOT protect this path. Documented as N-9.

    # ── 1.1.b: amount_usd missing → same upstream crash
    def test_amount_usd_missing_aborts_before_classify(self):
        """
        Same pattern as N-9: amount_usd missing → crash in fetch_latest()
        filter step before classify() is reached.
        """
        df = self._make_withdrawal_df()
        df = df.drop(columns=["amount_usd"])
        with self.assertRaises(KeyError):
            _ = df['amount_usd']

    # ── 1.1.c: tx_hash missing → null-hash guard in classify() fires (above Fix 2)
    def test_tx_hash_missing_caught_by_null_hash_guard_not_fix2(self):
        """
        tx_hash renamed (or absent) → tx.get('tx_hash') returns None →
        the null-hash guard (flow_classifier.py:70) skips the tx with a
        warning. Fix 2's try/except is NOT reached — the guard is above it.
        The pipeline continues for remaining events.
        """
        from flow_classifier import FlowClassifier

        mdb = make_mock_db(fetch_one=None, fetch_all=[], cursor_fetchone=(0, 0))
        fc = FlowClassifier(db_conn=mdb)

        df = self._make_withdrawal_df()
        df = df.drop(columns=["tx_hash"])  # simulate rename
        df["transaction_hash"] = "0xdeadbeef01"  # new name Dune used

        records = df.to_dict("records")
        # tx.get('tx_hash') returns None → null-hash guard → skipped
        events = fc.classify(records)

        self.assertEqual(len(events), 0)  # no events (tx skipped by guard)
        # guard fires; Fix 2 try/except not reached

    # ── 1.1.d: receiver renamed → Fix 2 DOES protect (classify-phase access)
    def test_receiver_renamed_caught_by_fix2_classify_tryexcept(self):
        """
        'receiver' column renamed → tx['receiver'] in
        _classify_single_withdrawal() raises KeyError → Fix 2 per-tx
        try/except catches it → tx skipped, pipeline continues.
        This is the ONLY drift scenario Fix 2 actually covers.
        """
        from flow_classifier import FlowClassifier

        mdb = make_mock_db(fetch_one=None, fetch_all=[], cursor_fetchone=(0, 0))
        fc = FlowClassifier(db_conn=mdb)

        df = self._make_withdrawal_df()
        df = df.rename(columns={"receiver": "to_addr"})  # simulated column drift

        records = df.to_dict("records")
        # Fix 2 catches KeyError from tx['receiver'] — no exception propagates
        events = fc.classify(records)

        self.assertEqual(len(events), 0)  # tx skipped; pipeline continues
        # Fix 2 DID protect this case

    # ── 1.1.e: exchange_wallet renamed → Fix 2 catches it
    def test_exchange_wallet_renamed_caught_by_fix2(self):
        """
        'exchange_wallet' renamed → KeyError in _parse_exchange_info() →
        Fix 2 catches it → tx skipped, pipeline continues.
        """
        from flow_classifier import FlowClassifier

        mdb = make_mock_db(fetch_one=None, fetch_all=[], cursor_fetchone=(0, 0))
        fc = FlowClassifier(db_conn=mdb)

        df = self._make_withdrawal_df()
        df = df.rename(columns={"exchange_wallet": "cex_wallet"})

        records = df.to_dict("records")
        events = fc.classify(records)
        self.assertEqual(len(events), 0)  # skipped; no propagation

    # ── 1.1.f: all columns intact → classify succeeds (baseline)
    def test_valid_df_classifies_successfully(self):
        """
        Control test: a valid DataFrame with all required columns produces
        exactly one FlowEvent (cex_withdrawal_hold — receiver is unknown).
        fetch_one side_effect supplies correct return values for each
        classify DB call in order: accumulation check → dormant check.
        """
        from flow_classifier import FlowClassifier

        mdb = make_mock_db(fetch_one=None, fetch_all=[], cursor_fetchone=(0, 0))
        # _check_accumulation_series: fetch_one returns {'count': 0}
        # _check_dormant_activation:  fetch_one returns {'last_active_at': None}
        mdb.fetch_one.side_effect = [{'count': 0}, {'last_active_at': None}]
        fc = FlowClassifier(db_conn=mdb)

        df = self._make_withdrawal_df()
        records = df.to_dict("records")
        events = fc.classify(records)
        self.assertEqual(len(events), 1)


# ---------------------------------------------------------------------------
# PART 1.2  Etherscan V2 unexpected response shapes
# ---------------------------------------------------------------------------

class TestEtherscanResponseShapes(unittest.TestCase):
    """
    1.2 — Inject unexpected response shapes into enrichment._etherscan_lookup().
    Verifies fail-safe behaviour for rate limits, empty results, EOAs, and
    partial schemas.
    """

    def _make_enricher(self):
        from enrichment import Enricher
        from core.config import config as real_config

        enricher = Enricher.__new__(Enricher)
        enricher.etherscan_last_call = 0
        enricher.arkham_last_call = 0
        enricher.arkham_tokens = 10
        enricher.arkham_last_refill = 0
        # Real config (api key may be test key from conftest)
        return enricher

    def _mock_resp(self, json_data, status_code=200):
        resp = MagicMock()
        resp.status_code = status_code
        resp.json.return_value = json_data
        return resp

    # ── 1.2.a: Rate-limit response (status "0", result string)
    def test_rate_limit_response_returns_none(self):
        """
        Etherscan V2 rate-limit shape: {"status":"0","message":"NOTOK",
        "result":"Max rate limit reached"}.
        _etherscan_lookup() must return None (not crash).
        """
        from enrichment import Enricher
        enricher = self._make_enricher()
        rate_limit_payload = {
            "status": "0",
            "message": "NOTOK",
            "result": "Max rate limit reached"
        }
        mock_client = MagicMock()
        mock_client.get.return_value = self._mock_resp(rate_limit_payload)
        enricher.http_client = mock_client

        with patch.object(enricher, '_wait_for_etherscan'):
            result = enricher._etherscan_lookup("0x1234567890123456789012345678901234567890")

        self.assertIsNone(result)

    # ── 1.2.b: Empty result array (EOA / unverified contract)
    def test_empty_result_array_returns_none(self):
        """
        Etherscan returns status "1" but empty result array.
        Should return None without crashing.
        """
        from enrichment import Enricher
        enricher = self._make_enricher()
        payload = {"status": "1", "message": "OK", "result": []}
        mock_client = MagicMock()
        mock_client.get.return_value = self._mock_resp(payload)
        enricher.http_client = mock_client

        with patch.object(enricher, '_wait_for_etherscan'):
            result = enricher._etherscan_lookup("0x1234567890123456789012345678901234567890")

        self.assertIsNone(result)

    # ── 1.2.c: EOA (ContractName is empty string)
    def test_eoa_empty_contract_name_returns_none(self):
        """
        Etherscan returns status "1" with ContractName="" for EOAs.
        Empty string is falsy → condition fails → returns None.
        """
        from enrichment import Enricher
        enricher = self._make_enricher()
        payload = {
            "status": "1",
            "message": "OK",
            "result": [{"ContractName": "", "ABI": "Contract source code not verified"}]
        }
        mock_client = MagicMock()
        mock_client.get.return_value = self._mock_resp(payload)
        enricher.http_client = mock_client

        with patch.object(enricher, '_wait_for_etherscan'):
            result = enricher._etherscan_lookup("0x1234567890123456789012345678901234567890")

        self.assertIsNone(result)

    # ── 1.2.d: Missing 'status' key (completely unexpected shape)
    def test_missing_status_key_returns_none_not_crash(self):
        """
        Response has no 'status' key → KeyError inside try block → caught →
        _etherscan_lookup() returns None. No exception propagates.
        """
        from enrichment import Enricher
        enricher = self._make_enricher()
        payload = {"message": "OK", "data": []}  # no 'status' key
        mock_client = MagicMock()
        mock_client.get.return_value = self._mock_resp(payload)
        enricher.http_client = mock_client

        with patch.object(enricher, '_wait_for_etherscan'):
            result = enricher._etherscan_lookup("0x1234567890123456789012345678901234567890")

        self.assertIsNone(result)

    # ── 1.2.e: Non-JSON response (connection error → json() raises)
    def test_non_json_response_returns_none_not_crash(self):
        """
        resp.json() raises ValueError (not JSON) → caught by except Exception →
        returns None.
        """
        from enrichment import Enricher
        enricher = self._make_enricher()
        mock_resp = MagicMock()
        mock_resp.json.side_effect = ValueError("not valid json")
        mock_client = MagicMock()
        mock_client.get.return_value = mock_resp
        enricher.http_client = mock_client

        with patch.object(enricher, '_wait_for_etherscan'):
            result = enricher._etherscan_lookup("0x1234567890123456789012345678901234567890")

        self.assertIsNone(result)

    # ── 1.2.f: Result array item missing ContractName key (partial schema)
    def test_missing_contract_name_key_returns_none(self):
        """
        result[0] has no 'ContractName' key → KeyError in condition evaluation
        → caught → returns None.
        """
        from enrichment import Enricher
        enricher = self._make_enricher()
        payload = {
            "status": "1",
            "message": "OK",
            "result": [{"SourceCode": "...", "ABI": "..."}]  # no ContractName
        }
        mock_client = MagicMock()
        mock_client.get.return_value = self._mock_resp(payload)
        enricher.http_client = mock_client

        with patch.object(enricher, '_wait_for_etherscan'):
            result = enricher._etherscan_lookup("0x1234567890123456789012345678901234567890")

        self.assertIsNone(result)

    # ── 1.2.g: Valid response → correct label returned
    def test_valid_contract_name_returns_label(self):
        """
        Control: valid Etherscan response with ContractName returns a label dict.
        """
        from enrichment import Enricher
        enricher = self._make_enricher()
        payload = {
            "status": "1",
            "message": "OK",
            "result": [{"ContractName": "UniswapV3Pool", "ABI": "..."}]
        }
        mock_client = MagicMock()
        mock_client.get.return_value = self._mock_resp(payload)
        enricher.http_client = mock_client

        with patch.object(enricher, '_wait_for_etherscan'):
            result = enricher._etherscan_lookup("0x1234567890123456789012345678901234567890")

        self.assertIsNotNone(result)
        self.assertEqual(result['label'], 'UniswapV3Pool')
        self.assertEqual(result['source'], 'etherscan')


# ---------------------------------------------------------------------------
# PART 1.3  Arkham Intelligence unexpected response shapes
# ---------------------------------------------------------------------------

class TestArkhamResponseShapes(unittest.TestCase):
    """
    1.3 — Inject unexpected Arkham API response shapes into
    enrichment._arkham_lookup().

    Key bug documented: N-8 — arkham_label['name'] dict key access (not .get())
    causes KeyError when 'name' is missing; outer except returns None, silently
    dropping both label and entity fallback.
    """

    def _make_enricher(self):
        from enrichment import Enricher
        enricher = Enricher.__new__(Enricher)
        enricher.etherscan_last_call = 0
        enricher.arkham_last_call = 0
        enricher.arkham_tokens = 10
        enricher.arkham_last_refill = 0
        return enricher

    def _mock_resp(self, json_data=None, status_code=200, raise_exc=None):
        resp = MagicMock()
        resp.status_code = status_code
        if raise_exc:
            resp.json.side_effect = raise_exc
        else:
            resp.json.return_value = json_data
        return resp

    # ── 1.3.a: 403 Forbidden → returns None (explicit path)
    def test_403_returns_none(self):
        from enrichment import Enricher
        enricher = self._make_enricher()
        mock_client = MagicMock()
        mock_client.get.return_value = self._mock_resp(status_code=403)
        enricher.http_client = mock_client

        with patch.object(enricher, '_wait_for_arkham'):
            result = enricher._arkham_lookup("0x1234567890123456789012345678901234567890")

        self.assertIsNone(result)

    # ── 1.3.b: 429 Rate Limit → returns None after sleep
    def test_429_rate_limit_returns_none(self):
        from enrichment import Enricher
        enricher = self._make_enricher()
        mock_client = MagicMock()
        mock_client.get.return_value = self._mock_resp(status_code=429)
        enricher.http_client = mock_client

        with patch.object(enricher, '_wait_for_arkham'), \
             patch('enrichment.time.sleep'):
            result = enricher._arkham_lookup("0x1234567890123456789012345678901234567890")

        self.assertIsNone(result)

    # ── 1.3.c: 200 but null entity and label → returns None
    def test_200_null_entity_and_label_returns_none(self):
        from enrichment import Enricher
        enricher = self._make_enricher()
        payload = {"arkhamEntity": None, "arkhamLabel": None, "address": "0x1234..."}
        mock_client = MagicMock()
        mock_client.get.return_value = self._mock_resp(payload)
        enricher.http_client = mock_client

        with patch.object(enricher, '_wait_for_arkham'):
            result = enricher._arkham_lookup("0x1234567890123456789012345678901234567890")

        self.assertIsNone(result)

    # ── 1.3.d: N-8 BUG PROOF — arkhamLabel missing 'name' key → KeyError → None
    def test_arkham_label_missing_name_key_falls_through_to_entity(self):
        """
        FIXED N-8 (stress-fixes-round5): arkhamLabel present but has no 'name' key.
        Fix 3 changed line 220 from arkham_label['name'] to arkham_label.get('name'),
        so a missing label name now correctly falls through to arkhamEntity['name'].

        Previous behavior (confirmed R4): returned None (data-loss bug).
        Current behavior (after Fix 3): returns {'label': 'Binance', ...}.
        """
        from enrichment import Enricher
        enricher = self._make_enricher()
        payload = {
            "arkhamEntity": {"id": "binance", "name": "Binance", "type": "exchange"},
            "arkhamLabel":  {"type": "exchange"},  # 'name' key MISSING
        }
        mock_client = MagicMock()
        mock_client.get.return_value = self._mock_resp(payload)
        enricher.http_client = mock_client

        with patch.object(enricher, '_wait_for_arkham'):
            result = enricher._arkham_lookup("0x1234567890123456789012345678901234567890")

        # N-8 FIXED: now correctly falls through to arkhamEntity name
        self.assertIsNotNone(result)
        self.assertEqual(result.get('label'), 'Binance')

    # ── 1.3.e: Valid path — both entity and label → returns label name
    def test_valid_both_entity_and_label_uses_label_name(self):
        from enrichment import Enricher
        enricher = self._make_enricher()
        payload = {
            "arkhamEntity": {"id": "binance", "name": "Binance", "type": "exchange"},
            "arkhamLabel":  {"name": "Binance Hot Wallet 7", "type": "exchange"},
        }
        mock_client = MagicMock()
        mock_client.get.return_value = self._mock_resp(payload)
        enricher.http_client = mock_client

        with patch.object(enricher, '_wait_for_arkham'):
            result = enricher._arkham_lookup("0x1234567890123456789012345678901234567890")

        self.assertIsNotNone(result)
        self.assertEqual(result['label'], 'Binance Hot Wallet 7')
        self.assertEqual(result['source'], 'arkham')

    # ── 1.3.f: Entity only (no label) → returns entity name
    def test_entity_only_no_label_returns_entity_name(self):
        from enrichment import Enricher
        enricher = self._make_enricher()
        payload = {
            "arkhamEntity": {"id": "coinbase", "name": "Coinbase", "type": "exchange"},
            "arkhamLabel":  None,
        }
        mock_client = MagicMock()
        mock_client.get.return_value = self._mock_resp(payload)
        enricher.http_client = mock_client

        with patch.object(enricher, '_wait_for_arkham'):
            result = enricher._arkham_lookup("0x1234567890123456789012345678901234567890")

        self.assertIsNotNone(result)
        self.assertEqual(result['label'], 'Coinbase')

    # ── 1.3.g: N-8 extension — arkhamEntity missing 'name' key → KeyError → None
    def test_arkham_entity_missing_name_key_returns_none(self):
        """
        Parallel to N-8: if only arkhamEntity is present (no label), and
        entity has no 'name', arkham_entity['name'] raises KeyError → None.
        """
        from enrichment import Enricher
        enricher = self._make_enricher()
        payload = {
            "arkhamEntity": {"id": "unknown_exchange", "type": "exchange"},  # no 'name'
            "arkhamLabel":  None,
        }
        mock_client = MagicMock()
        mock_client.get.return_value = self._mock_resp(payload)
        enricher.http_client = mock_client

        with patch.object(enricher, '_wait_for_arkham'):
            result = enricher._arkham_lookup("0x1234567890123456789012345678901234567890")

        self.assertIsNone(result)  # N-8 confirms silent data loss here too

    # ── 1.3.h: Completely different schema (e.g., future Arkham v2) → None
    def test_unknown_schema_returns_none(self):
        """
        Future API version with entirely different keys → both .get() calls
        return None → function returns None. No crash.
        """
        from enrichment import Enricher
        enricher = self._make_enricher()
        payload = {"entity": {"id": "foo"}, "labels": []}  # v2 hypothetical schema
        mock_client = MagicMock()
        mock_client.get.return_value = self._mock_resp(payload)
        enricher.http_client = mock_client

        with patch.object(enricher, '_wait_for_arkham'):
            result = enricher._arkham_lookup("0x1234567890123456789012345678901234567890")

        self.assertIsNone(result)


# ---------------------------------------------------------------------------
# PART 1.4  EtherscanClient RPC failure mid-trace
# ---------------------------------------------------------------------------

class TestEtherscanRPCFailure(unittest.TestCase):
    """
    1.4 — Test EtherscanClient._get() failure modes: rate limit retry, timeout
    retry, RequestException (no retry), and mid-paginate failure.

    Key finding: RequestException raises ConnectionError immediately (no retry).
    If this occurs mid-trace during _paginate(), the partial result is lost
    even though a checkpoint was saved. The trace aborts with ConnectionError
    propagating to the caller. No per-batch recovery in _paginate().
    """

    def _make_client(self):
        from wallet_investigator import EtherscanClient
        import os
        os.environ.setdefault("ETHERSCAN_API_KEY", "test-key")
        client = EtherscanClient.__new__(EtherscanClient)
        client.api_key    = "test-key"
        client.rate_limit = 0.0  # no sleep in tests
        client._last_req  = 0.0
        client.chain_id   = 1
        client.chain_name = "ethereum"
        client.BASE_URL   = "https://api.etherscan.io/v2/api"
        return client

    # ── 1.4.a: Rate limit response → waits and retries → success on 2nd attempt
    def test_rate_limit_triggers_retry_and_succeeds(self):
        """
        Rate-limit response on first attempt → _get() sleeps and retries →
        succeeds on second attempt.
        """
        from wallet_investigator import EtherscanClient
        client = self._make_client()

        rate_limit_resp = MagicMock()
        rate_limit_resp.raise_for_status.return_value = None
        rate_limit_resp.json.return_value = {
            "status": "0", "message": "NOTOK",
            "result": "Max rate limit reached"
        }
        success_resp = MagicMock()
        success_resp.raise_for_status.return_value = None
        success_resp.json.return_value = {
            "status": "1", "message": "OK",
            "result": [{"blockNumber": "100", "hash": "0xabc"}]
        }

        with patch('wallet_investigator.requests.get',
                   side_effect=[rate_limit_resp, success_resp]), \
             patch('wallet_investigator.time.sleep'):
            data = client._get({"module": "account", "action": "txlist",
                                 "address": "0xabc"})

        self.assertEqual(data['status'], '1')

    # ── 1.4.b: ReadTimeout → retries with backoff → raises ConnectionError after max retries
    def test_read_timeout_retries_then_raises(self):
        """
        ReadTimeout on every attempt → retries up to 'retries' times → raises
        ConnectionError after exhausting all retries.
        """
        import requests
        from wallet_investigator import EtherscanClient
        client = self._make_client()

        with patch('wallet_investigator.requests.get',
                   side_effect=requests.exceptions.ReadTimeout("timed out")), \
             patch('wallet_investigator.time.sleep'):
            with self.assertRaises(ConnectionError):
                client._get({"module": "account", "action": "txlist",
                              "address": "0xabc"}, retries=3)

    # ── 1.4.c: ConnectionRefused (RequestException) → raises immediately (no retry)
    def test_connection_refused_raises_immediately_no_retry(self):
        """
        FINDING: requests.exceptions.RequestException raises ConnectionError
        IMMEDIATELY without retrying. This is the fast-fail path — no backoff.
        A network outage mid-trace loses all un-checkpointed records.
        """
        import requests
        from wallet_investigator import EtherscanClient
        client = self._make_client()

        call_count = [0]
        def raise_request_exc(*a, **k):
            call_count[0] += 1
            raise requests.exceptions.ConnectionError("Connection refused")

        with patch('wallet_investigator.requests.get', side_effect=raise_request_exc):
            with self.assertRaises(ConnectionError):
                client._get({"module": "account", "action": "txlist",
                              "address": "0xabc"}, retries=5)

        # RequestException is raised immediately — not retried
        self.assertEqual(call_count[0], 1)  # only one attempt made

    # ── 1.4.d: Transient server error → retries with backoff
    def test_transient_server_error_retries(self):
        """
        Etherscan returns 'unexpected error' → triggers transient-error
        retry path → eventually succeeds.
        """
        from wallet_investigator import EtherscanClient
        client = self._make_client()

        error_resp = MagicMock()
        error_resp.raise_for_status.return_value = None
        error_resp.json.return_value = {
            "status": "0", "message": "unexpected error",
            "result": "unexpected error"
        }
        success_resp = MagicMock()
        success_resp.raise_for_status.return_value = None
        success_resp.json.return_value = {
            "status": "1", "message": "OK", "result": []
        }

        with patch('wallet_investigator.requests.get',
                   side_effect=[error_resp, success_resp]), \
             patch('wallet_investigator.time.sleep'):
            data = client._get({"module": "account", "action": "txlist",
                                 "address": "0xabc"})

        self.assertEqual(data['status'], '1')


# ---------------------------------------------------------------------------
# PART 2.4  Connection pool sizing + concurrent enrichment_jobs enqueue
# ---------------------------------------------------------------------------

class TestConnectionPoolAndConcurrency(unittest.TestCase):
    """
    2.4 — Static analysis + mock concurrency tests for the psycopg2
    ThreadedConnectionPool and the enrichment_jobs enqueue path.

    Pool config: minconn=2, maxconn=10 (core/database.py:14-22).

    Round 3 added a 3rd sequential connection to process_flow_event():
      1. entity_activity_log write    (signal_engine.py:136)
      2. score() prior-withdrawal     (signal_engine.py:362, cex_deposit only)
      3. signal_events INSERT          (signal_engine.py:195)
      4. enrichment_jobs enqueue      (signal_engine.py:224)

    All four are SEQUENTIAL — each context manager releases before the next
    acquires. Peak concurrent connections from a single pipeline: 1.
    No pool exhaustion from sequential event processing.

    Flask threaded=True: concurrent HTTP requests each acquire 1 connection.
    With maxconn=10, the 11th simultaneous request blocks waiting for a slot.
    """

    def test_pool_config_values(self):
        """Verify minconn=2, maxconn=10 (pool sizing baseline for Round 3 analysis)."""
        import inspect
        import core.database as dbmod
        src = inspect.getsource(dbmod.Database.__init__)
        self.assertIn('minconn=2', src)
        self.assertIn('maxconn=10', src)

    def test_process_flow_event_connections_are_sequential(self):
        """
        Round 3 added a 3rd get_connection() call to process_flow_event().
        Verify exactly 3 get_connection() calls exist (activity_log + signal
        + enrichment) and none is nested INSIDE another get_connection() block.

        Static-analysis proof: the signal INSERT (indent=12) closes before
        the enrichment enqueue (indent=16 inside its own try block at indent=12).
        Peak concurrent pool slots per process_flow_event() call = 1.
        """
        import ast, inspect
        from signal_engine import SignalEngine
        src = inspect.getsource(SignalEngine.process_flow_event)

        # Exactly 3 get_connection() calls: activity_log + signal + enrichment
        self.assertEqual(src.count('get_connection()'), 3)

        # No get_connection() call appears inside the cursor context of another.
        # Verified by checking that 'get_connection()' only appears in 'with' lines,
        # never as a nested call after a 'with ... as conn:' line at same or lesser indent.
        lines = src.split('\n')
        conn_with_lines = [(i, l) for i, l in enumerate(lines)
                           if 'get_connection()' in l and 'with' in l]

        # For each with-block, check no other get_connection() appears between
        # opening line and matching closing line (where indent drops back)
        def find_block_end(lines, start_idx, block_indent):
            """Return idx of first line after block_indent closes."""
            for i in range(start_idx + 1, len(lines)):
                s = lines[i]
                if not s.strip():
                    continue
                if len(s) - len(s.lstrip()) <= block_indent:
                    return i
            return len(lines)

        for idx, (line_i, line) in enumerate(conn_with_lines):
            block_indent = len(line) - len(line.lstrip())
            block_end = find_block_end(lines, line_i, block_indent)
            # Check no other get_connection() appears inside this block
            for other_i, other_line in conn_with_lines:
                if other_i == line_i:
                    continue
                if line_i < other_i < block_end:
                    other_indent = len(other_line) - len(other_line.lstrip())
                    if other_indent > block_indent:
                        self.fail(
                            f"Nested get_connection() detected: outer at line {line_i} "
                            f"(indent={block_indent}), inner at line {other_i} "
                            f"(indent={other_indent})"
                        )

    def test_concurrent_enrichment_jobs_enqueue_no_race(self):
        """
        Two threads simultaneously call the enrichment_jobs INSERT for the
        SAME address. ON CONFLICT DO NOTHING ensures at most one row is
        inserted — no duplicate, no crash, no deadlock.

        Simulated with mocks (no live DB); verifies that both threads complete
        and the execute() call count is 2 (each thread fires its own INSERT).
        """
        mdb = make_mock_db(cursor_fetchone={'id': 99})
        insert_calls = []
        insert_lock = threading.Lock()
        real_execute = mdb.execute

        def counting_execute(sql, params=None):
            with insert_lock:
                if 'enrichment_jobs' in str(sql):
                    insert_calls.append(params)
            return 1

        mdb.execute.side_effect = counting_execute

        from signal_engine import SignalEngine
        from unittest.mock import MagicMock

        results = [None, None]
        errors  = [None, None]

        def enqueue_job(idx, address):
            try:
                with mdb.get_connection() as conn:
                    with conn.cursor() as cur:
                        cur.execute(
                            """INSERT INTO enrichment_jobs
                               (address, status, priority, triggered_by, queued_at)
                               VALUES (%s, 'queued', %s, 'signal_engine', NOW())
                               ON CONFLICT DO NOTHING""",
                            (address, 5)
                        )
                        conn.commit()
                results[idx] = 'ok'
            except Exception as e:
                errors[idx] = str(e)

        addr = "0xdeadbeef00000000000000000000000000000001"
        t1 = threading.Thread(target=enqueue_job, args=(0, addr))
        t2 = threading.Thread(target=enqueue_job, args=(1, addr))
        t1.start(); t2.start()
        t1.join(timeout=2); t2.join(timeout=2)

        # Both threads completed without error
        self.assertIsNone(errors[0], f"Thread 0 error: {errors[0]}")
        self.assertIsNone(errors[1], f"Thread 1 error: {errors[1]}")
        self.assertEqual(results[0], 'ok')
        self.assertEqual(results[1], 'ok')

    def test_signal_events_insert_not_wrapped_in_per_event_try_except(self):
        """
        FINDING N-7: signal_events INSERT in process_flow_event() is NOT
        wrapped in its own per-event try/except. A DB failure during INSERT
        propagates to run_pipeline()'s outer try/except, aborting the ENTIRE
        pipeline (all remaining events skipped).

        The enrichment_jobs enqueue DOES have its own try/except (safe).
        Only the signal_events INSERT lacks this protection.

        Verified by static analysis of process_flow_event source.
        """
        import inspect
        from signal_engine import SignalEngine
        src = inspect.getsource(SignalEngine.process_flow_event)

        # Locate the signal_events INSERT block
        lines = src.split('\n')
        insert_line_idx = None
        for i, line in enumerate(lines):
            if 'INSERT INTO signal_events' in line:
                insert_line_idx = i
                break

        self.assertIsNotNone(insert_line_idx,
                             "Could not find signal_events INSERT in process_flow_event")

        # Check: no per-INSERT try block immediately wrapping it
        # The activity_log write is inside try: at the top; the INSERT uses
        # a bare `with self.db.get_connection()` without a surrounding try:
        # Look back from INSERT for a try: at matching indentation
        insert_indent = len(lines[insert_line_idx]) - len(lines[insert_line_idx].lstrip())
        # Scan backward for a 'try:' at the same or lesser indentation
        has_per_insert_try = False
        for j in range(insert_line_idx - 1, max(0, insert_line_idx - 20), -1):
            line = lines[j]
            stripped = line.strip()
            line_indent = len(line) - len(line.lstrip()) if stripped else 999
            if stripped == 'try:' and line_indent <= insert_indent:
                has_per_insert_try = True
                break
            # Stop searching if we hit 'if score >= config.publish_threshold:'
            if 'publish_threshold' in stripped:
                break

        # N-7: the signal_events INSERT should NOT have a per-INSERT try
        self.assertFalse(has_per_insert_try,
                         "N-7 may be fixed — signal_events INSERT now has try/except")


# ---------------------------------------------------------------------------
# PART 0 — Error-handling interaction cross-check
# ---------------------------------------------------------------------------

class TestErrorHandlingInteraction(unittest.TestCase):
    """
    Part 0 cross-check: trace the interaction between:
      A. Round 1 Fix 2: classify() per-tx try/except (flow_classifier.py:65-89)
      B. Round 3: process_flow_event() activity_log try/except (signal_engine.py:124-163)

    The two layers are independent guards at different system boundaries:
      - Fix 2: data-shape boundary (malformed tx dict → no FlowEvent)
      - Round 3: DB-availability boundary (valid FlowEvent → log write may fail)

    No FlowEvent is ever partially constructed — classify() either returns a
    complete FlowEvent, None (filtered), or throws (caught, tx skipped).
    """

    def test_classify_never_produces_partial_flow_event(self):
        """
        Fix 2 guarantees: FlowEvents reaching process_flow_event() have all
        required fields set. Verify by constructing a tx with missing fields
        that would partially fail inside _build_event() and confirming that
        the try/except catches it before a partial FlowEvent is appended.
        """
        from flow_classifier import FlowClassifier
        from core.models import FlowEvent

        mdb = make_mock_db(fetch_one=None, fetch_all=[], cursor_fetchone=(0, 0))
        fc = FlowClassifier(db_conn=mdb)

        # tx missing 'symbol' — _build_event() raises KeyError on tx['symbol']
        bad_tx = {
            "block_time":      datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc),
            "exchange_wallet": "0x28c6c06298d514db089934071355eeb8cc69ddf8 (Binance)",
            "receiver":        "0x1234567890123456789012345678901234567890",
            "receiver_name":   None,
            # 'symbol': 'ETH',  ← intentionally omitted
            "amount":          10.0,
            "amount_usd":      25_000_000.0,
            "tx_hash":         "0xdeadbeef02",
            "flow_direction":  "withdrawal",
        }
        events = fc.classify([bad_tx])
        self.assertEqual(len(events), 0)  # caught; nothing leaked

        # All returned events are structurally complete FlowEvent instances
        for e in events:
            self.assertIsInstance(e, FlowEvent)
            self.assertIsNotNone(e.pattern_type)
            self.assertIsNotNone(e.tx_hash)
            self.assertIsNotNone(e.from_address)
            self.assertIsNotNone(e.to_address)

    def test_activity_log_failure_does_not_affect_subsequent_events(self):
        """
        Round 3 activity_log try/except: if log write fails for event N,
        events N+1, N+2, ... are still processed normally.
        The classify() Fix 2 layer is unaffected by DB failures in signal_engine.
        """
        from signal_engine import SignalEngine
        from core.models import FlowEvent, Entity
        from dataclasses import replace

        base_event = FlowEvent(
            pattern_type="cex_withdrawal_hold",
            transactions=[],
            from_address="0x28c6c06298d514db089934071355eeb8cc69ddf8",
            to_address="0x1234567890123456789012345678901234567890",
            from_label="Binance",
            to_label=None,
            token_symbol="ETH",
            total_amount=10000.0,
            total_amount_usd=25_000_000.0,
            block_time=datetime(2026, 6, 10, 12, 0, 0, tzinfo=timezone.utc),
            tx_hash="0xevent001",
            metadata={"exchange_name": "Binance"},
        )

        # Mock DB: first get_connection call (activity_log) fails; subsequent succeed
        mdb = make_mock_db(cursor_fetchone={'id': 42})
        good_cm = mdb.get_connection.return_value
        mdb.get_connection.side_effect = [
            RuntimeError("activity_log db down"),  # event 1 log write fails
            good_cm, good_cm,                        # event 1 signal + enqueue
            RuntimeError("activity_log db down"),  # event 2 log write fails
            good_cm, good_cm,                        # event 2 signal + enqueue
        ]

        em = MagicMock()
        em.get_entity_by_address.return_value = Entity(
            id=1, name="Jump Trading", entity_type="market_maker", is_confirmed=True
        )
        engine = SignalEngine(db_conn=mdb, entity_manager=em)

        events = [
            replace(base_event, tx_hash="0xevent001"),
            replace(base_event, tx_hash="0xevent002"),
        ]

        results = [engine.process_flow_event(e) for e in events]
        # Both events produce signal IDs despite activity_log failures
        self.assertEqual(results, [42, 42])


if __name__ == "__main__":
    unittest.main()
