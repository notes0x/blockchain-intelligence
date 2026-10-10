import io
import json
from contextlib import redirect_stdout
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch

import networkx as nx
import pandas as pd
import pytest

from core.contracts import BalanceSheetMetadata, ProviderState
from wallet_investigator import (
    CHAIN_CONFIG,
    EtherscanClient,
    EtherscanHistoryFetchError,
    WalletInvestigator,
    build_investigation_summary,
)


WALLET = "0x1111111111111111111111111111111111111111"


def _client(monkeypatch):
    client = EtherscanClient.__new__(EtherscanClient)
    client.rate_limit = 0.0
    client._last_req = 0.0
    monkeypatch.setattr("wallet_investigator.time.sleep", lambda _: None)
    return client


def _response(records, *, status="1", message="OK"):
    return {"status": status, "message": message, "result": records}


def test_provider_and_balance_sheet_contracts_keep_completeness_provenance():
    provider = ProviderState(
        status="empty",
        provider="etherscan",
        source="etherscan:account/txlist",
        start_block=10,
        end_block=20,
        record_count=0,
        completeness="complete",
    ).to_dict()
    metadata = BalanceSheetMetadata(
        status="partial",
        reconciliation_status="partial",
        coverage={"start_block": 10, "end_block": 20},
        completeness={"normal_transactions": provider},
        provenance={"source": "Etherscan txlist + txlistinternal; RPC"},
    ).to_dict()

    assert provider["status"] == "empty"
    assert provider["completeness"] == "complete"
    assert provider["record_count"] == 0
    assert metadata["status"] == "partial"
    assert metadata["reconciliation_status"] == "partial"
    json.dumps(metadata)


def test_strict_history_pagination_distinguishes_valid_empty_from_api_error(monkeypatch):
    client = _client(monkeypatch)
    client._get = lambda params: {
        "status": "0",
        "message": "No transactions found",
        "result": "No transactions found",
    }

    records, state = client._paginate_with_completeness({}, end_block=100)

    assert records == []
    assert state.status == "empty"
    assert state.completeness == "complete"
    assert state.start_block == 0
    assert state.end_block == 100
    assert state.source == "etherscan:account/txlist"
    assert state.record_count == 0
    assert state.retrieved_at is not None


@pytest.mark.parametrize(
    "payload",
    [
        {"status": "0", "message": "NOTOK", "result": "NOTOK"},
        {"status": "1", "message": "OK", "result": {}},
        {"status": "1", "message": "OK"},
    ],
)
def test_strict_history_pagination_rejects_api_errors_and_malformed_responses(
    monkeypatch, payload
):
    client = _client(monkeypatch)
    client._get = lambda params: payload

    with pytest.raises(EtherscanHistoryFetchError):
        client._paginate_with_completeness({}, end_block=100)


def test_strict_history_pagination_exposes_rate_limit_state(monkeypatch):
    client = _client(monkeypatch)
    client._get = lambda params: {
        "status": "0",
        "message": "NOTOK",
        "result": "Max rate limit reached",
    }

    with pytest.raises(EtherscanHistoryFetchError) as error:
        client._paginate_with_completeness({}, end_block=100)

    assert error.value.status == "rate_limited"


def test_strict_history_pagination_marks_record_cap_as_partial(monkeypatch):
    client = _client(monkeypatch)
    pages = [
        _response([
            {"hash": "0xa", "blockNumber": "10"},
            {"hash": "0xb", "blockNumber": "11"},
        ]),
        _response([{"hash": "0xc", "blockNumber": "12"}]),
    ]
    client._get = lambda params: pages.pop(0)

    records, state = client._paginate_with_completeness(
        {"startblock": 10, "action": "txlist"},
        max_records=2,
        page_size=2,
        end_block=20,
    )

    assert [row["hash"] for row in records] == ["0xa", "0xb"]
    assert state.status == "available"
    assert state.completeness == "partial"
    assert state.record_count == 2


def _bare_investigator(balance_reader):
    investigator = WalletInvestigator.__new__(WalletInvestigator)
    investigator.history_end_block = 100
    investigator.w3 = type("Web3Stub", (), {
        "eth": type("EthStub", (), {
            "get_balance": staticmethod(balance_reader),
            "get_transaction_count": staticmethod(lambda address: 0),
            "get_code": staticmethod(lambda address: b""),
        })(),
        "from_wei": staticmethod(
            lambda value, unit: Decimal(value) / Decimal(10**18)
        ),
    })()
    investigator.enricher = type("Enricher", (), {
        "lookup": staticmethod(lambda address: {})
    })()
    return investigator


