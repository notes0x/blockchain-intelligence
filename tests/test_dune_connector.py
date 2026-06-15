"""
tests/test_dune_connector.py
Tests DuneConnector fetch behavior with a fully mocked Dune client:
flow_direction tagging, derived address columns, empty-result handling,
the disabled-deposit-query guard, and exponential backoff (2s, 4s, 8s).
"""

from unittest.mock import MagicMock

import pandas as pd
import pytest

import dune_connector
from dune_connector import DuneConnector, DEPOSIT_QUERY_SQL


def _result_mock(rows):
    """Mimic a dune_client results object."""
    res = MagicMock()
    res.get_rows.return_value = rows
    res.state = "QUERY_STATE_COMPLETED"
    return res


def _withdrawal_row(**overrides):
    row = {
        "block_time": pd.Timestamp.now(tz="UTC").isoformat(),
        "exchange_wallet":
            "0x28c6c06298d514db089934071355eeb8cc69ddf8 (Binance)",
        "receiver": "0x1234567890123456789012345678901234567890",
        "receiver_name": None,
        "symbol": "ETH",
        "amount": 500.0,
        "amount_usd": 1_500_000.0,
        "tx_hash": "0xw1",
    }
    row.update(overrides)
    return row


def _deposit_row(**overrides):
    row = {
        "block_time": pd.Timestamp.now(tz="UTC").isoformat(),
        "exchange_wallet":
            "0x28c6c06298d514db089934071355eeb8cc69ddf8 (Binance)",
        "sender": "0xABCDEF1234567890ABCDEF1234567890ABCDEF12",
        "sender_name": "whale.eth",
        "symbol": "USDC",
        "amount": 2_000_000.0,
        "amount_usd": 2_000_000.0,
        "tx_hash": "0xd1",
    }
    row.update(overrides)
    return row


@pytest.fixture
def connector(mock_db):
    c = DuneConnector()
    c.client = MagicMock()
    return c


@pytest.fixture
def no_sleep(monkeypatch):
    sleeps = []
    monkeypatch.setattr(dune_connector.time, "sleep",
                        lambda s: sleeps.append(s))
    return sleeps


class TestInterface:
    def test_fetch_deposits_exists_and_callable(self, connector):
        assert hasattr(connector, "fetch_deposits")
        assert callable(connector.fetch_deposits)

    def test_fetch_latest_exists_and_callable(self, connector):
        assert callable(connector.fetch_latest)

    def test_deposit_reference_sql_excludes_cold_wallet(self):
        # The known Coinbase cold wallet must stay excluded in the saved
        # query SQL (defense-in-depth with CEX_INTERNAL_SENDERS).
        assert "0xb166b43b24c2e42a12b2f788ae0efa536a914530" \
            in DEPOSIT_QUERY_SQL


class TestFetchLatest:
    def test_adds_withdrawal_flow_direction(self, connector):
        connector.client.get_latest_result.return_value = _result_mock(
            [_withdrawal_row()])
        df = connector.fetch_latest()
        assert not df.empty
        assert (df["flow_direction"] == "withdrawal").all()

    def test_derives_from_and_to_address(self, connector):
        connector.client.get_latest_result.return_value = _result_mock(
            [_withdrawal_row()])
        df = connector.fetch_latest()
        assert df.iloc[0]["from_address"] == \
            "0x28c6c06298d514db089934071355eeb8cc69ddf8"
        assert df.iloc[0]["to_address"] == \
            "0x1234567890123456789012345678901234567890"

    def test_empty_results_return_dataframe(self, connector):
        connector.client.get_latest_result.return_value = _result_mock([])
        df = connector.fetch_latest()
        assert isinstance(df, pd.DataFrame)
        assert df.empty

    def test_min_usd_filter_applied(self, connector):
        rows = [_withdrawal_row(amount_usd=400_000.0, tx_hash="0xsmall"),
                _withdrawal_row(amount_usd=900_000.0, tx_hash="0xbig")]
        connector.client.get_latest_result.return_value = _result_mock(rows)
        df = connector.fetch_latest(min_usd=500_000)
        assert list(df["tx_hash"]) == ["0xbig"]

    def test_exponential_backoff_2_4_then_raises(self, connector,
                                                 no_sleep):
        """Backoff is 2**(attempt+1): 2s after attempt 1, 4s after
        attempt 2; the 3rd failure (would back off 8s) raises instead."""
        connector.client.get_latest_result.side_effect = \
            Exception("dune down")
        with pytest.raises(RuntimeError, match="after 3 attempts"):
            connector.fetch_latest()
        assert no_sleep == [2, 4]
        assert connector.client.get_latest_result.call_count == 3


class TestFetchDeposits:
    def test_adds_deposit_flow_direction(self, connector):
        connector.deposit_query_id = 999
        connector.client.run_query.return_value = _result_mock(
            [_deposit_row()])
        df = connector.fetch_deposits()
        assert not df.empty
        assert (df["flow_direction"] == "deposit").all()

    def test_derives_from_and_to_address(self, connector):
        connector.deposit_query_id = 999
        connector.client.run_query.return_value = _result_mock(
            [_deposit_row()])
        df = connector.fetch_deposits()
        # from = depositing wallet (sender), to = exchange wallet
        assert df.iloc[0]["from_address"] == \
            "0xabcdef1234567890abcdef1234567890abcdef12"
        assert df.iloc[0]["to_address"] == \
            "0x28c6c06298d514db089934071355eeb8cc69ddf8"

    def test_empty_results_return_dataframe(self, connector):
        connector.deposit_query_id = 999
        connector.client.run_query.return_value = _result_mock([])
        df = connector.fetch_deposits()
        assert isinstance(df, pd.DataFrame)
        assert df.empty

    def test_unset_query_id_returns_empty_df_without_api_call(
            self, connector):
        connector.deposit_query_id = 0
        df = connector.fetch_deposits()
        assert isinstance(df, pd.DataFrame)
        assert df.empty
        connector.client.run_query.assert_not_called()

    def test_failed_state_triggers_retry_then_raises(self, connector,
                                                     no_sleep):
        connector.deposit_query_id = 999
        res = _result_mock([])
        res.state = "QUERY_STATE_FAILED"
        connector.client.run_query.return_value = res
        with pytest.raises(RuntimeError, match="after 3 attempts"):
            connector.fetch_deposits()
        assert no_sleep == [2, 4]

    def test_exponential_backoff_2_4_then_raises(self, connector,
                                                 no_sleep):
        connector.deposit_query_id = 999
        connector.client.run_query.side_effect = Exception("dune down")
        with pytest.raises(RuntimeError, match="after 3 attempts"):
            connector.fetch_deposits()
        assert no_sleep == [2, 4]
        assert connector.client.run_query.call_count == 3


class TestIngestResults:
    def test_empty_dataframe_short_circuits(self, connector):
        stats = connector.ingest_results(pd.DataFrame())
        assert stats == {"new_addresses": 0, "flow_events_classified": 0,
                         "enrichment_queued": 0}

    def test_parse_exchange_from_wallet_col(self, connector):
        addr, name = connector._parse_exchange_from_wallet_col(
            "0x28C6c06298d514Db089934071355E5743bf21d60 (Binance)")
        assert addr == "0x28c6c06298d514db089934071355e5743bf21d60"
        assert name == "Binance"

    def test_parse_exchange_unknown_format(self, connector):
        addr, name = connector._parse_exchange_from_wallet_col("0xdeadbeef")
        assert addr == "0xdeadbeef"
        assert name == "Unknown"
