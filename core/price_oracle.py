import os
import json
import time
import logging
import httpx
from typing import Optional, Dict

logger = logging.getLogger("price_oracle")

class PriceOracle:
    """
    Fetches token prices from CoinGecko free API with local caching.
    """
    CACHE_FILE = "_cache/prices.json"
    CACHE_TTL = 300  # 5 minutes
    
    # CoinGecko ID mapping
    SYMBOL_TO_ID = {
        "ETH": "ethereum",
        "BTC": "bitcoin",
        "USDT": "tether",
        "USDC": "usd-coin",
        "SOL": "solana"
    }

    def __init__(self):
        os.makedirs("_cache", exist_ok=True)
        self.prices: Dict[str, float] = {}

    def fetch_all(self):
        """
        Fetches fresh prices for all core tokens and updates the cache.
        """
        if self._load_cache():
            logger.info("Using cached prices.")
            return

        logger.info("Fetching fresh prices from CoinGecko...")
        ids = ",".join(self.SYMBOL_TO_ID.values())
        url = f"https://api.coingecko.com/api/v3/simple/price?ids={ids}&vs_currencies=usd"
        
        try:
            with httpx.Client() as client:
                resp = client.get(url)
                if resp.status_code == 200:
                    data = resp.json()
                    new_prices = {}
                    for symbol, cg_id in self.SYMBOL_TO_ID.items():
                        if cg_id in data:
                            new_prices[symbol] = float(data[cg_id]['usd'])
                    
                    self.prices = new_prices
                    self._save_cache()
                else:
                    logger.error(f"Failed to fetch prices: {resp.status_code} - {resp.text}")
        except Exception as e:
            logger.error(f"Error fetching prices: {e}")

    def get_price(self, symbol: str) -> Optional[float]:
        """Returns the current price of a token symbol."""
        return self.prices.get(symbol.upper())

    def _load_cache(self) -> bool:
        if not os.path.exists(self.CACHE_FILE):
            return False
        
        try:
            with open(self.CACHE_FILE, "r") as f:
                cache = json.load(f)
                if time.time() - cache.get("timestamp", 0) < self.CACHE_TTL:
                    self.prices = cache.get("prices", {})
                    return True
        except Exception as e:
            logger.warning(f"Failed to load price cache: {e}")
        
        return False

    def _save_cache(self):
        try:
            cache = {
                "timestamp": time.time(),
                "prices": self.prices
            }
            with open(self.CACHE_FILE, "w") as f:
                json.dump(cache, f)
        except Exception as e:
            logger.warning(f"Failed to save price cache: {e}")

# Global instance
oracle = PriceOracle()

def get_price(token_symbol: str) -> Optional[float]:
    """Helper function to get a price."""
    return oracle.get_price(token_symbol)
