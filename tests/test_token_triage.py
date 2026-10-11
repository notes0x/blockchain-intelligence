from decimal import Decimal
from datetime import datetime, timezone
import time

import pandas as pd
import requests
from core.token_triage import (
    BatchTokenPriceOracle,
    TokenBalanceCache,
    build_token_positions,
    query_candidate_balances,
    rank_balance_candidates,
)
from wallet_investigator import DataNormalizer, EtherscanClient


WALLET = "0x1111111111111111111111111111111111111111"
CONTRACT_A = "0xaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
CONTRACT_B = "0xbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
NOTABLE = "0x2222222222222222222222222222222222222222"


def _transfer(
    tx_hash,
    contract,
    sender,
    recipient,
    raw_value,
    *,
    symbol="TOK",
    decimals="18",
    log_index=None,
    block="100",
):
    row = {
        "hash": tx_hash,
        "blockNumber": block,
        "timeStamp": "1700000000",
        "transactionIndex": "2",
        "from": sender,
        "to": recipient,
        "value": str(raw_value),
        "tokenName": "Untrusted Name",
        "tokenSymbol": symbol,
        "tokenDecimal": decimals,
        "contractAddress": contract,
    }
    if log_index is not None:
        row["logIndex"] = str(log_index)
    return row


def test_normalizer_preserves_multiple_events_in_one_transaction_and_raw_fields():
    rows = [
        _transfer("0xtx", CONTRACT_A, NOTABLE, WALLET, 10**18, log_index=1),
        _transfer("0xtx", CONTRACT_B, WALLET, NOTABLE, 2 * 10**6,
                  symbol="TOK", decimals="6", log_index=2),
    ]

    normalized = DataNormalizer.erc20_transfers(rows, WALLET)

    assert len(normalized) == 2
    assert set(normalized["contractAddress"]) == {CONTRACT_A, CONTRACT_B}
    assert set(normalized["value_raw"]) == {"1000000000000000000", "2000000"}
    assert normalized["event_id"].is_unique


def test_normalizer_uses_log_index_for_same_token_events_in_one_transaction():
    rows = [
        _transfer("0xtx", CONTRACT_A, NOTABLE, WALLET, 5, log_index=9),
        _transfer("0xtx", CONTRACT_A, NOTABLE, WALLET, 5, log_index=10),
    ]

    normalized = DataNormalizer.erc20_transfers(rows, WALLET)

    assert len(normalized) == 2
    assert normalized["value_raw"].tolist() == ["5", "5"]
    assert normalized["event_id"].nunique() == 2


def test_position_groups_by_chain_wallet_and_contract_not_symbol():
    transfers = pd.DataFrame([
        {
            "chain": "ethereum", "hop_address": WALLET,
            "contractAddress": CONTRACT_A, "tokenSymbol": "USDC",
            "tokenName": "Fake USD", "tokenDecimal": 6,
            "value_raw": "100000000", "from": NOTABLE, "to": WALLET,
            "direction": "in", "event_id": "a",
            "timeStamp": pd.Timestamp("2026-01-01", tz="UTC"),
        },
        {
            "chain": "ethereum", "hop_address": WALLET,
            "contractAddress": CONTRACT_B, "tokenSymbol": "USDC",
            "tokenName": "Other USD", "tokenDecimal": 6,
            "value_raw": "100000000", "from": NOTABLE, "to": WALLET,
            "direction": "in", "event_id": "b",
        },
        {
            "chain": "ethereum", "hop_address": WALLET,
            "contractAddress": CONTRACT_A, "tokenSymbol": "USDC",
            "tokenName": "Fake USD", "tokenDecimal": 6,
            "value_raw": "25000000", "from": WALLET, "to": NOTABLE,
            "direction": "out", "event_id": "c",
            "timeStamp": pd.Timestamp("2026-01-03", tz="UTC"),
        },
    ])

    positions = build_token_positions(
        transfers,
        prices={("ethereum", CONTRACT_A): {"price_usd": Decimal("1"), "status": "available"}},
        notable_addresses={NOTABLE},
        min_candidate_usd=Decimal("100"),
    )

    assert len(positions) == 2
    first = next(p for p in positions if p["contract_address"] == CONTRACT_A)
    second = next(p for p in positions if p["contract_address"] == CONTRACT_B)
    assert first["incoming_raw"] == "100000000"
    assert first["outgoing_raw"] == "25000000"
    assert first["net_raw"] == "75000000"
    assert first["net_units"] == "75"
    assert first["first_seen"] == "2026-01-01T00:00:00+00:00"
    assert first["last_seen"] == "2026-01-03T00:00:00+00:00"
    assert first["notable_counterparties"] == [NOTABLE]
    assert "notable_counterparty" in first["candidate_reasons"]
    assert second["net_raw"] == "100000000"
    assert second["price_status"] == "unpriced"
    assert second["balance_query_eligible"] is False
    assert second["candidate"] is True


