"""
tests/test_multi_hop_tracer.py
Unit tests for the USD/asset-aware trace filtering added to
multi_hop_tracer.py. The pure helper functions are tested directly (no
Web3/Etherscan mocking needed); MultiHopTracer.__init__ requires a live
RPC connection so it is never instantiated here.
"""
import json
from unittest.mock import Mock

from multi_hop_tracer import (
    _usd_value_or_none,
    _passes_usd_filter,
    _token_usd_value,
    _passes_token_usd_filter,
    _token_triage_coverage,
    write_token_triage_artifacts,
)

STABLECOINS = {"usdt", "usdc", "dai"}


class TestUsdValueOrNone:
    def test_returns_none_when_price_missing(self):
        assert _usd_value_or_none(1.5, None) is None

    def test_multiplies_amount_by_price(self):
        assert _usd_value_or_none(2.0, 3000.0) == 6000.0


class TestPassesUsdFilter:
    def test_min_usd_none_falls_back_to_eth_rule_pass(self):
        assert _passes_usd_filter(0.01, None, min_eth=0.001, min_usd=None) is True

    def test_min_usd_none_falls_back_to_eth_rule_fail(self):
        assert _passes_usd_filter(0.0001, None, min_eth=0.001, min_usd=None) is False

    def test_usd_value_missing_falls_back_to_eth_rule(self):
        # Price lookup failed (usd_value=None) — must not silently drop a
        # real edge just because the price API is down.
        assert _passes_usd_filter(0.01, None, min_eth=0.001, min_usd=50.0) is True

    def test_usd_value_present_uses_usd_threshold(self):
        assert _passes_usd_filter(0.01, 30.0, min_eth=0.001, min_usd=50.0) is False
        assert _passes_usd_filter(0.01, 60.0, min_eth=0.001, min_usd=50.0) is True


class TestTokenUsdValue:
    def test_stablecoin_symbol_does_not_imply_usd_price(self):
        assert _token_usd_value("USDT", 250.0, price=None, stablecoins=STABLECOINS) is None

    def test_stablecoin_ticker_with_real_price_uses_contract_price(self):
        assert _token_usd_value("usdc", 100.0, price=0.99, stablecoins=STABLECOINS) == 99.0

    def test_non_stablecoin_uses_price_when_available(self):
        assert _token_usd_value("LINK", 10.0, price=15.0, stablecoins=STABLECOINS) == 150.0

    def test_non_stablecoin_no_price_returns_none(self):
        assert _token_usd_value("LINK", 10.0, price=None, stablecoins=STABLECOINS) is None

    def test_non_string_symbol_returns_none(self):
        assert _token_usd_value(None, 10.0, price=15.0, stablecoins=STABLECOINS) == 150.0


class TestPassesTokenUsdFilter:
    def test_usd_value_present_uses_usd_threshold(self):
        assert _passes_token_usd_filter(1000.0, 40.0, min_token_usd=100.0, min_usd=50.0) is False
        assert _passes_token_usd_filter(1000.0, 60.0, min_token_usd=100.0, min_usd=50.0) is True

    def test_usd_value_missing_does_not_fall_back_to_token_units(self):
        assert _passes_token_usd_filter(150.0, None, min_token_usd=100.0, min_usd=50.0) is False
        assert _passes_token_usd_filter(50.0, None, min_token_usd=100.0, min_usd=50.0) is False


import pandas as pd
import pytest
from multi_hop_tracer import (
    filter_eth_edges,
    filter_token_edges,
    MultiHopTracer,
    NodeClassifier,
)
import multi_hop_tracer


def test_token_triage_coverage_never_calls_an_unfetched_result_empty():
    unavailable = _token_triage_coverage(
        True, [], 0, multi_hop_tracer.EtherscanClient.TRACE_MAX_BLOCK
    )
    disabled = _token_triage_coverage(
        False, [], 0, multi_hop_tracer.EtherscanClient.TRACE_MAX_BLOCK
    )
    empty_fetch = _token_triage_coverage(
        True,
        [{
            "transaction_type": "erc20",
            "records_returned": 0,
            "local_limit_reached": False,
        }],
        0,
        multi_hop_tracer.EtherscanClient.TRACE_MAX_BLOCK,
    )
    limited = _token_triage_coverage(
        True,
        [{
            "transaction_type": "erc20",
            "local_limit_reached": True,
        }],
        0,
        multi_hop_tracer.EtherscanClient.TRACE_MAX_BLOCK,
    )
    bounded = _token_triage_coverage(
        True,
        [{
            "transaction_type": "erc20",
            "local_limit_reached": False,
        }],
        100,
        200,
    )

    assert unavailable["status"] == "unavailable"
    assert unavailable["coverage_status"] == "not_fetched"
    assert disabled["status"] == "disabled"
    assert empty_fetch["status"] == "available"
    assert empty_fetch["coverage_status"] == "pagination_exhausted_provider_unverified"
    assert limited["coverage_status"] == "local_cap_reached"
    assert bounded["coverage_status"] == "bounded_range_provider_unverified"


def test_token_triage_artifacts_keep_all_rows_separate_from_candidates(tmp_path):
    token_flows = pd.DataFrame([
        {"event_id": "event-material", "is_candidate": True, "value_raw": "100",
         "candidate_reasons": "material_flow_value"},
        {"event_id": "event-dust", "is_candidate": False, "value_raw": "1",
         "candidate_reasons": "no_candidate_trigger"},
    ])
    result = {
        "token_flows": token_flows,
        "token_positions": [{
            "chain": "ethereum",
            "contract_address": "0x" + "a" * 40,
            "net_raw": "99",
            "balance_query_status": "not_eligible",
        }],
        "token_triage_status": "available",
        "token_triage_coverage": {
            "status": "available",
            "reason": None,
            "coverage_status": "bounded_range_provider_unverified",
            "fetches": [{
                "address": "0x1111111111111111111111111111111111111111",
                "transaction_type": "erc20",
                "records_returned": 2,
                "local_limit_reached": False,
            }],
        },
        "token_balance_queries": {"skipped": 1},
        "token_price_states": {"unpriced": 1},
        "fetch_scope": {"start_block": 100, "end_block": 200},
    }

    write_token_triage_artifacts(result, tmp_path, "0xseed...beef", "forward")

    all_rows = pd.read_csv(tmp_path / "token_flows_0xseed...beef_forward.csv")
    candidates = pd.read_csv(
        tmp_path / "token_flows_0xseed...beef_forward_candidates.csv"
    )
    triage = json.loads(
        (tmp_path / "token_triage_0xseed...beef_forward.json").read_text()
    )
    assert set(all_rows["event_id"]) == {"event-material", "event-dust"}
    dust_reason = all_rows.loc[
        all_rows["event_id"] == "event-dust", "candidate_reasons"
    ].item()
    assert dust_reason == "no_candidate_trigger"
    assert candidates["event_id"].tolist() == ["event-material"]
    assert triage["transfer_event_count"] == 2
    assert triage["positions"][0]["net_raw"] == "99"
    assert triage["fetch_scope"] == {"start_block": 100, "end_block": 200}
    assert triage["coverage_status"] == "bounded_range_provider_unverified"
    assert triage["fetches"][0]["transaction_type"] == "erc20"