def test_identity_distinguishes_confirmed_zero_from_rpc_failure():
    called_with = []

    def zero_balance(address, block_identifier=None):
        called_with.append(block_identifier)
        return 0

    confirmed = _bare_investigator(zero_balance).get_identity(WALLET)
    assert confirmed["balance_eth"] == 0.0
    assert confirmed["balance_status"] == "available"
    assert confirmed["balance_snapshot_block"] == 100
    assert called_with == [100]

    def failed_balance(address, block_identifier=None):
        raise ConnectionError("RPC unavailable")

    unavailable = _bare_investigator(failed_balance)
    unavailable._retry_rpc_call = lambda fn, fallback, **kwargs: fallback
    failed = unavailable.get_identity(WALLET)
    assert failed["balance_eth"] is None
    assert failed["balance_status"] == "unavailable"
    assert failed["balance_error"]


def test_identity_reads_opening_balance_at_requested_historical_block():
    called_with = []

    def balance(address, block_identifier=None):
        called_with.append(block_identifier)
        return {20: 3 * 10**18, 100: 5 * 10**18}[block_identifier]

    identity = _bare_investigator(balance).get_identity(
        WALLET,
        block_identifier=100,
        opening_block_identifier=20,
    )

    assert called_with == [100, 20]
    assert identity["opening_balance_wei"] == str(3 * 10**18)
    assert identity["opening_balance_eth"] == 3.0
    assert identity["opening_balance_status"] == "available"
    assert identity["opening_balance_snapshot_block"] == 20


def test_failed_opening_balance_is_unavailable_and_never_uses_latest():
    called_with = []

    def balance(address, block_identifier=None):
        called_with.append(block_identifier)
        if block_identifier == 20:
            raise ValueError("historical state unavailable")
        return 5 * 10**18

    investigator = _bare_investigator(balance)
    def retry(fn, fallback, **kwargs):
        try:
            return fn()
        except Exception:
            return fallback

    investigator._retry_rpc_call = retry
    identity = investigator.get_identity(
        WALLET,
        block_identifier=100,
        opening_block_identifier=20,
    )

    assert called_with == [100, 20]
    assert identity["opening_balance_eth"] is None
    assert identity["opening_balance_status"] == "unavailable"
    assert identity["opening_balance_error"]


def test_json_summary_exposes_balance_and_provider_failure_states():
    report = {
        "address": WALLET,
        "chain": "ethereum",
        "identity": {
            "balance_eth": None,
            "balance_status": "unavailable",
            "balance_error": "RPC balance read failed",
            "opening_balance_eth": 2.5,
            "opening_balance_status": "available",
            "opening_balance_snapshot_block": 10,
        },
        "balance_sheet": {
            "total_received": None,
            "current_balance": None,
            "status": "unavailable",
            "coverage": {"start_block": 0, "end_block": 100},
            "completeness": {"normal_transactions": {"status": "failed"}},
            "reconciliation_status": "unavailable",
            "provenance": {"source": "Etherscan txlist + RPC"},
        },
        "provider_states": {
            "normal_transactions": {
                "status": "failed",
                "provider": "etherscan",
                "error": {"message": "API unavailable"},
            }
        },
        "errors": [{"code": "TRANSACTION_HISTORY_UNAVAILABLE"}],
    }

    summary = build_investigation_summary(report, {"native_token": "ETH"})

    assert summary["identity"]["balance_eth"] is None
    assert summary["identity"]["balance_status"] == "unavailable"
    assert summary["identity"]["opening_balance_eth"] == 2.5
    assert summary["identity"]["opening_balance_snapshot_block"] == 10
    assert summary["balance_sheet"]["reconciliation_status"] == "unavailable"
    assert summary["provider_states"]["normal_transactions"]["status"] == "failed"
    assert summary["status"] == "partial"
    assert summary["errors"][0]["code"] == "TRANSACTION_HISTORY_UNAVAILABLE"
    json.dumps(summary)