def test_non_candidate_positions_report_explicit_exclusion_reason():
    transfers = pd.DataFrame([{
        "chain": "ethereum", "hop_address": WALLET,
        "contractAddress": CONTRACT_A, "tokenSymbol": "T",
        "tokenName": "Token", "tokenDecimal": 18,
        "value_raw": "1", "from": NOTABLE, "to": WALLET,
        "direction": "in", "event_id": "small-priced",
    }])

    [position] = build_token_positions(
        transfers,
        prices={("ethereum", CONTRACT_A): {"status": "available", "price_usd": "1"}},
        notable_addresses=set(),
        min_candidate_usd=Decimal("100"),
    )

    assert position["candidate"] is False
    assert position["candidate_reasons"] == ["no_candidate_trigger"]


def test_zero_net_but_material_gross_flow_remains_balance_candidate():
    transfers = pd.DataFrame([
        {
            "chain": "ethereum", "hop_address": WALLET,
            "contractAddress": CONTRACT_A, "tokenSymbol": "T",
            "tokenName": "T", "tokenDecimal": 18,
            "value_raw": str(200 * 10**18), "from": NOTABLE, "to": WALLET,
            "direction": "in", "event_id": "in",
        },
        {
            "chain": "ethereum", "hop_address": WALLET,
            "contractAddress": CONTRACT_A, "tokenSymbol": "T",
            "tokenName": "T", "tokenDecimal": 18,
            "value_raw": str(200 * 10**18), "from": WALLET, "to": NOTABLE,
            "direction": "out", "event_id": "out",
        },
    ])

    [position] = build_token_positions(
        transfers,
        prices={("ethereum", CONTRACT_A): {"price_usd": Decimal("1"), "status": "available"}},
        notable_addresses=set(),
        min_candidate_usd=Decimal("100"),
    )

    assert position["net_raw"] == "0"
    assert position["gross_flow_usd"] == "400"
    assert position["candidate"] is True
    assert position["balance_query_eligible"] is True
    assert "material_flow_value" in position["candidate_reasons"]


def test_non_ascii_symbol_is_review_annotation_not_fake_token_claim():
    transfers = pd.DataFrame([
        {
            "chain": "ethereum", "hop_address": WALLET,
            "contractAddress": CONTRACT_A, "tokenSymbol": "ĖTḨ",
            "tokenName": "ETH", "tokenDecimal": 18,
            "value_raw": "10", "from": WALLET, "to": NOTABLE,
            "direction": "out", "event_id": "dust",
        },
    ])

    [position] = build_token_positions(
        transfers,
        prices={},
        notable_addresses={NOTABLE},
        min_candidate_usd=Decimal("100"),
    )

    assert position["metadata_risk"] == "non_ascii_symbol"
    assert position["candidate"] is True
    assert position["balance_query_eligible"] is False
    assert "suspicious_metadata_review" in position["candidate_reasons"]


def test_notable_sender_dust_stays_visible_but_is_not_balance_query_eligible():
    transfers = pd.DataFrame([
        {
            "chain": "ethereum", "hop_address": WALLET,
            "contractAddress": CONTRACT_A, "tokenSymbol": "T",
            "tokenName": "Token", "tokenDecimal": 18,
            "value_raw": "1", "from": NOTABLE, "to": WALLET,
            "direction": "in", "event_id": "notable-dust",
        },
    ])

    [position] = build_token_positions(
        transfers,
        prices={("ethereum", CONTRACT_A): {"price_usd": "1", "status": "available"}},
        notable_addresses={NOTABLE},
        min_candidate_usd=Decimal("100"),
    )

    assert position["candidate"] is True
    assert position["balance_query_eligible"] is False
    assert position["counterparties"] == [NOTABLE]
    assert position["notable_counterparties"] == [NOTABLE]
    assert "notable_counterparty" in position["candidate_reasons"]


