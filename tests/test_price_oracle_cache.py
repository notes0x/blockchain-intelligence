"""
tests/test_price_oracle_cache.py
Regression test for the _cache/prices.json collision between
wallet_investigator.PriceOracle (historical, 24h TTL) and
core/price_oracle.py's PriceOracle (spot, 5-min TTL). They must never
write to the same filename.
"""
from wallet_investigator import PriceOracle as HistoricalPriceOracle
from core.price_oracle import PriceOracle as SpotPriceOracle


def test_historical_oracle_uses_dedicated_cache_file():
    assert HistoricalPriceOracle.CACHE_FILE == "prices_historical.json"


def test_historical_and_spot_oracle_caches_do_not_collide():
    # SpotPriceOracle.CACHE_FILE is a full relative path ("_cache/prices.json");
    # HistoricalPriceOracle.CACHE_FILE is just the filename joined onto its
    # own _cache_dir. Compare basenames — they must differ.
    import os
    assert os.path.basename(SpotPriceOracle.CACHE_FILE) != HistoricalPriceOracle.CACHE_FILE