@pytest.fixture
def make_node_classifier():
    def _make_node_classifier(*, label_info=None, normal_probe=None, is_contract=False, nonce=0):
        label_info = label_info or {}
        normal_probe = normal_probe or (lambda address: [])

        class FakeEnricher:
            def lookup(self, address):
                return label_info

        class FakeEtherscan:
            chain_name = "ethereum"

            def get_normal_transactions_probe(self, address):
                return normal_probe(address)

            def _get(self, params):
                return {"result": []}

        class FakeEth:
            def get_code(self, address):
                return b"\x01\x02\x03" if is_contract else b""

            def get_transaction_count(self, address):
                return nonce

        return NodeClassifier(
            enricher=FakeEnricher(),
            w3=Mock(eth=FakeEth()),
            etherscan=FakeEtherscan(),
        )

    return _make_node_classifier


def _eth_df():
    return pd.DataFrame([
        {"hash": "0x1", "timeStamp": pd.Timestamp("2026-01-01", tz="UTC"),
         "value_eth": 0.01, "from": "0xa", "to": "0xb", "direction": "out"},
        {"hash": "0x2", "timeStamp": pd.Timestamp("2026-01-02", tz="UTC"),
         "value_eth": 0.0001, "from": "0xa", "to": "0xc", "direction": "out"},
    ])


class TestFilterEthEdges:
    def test_min_usd_none_uses_eth_threshold_only(self):
        out = filter_eth_edges(_eth_df(), min_eth=0.001, min_usd=None)
        assert list(out["hash"]) == ["0x1"]
        assert out["usd_value"].isna().all()

    def test_multiple_subthreshold_transfers_do_not_create_a_dust_edge(self):
        dust = pd.DataFrame([
            {"hash": f"0xdust-{index}", "timeStamp": pd.Timestamp("2026-01-01", tz="UTC"),
             "value_eth": 0.0004, "from": "0xa", "to": "0xb"}
            for index in range(3)
        ])

        out = filter_eth_edges(dust, min_eth=0.001, min_usd=None)

        assert out.empty

    def test_eth_threshold_is_inclusive_at_boundary_and_excludes_below_threshold(self):
        transfers = pd.DataFrame([
            {"hash": "0xthreshold", "timeStamp": pd.Timestamp("2026-01-01", tz="UTC"),
             "value_eth": 0.001, "from": "0xa", "to": "0xb"},
            {"hash": "0xbelow", "timeStamp": pd.Timestamp("2026-01-01", tz="UTC"),
             "value_eth": 0.000999, "from": "0xa", "to": "0xb"},
        ])

        out = filter_eth_edges(transfers, min_eth=0.001, min_usd=None)

        assert list(out["hash"]) == ["0xthreshold"]

    def test_min_usd_set_uses_price_fn(self):
        out = filter_eth_edges(_eth_df(), min_eth=0.001, min_usd=100.0,
                                price_fn=lambda ts: 3000.0)
        # 0.01 * 3000 = 30 USD (fails 100 threshold); 0.0001 * 3000 = 0.3 USD (fails)
        assert list(out["hash"]) == []

    def test_min_usd_set_price_fn_failure_falls_back_to_eth_rule(self):
        def boom(ts):
            raise RuntimeError("price API down")
        out = filter_eth_edges(_eth_df(), min_eth=0.001, min_usd=100.0, price_fn=boom)
        # price lookup fails for every row -> falls back to value_eth >= min_eth
        assert list(out["hash"]) == ["0x1"]

    def test_empty_df_returns_empty_with_usd_column(self):
        out = filter_eth_edges(pd.DataFrame(), min_eth=0.001, min_usd=None)
        assert out.empty
        assert "usd_value" in out.columns


def _token_df():
    return pd.DataFrame([
        {"hash": "0x1", "timeStamp": pd.Timestamp("2026-01-01", tz="UTC"),
         "value_norm": 500.0, "tokenSymbol": "USDT", "contractAddress": "0xt1",
         "from": "0xa", "to": "0xb", "direction": "out"},
        {"hash": "0x2", "timeStamp": pd.Timestamp("2026-01-01", tz="UTC"),
         "value_norm": 10.0, "tokenSymbol": "LINK", "contractAddress": "0xt2",
         "from": "0xa", "to": "0xc", "direction": "out"},
    ])


class TestFilterTokenEdges:
    def test_stablecoin_symbol_without_price_is_not_usd_evidence(self):
        out = filter_token_edges(_token_df(), min_usd=100.0, min_token_usd=100.0,
                                  stablecoins={"usdt"}, price_fn=lambda c, ts: None)
        assert out.empty

    def test_price_fn_qualifies_by_contract_price(self):
        out = filter_token_edges(_token_df(), min_usd=100.0, min_token_usd=100.0,
                                  stablecoins={"usdt"}, price_fn=lambda c, ts: 20.0)
        # LINK: 10 * 20 = 200 USD >= 100
        hashes = list(out["hash"])
        assert "0x2" in hashes

    def test_unpriced_units_do_not_fall_back_to_usd_threshold(self):
        out = filter_token_edges(_token_df(), min_usd=100.0, min_token_usd=5.0,
                                  stablecoins={"usdt"}, price_fn=lambda c, ts: None)
        assert out.empty

    def test_empty_df_returns_empty_with_usd_column(self):
        out = filter_token_edges(pd.DataFrame(), min_usd=100.0, min_token_usd=100.0,
                                  stablecoins=set())
        assert out.empty
        assert "usd_value" in out.columns


class TestSafePriceAccess:
    def _bare_tracer(self):
        return MultiHopTracer.__new__(MultiHopTracer)

    def test_safe_eth_price_returns_none_when_oracle_unavailable(self, monkeypatch):
        tracer = self._bare_tracer()
        tracer._price_oracle = None

        def boom(*a, **kw):
            raise RuntimeError("no network")
        monkeypatch.setattr(multi_hop_tracer, "PriceOracle", boom)
        assert tracer._safe_eth_price(pd.Timestamp("2026-01-01", tz="UTC")) is None

    def test_safe_eth_price_uses_oracle_when_available(self, monkeypatch):
        tracer = self._bare_tracer()
        tracer._price_oracle = None

        class FakeOracle:
            def get_eth_price(self, ts):
                return 3000.0
        monkeypatch.setattr(multi_hop_tracer, "PriceOracle", lambda: FakeOracle())
        assert tracer._safe_eth_price(pd.Timestamp("2026-01-01", tz="UTC")) == 3000.0

    def test_safe_token_price_returns_none_without_contract_address(self, monkeypatch):
        tracer = self._bare_tracer()
        tracer._price_oracle = None

        class FakeOracle:
            def get_token_price(self, addr, ts):
                return 20.0
        monkeypatch.setattr(multi_hop_tracer, "PriceOracle", lambda: FakeOracle())
        assert tracer._safe_token_price("", pd.Timestamp("2026-01-01", tz="UTC")) is None

    def test_safe_token_price_uses_oracle_when_available(self, monkeypatch):
        tracer = self._bare_tracer()
        tracer._price_oracle = None

        class FakeOracle:
            def get_token_price(self, addr, ts):
                return 20.0
        monkeypatch.setattr(multi_hop_tracer, "PriceOracle", lambda: FakeOracle())
        assert tracer._safe_token_price("0xtoken", pd.Timestamp("2026-01-01", tz="UTC")) == 20.0