def test_candidate_ranker_defers_over_budget_without_dropping_candidates():
    positions = [
        {"chain": "ethereum", "wallet_address": WALLET,
         "contract_address": CONTRACT_A, "candidate": True,
         "balance_query_eligible": True, "gross_flow_usd": "200"},
        {"chain": "ethereum", "wallet_address": WALLET,
         "contract_address": CONTRACT_B, "candidate": True,
         "balance_query_eligible": True, "gross_flow_usd": "500"},
        {"chain": "ethereum", "wallet_address": WALLET,
         "contract_address": "0xcccccccccccccccccccccccccccccccccccccccc",
         "candidate": True, "balance_query_eligible": False,
         "gross_flow_usd": None},
    ]

    ranked = rank_balance_candidates(positions, max_queries=1)

    assert ranked[0]["contract_address"] == CONTRACT_B
    assert ranked[0]["balance_query_status"] == "selected"
    states = {p["contract_address"]: p["balance_query_status"] for p in ranked}
    assert states[CONTRACT_A] == "deferred_budget"
    assert states["0xcccccccccccccccccccccccccccccccccccccccc"] == "not_eligible"


def test_token_balance_result_distinguishes_zero_from_failed(monkeypatch):
    client = EtherscanClient.__new__(EtherscanClient)
    client.chain_id = 1
    client.chain_name = "ethereum"
    client.api_key = "test"
    client.rate_limit = 0.0
    client._last_req = 0.0
    responses = iter([
        {"status": "1", "message": "OK", "result": "0"},
        {"status": "0", "message": "NOTOK", "result": "invalid token"},
    ])
    monkeypatch.setattr(client, "_wait", lambda **kwargs: None)
    monkeypatch.setattr(client, "_get", lambda params: next(responses))

    zero = client.get_token_balance_with_state(WALLET, CONTRACT_A)
    failed = client.get_token_balance_with_state(WALLET, CONTRACT_B)

    assert zero["status"] == "available"
    assert zero["balance_raw"] == "0"
    assert failed["status"] == "failed"
    assert failed["balance_raw"] is None
    assert failed["error"]


def test_token_page_pagination_preserves_repeated_events_and_deduplicates_overlap(
    monkeypatch,
):
    client = EtherscanClient.__new__(EtherscanClient)
    client.rate_limit = 0.0
    client._last_req = 0.0
    client.TRACE_MIN_REQUEST_INTERVAL = 0.0
    first = _transfer("0xtx", CONTRACT_A, NOTABLE, WALLET, 5)
    second = dict(first)
    extra = _transfer("0xtx", CONTRACT_A, NOTABLE, WALLET, 7)
    pages = iter([
        {"status": "1", "message": "OK", "result": [first, second]},
        {"status": "1", "message": "OK", "result": [first, second, extra]},
        {"status": "0", "message": "No transactions found",
         "result": "No transactions found"},
    ])
    monkeypatch.setattr(client, "_get", lambda params: next(pages))
    monkeypatch.setattr("wallet_investigator.time.sleep", lambda _: None)

    records = client._paginate_by_page(
        {"module": "account", "action": "tokentx", "startblock": 0},
        page_size=2,
        end_block=200,
    )

    assert [record["value"] for record in records] == ["5", "5", "7"]
    normalized = DataNormalizer.erc20_transfers(records, WALLET)
    assert len(normalized) == 3
    assert normalized["event_id"].is_unique


def test_batch_prices_are_keyed_by_contract_and_cache_unpriced_state(monkeypatch, tmp_path):
    oracle = BatchTokenPriceOracle(tmp_path / "prices.json")
    requested = []

    class Response:
        def raise_for_status(self):
            pass

        def json(self):
            return {
                "coins": {
                    f"ethereum:{CONTRACT_A}": {"price": 1.25, "timestamp": 1700000000}
                }
            }

    def fake_get(url, timeout):
        requested.append(url)
        return Response()

    monkeypatch.setattr("core.token_triage.requests.get", fake_get)

    first = oracle.get_prices("ethereum", [CONTRACT_A, CONTRACT_B])
    second = oracle.get_prices("ethereum", [CONTRACT_A, CONTRACT_B])

    assert len(requested) == 1
    assert CONTRACT_A in requested[0]
    assert first[("ethereum", CONTRACT_A)]["price_usd"] == "1.25"
    assert first[("ethereum", CONTRACT_B)]["status"] == "unpriced"
    assert second[("ethereum", CONTRACT_B)]["status"] == "unpriced"


