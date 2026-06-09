import time
import logging
from contextlib import contextmanager
import psycopg2
import psycopg2.pool
from psycopg2.extras import RealDictCursor
import pandas as pd
from core.config import config

logger = logging.getLogger(__name__)

class Database:
    def __init__(self):
        self._pool = psycopg2.pool.ThreadedConnectionPool(
            minconn=2,
            maxconn=10,
            host=config.db_host,
            port=config.db_port,
            dbname=config.db_name,
            user=config.db_user,
            password=config.db_password
        )

    @contextmanager
    def get_connection(self):
        conn = self._pool.getconn()
        try:
            yield conn
        finally:
            self._pool.putconn(conn)

    def close(self):
        self._pool.closeall()

    def execute(self, sql, params=None):
        start_time = time.time()
        with self.get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(sql, params)
                rowcount = cur.rowcount
            conn.commit()
        
        duration = time.time() - start_time
        if duration > 2.0:
            logger.warning(f"Slow query ({duration:.2f}s): {sql}")
        return rowcount

    def fetch_one(self, sql, params=None):
        start_time = time.time()
        with self.get_connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(sql, params)
                result = cur.fetchone()
        
        duration = time.time() - start_time
        if duration > 2.0:
            logger.warning(f"Slow query ({duration:.2f}s): {sql}")
        return result

    def fetch_all(self, sql, params=None):
        start_time = time.time()
        with self.get_connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(sql, params)
                results = cur.fetchall()
        
        duration = time.time() - start_time
        if duration > 2.0:
            logger.warning(f"Slow query ({duration:.2f}s): {sql}")
        return results

    def fetch_df(self, sql, params=None):
        start_time = time.time()
        with self.get_connection() as conn:
            df = pd.read_sql_query(sql, conn, params=params)
        
        duration = time.time() - start_time
        if duration > 2.0:
            logger.warning(f"Slow query ({duration:.2f}s): {sql}")
        return df

db = Database()