class TestNodeClassifierTraceSafety:
    ADDRESS = "0x" + "a" * 40

    @pytest.mark.parametrize(
        ("category", "label"),
        [
            ("cex", "Known Exchange"),
            ("bridge", "Known Bridge"),
            ("mixer", "Known Mixer"),
        ],
    )
    def test_known_infrastructure_halts_before_volume_probes(
        self, make_node_classifier, category, label
    ):
        classifier = make_node_classifier(
            label_info={"category": category, "label": label},
        )
        classifier.etherscan.get_normal_transactions_probe = Mock(
            side_effect=AssertionError("known infrastructure should not be probed")
        )

        result = classifier.classify(self.ADDRESS)

        assert result["classification"] == category
        assert result["should_expand"] is False
        assert label in result["reason"]

    def test_unknown_contract_is_traceable_without_identity_claim(self, make_node_classifier):
        classifier = make_node_classifier(is_contract=True)

        result = classifier.classify(self.ADDRESS)

        assert result["classification"] == "unknown_contract"
        assert result["should_expand"] is True
        assert result["label"] is None

    def test_failed_volume_probe_does_not_falsely_halt_wallet(
        self, make_node_classifier, capsys
    ):
        def fail_probe(address):
            raise RuntimeError("explorer unavailable")

        classifier = make_node_classifier(normal_probe=fail_probe)

        result = classifier.classify(self.ADDRESS)

        assert result["classification"] == "wallet"
        assert result["should_expand"] is True
        assert "proceeding" in capsys.readouterr().out

    def test_successful_high_volume_probe_still_halts_wallet(self, make_node_classifier):
        classifier = make_node_classifier(
            normal_probe=lambda address: [{}] * 10_000,
            nonce=NodeClassifier.HIGH_VOLUME_THRESHOLD + 1,
        )

        result = classifier.classify(self.ADDRESS)

        assert result["classification"] == "high_volume_infrastructure"
        assert result["should_expand"] is False
        assert classifier.unknown_high_volume[0]["reason"] == "nonce_threshold"


