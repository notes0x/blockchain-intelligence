from decimal import Decimal

import pandas as pd
import pytest

from core.contracts import ProviderState
from wallet_investigator import (
    BridgeDetector,
    DataNormalizer,
    GraphBuilder,
    WalletInvestigator,
    _format_eth_amount,
)


WALLET = "0x1111111111111111111111111111111111111111"
FUNDER = "0x2222222222222222222222222222222222222222"
CEX = "0x3333333333333333333333333333333333333333"
CONTRACT = "0x4444444444444444444444444444444444444444"
WETH = "0x5555555555555555555555555555555555555555"
ROUTER = "0x6666666666666666666666666666666666666666"


def _normal_tx(tx_hash, sender, recipient, value_wei, *,
               is_error="0", receipt_status="1", contract_address=""):
    return {
        "blockNumber": "100",
        "timeStamp": "1700000000",
        "hash": tx_hash,
        "from": sender,
        "to": recipient,
        "value": str(value_wei),
        "gasUsed": "21000",
        "gasPrice": "1000000000",
        "isError": is_error,
        "txreceipt_status": receipt_status,
        "contractAddress": contract_address,
        "input": "0x",
    }


def _internal_tx(tx_hash, trace_id, sender, recipient, value_wei, *,
                 is_error="0", err_code=""):
    return {
        "blockNumber": "100",
        "timeStamp": "1700000000",
        "hash": tx_hash,
        "traceId": trace_id,
        "from": sender,
        "to": recipient,
        "value": str(value_wei),
        "isError": is_error,
        "errCode": err_code,
    }


@pytest.fixture
def synthetic_ledger():
    normal_raw = [
        _normal_tx("0xin", FUNDER, WALLET, 10**18),
        _normal_tx("0xfailed-in", FUNDER, WALLET, 2 * 10**18,
                   is_error="1", receipt_status="0"),
        _normal_tx("0xout", WALLET, CEX, 2 * 10**17),
        _normal_tx("0xfailed-out", WALLET, CEX, 4 * 10**17,
                   is_error="1", receipt_status="0"),
        _normal_tx("0xself", WALLET, WALLET, 5 * 10**17),
        _normal_tx("0xcreate", WALLET, "", 3 * 10**17,
                   contract_address=CONTRACT),
        _normal_tx("0xwrap", WALLET, WETH, 25 * 10**16),
    ]
    internal_raw = [
        _internal_tx("0xunwrap", "0", WETH, WALLET, 15 * 10**16),
        _internal_tx("0xtraces", "0_0", FUNDER, WALLET, 5 * 10**16),
        _internal_tx("0xtraces", "0_1", WALLET, CEX, 5 * 10**16),
        _internal_tx("0xtraces", "0_2", WALLET, CEX, 7 * 10**17,
                     is_error="1", err_code="REVERT"),
    ]
    return {
        "normal": DataNormalizer.normal_txs(normal_raw, WALLET),
        "internal": DataNormalizer.internal_txs(internal_raw, WALLET),
        "erc20": pd.DataFrame(),
        "provider_states": {
            "normal_transactions": ProviderState(
                status="available",
                provider="etherscan",
                source="etherscan:account/txlist",
                start_block=0,
                end_block=100,
                completeness="complete",
            ),
            "internal_transactions": ProviderState(
                status="available",
                provider="etherscan",
                source="etherscan:account/txlistinternal",
                start_block=0,
                end_block=100,
                completeness="complete",
            ),
        },
        "history_start_block": 0,
        "history_end_block": 100,
    }


def _bare_investigator():
    return WalletInvestigator.__new__(WalletInvestigator)


def test_normal_rows_keep_exact_wei_and_contract_creation_endpoint(synthetic_ledger):
    normal = synthetic_ledger["normal"]
    assert int(normal.loc[normal["hash"] == "0xin", "value_wei"].iloc[0]) == 10**18
    assert normal.loc[normal["hash"] == "0xin", "value_eth_exact"].iloc[0] == Decimal("1")

    creation = normal.loc[normal["hash"] == "0xcreate"].iloc[0]
    assert creation["to"] == ""
    assert creation["call_target"] == ""
    assert creation["movement_to"] == CONTRACT


