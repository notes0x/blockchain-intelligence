"""
tests/test_multi_hop_tracer.py
Unit tests for the USD/asset-aware trace filtering added to
multi_hop_tracer.py. The pure helper functions are tested directly (no
Web3/Etherscan mocking needed); MultiHopTracer.__init__ requires a live
RPC connection so it is never instantiated here.
"""
from multi_hop_tracer import (
    _usd_value_or_none,
    _passes_usd_filter,
    _token_usd_value,
    _passes_token_usd_filter,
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
    def test_stablecoin_is_one_to_one_usd(self):
        assert _token_usd_value("USDT", 250.0, price=None, stablecoins=STABLECOINS) == 250.0

    def test_stablecoin_case_insensitive(self):
        assert _token_usd_value("usdc", 100.0, price=None, stablecoins=STABLECOINS) == 100.0

    def test_non_stablecoin_uses_price_when_available(self):
        assert _token_usd_value("LINK", 10.0, price=15.0, stablecoins=STABLECOINS) == 150.0

    def test_non_stablecoin_no_price_returns_none(self):
        assert _token_usd_value("LINK", 10.0, price=None, stablecoins=STABLECOINS) is None

    def test_non_string_symbol_returns_none(self):
        assert _token_usd_value(None, 10.0, price=15.0, stablecoins=STABLECOINS) is None


class TestPassesTokenUsdFilter:
    def test_usd_value_present_uses_usd_threshold(self):
        assert _passes_token_usd_filter(1000.0, 40.0, min_token_usd=100.0, min_usd=50.0) is False
        assert _passes_token_usd_filter(1000.0, 60.0, min_token_usd=100.0, min_usd=50.0) is True

    def test_usd_value_missing_falls_back_to_min_token_usd(self):
        assert _passes_token_usd_filter(150.0, None, min_token_usd=100.0, min_usd=50.0) is True
        assert _passes_token_usd_filter(50.0, None, min_token_usd=100.0, min_usd=50.0) is False
