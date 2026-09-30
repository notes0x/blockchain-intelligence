import os
from dataclasses import dataclass
from dotenv import load_dotenv

load_dotenv()

# NEW: CexDeposit — fail-safe integer env parser. Placeholder or garbage
# values (e.g. "your_new_query_id") must disable the feature, never crash
# config import.
def _safe_int_env(name: str, default: str = "0") -> int:
    raw = os.getenv(name, default) or default
    try:
        return int(raw)
    except (TypeError, ValueError):
        print(f"[config] WARN: {name}={raw!r} is not a valid integer — "
              f"treating as unset")
        return 0

@dataclass
class Config:
    # Database
    db_host: str = os.getenv("DB_HOST", "localhost")
    db_port: str = os.getenv("DB_PORT", "5432")
    db_name: str = os.getenv("DB_NAME", "onchain_intel")
    db_user: str = os.getenv("DB_USER", "postgres")
    db_password: str = os.getenv("DB_PASSWORD", "")

    # APIs
    dune_api_key: str = os.getenv("DUNE_API_KEY", "")
    etherscan_api_key: str = os.getenv("ETHERSCAN_API_KEY", "")
    arkham_api_key: str = os.getenv("ARKHAM_API_KEY", "")
    anthropic_key: str = os.getenv("ANTHROPIC_API_KEY", "")
    web_search_endpoint: str = os.getenv(
        "WEB_SEARCH_ENDPOINT", "https://api.tavily.com/search"
    )
    web_search_api_key: str = os.getenv("WEB_SEARCH_API_KEY", "")
    web_intelligence_llm_enabled: bool = (
        os.getenv("WEB_INTELLIGENCE_LLM_ENABLED", "").strip().lower()
        in {"1", "true", "yes", "on"}
    )

    # Dune Query IDs
    dune_query_id_cex_withdrawals: str = os.getenv("DUNE_QUERY_ID_CEX_WITHDRAWALS", "")
    # NEW: CexDeposit — optional saved query for deposits; when unset (0),
    # deposit detection is disabled and fetch_deposits() returns empty.
    dune_query_id_cex_deposits: int = _safe_int_env("DUNE_QUERY_ID_CEX_DEPOSITS")

    # Thresholds
    min_usd: float = float(os.getenv("MIN_USD_THRESHOLD", "500000"))
    draft_threshold: int = int(os.getenv("DRAFT_THRESHOLD", "40"))
    publish_threshold: int = int(os.getenv("PUBLISH_THRESHOLD", "40"))
    high_priority_threshold: int = int(os.getenv("HIGH_PRIORITY_THRESHOLD", "65"))

    # Operational
    poll_interval_minutes: int = int(os.getenv("POLL_INTERVAL_MINUTES", "30"))
    lookback_hours: int = int(os.getenv("LOOKBACK_HOURS", "24"))

    # Logging
    log_level: str = os.getenv("LOG_LEVEL", "INFO")
    log_file: str = os.getenv("LOG_FILE", "logs/onchain_intel.log")

    def validate(self):
        required_vars = {
            "DB_HOST": self.db_host,
            "DB_PORT": self.db_port,
            "DB_NAME": self.db_name,
            "DB_USER": self.db_user,
            "DB_PASSWORD": self.db_password,
            "DUNE_API_KEY": self.dune_api_key,
            "ETHERSCAN_API_KEY": self.etherscan_api_key,
            "ANTHROPIC_API_KEY": self.anthropic_key,
            "DUNE_QUERY_ID_CEX_WITHDRAWALS": self.dune_query_id_cex_withdrawals
        }
        missing = [var for var, value in required_vars.items() if not value]
        if missing:
            raise EnvironmentError(f"Missing required environment variables: {', '.join(missing)}")

        # NEW: CexDeposit — optional, warn instead of failing
        if not self.dune_query_id_cex_deposits:
            print("[config] WARN: DUNE_QUERY_ID_CEX_DEPOSITS not set — "
                  "deposit detection disabled")

config = Config()
config.validate()