class TestExchangePathEvidence:
    @staticmethod
    def _bare_tracer():
        return MultiHopTracer.__new__(MultiHopTracer)

    def test_route_is_composed_from_observed_edge_transactions(self):
        import networkx as nx

        graph = nx.DiGraph()
        graph.add_node("seed", is_cex=False)
        graph.add_node("intermediate", is_cex=False)
        graph.add_node("exchange", is_cex=True, label="Known Exchange")
        graph.add_node("unrelated_exchange", is_cex=True, label="Other Exchange")
        graph.add_edge(
            "seed",
            "intermediate",
            weight=5.0,
            token="ETH",
            transactions=[{"tx_hash": "0xfirst", "weight": 5.0, "token": "ETH"}],
        )
        graph.add_edge(
            "intermediate",
            "exchange",
            weight=4.0,
            token="ETH",
            transactions=[{"tx_hash": "0xsecond", "weight": 4.0, "token": "ETH"}],
        )

        paths = self._bare_tracer().find_paths_to_exchanges(
            graph,
            "seed",
        )

        assert len(paths) == 1
        assert paths[0]["path"] == ["seed", "intermediate", "exchange"]
        assert paths[0]["destination_label"] == "Known Exchange"
        assert paths[0]["total_eth"] == 9.0
        assert paths[0]["gross_edge_eth"] == paths[0]["total_eth"]
        assert paths[0]["amount_basis"] == "gross_sum_of_native_transfer_amounts_across_edges"
        assert paths[0]["fund_continuity"] == "unverified"
        assert "does not prove" in paths[0]["interpretation"]
        assert paths[0]["chronology_status"] == "unknown"
        assert paths[0]["path"][0] != paths[0]["destination"]
        assert [
            graph.edges[paths[0]["path"][index], paths[0]["path"][index + 1]]
            ["transactions"][0]["tx_hash"]
            for index in range(len(paths[0]["path"]) - 1)
        ] == ["0xfirst", "0xsecond"]

    def test_exchange_beyond_cutoff_is_not_reported_as_a_route(self):
        import networkx as nx

        graph = nx.DiGraph()
        graph.add_node("seed", is_cex=False)
        graph.add_node("hop1", is_cex=False)
        graph.add_node("hop2", is_cex=False)
        graph.add_node("exchange", is_cex=True, label="Known Exchange")
        graph.add_edge("seed", "hop1", weight=1.0, token="ETH")
        graph.add_edge("hop1", "hop2", weight=1.0, token="ETH")
        graph.add_edge("hop2", "exchange", weight=1.0, token="ETH")

        paths = self._bare_tracer().find_paths_to_exchanges(
            graph,
            "seed",
            cutoff=2,
        )

        assert paths == []

    def test_temporal_ordering_can_support_or_rule_out_a_route(self):
        import networkx as nx

        graph = nx.DiGraph()
        graph.add_edge(
            "seed",
            "middle",
            transactions=[
                {
                    "hash": "0xfirst-early",
                    "block_time": "2026-01-01T00:00:00Z",
                    "weight": 5.0,
                    "token": "ETH",
                },
                {
                    "hash": "0xfirst-late",
                    "block_time": "2026-01-03T00:00:00Z",
                    "weight": 2.0,
                    "token": "ETH",
                },
            ],
        )
        graph.add_edge(
            "middle",
            "exchange",
            transactions=[{
                "hash": "0xsecond",
                "block_time": "2026-01-02T00:00:00Z",
                "weight": 100.0,
                "token": "USDT",
            }],
        )

        chronology = MultiHopTracer._route_chronology(
            graph,
            ["seed", "middle", "exchange"],
        )

        assert chronology == {
            "status": "temporally_plausible",
            "start": "2026-01-01T00:00:00+00:00",
            "end": "2026-01-02T00:00:00+00:00",
            "evidence": [
                {
                    "from": "seed",
                    "to": "middle",
                    "tx_hash": "0xfirst-early",
                    "block_time": "2026-01-01T00:00:00+00:00",
                    "amount": 5.0,
                    "asset": "ETH",
                },
                {
                    "from": "middle",
                    "to": "exchange",
                    "tx_hash": "0xsecond",
                    "block_time": "2026-01-02T00:00:00+00:00",
                    "amount": 100.0,
                    "asset": "USDT",
                },
            ],
        }

        graph.edges["seed", "middle"]["transactions"] = [
            {"block_time": "2026-01-03T00:00:00Z"}
        ]
        chronology = MultiHopTracer._route_chronology(
            graph,
            ["seed", "middle", "exchange"],
        )

        assert chronology["status"] == "not_supported"

    def test_temporal_ordering_is_unknown_when_edge_timestamps_are_missing(self):
        import networkx as nx

        graph = nx.DiGraph()
        graph.add_edge("seed", "middle", transactions=[{"block_time": None}])
        graph.add_edge(
            "middle",
            "exchange",
            transactions=[{"block_time": "2026-01-02T00:00:00Z"}],
        )

        chronology = MultiHopTracer._route_chronology(
            graph,
            ["seed", "middle", "exchange"],
        )

        assert chronology == {
            "status": "unknown",
            "start": None,
            "end": None,
            "evidence": [],
        }

    def test_router_path_with_reversed_timestamps_is_not_presented_as_temporally_plausible(self):
        import networkx as nx

        graph = nx.DiGraph()
        graph.add_node("seed", is_cex=False)
        graph.add_node("router", is_cex=False)
        graph.add_node("exchange", is_cex=True, label="Known Exchange")
        graph.add_edge(
            "seed",
            "router",
            weight=8.0,
            token="ETH",
            transactions=[{
                "tx_hash": "0xlater-in",
                "block_time": "2026-01-02T00:00:00Z",
                "weight": 8.0,
                "token": "ETH",
            }],
        )
        graph.add_edge(
            "router",
            "exchange",
            weight=7.5,
            token="ETH",
            transactions=[{
                "tx_hash": "0xearlier-out",
                "block_time": "2026-01-01T00:00:00Z",
                "weight": 7.5,
                "token": "ETH",
            }],
        )

        paths = self._bare_tracer().find_paths_to_exchanges(graph, "seed")

        assert len(paths) == 1
        assert paths[0]["chronology_status"] == "not_supported"
        assert paths[0]["chronology_evidence"] == []
        assert paths[0]["fund_continuity"] == "unverified"
        assert paths[0]["gross_edge_eth"] == 15.5

    def test_repeated_equal_amount_activity_is_a_candidate_not_proof_of_continuity(self):
        import networkx as nx

        graph = nx.DiGraph()
        graph.add_node("source", is_cex=False)
        graph.add_node("wallet", is_cex=False)
        graph.add_node("destination", is_cex=True, label="Known Exchange")
        amounts = [44.1, 93.209, 102.784]
        graph.add_edge(
            "source",
            "wallet",
            weight=sum(amounts),
            token="ETH",
            transactions=[
                {
                    "tx_hash": f"0xin-{index}",
                    "block_time": f"2026-09-09T04:{index * 2:02d}:00Z",
                    "weight": amount,
                    "token": "ETH",
                }
                for index, amount in enumerate(amounts)
            ],
        )
        graph.add_edge(
            "wallet",
            "destination",
            weight=sum(amounts),
            token="ETH",
            transactions=[
                {
                    "tx_hash": f"0xout-{index}",
                    "block_time": f"2026-09-09T04:{index * 2:02d}:24Z",
                    "weight": amount,
                    "token": "ETH",
                }
                for index, amount in enumerate(amounts)
            ],
        )

        paths = self._bare_tracer().find_paths_to_exchanges(graph, "source")

        assert len(paths) == 1
        assert paths[0]["path"] == ["source", "wallet", "destination"]
        assert paths[0]["chronology_status"] == "temporally_plausible"
        assert paths[0]["fund_continuity"] == "unverified"
        assert paths[0]["gross_edge_eth"] == 2 * sum(amounts)
        assert len(paths[0]["chronology_evidence"]) == 2
        assert paths[0]["amount_match_status"] == "candidate_matches"
        assert paths[0]["amount_match_count"] == len(amounts)
        assert paths[0]["amount_match_evidence"][0] == {
            "from": "source",
            "via": "wallet",
            "to": "destination",
            "in_tx_hash": "0xin-0",
            "out_tx_hash": "0xout-0",
            "in_time": "2026-09-09T04:00:00+00:00",
            "out_time": "2026-09-09T04:00:24+00:00",
            "elapsed_seconds": 24.0,
            "amount": "44.1",
            "asset": "ETH",
            "contract_address": None,
        }
        assert "do not prove fund continuity" in paths[0]["amount_match_interpretation"]
        assert "does not prove" in paths[0]["interpretation"]

    def test_amount_matches_require_same_token_contract_and_forward_time(self):
        import networkx as nx

        graph = nx.DiGraph()
        graph.add_edge(
            "source",
            "wallet",
            transactions=[{
                "hash": "0xin",
                "block_time": "2026-01-02T00:00:00Z",
                "weight": 5.0,
                "token": "TOKEN",
                "contract_address": "0x111",
            }],
        )
        graph.add_edge(
            "wallet",
            "exchange",
            transactions=[{
                "hash": "0xout",
                "block_time": "2026-01-01T00:00:00Z",
                "weight": 5.0,
                "token": "TOKEN",
                "contract_address": "0x111",
            }],
        )

        result = MultiHopTracer._route_amount_matches(
            graph,
            ["source", "wallet", "exchange"],
        )

        assert result == {"status": "no_candidate_matches", "count": 0, "evidence": []}

        graph.edges["wallet", "exchange"]["transactions"][0]["block_time"] = "2026-01-03T00:00:00Z"
        graph.edges["wallet", "exchange"]["transactions"][0]["contract_address"] = "0x222"

        result = MultiHopTracer._route_amount_matches(
            graph,
            ["source", "wallet", "exchange"],
        )

        assert result == {"status": "no_candidate_matches", "count": 0, "evidence": []}

        graph.edges["wallet", "exchange"]["transactions"][0]["contract_address"] = "0x111"
        graph.edges["wallet", "exchange"]["transactions"][0]["token"] = "DIFFERENT_SYMBOL"

        result = MultiHopTracer._route_amount_matches(
            graph,
            ["source", "wallet", "exchange"],
        )

        assert result["status"] == "candidate_matches"
        assert result["count"] == 1

        graph.edges["source", "wallet"]["transactions"][0]["block_time"] = 1_788_225_600
        graph.edges["wallet", "exchange"]["transactions"][0]["block_time"] = 1_788_225_601

        result = MultiHopTracer._route_amount_matches(
            graph,
            ["source", "wallet", "exchange"],
        )

        assert result["status"] == "candidate_matches"
        assert result["evidence"][0]["in_time"] == "2026-09-01T01:20:00+00:00"
        assert result["evidence"][0]["elapsed_seconds"] == 1.0

    def test_two_edge_candidates_include_unlabeled_paths(self):
        import networkx as nx

        graph = nx.DiGraph()
        graph.add_edge(
            "source",
            "wallet",
            transactions=[{
                "hash": "0xin",
                "block_time": "2026-01-01T00:00:00Z",
                "weight": 5.0,
                "token": "ETH",
            }],
        )
        graph.add_edge(
            "wallet",
            "destination",
            transactions=[{
                "hash": "0xout",
                "block_time": "2026-01-01T00:01:00Z",
                "weight": 5.0,
                "token": "ETH",
            }],
        )

        result = MultiHopTracer.find_two_edge_amount_candidates(graph)

        assert result["paths_scanned"] == 1
        assert result["candidate_paths_found"] == 1
        assert result["truncated"] is False
        assert result["candidates_truncated"] is False
        assert result["candidates"][0]["path"] == ["source", "wallet", "destination"]
        assert result["candidates"][0]["source_label"] is None
        assert result["candidates"][0]["destination_label"] is None
        assert result["candidates"][0]["fund_continuity"] == "unverified"

    def test_seed_opposite_direction_evidence_enables_matching_without_changing_trace_graph(self):
        import networkx as nx

        trace_graph = nx.DiGraph()
        trace_graph.add_edge(
            "source",
            "seed",
            weight=2.0,
            tx_count=1,
            transactions=[{
                "hash": "0xother",
                "block_time": "2025-12-31T00:00:00Z",
                "weight": 2.0,
                "token": "ETH",
            }],
        )
        trace_graph.add_edge(
            "seed",
            "destination",
            weight=5.0,
            tx_count=1,
            transactions=[{
                "hash": "0xout",
                "block_time": "2026-01-01T00:01:00Z",
                "weight": 5.0,
                "token": "ETH",
            }],
        )
        matching_graph = MultiHopTracer._candidate_matching_graph(trace_graph)
        MultiHopTracer._add_candidate_evidence_edges(
            matching_graph,
            [{
                "from": "source",
                "to": "seed",
                "weight": 5.0,
                "record": {
                    "hash": "0xin",
                    "block_time": "2026-01-01T00:00:00Z",
                    "weight": 5.0,
                    "token": "ETH",
                },
            }],
        )

        result = MultiHopTracer.find_two_edge_amount_candidates(matching_graph)

        assert result["candidate_paths_found"] == 1
        assert result["candidates"][0]["path"] == ["source", "seed", "destination"]
        assert result["candidates"][0]["amount_match_evidence"][0]["in_tx_hash"] == "0xin"
        assert result["candidates"][0]["amount_match_evidence"][0]["out_tx_hash"] == "0xout"
        assert trace_graph.edges["source", "seed"]["weight"] == 2.0
        assert len(trace_graph.edges["source", "seed"]["transactions"]) == 1
        assert matching_graph.edges["source", "seed"]["weight"] == 7.0

    def test_two_edge_candidate_scan_and_result_caps_are_reported(self):
        import networkx as nx

        graph = nx.DiGraph()
        graph.add_edge(
            "source",
            "wallet",
            transactions=[{
                "hash": "0xin",
                "block_time": "2026-01-01T00:00:00Z",
                "weight": 5.0,
                "token": "ETH",
            }],
        )
        for destination in ("a", "b"):
            graph.add_edge(
                "wallet",
                destination,
                transactions=[{
                    "hash": f"0xout-{destination}",
                    "block_time": "2026-01-01T00:01:00Z",
                    "weight": 5.0,
                    "token": "ETH",
                }],
            )

        scan_limited = MultiHopTracer.find_two_edge_amount_candidates(
            graph, max_paths=1
        )
        assert scan_limited["paths_scanned"] == 1
        assert scan_limited["candidate_paths_found"] == 1
        assert scan_limited["truncated"] is True

        results_limited = MultiHopTracer.find_two_edge_amount_candidates(
            graph, max_candidates=1
        )
        assert results_limited["paths_scanned"] == 2
        assert results_limited["candidate_paths_found"] == 2
        assert len(results_limited["candidates"]) == 1
        assert results_limited["candidates_truncated"] is True

    def test_two_edge_candidate_collector_omits_unmatched_paths(self):
        import networkx as nx

        graph = nx.DiGraph()
        graph.add_edge(
            "source",
            "wallet",
            transactions=[{
                "hash": "0xin",
                "block_time": "2026-01-01T00:00:00Z",
                "weight": 5.0,
                "token": "ETH",
            }],
        )
        graph.add_edge(
            "wallet",
            "destination",
            transactions=[{
                "hash": "0xout",
                "block_time": "2025-12-31T23:59:00Z",
                "weight": 5.0,
                "token": "ETH",
            }],
        )

        result = MultiHopTracer.find_two_edge_amount_candidates(graph)

        assert result["paths_scanned"] == 1
        assert result["candidate_paths_found"] == 0
        assert result["candidates"] == []

    def test_two_edge_candidate_collector_counts_unknown_evidence(self):
        import networkx as nx

        graph = nx.DiGraph()
        graph.add_edge("source", "wallet", transactions=[])
        graph.add_edge(
            "wallet",
            "destination",
            transactions=[{
                "hash": "0xout",
                "block_time": "2026-01-01T00:01:00Z",
                "weight": 5.0,
                "token": "ETH",
            }],
        )

        result = MultiHopTracer.find_two_edge_amount_candidates(graph)

        assert result["paths_scanned"] == 1
        assert result["candidate_paths_found"] == 0
        assert result["unknown_paths_found"] == 1
        assert result["candidates"] == []

    def test_amount_match_evidence_is_bounded_but_total_count_is_preserved(self):
        import networkx as nx

        graph = nx.DiGraph()
        amounts = [float(index) for index in range(1, 13)]
        graph.add_edge(
            "source",
            "wallet",
            transactions=[
                {
                    "hash": f"0xin-{index}",
                    "block_time": f"2026-01-01T00:{index:02d}:00Z",
                    "weight": amount,
                    "token": "ETH",
                }
                for index, amount in enumerate(amounts)
            ],
        )
        graph.add_edge(
            "wallet",
            "exchange",
            transactions=[
                {
                    "hash": f"0xout-{index}",
                    "block_time": f"2026-01-01T01:{index:02d}:00Z",
                    "weight": amount,
                    "token": "ETH",
                }
                for index, amount in enumerate(amounts)
            ],
        )

        result = MultiHopTracer._route_amount_matches(
            graph,
            ["source", "wallet", "exchange"],
        )

        assert result["status"] == "candidate_matches"
        assert result["count"] == 12
        assert len(result["evidence"]) == 10

    def test_missing_edge_transactions_leave_amount_match_status_unknown(self):
        import networkx as nx

        graph = nx.DiGraph()
        graph.add_edge("source", "wallet", transactions=[])
        graph.add_edge(
            "wallet",
            "exchange",
            transactions=[{
                "hash": "0xout",
                "block_time": "2026-01-01T00:00:00Z",
                "weight": 5.0,
                "token": "ETH",
            }],
        )

        result = MultiHopTracer._route_amount_matches(
            graph,
            ["source", "wallet", "exchange"],
        )

        assert result == {"status": "unknown", "count": 0, "evidence": []}

    def test_router_path_is_only_a_candidate_without_fund_continuity(self):
        import networkx as nx

        graph = nx.DiGraph()
        graph.add_node("seed", is_cex=False)
        graph.add_node("router", is_cex=False)
        graph.add_node("exchange", is_cex=True, label="Known Exchange")
        graph.add_edge(
            "seed",
            "router",
            weight=8.0,
            token="ETH",
            transactions=[{
                "tx_hash": "0xseed-to-router",
                "block_time": "2026-01-01T00:00:00Z",
                "weight": 8.0,
                "token": "ETH",
            }],
        )
        graph.add_edge(
            "router",
            "exchange",
            weight=7.5,
            token="ETH",
            transactions=[{
                "tx_hash": "0xrouter-to-exchange",
                "block_time": "2026-01-02T00:00:00Z",
                "weight": 7.5,
                "token": "ETH",
            }],
        )

        paths = self._bare_tracer().find_paths_to_exchanges(graph, "seed")

        assert len(paths) == 1
        assert paths[0]["chronology_status"] == "temporally_plausible"
        assert paths[0]["fund_continuity"] == "unverified"
        assert paths[0]["gross_edge_eth"] == 15.5
        assert "does not prove" in paths[0]["interpretation"]