def test_eth_display_formatter_preserves_sub_five_decimal_amounts():
    assert _format_eth_amount(1e-18, "1") == "0.000000000000000001"
    assert _format_eth_amount(1.0, str(10**18)) == "1.00000"


def test_normal_transactions_retain_one_row_per_transaction_hash():
    row = _normal_tx("0xduplicate", FUNDER, WALLET, 1)

    normalized = DataNormalizer.normal_txs([row, dict(row)], WALLET)

    assert len(normalized) == 1


def test_internal_trace_identity_survives_same_transaction_hash(synthetic_ledger):
    internal = synthetic_ledger["internal"]
    traced = internal[internal["hash"] == "0xtraces"]

    assert len(traced) == 3
    assert traced["traceId"].tolist() == ["0_0", "0_1", "0_2"]
    assert traced["is_success"].tolist() == [True, True, False]
    assert traced.loc[traced["traceId"] == "0_2", "errCode"].iloc[0] == "REVERT"


def test_missing_or_conflicting_execution_state_is_not_assumed_success():
    unknown = _normal_tx("0xunknown", FUNDER, WALLET, 1)
    unknown.pop("isError")
    unknown.pop("txreceipt_status")
    conflict = _normal_tx(
        "0xconflict", FUNDER, WALLET, 1, is_error="0", receipt_status="0"
    )

    normalized = DataNormalizer.normal_txs([unknown, conflict], WALLET)
    by_hash = normalized.set_index("hash")

    assert by_hash.loc["0xunknown", "execution_status"] == "unknown"
    assert not by_hash.loc["0xunknown", "is_success"]
    assert by_hash.loc["0xconflict", "execution_status"] == "conflict"
    assert not by_hash.loc["0xconflict", "is_success"]


def test_internal_rows_preserve_exact_wei_trace_id_and_error_code():
    raw = [
        _internal_tx("0xmulti", "0", WALLET, CEX, 1),
        _internal_tx("0xmulti", "0_1", WALLET, CEX, 2),
    ]

    normalized = DataNormalizer.internal_txs(raw, WALLET)

    assert normalized["value_wei"].tolist() == [1, 2]
    assert normalized["value_eth_exact"].tolist() == [
        Decimal(1) / Decimal(10**18),
        Decimal(2) / Decimal(10**18),
    ]
    assert normalized["traceId"].tolist() == ["0", "0_1"]


def test_volume_excludes_failed_and_self_value_but_keeps_failed_tx_fees(
    synthetic_ledger,
):
    result = _bare_investigator().get_volume(WALLET, synthetic_ledger)

    assert result["eth_in"] == pytest.approx(1.0)
    assert result["eth_out"] == pytest.approx(0.75)
    assert result["internal_eth_in"] == pytest.approx(0.2)
    assert result["internal_eth_out"] == pytest.approx(0.05)
    assert result["total_tx_fees_eth"] == pytest.approx(0.000105)


def test_balance_sheet_filters_failed_rows_and_self_transfers(synthetic_ledger):
    counterparties = pd.DataFrame([
        {"address": CEX, "address_category": "cex"},
        {"address": CONTRACT, "address_category": "unknown"},
        {"address": WETH, "address_category": "unknown"},
    ])

    sheet = _bare_investigator().get_balance_sheet(
        WALLET,
        synthetic_ledger,
        counterparties,
        {"balance_eth": 0.8, "balance_status": "available"},
    )

    assert sheet["total_received"] == pytest.approx(1.2)
    assert sheet["to_known_cex"] == pytest.approx(0.25)
    assert sheet["to_unknown"] == pytest.approx(0.55)
    assert sheet["fees_paid"] == pytest.approx(0.000105)
    assert sheet["reconciliation_status"] == "partial"


def test_balance_sheet_reconciles_internal_outflows_against_opening_balance(
    synthetic_ledger,
):
    counterparties = pd.DataFrame([
        {"address": CEX, "address_category": "cex"},
        {"address": CONTRACT, "address_category": "unknown"},
        {"address": WETH, "address_category": "unknown"},
    ])

    sheet = _bare_investigator().get_balance_sheet(
        WALLET,
        synthetic_ledger,
        counterparties,
        {
            "balance_eth": 0.5,
            "balance_wei": str(5 * 10**17),
            "balance_status": "available",
            "balance_snapshot_block": 100,
            "opening_balance_eth": 0.100105,
            "opening_balance_wei": str(100105 * 10**12),
            "opening_balance_status": "available",
            "opening_balance_snapshot_block": 0,
        },
    )

    assert sheet["total_received"] == pytest.approx(1.2)
    assert sheet["to_known_cex"] == pytest.approx(0.25)
    assert sheet["total_outflows"] == pytest.approx(0.8)
    assert sheet["reconciliation_residual_wei"] == "0"
    assert sheet["reconciliation_residual"] == pytest.approx(0.0)
    assert sheet["reconciliation_status"] == "reconciled"