def test_expired_price_cache_is_reported_as_stale_and_not_used_for_valuation(
    monkeypatch, tmp_path
):
    now = datetime.now(timezone.utc)
    oracle = BatchTokenPriceOracle(tmp_path / "prices.json")
    oracle.cache[oracle._cache_key("ethereum", CONTRACT_A)] = {
        "status": "available",
        "price_usd": "3.5",
        "source": "DefiLlama prices/current",
        "retrieved_at": (now - oracle.CACHE_TTL * 2).isoformat(),
    }
    monkeypatch.setattr(
        "core.token_triage.requests.get",
        lambda *args, **kwargs: (_raise_price_request_error()),
    )

    [price_state] = oracle.get_prices("ethereum", [CONTRACT_A], now=now).values()
    transfers = pd.DataFrame([{
        "chain": "ethereum", "hop_address": WALLET,
        "contractAddress": CONTRACT_A, "tokenSymbol": "T",
        "tokenDecimal": 18, "value_raw": str(10**18),
        "from": NOTABLE, "to": WALLET, "direction": "in", "event_id": "stale",
    }])
    [position] = build_token_positions(
        transfers,
        prices={("ethereum", CONTRACT_A): price_state},
        notable_addresses=set(),
    )

    assert price_state["status"] == "stale"
    assert position["price_status"] == "stale"
    assert position["net_position_usd_estimate"] is None
    assert "price_unavailable_review" in position["candidate_reasons"]


def _raise_price_request_error():
    raise requests.RequestException("offline")


def test_balance_reads_are_candidate_only_rate_limited_by_budget_and_cached(tmp_path):
    positions = [
        {
            "chain": "ethereum", "wallet_address": WALLET,
            "contract_address": CONTRACT_A, "token_decimals": 6,
            "net_raw": "1000000", "candidate": True,
            "balance_query_eligible": True, "gross_flow_usd": "200",
            "net_position_usd_estimate": "1",
        },
        {
            "chain": "ethereum", "wallet_address": WALLET,
            "contract_address": CONTRACT_B, "token_decimals": 18,
            "net_raw": "0", "candidate": True,
            "balance_query_eligible": True, "gross_flow_usd": "100",
            "net_position_usd_estimate": "0",
        },
        {
            "chain": "ethereum", "wallet_address": WALLET,
            "contract_address": "0xcccccccccccccccccccccccccccccccccccccccc",
            "token_decimals": 18, "net_raw": "10", "candidate": True,
            "balance_query_eligible": False, "gross_flow_usd": None,
            "net_position_usd_estimate": None,
        },
    ]

    class FakeClient:
        calls = []

        def get_token_balance_with_state(self, address, contract, tag):
            self.calls.append((address, contract, tag))
            return {
                "status": "available",
                "balance_raw": "2000000" if contract == CONTRACT_A else "0",
                "source": "etherscan:account/tokenbalance",
                "retrieved_at": datetime.now(timezone.utc).isoformat(),
                "tag": tag,
            }

    client = FakeClient()
    cache = TokenBalanceCache(tmp_path / "balances.json")
    result, counts = query_candidate_balances(
        positions, client=client, cache=cache, max_queries=1
    )

    by_contract = {row["contract_address"]: row for row in result}
    assert len(client.calls) == 1
    assert client.calls[0][1] == CONTRACT_A
    assert by_contract[CONTRACT_A]["balance_units"] == "2"
    assert by_contract[CONTRACT_A]["balance_vs_net_delta_raw"] == "1000000"
    assert by_contract[CONTRACT_B]["balance_query_status"] == "deferred_budget"
    assert by_contract["0xcccccccccccccccccccccccccccccccccccccccc"][
        "balance_query_status"
    ] == "not_eligible"
    assert counts == {
        "queried": 1, "cached": 0, "skipped": 1, "deferred": 1,
        "deferred_daily_budget": 0, "unsupported_chain": 0, "failed": 0,
        "selected": 1, "candidate_count": 3, "balance_eligible_count": 2,
        "daily_query_limit": TokenBalanceCache.DAILY_QUERY_LIMIT,
    }

    repeated, repeated_counts = query_candidate_balances(
        positions[:1], client=client, cache=cache, max_queries=1
    )
    assert repeated[0]["balance_query_status"] == "cached"
    assert len(client.calls) == 1
    assert repeated_counts["cached"] == 1