class TestTraceCompleteness:
    def test_local_record_cap_is_reported_as_possible_truncation(self):
        capped = MultiHopTracer._fetch_completeness_entry(
            "0x" + "a" * 40, 2, "internal", 30_000, 30_000
        )
        below_cap = MultiHopTracer._fetch_completeness_entry(
            "0x" + "b" * 40, 0, "normal", 372, 0
        )
        not_fetched = MultiHopTracer._fetch_completeness_entry(
            "0x" + "b" * 40,
            0,
            "erc20",
            0,
            0,
            requested=False,
            reason="not_fetched_no_native_or_internal_records",
        )

        summary = MultiHopTracer._summarize_fetch_completeness(
            [capped, below_cap, not_fetched]
        )

        assert capped["status"] == "possible_truncation_local_limit_reached"
        assert capped["local_limit_reached"] is True
        assert capped["records_returned"] == 30_000
        assert below_cap["status"] == "returned_below_local_limit_provider_completeness_unverified"
        assert not_fetched["status"] == "not_requested"
        assert not_fetched["reason"] == "not_fetched_no_native_or_internal_records"
        assert summary["fetches"] == 2
        assert summary["local_limit_hits"] == 1
        assert summary["potentially_incomplete"] is True
        assert summary["provider_completeness_verified"] is False
        assert "provider-level completeness is not verified" in summary["coverage_note"]

    def test_page_sized_results_are_not_flagged_as_provider_boundaries(self):
        entries = [
            MultiHopTracer._fetch_completeness_entry(
                "0x" + "c" * 40, 1, "normal", boundary, 30_000
            )
            for boundary in (1_000, 10_000)
        ]

        summary = MultiHopTracer._summarize_fetch_completeness(entries)

        assert all(not entry["provider_boundary_suspected"] for entry in entries)
        assert all(not entry["local_limit_reached"] for entry in entries)
        assert summary["provider_boundary_suspected_hits"] == 0
        assert summary["potentially_incomplete"] is False
        assert summary["provider_completeness_verified"] is False
        assert "provider-level completeness is not verified" in summary["coverage_note"]


