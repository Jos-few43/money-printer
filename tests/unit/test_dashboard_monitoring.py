import sys
import sqlite3
from pathlib import Path
from datetime import datetime
from unittest.mock import MagicMock
import pytest

# Mock dependencies before importing the module under test
mock_st = MagicMock()


def mock_cache_data(*args, **kwargs):
    return lambda f: f


mock_st.cache_data = mock_cache_data
sys.modules["streamlit"] = mock_st
sys.modules["streamlit_autorefresh"] = MagicMock()
sys.modules["plotly"] = MagicMock()
sys.modules["plotly.graph_objects"] = MagicMock()
sys.modules["plotly.express"] = MagicMock()
sys.modules["pandas"] = MagicMock()
sys.modules["psutil"] = MagicMock()
sys.modules["httpx"] = MagicMock()

# Now import the functions to test
import dashboard.monitoring as monitoring  # noqa: E402
from dashboard.monitoring import (  # noqa: E402
    get_db_path,
    query_trades,
    query_open_positions,
    query_pnl_summary,
)


@pytest.fixture
def test_db(tmp_path):
    db_path = tmp_path / "test.sqlite"
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()
    cursor.execute(
        "CREATE TABLE trades (pair TEXT, strategy TEXT, exchange TEXT, "
        "open_date TEXT, close_date TEXT, open_rate REAL, close_rate REAL, "
        "amount REAL, stake_amount REAL, close_profit_abs REAL, "
        "close_profit REAL, is_open INTEGER, exit_reason TEXT)"
    )
    conn.commit()
    conn.close()
    return db_path


class TestDashboardMonitoring:

    def test_get_db_path(self, monkeypatch):
        mock_user_data_dir = Path("/tmp/user_data")
        monkeypatch.setattr(monitoring, "USER_DATA_DIR", mock_user_data_dir)

        # Test exchange normalization
        p1 = get_db_path("S", "binanceus", "p")
        assert p1 == mock_user_data_dir / "p-S-binance-us.sqlite"
        p2 = get_db_path("S", "kraken", "l")
        assert p2 == mock_user_data_dir / "l-S-kraken.sqlite"

    def test_query_trades_empty(self, test_db):
        assert query_trades(test_db) == []

    def test_query_trades_missing_file(self, tmp_path):
        assert query_trades(tmp_path / "m.sqlite") == []

    def test_query_trades_success(self, test_db):
        conn = sqlite3.connect(test_db)
        now = datetime.now().isoformat()
        conn.execute(
            'INSERT INTO trades VALUES ("BTC/USDT", "S", "k", ?, ?, '
            '5.0, 5.1, 0.1, 5.0, 1.0, 2.0, 0, "r")',
            (now, now),
        )
        conn.commit()
        conn.close()

        trades = query_trades(test_db)
        assert len(trades) == 1
        assert trades[0].pair == "BTC/USDT"

    def test_query_open_positions(self, test_db):
        conn = sqlite3.connect(test_db)
        now = datetime.now().isoformat()
        conn.execute(
            "INSERT INTO trades (pair, is_open, open_date) "
            'VALUES ("BTC/USDT", 1, ?)',
            (now,),
        )
        conn.commit()
        conn.close()

        positions = query_open_positions(test_db)
        assert len(positions) == 1
        assert positions[0].pair == "BTC/USDT"

    def test_query_pnl_summary(self, test_db):
        conn = sqlite3.connect(test_db)
        conn.execute(
            "INSERT INTO trades (close_profit_abs, is_open) VALUES (10.0, 0)"
        )
        conn.execute(
            "INSERT INTO trades (close_profit_abs, is_open) VALUES (-5.0, 0)"
        )
        conn.execute("INSERT INTO trades (is_open) VALUES (1)")
        conn.commit()
        conn.close()

        summary = query_pnl_summary(test_db)
        assert summary["total_profit"] == 5.0
        assert summary["win_rate"] == 50.0