def test_text_report_shows_precise_amounts_and_correct_metric_labels(monkeypatch):
    investigator = WalletInvestigator.__new__(WalletInvestigator)
    investigator.chain = "ethereum"
    investigator.chain_cfg = CHAIN_CONFIG["ethereum"]
    investigator.bridge_detector = SimpleNamespace(
        print_report=lambda *args, **kwargs: None
    )
    monkeypatch.setattr(
        "wallet_investigator.SanctionsChecker",
        lambda: SimpleNamespace(is_sanctioned=lambda address: {"hit": False}),
    )
    report = {
        "address": WALLET,
        "identity": {
            "balance_eth": 1e-18,
            "balance_wei": "1",
            "nonce": 0,
            "is_contract": False,
            "label": None,
            "ens": None,
            "category": None,
        },
        "volume": {
            "eth_in": 1e-18,
            "eth_in_wei": "1",
            "eth_out": 0.0,
            "eth_out_wei": "0",
            "internal_eth_in": 0.0,
            "internal_eth_in_wei": "0",
            "internal_eth_out": 0.0,
            "internal_eth_out_wei": "0",
            "total_tx_fees_eth": 0.0,
            "total_tx_fees_wei": "0",
            "unique_tokens": 0,
            "first_seen": None,
            "last_seen": None,
            "active_days": 0,
        },
        "risk_flags": [],
        "counterparties": pd.DataFrame(),
        "time_series": pd.DataFrame(),
        "balance_sheet": {
            "status": "partial",
            "reconciliation_status": "partial",
            "opening_balance_status": "unavailable",
            "coverage": {"start_block": 10, "end_block": 20},
            "provenance": {"source": "RPC + Etherscan"},
            "total_received": 1e-18,
            "total_received_wei": "1",
            "opening_balance_eth": None,
            "to_known_cex": 0.0,
            "to_known_cex_wei": "0",
            "to_known_defi": 0.0,
            "to_known_defi_wei": "0",
            "to_known_bridge": 0.0,
            "to_known_bridge_wei": "0",
            "to_known_mixer": 0.0,
            "to_known_mixer_wei": "0",
            "to_known_high_risk": 0.0,
            "to_known_high_risk_wei": "0",
            "to_unknown": 0.0,
            "to_unknown_wei": "0",
            "recipient_addresses_total": 0,
            "labeled_recipient_addresses": 0,
            "recipient_label_coverage_pct": None,
            "recipient_label_coverage_basis": (
                "Unique nonzero successful native-ETH destinations in fetched "
                "normal and internal history."
            ),
            "total_outflows": 0.0,
            "total_outflows_wei": "0",
            "fees_paid": 0.0,
            "fees_paid_wei": "0",
            "current_balance": 1e-18,
            "current_balance_wei": "1",
            "reconciliation_residual": None,
            "reconciliation_residual_wei": None,
            "unaccounted": None,
            "known_destination_share_pct": None,
        },
        "bridge_events": pd.DataFrame(),
        "time_of_day": {},
        "graph": nx.DiGraph(),
        "graph_metrics": pd.DataFrame(),
    }
    output = io.StringIO()

    with redirect_stdout(output):
        investigator.print_report(report)

    rendered = output.getvalue()
    assert "0.000000000000000001 ETH" in rendered
    assert "Known Destination Share: Unavailable" in rendered
    assert "Reconciliation Residual: Unavailable" in rendered
    assert "Status                : partial" in rendered
    assert "To Known High-Risk: 0.00000 ETH" in rendered
    assert "Labeled Recipient Addresses: 0 / 0" in rendered

    report["identity"]["balance_eth"] = 0.0
    report["identity"]["balance_wei"] = "0"
    output = io.StringIO()
    with redirect_stdout(output):
        investigator.print_report(report)
    assert "Balance      : 0.00000 ETH" in output.getvalue()


def test_unavailable_history_is_not_returned_as_zero_balance_sheet_data():
    investigator = WalletInvestigator.__new__(WalletInvestigator)
    failed = ProviderState(
        status="failed",
        provider="etherscan",
        source="etherscan:account/txlist",
        completeness="unavailable",
        error={"message": "API unavailable"},
    )
    data = {
        "normal": pd.DataFrame(),
        "internal": pd.DataFrame(),
        "erc20": pd.DataFrame(),
        "provider_states": {
            "normal_transactions": failed,
            "internal_transactions": ProviderState(
                status="empty",
                provider="etherscan",
                source="etherscan:account/txlistinternal",
                record_count=0,
                completeness="complete",
            ),
        },
        "history_start_block": 0,
        "history_end_block": 100,
    }

    sheet = investigator.get_balance_sheet(
        WALLET,
        data,
        pd.DataFrame(),
        {"balance_eth": 0.0, "balance_status": "available"},
    )

    assert sheet["status"] == "unavailable"
    assert sheet["reconciliation_status"] == "unavailable"
    assert sheet["total_received"] is None
    assert sheet["to_unknown"] is None
    assert sheet["unaccounted"] is None