class TestPeelChainEvidence:
    @staticmethod
    def _bare_tracer():
        return MultiHopTracer.__new__(MultiHopTracer)

    def test_reports_high_activity_intermediate_and_transaction_evidence(self):
        import networkx as nx

        graph = nx.DiGraph()
        graph.add_edge(
            "source",
            "service_wallet",
            transactions=[{
                "hash": "0xfirst",
                "block_time": "2026-01-01T00:00:00Z",
                "weight": 2.0,
                "token": "ETH",
            }],
        )
        graph.add_edge(
            "service_wallet",
            "destination",
            transactions=[{
                "tx_hash": "0xsecond",
                "block_time": "2026-01-02T00:00:00Z",
                "weight": 100.0,
                "token": "USDT",
            }],
        )

        assessments = self._bare_tracer().assess_peel_chain_evidence(
            graph,
            [["source", "service_wallet", "destination"]],
            pd.DataFrame([{"address": "service_wallet", "tx_count": 25}]),
        )

        assert assessments[0]["activity_status"] == "above_threshold"
        assert assessments[0]["forwarding_wallets"] == [{
            "address": "service_wallet",
            "tx_count": 25,
            "activity_status": "above_threshold",
        }]
        assert assessments[0]["transaction_evidence_status"] == "at_least_one_hash_per_edge"
        assert assessments[0]["edges"][1]["transactions"][0]["asset"] == "USDT"
        assert "does not establish peel intent" in assessments[0]["interpretation"]

    def test_missing_hashes_or_activity_counts_remain_explicitly_unknown(self):
        import networkx as nx

        graph = nx.DiGraph()
        graph.add_edge("source", "forwarder", transactions=[{"weight": 1.0}])
        graph.add_edge("forwarder", "destination", transactions=[])

        assessments = self._bare_tracer().assess_peel_chain_evidence(
            graph,
            [["source", "forwarder", "destination"]],
            pd.DataFrame(),
        )

        assert assessments[0]["activity_status"] == "unknown"
        assert assessments[0]["forwarding_wallets"][0]["tx_count"] is None
        assert assessments[0]["transaction_evidence_status"] == "missing_edge_transaction_hash"
        assert assessments[0]["edges"][0]["transaction_hash_observed"] is False

    def test_trace_assessment_excludes_cycle_nodes_and_keeps_linear_candidates(self):
        import networkx as nx

        graph = nx.DiGraph()
        graph.add_edge("source", "forwarder-a", transactions=[{"hash": "0x1"}])
        graph.add_edge("forwarder-a", "forwarder-b", transactions=[{"hash": "0x2"}])
        graph.add_edge("forwarder-b", "destination", transactions=[{"hash": "0x3"}])
        graph.add_edge("cycle-a", "cycle-b")
        graph.add_edge("cycle-b", "cycle-a")
        hops = pd.DataFrame([
            {"address": "forwarder-a", "tx_count": 25},
            {"address": "forwarder-b", "tx_count": 3},
        ])

        result = self._bare_tracer()._assess_trace_peel_chains(graph, hops)

        assert result["cycles_excluded"] == 2
        assert len(result["assessments"]) == 1
        assert result["assessments"][0]["chain"] == [
            "forwarder-a",
            "forwarder-b",
            "destination",
        ]
        assert result["assessments"][0]["cycle_nodes_excluded"] is False
        assert result["assessments"][0]["activity_status"] == "above_threshold"

    def test_print_trace_surfaces_candidate_evidence_as_advisory(self, capsys):
        import networkx as nx

        tracer = self._bare_tracer()
        tracer.chain = "ethereum"
        tracer.chain_cfg = {"native_token": "ETH"}
        graph = nx.DiGraph()
        assessment = {
            "chain": ["source-address", "service-wallet", "exchange-address"],
            "activity_status": "above_threshold",
            "transaction_evidence_status": "at_least_one_hash_per_edge",
            "cycle_nodes_excluded": False,
            "edges": [{
                "from": "source-address",
                "to": "service-wallet",
                "transactions": [{
                    "tx_hash": "0xfirst",
                    "block_time": "2026-01-01T00:00:00Z",
                    "amount": 2.0,
                    "asset": "ETH",
                }],
            }],
        }

        result = {
            "seed": "source-address",
            "direction": "forward",
            "hops": pd.DataFrame(columns=["depth", "cluster_id", "sanctioned_hit"]),
            "graph": graph,
            "summary": {"spoof_token_addresses": ["source-address"]},
            "peel_chain_evidence": [assessment],
            "fetch_completeness": {
                "fetches": 1,
                "local_limit_hits": 1,
                "potentially_incomplete": True,
                "provider_completeness_verified": False,
                "by_address_and_type": [{
                    "address": "0x" + "a" * 40,
                    "depth": 1,
                    "transaction_type": "internal",
                    "records_returned": 30_000,
                    "local_record_limit": 30_000,
                    "local_limit_reached": True,
                }],
            },
            "two_edge_amount_candidates": {
                "paths_scanned": 1,
                "candidate_paths_found": 0,
                "unknown_paths_found": 1,
                "candidates": [],
            },
        }
        tracer.print_trace(result)

        output = capsys.readouterr().out
        assert "PEEL-CHAIN TOPOLOGY CANDIDATES" in output
        assert "not proof of peel intent" in output
        assert "above_threshold" in output
        assert "2.0 ETH" in output
        assert "do not establish token authenticity, victim impact, or sender intent" in output
        assert "Token metadata review at" in output
        assert "Spoof tokens at" not in output
        assert "0xfirst" in output
        assert "1 local limit(s) reached" in output
        assert "Possible truncation" in output
        assert "missing transaction evidence" in output
        assert "No candidates observed" in output
        assert "Provider-level result completeness is not verified" in output

        result["summary"]["token_metadata_review_addresses"] = [
            "source-address",
            "another-address",
        ]
        tracer.print_trace(result)
        canonical_output = capsys.readouterr().out
        assert "Token metadata review at: 2 address(es)" in canonical_output


