import sqlite3
import time
import logging
import signal
from dataclasses import dataclass
from .coinbase_data import CoinbaseDataFetcher

logger = logging.getLogger(__name__)


@dataclass
class TickerSnapshot:
    exchange: str
    pair: str
    bid: float
    ask: float
    spread: float
    mid_price: float
    volume: float
    timestamp: float


class TickerCollector:
    PAIRS = [
        "BTC/USDT",
        "ETH/USDT",
        "SOL/USDT",
        "ETH/BTC",
        "SOL/BTC",
        "LINK/USDT",
        "LINK/ETH",
        "LINK/BTC",
    ]

    def __init__(
        self,
        exchanges: list[str],
        db_path: str = "ticker_data.db",
        interval: int = 60,
        batch_size: int = 100,
    ):
        self.exchanges = exchanges
        self.db_path = db_path
        self.interval = interval
        self.batch_size = batch_size
        self._buffer: list[TickerSnapshot] = []
        self._running = False
        self.fetchers: dict = {}
        self._init_fetchers()
        self._init_db()

    def _init_fetchers(self):
        for name in self.exchanges:
            if name == "coinbase":
                self.fetchers[name] = CoinbaseDataFetcher()
            else:
                import ccxt

                exchange_class = getattr(ccxt, name)
                self.fetchers[name] = exchange_class({"enableRateLimit": True})

    def _init_db(self):
        conn = sqlite3.connect(self.db_path)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS ticker_snapshots (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                exchange TEXT NOT NULL,
                pair TEXT NOT NULL,
                bid REAL NOT NULL,
                ask REAL NOT NULL,
                spread REAL NOT NULL,
                mid_price REAL NOT NULL,
                volume REAL NOT NULL,
                timestamp REAL NOT NULL
            )
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_exchange_pair_time
            ON ticker_snapshots(exchange, pair, timestamp)
        """)
        conn.commit()
        conn.close()

    def _fetch_snapshot(self) -> list[TickerSnapshot]:
        snapshots = []
        now = time.time()

        for name, fetcher in self.fetchers.items():
            try:
                tickers = fetcher.fetch_tickers(self.PAIRS)
            except Exception as e:
                logger.warning("Failed to fetch from %s: %s", name, e)
                continue

            for pair, ticker in tickers.items():
                if not ticker.get("bid") or not ticker.get("ask"):
                    continue
                bid = float(ticker["bid"])
                ask = float(ticker["ask"])
                mid = (bid + ask) / 2
                spread = (ask - bid) / mid if mid > 0 else 0

                snapshots.append(
                    TickerSnapshot(
                        exchange=name,
                        pair=pair,
                        bid=bid,
                        ask=ask,
                        spread=spread,
                        mid_price=mid,
                        volume=float(ticker.get("quoteVolume", 0) or 0),
                        timestamp=now,
                    )
                )
        return snapshots

    def _flush(self):
        if not self._buffer:
            return
        conn = sqlite3.connect(self.db_path)
        data = [
            (
                s.exchange,
                s.pair,
                s.bid,
                s.ask,
                s.spread,
                s.mid_price,
                s.volume,
                s.timestamp,
            )
            for s in self._buffer
        ]
        conn.executemany(
            """
            INSERT INTO ticker_snapshots
            (exchange, pair, bid, ask, spread, mid_price, volume, timestamp)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
            data,
        )
        conn.commit()
        conn.close()
        logger.info(
            "Flushed %d snapshots to %s", len(self._buffer), self.db_path
        )
        self._buffer.clear()

    def collect(self):
        self._running = True

        def shutdown_handler(signum, frame):
            logger.info("Shutdown signal received")
            self._running = False

        signal.signal(signal.SIGINT, shutdown_handler)
        signal.signal(signal.SIGTERM, shutdown_handler)

        logger.info(
            "Starting ticker collector: exchanges=%s, interval=%ds, pairs=%s",
            self.exchanges,
            self.interval,
            self.PAIRS,
        )

        while self._running:
            try:
                snapshots = self._fetch_snapshot()
                self._buffer.extend(snapshots)
                logger.debug("Collected %d snapshots", len(snapshots))

                if len(self._buffer) >= self.batch_size:
                    self._flush()

            except Exception as e:
                logger.error("Collection error: %s", e)

            self._flush()

            slept = 0
            while self._running and slept < self.interval:
                time.sleep(1)
                slept += 1

        self._flush()
        logger.info("Collector stopped")

    def get_latest(
        self, exchange: str, pair: str, limit: int = 100
    ) -> list[dict]:
        conn = sqlite3.connect(self.db_path)
        cursor = conn.execute(
            """
            SELECT exchange, pair, bid, ask, spread, mid_price, volume, timestamp
            FROM ticker_snapshots
            WHERE exchange = ? AND pair = ?
            ORDER BY timestamp DESC
            LIMIT ?
        """,
            (exchange, pair, limit),
        )
        rows = cursor.fetchall()
        conn.close()
        return [
            {
                "exchange": r[0],
                "pair": r[1],
                "bid": r[2],
                "ask": r[3],
                "spread": r[4],
                "mid_price": r[5],
                "volume": r[6],
                "timestamp": r[7],
            }
            for r in rows
        ]