def test_unavailable_balance_status_clears_stale_numeric_values():
    available = ProviderState(
        status="empty",
        provider="etherscan",
        completeness="complete",
    )
    sheet = WalletInvestigator.__new__(WalletInvestigator).get_balance_sheet(
        WALLET,
        {
            "normal": pd.DataFrame(),
            "internal": pd.DataFrame(),
            "erc20": pd.DataFrame(),
            "provider_states": {
                "normal_transactions": available,
                "internal_transactions": available,
            },
            "history_start_block": 0,
            "history_end_block": 100,
        },
        pd.DataFrame(),
        {
            "balance_eth": 0.0,
            "balance_wei": "0",
            "balance_status": "unavailable",
            "balance_snapshot_block": None,
            "opening_balance_eth": 0.5,
            "opening_balance_wei": str(5 * 10**17),
            "opening_balance_status": "unavailable",
            "opening_balance_snapshot_block": None,
        },
    )

    assert sheet["current_balance"] is None
    assert sheet["current_balance_wei"] is None
    assert sheet["opening_balance_eth"] is None
    assert sheet["opening_balance_wei"] is None
    assert sheet["reconciliation_residual"] is None
    assert sheet["status"] == "unavailable"


def test_unavailable_transaction_sources_do_not_become_zero_volume():
    failed = ProviderState(
        status="failed",
        provider="etherscan",
        completeness="unavailable",
        error={"message": "API unavailable"},
    )
    empty = ProviderState(
        status="empty",
        provider="etherscan",
        completeness="complete",
    )
    volume = WalletInvestigator.__new__(WalletInvestigator).get_volume(
        WALLET,
        {
            "normal": pd.DataFrame(),
            "internal": pd.DataFrame(),
            "erc20": pd.DataFrame(),
            "provider_states": {
                "normal_transactions": failed,
                "internal_transactions": empty,
            },
        },
    )

    assert volume["status"] == "unavailable"
    assert volume["eth_in"] is None
    assert volume["eth_out"] is None
    assert volume["total_tx_fees_eth"] is None
    assert volume["internal_eth_in"] == 0.0
    assert volume["internal_eth_out"] == 0.0


def test_text_report_displays_unavailable_status_and_scope_notes():
    report = {
        "address": WALLET,
        "identity": {
            "balance_eth": None,
            "balance_status": "unavailable",
            "nonce": 0,
            "is_contract": False,
            "label": None,
            "ens": None,
            "category": None,
        },
        "volume": {
            "eth_in": 0.0,
            "eth_out": 0.0,
            "internal_eth_in": 0.0,
            "internal_eth_out": 0.0,
            "total_tx_fees_eth": 0.0,
            "unique_tokens": 0,
            "first_seen": None,
            "last_seen": None,
            "active_days": 0,
        },
        "balance_sheet": {
            "total_received": None,
            "to_known_cex": None,
            "to_known_defi": None,
            "to_known_bridge": None,
            "to_known_mixer": None,
            "to_unknown": None,
            "fees_paid": None,
            "current_balance": None,
            "unaccounted": None,
            "accounted_pct": None,
            "status": "unavailable",
            "reconciliation_status": "unavailable",
            "coverage": {"start_block": 0, "end_block": 100},
            "provenance": {"source": "Etherscan txlist + RPC"},
            "residual_scope_note": "Residual may include validator withdrawals.",
            "asset_scope_note": "WETH is reported as native ETH movement.",
        },
        "risk_flags": [],
        "counterparties": pd.DataFrame(),
        "time_series": pd.DataFrame(),
        "bridge_events": pd.DataFrame(),
        "graph": nx.DiGraph(),
        "graph_metrics": pd.DataFrame(),
        "time_of_day": {},
    }
    stub = SimpleNamespace(
        chain="ethereum",
        chain_cfg=CHAIN_CONFIG["ethereum"],
        bridge_detector=SimpleNamespace(print_report=lambda *args, **kwargs: None),
    )
    output = io.StringIO()

    with patch("wallet_investigator.SanctionsChecker") as sanctions:
        sanctions.return_value.is_sanctioned.return_value = {"hit": False}
        with redirect_stdout(output):
            WalletInvestigator.print_report(stub, report)

    text = output.getvalue()
    assert "Balance      : Unavailable (RPC)" in text
    assert "Status                : unavailable" in text
    assert "Reconciliation Status: unavailable" in text
    assert "Current Balance   : Unavailable" in text
    assert "Residual may include validator withdrawals." in text
    assert "WETH is reported as native ETH movement." in text