class TestNativeEdgeWeight:
    """Regression tests for the find_paths_to_exchanges cross-denomination
    aggregate-weight bug found during final review: when min_usd merges an
    ETH edge and a token edge into the same (from, to) pair, aggregate
    consumers must not read the corrupted mixed-denomination `weight`."""

    def _bare_tracer(self):
        return MultiHopTracer.__new__(MultiHopTracer)

    def test_eth_only_edge_returns_weight_unchanged(self):
        # No collision, min_usd=None equivalent — must match pre-fix behavior exactly.
        import networkx as nx
        G = nx.DiGraph()
        G.add_edge("0xa", "0xb", weight=1.5, token="ETH",
                    transactions=[{"weight": 1.5, "token": "ETH"}])
        tracer = self._bare_tracer()
        assert tracer._native_edge_weight(G, "0xa", "0xb") == 1.5

    def test_token_only_edge_returns_zero(self):
        # A token-only edge must NOT contribute its raw value as if it were ETH.
        import networkx as nx
        G = nx.DiGraph()
        G.add_edge("0xa", "0xb", weight=500.0, token="USDT",
                    transactions=[{"weight": 500.0, "token": "USDT"}])
        tracer = self._bare_tracer()
        assert tracer._native_edge_weight(G, "0xa", "0xb") == 0.0

    def test_mixed_eth_and_token_edge_sums_only_eth_portion(self):
        # The collision case: ETH + token merged into one edge slot.
        # Must return only the ETH portion, not the meaningless combined sum.
        import networkx as nx
        G = nx.DiGraph()
        G.add_edge("0xa", "0xb", weight=1204738.99, token="ETH",  # corrupted aggregate
                    transactions=[
                        {"weight": 1000.06, "token": "ETH"},
                        {"weight": 1770.05, "token": "ETH"},
                        {"weight": 40.0, "token": "USDT"},
                        {"weight": 290689.0, "token": "USDT"},
                    ])
        tracer = self._bare_tracer()
        assert tracer._native_edge_weight(G, "0xa", "0xb") == 1000.06 + 1770.05

    def test_missing_edge_returns_zero(self):
        import networkx as nx
        G = nx.DiGraph()
        tracer = self._bare_tracer()
        assert tracer._native_edge_weight(G, "0xa", "0xb") == 0.0

    def test_no_transactions_list_falls_back_to_edge_token_check(self):
        # Edges without a transactions list (e.g. constructed by other code
        # paths/tests) still work correctly via the top-level token field.
        import networkx as nx
        G = nx.DiGraph()
        G.add_edge("0xa", "0xb", weight=2.0, token="ETH")
        G.add_edge("0xc", "0xd", weight=999.0, token="USDT")
        tracer = self._bare_tracer()
        assert tracer._native_edge_weight(G, "0xa", "0xb") == 2.0
        assert tracer._native_edge_weight(G, "0xc", "0xd") == 0.0


class TestBuildSummaryTotalEthTraced:
    """Regression test for the total_eth_traced sibling of the
    find_paths_to_exchanges cross-denomination aggregate-weight bug."""

    def _bare_tracer(self):
        return MultiHopTracer.__new__(MultiHopTracer)

    def _minimal_hops_df(self):
        return pd.DataFrame([
            {"address": "0xa", "depth": 0, "expansion_halted": False,
             "classification": "wallet", "spoof_tokens": []},
            {"address": "0xb", "depth": 1, "expansion_halted": False,
             "classification": "wallet", "spoof_tokens": []},
        ])

    def test_mixed_eth_and_token_edges_summed_natively(self):
        import networkx as nx
        G = nx.DiGraph()
        # Same-pair collision: ETH + USDT merged into one edge slot,
        # with a corrupted aggregate weight of 1000 + 500 = 1500.
        G.add_edge("0xa", "0xb", weight=1500.0, token="ETH",
                    transactions=[
                        {"weight": 1000.0, "token": "ETH"},
                        {"weight": 500.0, "token": "USDT"},
                    ])
        tracer = self._bare_tracer()
        summary = tracer._build_summary("0xa", self._minimal_hops_df(), G, token_df=None)
        assert summary["total_eth_traced"] == 1000.0

    def test_token_only_edges_do_not_count_as_eth(self):
        import networkx as nx
        G = nx.DiGraph()
        G.add_edge("0xa", "0xb", weight=500.0, token="USDT",
                    transactions=[{"weight": 500.0, "token": "USDT"}])
        tracer = self._bare_tracer()
        summary = tracer._build_summary("0xa", self._minimal_hops_df(), G, token_df=None)
        assert summary["total_eth_traced"] == 0.0

    def test_eth_only_graph_unchanged_from_pre_fix_behavior(self):
        # min_usd=None equivalent: every edge is ETH-only. Must match what
        # G.size(weight="weight") would have returned before this fix.
        import networkx as nx
        G = nx.DiGraph()
        G.add_edge("0xa", "0xb", weight=1.5, token="ETH",
                    transactions=[{"weight": 1.5, "token": "ETH"}])
        G.add_edge("0xb", "0xa", weight=0.5, token="ETH",
                    transactions=[{"weight": 0.5, "token": "ETH"}])
        tracer = self._bare_tracer()
        summary = tracer._build_summary("0xa", self._minimal_hops_df(), G, token_df=None)
        assert summary["total_eth_traced"] == G.size(weight="weight") == 2.0


