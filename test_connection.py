import sys
import logging
from core.database import db

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

def test_connection():
    logger.info("Testing database connection...")
    try:
        # Test basic connection
        with db.get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1")
                result = cur.fetchone()
                if result[0] == 1:
                    logger.info("Successfully connected to the database.")
                else:
                    logger.error("Database connection test failed: unexpected result.")
                    sys.exit(1)
        
        # Test table existence
        tables = [
            "entities", "addresses", "address_labels", "entity_positions",
            "signal_events", "entity_activity_log", "dex_contracts",
            "cex_wallets", "enrichment_jobs"
        ]
        
        logger.info("Checking for required tables...")
        missing_tables = []
        for table in tables:
            result = db.fetch_one(
                "SELECT EXISTS (SELECT FROM information_schema.tables WHERE table_name = %s)",
                (table,)
            )
            if result['exists']:
                logger.info(f"  [ok] Table '{table}' exists.")
            else:
                logger.error(f"  [fail] Table '{table}' is missing.")
                missing_tables.append(table)
        
        if missing_tables:
            logger.error(f"Connection test failed. Missing tables: {', '.join(missing_tables)}")
            sys.exit(1)
        else:
            logger.info("All tables verified. Database setup is correct.")

    except Exception as e:
        logger.error(f"Database connection error: {e}")
        sys.exit(1)

if __name__ == "__main__":
    test_connection()
