import sys
from unittest.mock import MagicMock

# Mock st.cache_data BEFORE importing the module
mock_st = MagicMock()


def mock_cache_data(*args, **kwargs):
    return lambda f: f


mock_st.cache_data = mock_cache_data
sys.modules["streamlit"] = mock_st

# Mock other dependencies
sys.modules["streamlit_autorefresh"] = MagicMock()
sys.modules["plotly"] = MagicMock()
sys.modules["plotly.graph_objects"] = MagicMock()
sys.modules["plotly.express"] = MagicMock()
sys.modules["pandas"] = MagicMock()
sys.modules["psutil"] = MagicMock()
sys.modules["httpx"] = MagicMock()

import pytest
import sqlite3
from pathlib import Path
from datetime import datetime
from unittest.mock import patch

# Now import the functions to test
import dashboard.monitoring as monitoring
from dashboard.monitoring import (
    get_db_path,
    query_trades,
    query_open_positions,
    query_pnl_summary,
    Trade,
    Position,
)


@pytest.fixture
def test_db(tmp_path):
    db_path = tmp_path / "test.sqlite"
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()
    cursor.execute("""
        CREATE TABLE trades (
            pair TEXT,
            strategy TEXT,
            exchange TEXT,
            open_date TEXT,
            close_date TEXT,
            open_rate REAL,
            close_rate REAL,
            amount REAL,
            stake_amount REAL,
            close_profit_abs REAL,
            close_profit REAL,
            is_open INTEGER,
            exit_reason TEXT
        )
    """)
    conn.commit()
    conn.close()
    return db_path


class TestDashboardMonitoring:

    def test_get_db_path(self, monkeypatch):
        mock_user_data_dir = Path("/tmp/user_data")
        monkeypatch.setattr(monitoring, "USER_DATA_DIR", mock_user_data_dir)

        # Test exchange normalization
        assert (
            get_db_path("Strat", "binanceus", "paper")
            == mock_user_data_dir / "paper-Strat-binance-us.sqlite"
        )
        assert (
            get_db_path("Strat", "binance-us", "paper")
            == mock_user_data_dir / "paper-Strat-binance-us.sqlite"
        )
        assert (
            get_db_path("Strat", "kraken", "live")
            == mock_user_data_dir / "live-Strat-kraken.sqlite"
        )

    def test_query_trades_empty(self, test_db):
        trades = query_trades(test_db)
        assert trades == []

    def test_query_trades_missing_file(self, tmp_path):
        assert query_trades(tmp_path / "missing.sqlite") == []

    def test_query_trades_success(self, test_db):
        conn = sqlite3.connect(test_db)
        cursor = conn.cursor()
        now = datetime.now().isoformat()
        cursor.execute(
            """
            INSERT INTO trades VALUES (
                'BTC/USDT', 'Strat', 'kraken', ?, ?, 50000.0, 51000.0, 0.1, 5000.0, 100.0, 2.0, 0, 'roi'
            )
        """,
            (now, now),
        )
        conn.commit()
        conn.close()

        trades = query_trades(test_db)
        assert len(trades) == 1
        trade = trades[0]
        assert isinstance(trade, Trade)
        assert trade.pair == "BTC/USDT"
        assert trade.strategy == "Strat"
        assert trade.close_profit_abs == 100.0
        assert trade.is_open is False

    def test_query_open_positions(self, test_db):
        conn = sqlite3.connect(test_db)
        cursor = conn.cursor()
        now = datetime.now().isoformat()
        # One open, one closed
        cursor.execute(
            """
            INSERT INTO trades (pair, strategy, exchange, open_rate, amount, stake_amount, open_date, is_open)
            VALUES ('BTC/USDT', 'Strat', 'kraken', 50000.0, 0.1, 5000.0, ?, 1)
        """,
            (now,),
        )
        cursor.execute(
            """
            INSERT INTO trades (pair, strategy, exchange, open_rate, amount, stake_amount, open_date, is_open)
            VALUES ('ETH/USDT', 'Strat', 'kraken', 3000.0, 1.0, 3000.0, ?, 0)
        """,
            (now,),
        )
        conn.commit()
        conn.close()

        positions = query_open_positions(test_db)
        assert len(positions) == 1
        assert positions[0].pair == "BTC/USDT"
        assert isinstance(positions[0], Position)

    def test_query_pnl_summary(self, test_db):
        conn = sqlite3.connect(test_db)
        cursor = conn.cursor()
        # 2 closed trades: one win (100), one loss (-50)
        # 1 open trade
        cursor.execute(
            "INSERT INTO trades (close_profit_abs, is_open) VALUES (100.0, 0)"
        )
        cursor.execute(
            "INSERT INTO trades (close_profit_abs, is_open) VALUES (-50.0, 0)"
        )
        cursor.execute("INSERT INTO trades (is_open) VALUES (1)")
        conn.commit()
        conn.close()

        summary = query_pnl_summary(test_db)
        assert summary["total_profit"] == 50.0
        assert summary["total_trades"] == 3
        assert summary["win_rate"] == 50.0  # 1 win out of 2 closed
        assert summary["avg_profit"] == 25.0  # 50 / 2

    def test_query_pnl_summary_no_closed(self, test_db):
        conn = sqlite3.connect(test_db)
        cursor = conn.cursor()
        cursor.execute("INSERT INTO trades (is_open) VALUES (1)")
        conn.commit()
        conn.close()

        summary = query_pnl_summary(test_db)
        assert summary["total_profit"] == 0.0
        assert summary["total_trades"] == 1
        assert summary["win_rate"] == 0.0
        assert summary["avg_profit"] == 0.0