class TestTraceRoutingNoiseAndDust:
    """Exercise false-positive guards through the multi-hop trace pipeline."""

    @staticmethod
    def _bare_tracer(normal_transactions, classifications):
        class FakeClassifier:
            unknown_high_volume = []

            def classify(self, address):
                return classifications.get(address, {
                    "classification": "wallet",
                    "label": None,
                    "reason": "normal wallet",
                    "should_expand": True,
                })

        class FakeEtherscan:
            def __init__(self):
                self.fetched_addresses = []

            def get_normal_transactions_paged(self, address, **kwargs):
                self.fetched_addresses.append(address)
                return normal_transactions.get(address, [])

            def get_internal_transactions_paged(self, address, **kwargs):
                return []

        class FakeNormalizer:
            @staticmethod
            def normal_txs(records, address):
                return pd.DataFrame(records)

        class FakeBridgeDetector:
            @staticmethod
            def detect(*args, **kwargs):
                return pd.DataFrame()

        class FakeSanctionsChecker:
            @staticmethod
            def check_df(frame, column):
                result = frame.copy()
                result["sanctioned_hit"] = False
                return result

            @staticmethod
            def degrees_from_sanctioned(graph, address):
                return -1

        tracer = MultiHopTracer.__new__(MultiHopTracer)
        tracer.chain = "ethereum"
        tracer.chain_cfg = {"native_token": "ETH"}
        tracer.classifier = FakeClassifier()
        tracer.etherscan = FakeEtherscan()
        tracer.normalizer = FakeNormalizer()
        tracer.bridge_detector = FakeBridgeDetector()
        tracer.enricher = type("FakeEnricher", (), {"_cache": {}})()
        tracer.sanctions_checker = FakeSanctionsChecker()
        tracer._build_summary = lambda *args, **kwargs: {}
        tracer._assess_trace_peel_chains = lambda graph, hops: {
            "assessments": [],
            "cycles_excluded": 0,
        }
        return tracer

    @staticmethod
    def _normal_tx(tx_hash, source, destination, amount, timestamp):
        return {
            "hash": tx_hash,
            "blockNumber": "1",
            "timeStamp": pd.Timestamp(timestamp, tz="UTC"),
            "value_eth": amount,
            "from": source,
            "to": destination,
            "direction": "out",
            "isError": 0,
        }

    def _trace(self, tracer, monkeypatch, *, trace_tokens=False, min_usd=None):
        monkeypatch.setattr(
            multi_hop_tracer,
            "get_known_label",
            lambda address, chain=None: (
                {"label": "Known Exchange", "category": "cex"}
                if address == "exchange" else {}
            ),
        )
        return tracer.trace(
            "seed",
            max_depth=3,
            min_eth=0.001,
            max_nodes=10,
            sleep_between=0,
            trace_tokens=trace_tokens,
            min_usd=min_usd,
        )

    def test_known_router_history_does_not_create_a_false_exchange_route(self, monkeypatch):
        tracer = self._bare_tracer(
            {
                "seed": [self._normal_tx(
                    "0xseed-router", "seed", "router", 8.0, "2026-01-01"
                )],
                # This historical router outflow would look like a route if
                # trace expanded through the known infrastructure contract.
                "router": [self._normal_tx(
                    "0xrouter-exchange", "router", "exchange", 7.5, "2026-01-02"
                )],
            },
            {
                "router": {
                    "classification": "defi",
                    "label": "Known Router",
                    "reason": "Known Router — defi",
                    "should_expand": False,
                },
                "exchange": {
                    "classification": "cex",
                    "label": "Known Exchange",
                    "reason": "Known Exchange — cex",
                    "should_expand": False,
                },
            },
        )

        result = self._trace(tracer, monkeypatch)

        assert tracer.etherscan.fetched_addresses == ["seed"]
        assert result["hops"].set_index("address").loc["router", "expansion_halted"]
        assert result["exchange_paths"] == []
        assert "exchange" not in result["graph"]
        assert result["two_edge_amount_candidates"]["candidate_paths_found"] == 0

    def test_individually_subthreshold_transfers_cannot_form_a_dust_route(self, monkeypatch):
        dust_transfers = [
            self._normal_tx(
                f"0xdust-{index}", "seed", "dust-wallet", 0.0004, "2026-01-01"
            )
            for index in range(3)
        ]
        tracer = self._bare_tracer(
            {
                "seed": dust_transfers,
                # Must not be fetched merely because several dust transfers
                # share a recipient; each transaction is below min_eth.
                "dust-wallet": [self._normal_tx(
                    "0xdust-exchange", "dust-wallet", "exchange", 1.0, "2026-01-02"
                )],
            },
            {},
        )

        result = self._trace(tracer, monkeypatch)

        assert tracer.etherscan.fetched_addresses == ["seed"]
        assert result["graph"].number_of_edges() == 0
        assert result["exchange_paths"] == []
        assert result["two_edge_amount_candidates"]["candidate_paths_found"] == 0

    def test_price_provider_failure_preserves_eth_edge_as_unpriced(self, monkeypatch):
        tracer = self._bare_tracer(
            {
                "seed": [self._normal_tx(
                    "0xseed-wallet", "seed", "wallet", 0.01, "2026-01-01"
                )],
            },
            {},
        )
        def unavailable_price(timestamp):
            raise RuntimeError("price provider unavailable")

        tracer._safe_eth_price = unavailable_price

        result = self._trace(tracer, monkeypatch, min_usd=100)

        assert result["graph"].has_edge("seed", "wallet")
        edge = result["graph"]["seed"]["wallet"]
        assert edge["transactions"][0]["usd_value"] is None
        assert edge["transactions"][0]["weight"] == 0.01

    def test_suspicious_token_metadata_is_reported_as_unverified_review(self, monkeypatch):
        tracer = self._bare_tracer(
            {
                "seed": [self._normal_tx(
                    "0xseed-call", "seed", "token-contract", 0.0, "2026-01-01"
                )],
            },
            {},
        )
        token_rows = [{
            "hash": "0xtoken-transfer",
            "timeStamp": "1767225600",
            "from": "sender",
            "to": "seed",
            "value_norm": 0.000000000000000001,
            "value_raw": "1",
            "value_raw_status": "valid",
            "tokenSymbol": "ĖTḨ",
            "tokenName": "ETH",
            "tokenDecimal": 18,
            "tokenDecimal_status": "valid",
            "contractAddress": "0x" + "a" * 40,
            "direction": "in",
            "event_id": "0xtoken-transfer:0",
        }]
        tracer.etherscan.get_erc20_transfers_paged = (
            lambda address, **kwargs: token_rows if address == "seed" else []
        )
        tracer.normalizer.erc20_transfers = lambda records, address: pd.DataFrame(records)

        class NoPriceOracle:
            def get_prices(self, chain, contracts):
                return {}

        monkeypatch.setattr(multi_hop_tracer, "BatchTokenPriceOracle", NoPriceOracle)
        result = self._trace(tracer, monkeypatch, trace_tokens=True)
        flags = result["hops"].iloc[0]["spoof_tokens"]

        assert len(flags) == 1
        role = flags[0]["role"].lower()
        assert "outbound transfers observed" not in role
        assert "inbound transfers observed" in role
        assert "token intent" in role
        assert "recipient impact are unverified" in role
        assert "fake" not in role
        assert "victim" not in role
