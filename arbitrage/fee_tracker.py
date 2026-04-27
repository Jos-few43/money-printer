import sqlite3
import logging
from typing import Optional
from dataclasses import dataclass
from datetime import datetime

logger = logging.getLogger(__name__)


@dataclass
class FeeRecord:
    exchange: str
    timestamp: float
    taker_fee_rate: float
    maker_fee_rate: float
    volume_30d_usd: float


class FeeTracker:
    _memory_conn: sqlite3.Connection | None = None

    def __init__(self, db_path: str = "fees.db"):
        self.db_path = db_path

    def _get_conn(self) -> sqlite3.Connection:
        if self.db_path == ":memory:":
            if FeeTracker._memory_conn is None:
                FeeTracker._memory_conn = sqlite3.connect(
                    self.db_path, check_same_thread=False
                )
                self._init_db(FeeTracker._memory_conn)
            return FeeTracker._memory_conn
        else:
            conn = sqlite3.connect(self.db_path)
            self._init_db(conn)
            return conn

    def _init_db(self, conn: sqlite3.Connection):
        conn.execute("""
            CREATE TABLE IF NOT EXISTS fee_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                exchange TEXT NOT NULL,
                timestamp REAL NOT NULL,
                taker_fee_rate REAL NOT NULL,
                maker_fee_rate REAL NOT NULL,
                volume_30d_usd REAL NOT NULL
            )
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_exchange_time 
            ON fee_history(exchange, timestamp)
        """)

    def record_fees(
        self,
        exchange: str,
        taker_rate: float,
        maker_rate: float,
        volume_usd: float,
    ):
        conn = self._get_conn()
        conn.execute(
            """
            INSERT INTO fee_history 
            (exchange, timestamp, taker_fee_rate, maker_fee_rate, volume_30d_usd)
            VALUES (?, ?, ?, ?, ?)
        """,
            (
                exchange,
                datetime.now().timestamp(),
                taker_rate,
                maker_rate,
                volume_usd,
            ),
        )
        conn.commit()
        logger.info(
            f"Recorded fees for {exchange}: taker={taker_rate}, maker={maker_rate}"
        )

    def get_current_fees(self, exchange: str) -> Optional[dict]:
        conn = self._get_conn()
        cursor = conn.execute(
            """
            SELECT taker_fee_rate, maker_fee_rate, volume_30d_usd, timestamp
            FROM fee_history
            WHERE exchange = ?
            ORDER BY timestamp DESC
            LIMIT 1
        """,
            (exchange,),
        )
        row = cursor.fetchone()

        if row:
            return {
                "taker_fee_rate": row[0],
                "maker_fee_rate": row[1],
                "volume_30d_usd": row[2],
                "timestamp": row[3],
            }
        return None

    def refresh_fees_from_api(self, exchange: str, config: dict | None = None):
        if exchange == "coinbase" and config:
            from .coinbase_client import CoinbaseClient, CoinbaseConfig

            cfg = CoinbaseConfig(
                api_key=config.get("api_key", ""),
                api_secret=config.get("api_secret", ""),
                sandbox=config.get("sandbox", True),
            )
            client = CoinbaseClient(cfg)
            result = client.get_fees()
            if result:
                for tier in result.get("fee_tiers", []):
                    volume = float(tier.get("usd_volume", 0))
                    taker = float(tier.get("taker_fee_rate", 0))
                    maker = float(tier.get("maker_fee_rate", 0))
                    self.record_fees(exchange, taker, maker, volume)
                return True
        return False

    def get_fee_tier_progress(self, exchange: str) -> dict:
        tiers = [
            {"volume": 0, "taker": 0.006, "maker": 0.005},
            {"volume": 10000, "taker": 0.005, "maker": 0.004},
            {"volume": 50000, "taker": 0.004, "maker": 0.0035},
            {"volume": 100000, "taker": 0.0035, "maker": 0.003},
            {"volume": 500000, "taker": 0.003, "maker": 0.0025},
            {"volume": 1000000, "taker": 0.0025, "maker": 0.002},
        ]

        current = self.get_current_fees(exchange)
        if not current:
            return {"error": "No fee data", "tiers": tiers}

        current_vol = current["volume_30d_usd"]
        current_tier = 0

        for i, tier in enumerate(tiers):
            if current_vol < tier["volume"]:
                current_tier = max(0, i - 1)
                break

        next_tier = tiers[min(current_tier + 1, len(tiers) - 1)]
        progress = (
            (current_vol - tiers[current_tier]["volume"])
            / (next_tier["volume"] - tiers[current_tier]["volume"])
            * 100
        )

        return {
            "current_tier": current_tier,
            "current_taker": tiers[current_tier]["taker"],
            "next_tier_taker": next_tier["taker"],
            "volume_to_next": next_tier["volume"] - current_vol,
            "progress_pct": min(100, progress),
        }