def test_balance_sheet_deduplicates_normal_and_root_trace_movement(
    synthetic_ledger,
):
    internal_duplicate = DataNormalizer.internal_txs(
        [_internal_tx("0xout", "0", WALLET, CEX, 2 * 10**17)],
        WALLET,
    )
    synthetic_ledger["internal"] = pd.concat(
        [synthetic_ledger["internal"], internal_duplicate],
        ignore_index=True,
    )
    counterparties = pd.DataFrame([
        {"address": CEX, "address_category": "cex"},
        {"address": CONTRACT, "address_category": "unknown"},
        {"address": WETH, "address_category": "unknown"},
    ])

    sheet = _bare_investigator().get_balance_sheet(
        WALLET,
        synthetic_ledger,
        counterparties,
        {
            "balance_eth": 0.5,
            "balance_wei": str(5 * 10**17),
            "balance_status": "available",
            "balance_snapshot_block": 100,
            "opening_balance_eth": 0.100105,
            "opening_balance_wei": str(100105 * 10**12),
            "opening_balance_status": "available",
            "opening_balance_snapshot_block": 0,
        },
    )

    assert sheet["total_outflows"] == pytest.approx(0.8)
    assert sheet["reconciliation_residual_wei"] == "0"


def test_missing_opening_balance_never_produces_reconciled_residual(
    synthetic_ledger,
):
    sheet = _bare_investigator().get_balance_sheet(
        WALLET,
        synthetic_ledger,
        pd.DataFrame([{"address": CEX, "address_category": "cex"}]),
        {
            "balance_eth": 0.8,
            "balance_status": "available",
            "balance_snapshot_block": 100,
        },
    )

    assert sheet["opening_balance_status"] == "unavailable"
    assert sheet["reconciliation_residual"] is None
    assert sheet["unaccounted"] is None
    assert sheet["reconciliation_status"] == "partial"


def test_partial_history_cannot_be_reported_as_a_complete_reconciliation(
    synthetic_ledger,
):
    synthetic_ledger["provider_states"]["normal_transactions"] = ProviderState(
        status="available",
        provider="etherscan",
        start_block=0,
        end_block=100,
        completeness="partial",
        warnings=["Record cap reached."],
    )
    counterparties = pd.DataFrame([
        {"address": CEX, "address_category": "cex"},
        {"address": CONTRACT, "address_category": "unknown"},
        {"address": WETH, "address_category": "unknown"},
    ])
    sheet = _bare_investigator().get_balance_sheet(
        WALLET,
        synthetic_ledger,
        counterparties,
        {
            "balance_eth": 0.5,
            "balance_wei": str(5 * 10**17),
            "balance_status": "available",
            "balance_snapshot_block": 100,
            "opening_balance_eth": 0.100105,
            "opening_balance_wei": str(100105 * 10**12),
            "opening_balance_status": "available",
            "opening_balance_snapshot_block": 0,
        },
    )

    assert sheet["status"] == "partial"
    assert sheet["reconciliation_status"] == "partial"
    assert sheet["reconciliation_residual"] is None
    assert sheet["completeness"]["history_status"] == "partial"


def test_empty_complete_history_has_no_known_destination_share(synthetic_ledger):
    synthetic_ledger["normal"] = pd.DataFrame()
    synthetic_ledger["internal"] = pd.DataFrame()
    counterparties = pd.DataFrame()
    sheet = _bare_investigator().get_balance_sheet(
        WALLET,
        synthetic_ledger,
        counterparties,
        {
            "balance_eth": 0.0,
            "balance_wei": "0",
            "balance_status": "available",
            "balance_snapshot_block": 100,
            "opening_balance_eth": 0.0,
            "opening_balance_wei": "0",
            "opening_balance_status": "available",
            "opening_balance_snapshot_block": 0,
        },
    )

    assert sheet["known_destination_share_pct"] is None
    assert sheet["accounted_pct"] is None