def test_balance_daily_budget_and_chain_allowlist_fail_closed(tmp_path):
    unsupported_position = {
        "chain": "base", "wallet_address": WALLET,
        "contract_address": CONTRACT_A, "token_decimals": 18,
        "net_raw": "10", "candidate": True, "balance_query_eligible": True,
        "gross_flow_usd": "500", "net_position_usd_estimate": "1",
    }
    supported_position = {
        **unsupported_position, "chain": "ethereum", "contract_address": CONTRACT_B,
        "gross_flow_usd": "200",
    }

    class NoCallClient:
        def get_token_balance_with_state(self, *args, **kwargs):
            raise AssertionError("unsupported chain must not make an Etherscan call")

    cache = TokenBalanceCache(tmp_path / "balances.json")
    unsupported, unsupported_counts = query_candidate_balances(
        [unsupported_position],
        client=NoCallClient(),
        cache=cache,
        max_queries=1,
        supported_chains={"ethereum", "arbitrum", "polygon"},
    )
    assert unsupported[0]["balance_query_status"] == "unsupported_chain"
    assert unsupported_counts["unsupported_chain"] == 1

    class SuccessClient:
        def __init__(self):
            self.calls = []

        def get_token_balance_with_state(self, address, contract, tag="latest"):
            self.calls.append((address, contract, tag))
            return {
                "status": "available", "balance_raw": "0", "tag": tag,
                "source": "test", "retrieved_at": datetime.now(timezone.utc).isoformat(),
            }

    success_client = SuccessClient()
    both, _ = query_candidate_balances(
        [unsupported_position, supported_position],
        client=success_client,
        cache=cache,
        max_queries=1,
        supported_chains={"ethereum", "arbitrum", "polygon"},
    )
    statuses = {row["chain"]: row["balance_query_status"] for row in both}
    assert statuses == {"ethereum": "queried", "base": "unsupported_chain"}
    assert success_client.calls == [(WALLET, CONTRACT_B, "latest")]

    deferred, deferred_counts = query_candidate_balances(
        [supported_position],
        client=NoCallClient(),
        cache=TokenBalanceCache(tmp_path / "daily-budget.json"),
        max_queries=1,
        max_daily_queries=0,
        supported_chains={"ethereum", "arbitrum", "polygon"},
    )
    assert deferred[0]["balance_query_status"] == "deferred_daily_budget"
    assert deferred_counts["deferred_daily_budget"] == 1


def test_token_balance_calls_share_the_three_per_second_etherscan_limiter(monkeypatch):
    import wallet_investigator

    sleeps = []

    class Response:
        def raise_for_status(self):
            pass

        @staticmethod
        def json():
            return {"status": "1", "result": "0"}

    client = EtherscanClient(api_key="test-key", rate_limit=0.1)
    client._last_req = time.time() - 0.1
    monkeypatch.setattr(wallet_investigator.time, "sleep", sleeps.append)
    monkeypatch.setattr(
        wallet_investigator.requests, "get", lambda *args, **kwargs: Response()
    )

    state = client.get_token_balance_with_state(WALLET, CONTRACT_A)

    assert state["status"] == "available"
    assert state["balance_raw"] == "0"
    assert sleeps and sum(sleeps) >= (1 / 3) - 0.02


def test_normalizer_preserves_invalid_decimals_but_marks_them_unusable():
    normalized = DataNormalizer.erc20_transfers(
        [_transfer("0x", CONTRACT_A, NOTABLE, WALLET, 1,
                   decimals="bad", log_index=1)],
        WALLET,
    )

    assert len(normalized) == 1
    assert normalized.iloc[0]["value_raw"] == "1"
    assert normalized.iloc[0]["tokenDecimal"] is None
    assert normalized.iloc[0]["tokenDecimal_status"] == "invalid"
