import os
from dataclasses import dataclass
from dotenv import load_dotenv

load_dotenv()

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

    # Dune Query IDs
    dune_query_id_cex_withdrawals: str = os.getenv("DUNE_QUERY_ID_CEX_WITHDRAWALS", "")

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

config = Config()
config.validate()