def test_summary_amounts_include_exact_wei_and_valuation_basis(synthetic_ledger):
    synthetic_ledger["normal"]["usd_value"] = 1.0
    volume = _bare_investigator().get_volume(
        WALLET, synthetic_ledger, oracle=object()
    )

    assert volume["eth_in_wei"] == str(10**18)
    assert volume["eth_out_wei"] == str(75 * 10**16)
    assert "transaction timestamp" in volume["usd_valuation_basis"]

    counterparties = pd.DataFrame([
        {"address": CEX, "address_category": "cex"},
        {"address": CONTRACT, "address_category": "unknown"},
        {"address": WETH, "address_category": "unknown"},
    ])
    sheet = _bare_investigator().get_balance_sheet(
        WALLET,
        synthetic_ledger,
        counterparties,
        {
            "balance_eth": 0.5,
            "balance_wei": str(5 * 10**17),
            "balance_status": "available",
            "balance_snapshot_block": 100,
            "opening_balance_eth": 0.100105,
            "opening_balance_wei": str(100105 * 10**12),
            "opening_balance_status": "available",
            "opening_balance_snapshot_block": 0,
        },
        oracle=type("Oracle", (), {
            "get_eth_price": staticmethod(lambda timestamp: 2000.0)
        })(),
    )

    assert sheet["total_received_wei"] == str(12 * 10**17)
    assert sheet["fees_paid_wei"] == str(105 * 10**12)
    assert sheet["reconciliation_residual_wei"] == "0"
    assert "latest successful native-ETH movement" in sheet["usd_valuation_basis"]
    assert sheet["usd_valuation_timestamp"]
    assert "validator withdrawals" in sheet["residual_scope_note"]
    assert "block rewards" in sheet["residual_scope_note"]
    assert "self-destruct payouts" in sheet["residual_scope_note"]


def test_counterparties_exclude_failed_rows_and_self_transfers(synthetic_ledger):
    investigator = _bare_investigator()
    investigator.enricher = type("Enricher", (), {
        "enrich_df": staticmethod(lambda frame, column: frame)
    })()

    counterparties = investigator.get_counterparties(WALLET, synthetic_ledger)
    by_address = counterparties.set_index("address")

    assert by_address.loc[FUNDER, "eth_received"] == pytest.approx(1.05)
    assert by_address.loc[CEX, "eth_sent"] == pytest.approx(0.25)
    assert by_address.loc[CONTRACT, "eth_sent"] == pytest.approx(0.3)
    assert by_address.loc[WETH, "eth_sent"] == pytest.approx(0.25)
    assert by_address.loc[WETH, "eth_received"] == pytest.approx(0.15)
    assert WALLET not in by_address.index


def test_zero_value_call_target_is_separate_from_internal_eth_recipient():
    normal = DataNormalizer.normal_txs([
        _normal_tx(
            "0xcall",
            WALLET,
            ROUTER,
            0,
        ) | {"input": "0x12345678"},
    ], WALLET)
    internal = DataNormalizer.internal_txs([
        _internal_tx("0xcall", "0_0", WALLET, CEX, 10**17),
    ], WALLET)
    investigator = _bare_investigator()
    investigator.enricher = type("Enricher", (), {
        "enrich_df": staticmethod(lambda frame, column: frame)
    })()

    counterparties = investigator.get_counterparties(
        WALLET,
        {"normal": normal, "internal": internal, "erc20": pd.DataFrame()},
    ).set_index("address")

    assert counterparties.loc[ROUTER, "eth_sent"] == 0
    assert counterparties.loc[ROUTER, "call_target_count"] == 1
    assert counterparties.loc[CEX, "eth_sent"] == pytest.approx(0.1)
    assert counterparties.loc[CEX, "call_target_count"] == 0


