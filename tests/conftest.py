"""
Shared pytest fixtures for money-printer tests.
"""

import os
import sys
import sqlite3
import tempfile
from datetime import datetime, timedelta
from pathlib import Path
from typing import Generator
from unittest.mock import MagicMock

import pytest
import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent.parent))


@pytest.fixture
def temp_db() -> Generator[str, None, None]:
    """Create a temporary SQLite database for testing."""
    fd, db_path = tempfile.mkstemp(suffix=".sqlite")
    os.close(fd)
    yield db_path
    os.unlink(db_path)


@pytest.fixture
def db_connection(temp_db: str) -> Generator[sqlite3.Connection, None, None]:
    """Create a database connection with test schema."""
    conn = sqlite3.connect(temp_db)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS trades (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            pair TEXT NOT NULL,
            exchange TEXT NOT NULL,
            side TEXT NOT NULL,
            amount REAL NOT NULL,
            price REAL NOT NULL,
            timestamp DATETIME DEFAULT CURRENT_TIMESTAMP,
            profit REAL,
            open_rate REAL,
            close_rate REAL
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS signals (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            pair TEXT NOT NULL,
            signal TEXT NOT NULL,
            score REAL,
            timestamp DATETIME DEFAULT CURRENT_TIMESTAMP
        )
    """)
    conn.commit()
    yield conn
    conn.close()


@pytest.fixture
def sample_portfolio_value() -> float:
    return 10000.0


@pytest.fixture
def sample_entry_price() -> float:
    return 50000.0


@pytest.fixture
def sample_stop_loss() -> float:
    return 49000.0


@pytest.fixture
def sample_atr() -> float:
    return 1000.0


@pytest.fixture
def sample_order_book() -> dict:
    return {
        "bids": [
            (50000.0, 10.0),
            (49999.0, 15.0),
            (49998.0, 20.0),
            (49997.0, 25.0),
            (49996.0, 30.0),
        ],
        "asks": [
            (50001.0, 8.0),
            (50002.0, 12.0),
            (50003.0, 18.0),
            (50004.0, 22.0),
            (50005.0, 28.0),
        ],
    }


@pytest.fixture
def sample_trades() -> list[dict]:
    return [
        {"price": 50000.0, "volume": 1.5, "side": "buy"},
        {"price": 50001.0, "volume": 2.0, "side": "buy"},
        {"price": 49999.0, "volume": 1.0, "side": "sell"},
        {"price": 50002.0, "volume": 0.5, "side": "buy"},
        {"price": 49998.0, "volume": 3.0, "side": "sell"},
    ]


@pytest.fixture
def sample_whale_transactions() -> list[dict]:
    return [
        {
            "symbol": "BTC",
            "amount": 150.0,
            "usd_value": 7500000.0,
            "from_address": "0xabc...",
            "to_address": "exchange_wallet",
            "timestamp": datetime.utcnow().isoformat(),
            "direction": "outflow",
        },
        {
            "symbol": "BTC",
            "amount": 200.0,
            "usd_value": 10000000.0,
            "from_address": "exchange_wallet",
            "to_address": "0xdef...",
            "timestamp": datetime.utcnow().isoformat(),
            "direction": "inflow",
        },
    ]


@pytest.fixture
def sample_exchange_flows() -> dict:
    return {
        "symbol": "btc",
        "exchange_netflow": -5000.0,
        "exchange_balance": 2500000.0,
        "timestamp": datetime.utcnow().isoformat(),
    }


@pytest.fixture
def sample_funding_rates() -> list[dict]:
    return [
        {
            "exchange": "binanceus",
            "pair": "BTC/USDT",
            "rate_8h": 0.0001,
            "timestamp": datetime.utcnow().isoformat(),
        },
        {
            "exchange": "bybit",
            "pair": "BTC/USDT",
            "rate_8h": -0.0002,
            "timestamp": datetime.utcnow().isoformat(),
        },
    ]


@pytest.fixture
def sample_news_items() -> list[dict]:
    return [
        {
            "text": "Bitcoin breaks $100k, bullish momentum continues",
            "source": "cryptopanic",
            "timestamp": datetime.utcnow().isoformat(),
        },
        {
            "text": "SEC investigation into major exchange",
            "source": "reddit",
            "timestamp": (datetime.utcnow() - timedelta(hours=1)).isoformat(),
        },
        {
            "text": "Institutional adoption reaches new highs",
            "source": "twitter",
            "timestamp": (datetime.utcnow() - timedelta(hours=2)).isoformat(),
        },
    ]


@pytest.fixture
def sample_sentiment_scores() -> list[dict]:
    return [
        {
            "score": 0.8,
            "magnitude": 0.9,
            "timestamp": datetime.utcnow().isoformat(),
        },
        {
            "score": -0.3,
            "magnitude": 0.6,
            "timestamp": (datetime.utcnow() - timedelta(hours=1)).isoformat(),
        },
        {
            "score": 0.5,
            "magnitude": 0.7,
            "timestamp": (datetime.utcnow() - timedelta(hours=2)).isoformat(),
        },
    ]


@pytest.fixture
def mock_whale_tracker():
    tracker = MagicMock()
    tracker.fetch_recent_transactions.return_value = [
        {"amount": 100, "direction": "outflow"},
        {"amount": 50, "direction": "inflow"},
        {"amount": 200, "direction": "outflow"},
    ]
    return tracker


@pytest.fixture
def mock_flow_tracker():
    tracker = MagicMock()
    tracker.fetch_glassnode_flows.return_value = {
        "exchange_netflow": -5000,
        "signal": "accumulation",
    }
    tracker.get_trading_signal.return_value = "accumulation"
    return tracker


@pytest.fixture
def mock_funding_fetcher():
    fetcher = MagicMock()
    fetcher.fetch_all_funding.return_value = [
        MagicMock(rate_8h=0.0001),
        MagicMock(rate_8h=-0.0002),
    ]
    return fetcher


@pytest.fixture
def mock_exchange():
    exchange = MagicMock()
    exchange.fetch_tickers.return_value = {
        "BTC/USDT": {
            "bid": 50000.0,
            "ask": 50001.0,
            "quoteVolume": 1000000.0,
            "timestamp": int(datetime.utcnow().timestamp() * 1000),
        },
        "ETH/USDT": {
            "bid": 3000.0,
            "ask": 3001.0,
            "quoteVolume": 500000.0,
            "timestamp": int(datetime.utcnow().timestamp() * 1000),
        },
    }
    exchange.fetch_balance.return_value = {
        "USDT": {"free": 10000.0, "used": 1000.0, "total": 11000.0},
        "BTC": {"free": 0.5, "used": 0.0, "total": 0.5},
    }
    exchange.fetch_ohlcv.return_value = [
        [
            datetime.utcnow().timestamp() * 1000,
            50000.0,
            50100.0,
            49800.0,
            50050.0,
            100.0,
        ]
        for _ in range(100)
    ]
    return exchange


@pytest.fixture
def sample_ohlcv_dataframe() -> pd.DataFrame:
    dates = pd.date_range(start="2024-01-01", periods=100, freq="1h")
    return pd.DataFrame(
        {
            "date": dates,
            "open": np.random.uniform(49000, 51000, 100),
            "high": np.random.uniform(50000, 52000, 100),
            "low": np.random.uniform(48000, 50000, 100),
            "close": np.random.uniform(49000, 51000, 100),
            "volume": np.random.uniform(100, 1000, 100),
        }
    )


@pytest.fixture
def sample_kelly_stats() -> dict:
    return {
        "win_rate": 0.55,
        "avg_win": 1.5,
        "avg_loss": 1.0,
    }


@pytest.fixture
def sample_position_sizes() -> list[dict]:
    return [
        {"pair": "BTC/USDT", "size": 0.02, "heat": 0.05},
        {"pair": "ETH/USDT", "size": 0.03, "heat": 0.07},
        {"pair": "SOL/USDT", "size": 0.01, "heat": 0.03},
    ]


@pytest.fixture
def mock_strategy_config() -> dict:
    return {
        "timeframe": "15m",
        "stake_currency": "USDT",
        "stake_amount": 100,
        "max_open_trades": 3,
        "minimal_roi": {"0": 0.1, "30": 0.05, "60": 0.02},
        "stoploss": -0.05,
        "trailing_stop": True,
        "trailing_stop_positive": 0.02,
        "trailing_stop_positive_offset": 0.03,
        "trailing_only_offset_is_reached": True,
    }