def test_counterparties_deduplicate_matching_root_trace(synthetic_ledger):
    duplicate = DataNormalizer.internal_txs(
        [_internal_tx("0xout", "0", WALLET, CEX, 2 * 10**17)],
        WALLET,
    )
    synthetic_ledger["internal"] = pd.concat(
        [synthetic_ledger["internal"], duplicate],
        ignore_index=True,
    )
    investigator = _bare_investigator()
    investigator.enricher = type("Enricher", (), {
        "enrich_df": staticmethod(lambda frame, column: frame)
    })()

    counterparties = investigator.get_counterparties(
        WALLET, synthetic_ledger
    ).set_index("address")

    assert counterparties.loc[CEX, "eth_sent"] == pytest.approx(0.25)


def test_internal_only_eth_recipient_is_used_for_known_destination_category(
    synthetic_ledger,
):
    synthetic_ledger["normal"] = pd.DataFrame()
    synthetic_ledger["internal"] = DataNormalizer.internal_txs([
        _internal_tx("0xinternal-only", "0_0", WALLET, CEX, 10**17),
    ], WALLET)
    investigator = _bare_investigator()
    investigator.enricher = type("Enricher", (), {
        "enrich_df": staticmethod(
            lambda frame, column: frame.assign(address_category="cex")
        )
    })()

    counterparties = investigator.get_counterparties(
        WALLET, synthetic_ledger
    )
    sheet = investigator.get_balance_sheet(
        WALLET,
        synthetic_ledger,
        counterparties,
        {"balance_eth": 0.0, "balance_status": "available"},
    )

    assert sheet["to_known_cex"] == pytest.approx(0.1)
    assert sheet["total_outflows"] == pytest.approx(0.1)


def test_balance_sheet_separates_labeled_high_risk_from_unknown_and_counts_labels(
    synthetic_ledger,
):
    counterparties = pd.DataFrame([
        {
            "address": CEX,
            "address_label": "Binance Deposit Address",
            "address_category": "cex",
        },
        {
            "address": CONTRACT,
            "address_label": "Etherscan Fake_Phishing4309467",
            "address_category": "high_risk",
        },
        {
            "address": WETH,
            "address_label": WETH,
            "address_category": "unknown",
        },
    ])
    sheet = _bare_investigator().get_balance_sheet(
        WALLET,
        synthetic_ledger,
        counterparties,
        {"balance_eth": 0.0, "balance_status": "available"},
    )

    assert sheet["to_known_cex"] == pytest.approx(0.25)
    assert sheet["to_known_high_risk"] == pytest.approx(0.3)
    assert sheet["to_unknown"] == pytest.approx(0.25)
    assert sheet["recipient_addresses_total"] == 3
    assert sheet["labeled_recipient_addresses"] == 2
    assert sheet["recipient_label_coverage_pct"] == pytest.approx(200 / 3)
    assert sheet["known_destination_share_pct"] == pytest.approx(100 * 0.25 / 1.2)


def test_graph_excludes_failed_normal_transfers(synthetic_ledger):
    graph = GraphBuilder.build(synthetic_ledger["normal"])

    assert graph.edges[WALLET, CEX]["weight"] == pytest.approx(0.2)
    assert graph.edges[WALLET, CEX]["tx_count"] == 1


def test_bridge_detection_excludes_conflicting_execution_status():
    bridge = "0x6666666666666666666666666666666666666666"
    detector = BridgeDetector()
    detector.bridge_map = {
        bridge: {
            "name": "Test Bridge",
            "destination": "arbitrum",
            "match_method": "test",
        }
    }
    detector._bridge_addrs = {bridge}
    rows = [
        _normal_tx("0xbridge-ok", WALLET, bridge, 10**17),
        _normal_tx(
            "0xbridge-conflict",
            WALLET,
            bridge,
            10**17,
            is_error="0",
            receipt_status="0",
        ),
    ]

    events = detector.detect(DataNormalizer.normal_txs(rows, WALLET), WALLET)

    assert events["tx_hash"].tolist() == ["0xbridge-ok"]


def test_weth_wrap_and_unwrap_are_native_eth_movements(synthetic_ledger):
    normal = synthetic_ledger["normal"].set_index("hash")
    internal = synthetic_ledger["internal"].set_index("hash")

    assert normal.loc["0xwrap", "to"] == WETH
    assert normal.loc["0xwrap", "value_eth"] == pytest.approx(0.25)
    assert internal.loc["0xunwrap", "from"] == WETH
    assert internal.loc["0xunwrap", "direction"] == "in"
    assert internal.loc["0xunwrap", "value_eth"] == pytest.approx(0.15)
