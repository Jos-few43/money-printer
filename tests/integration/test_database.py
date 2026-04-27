"""
Integration tests for database connections and queries.

Tests for:
- SQLite database initialization
- Trade table operations
- Signal table operations
- Query performance
- Transaction handling
"""

import sqlite3
from datetime import datetime, timedelta
from pathlib import Path


class TestDatabaseInitialization:
    def test_database_creates_successfully(self, temp_db):
        assert Path(temp_db).exists()

    def test_tables_created_on_init(self, db_connection):
        cursor = db_connection.cursor()
        cursor.execute("SELECT name FROM sqlite_master WHERE type='table'")
        tables = [row[0] for row in cursor.fetchall()]
        assert "trades" in tables
        assert "signals" in tables

    def test_trades_table_schema(self, db_connection):
        cursor = db_connection.cursor()
        cursor.execute("PRAGMA table_info(trades)")
        columns = {row[1]: row[2] for row in cursor.fetchall()}
        assert "id" in columns
        assert "pair" in columns
        assert "exchange" in columns
        assert "side" in columns
        assert "amount" in columns
        assert "price" in columns
        assert "timestamp" in columns

    def test_signals_table_schema(self, db_connection):
        cursor = db_connection.cursor()
        cursor.execute("PRAGMA table_info(signals)")
        columns = {row[1]: row[2] for row in cursor.fetchall()}
        assert "id" in columns
        assert "pair" in columns
        assert "signal" in columns
        assert "score" in columns
        assert "timestamp" in columns


class TestTradeOperations:
    def test_insert_trade(self, db_connection):
        cursor = db_connection.cursor()
        cursor.execute(
            """
            INSERT INTO trades (pair, exchange, side, amount, price, timestamp)
            VALUES (?, ?, ?, ?, ?, ?)
        """,
            (
                "BTC/USDT",
                "binanceus",
                "buy",
                0.1,
                50000.0,
                datetime.utcnow().isoformat(),
            ),
        )
        db_connection.commit()
        assert cursor.lastrowid > 0

    def test_insert_trade_with_profit(self, db_connection):
        cursor = db_connection.cursor()
        cursor.execute(
            """
            INSERT INTO trades (pair, exchange, side, amount, price, timestamp, profit, open_rate, close_rate)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
            (
                "BTC/USDT",
                "binanceus",
                "sell",
                0.1,
                51000.0,
                datetime.utcnow().isoformat(),
                100.0,
                50000.0,
                51000.0,
            ),
        )
        db_connection.commit()
        assert cursor.lastrowid > 0

    def test_query_trades_by_pair(self, db_connection):
        cursor = db_connection.cursor()
        for i in range(3):
            cursor.execute(
                """
                INSERT INTO trades (pair, exchange, side, amount, price, timestamp)
                VALUES (?, ?, ?, ?, ?, ?)
            """,
                (
                    "BTC/USDT" if i < 2 else "ETH/USDT",
                    "binanceus",
                    "buy",
                    0.1,
                    50000.0 + i * 100,
                    datetime.utcnow().isoformat(),
                ),
            )
        db_connection.commit()

        cursor.execute("SELECT * FROM trades WHERE pair = ?", ("BTC/USDT",))
        btc_trades = cursor.fetchall()
        assert len(btc_trades) == 2

    def test_query_trades_by_exchange(self, db_connection):
        cursor = db_connection.cursor()
        cursor.execute(
            """
            INSERT INTO trades (pair, exchange, side, amount, price, timestamp)
            VALUES (?, ?, ?, ?, ?, ?)
        """,
            (
                "BTC/USDT",
                "binanceus",
                "buy",
                0.1,
                50000.0,
                datetime.utcnow().isoformat(),
            ),
        )
        cursor.execute(
            """
            INSERT INTO trades (pair, exchange, side, amount, price, timestamp)
            VALUES (?, ?, ?, ?, ?, ?)
        """,
            (
                "BTC/USDT",
                "kraken",
                "buy",
                0.1,
                50000.0,
                datetime.utcnow().isoformat(),
            ),
        )
        db_connection.commit()

        cursor.execute(
            "SELECT * FROM trades WHERE exchange = ?", ("binanceus",)
        )
        binance_trades = cursor.fetchall()
        assert len(binance_trades) == 1

    def test_query_trades_by_time_range(self, db_connection):
        cursor = db_connection.cursor()
        now = datetime.utcnow()
        for i in range(5):
            ts = (now - timedelta(hours=i)).isoformat()
            cursor.execute(
                """
                INSERT INTO trades (pair, exchange, side, amount, price, timestamp)
                VALUES (?, ?, ?, ?, ?, ?)
            """,
                ("BTC/USDT", "binanceus", "buy", 0.1, 50000.0, ts),
            )
        db_connection.commit()

        start_time = (now - timedelta(hours=2)).isoformat()
        end_time = now.isoformat()
        cursor.execute(
            """
            SELECT * FROM trades WHERE timestamp BETWEEN ? AND ?
        """,
            (start_time, end_time),
        )
        recent_trades = cursor.fetchall()
        assert len(recent_trades) == 3

    def test_update_trade_profit(self, db_connection):
        cursor = db_connection.cursor()
        cursor.execute(
            """
            INSERT INTO trades (pair, exchange, side, amount, price, timestamp)
            VALUES (?, ?, ?, ?, ?, ?)
        """,
            (
                "BTC/USDT",
                "binanceus",
                "buy",
                0.1,
                50000.0,
                datetime.utcnow().isoformat(),
            ),
        )
        db_connection.commit()
        trade_id = cursor.lastrowid

        cursor.execute(
            """
            UPDATE trades SET profit = ?, close_rate = ? WHERE id = ?
        """,
            (100.0, 51000.0, trade_id),
        )
        db_connection.commit()

        cursor.execute(
            "SELECT profit, close_rate FROM trades WHERE id = ?", (trade_id,)
        )
        row = cursor.fetchone()
        assert row[0] == 100.0
        assert row[1] == 51000.0

    def test_delete_trade(self, db_connection):
        cursor = db_connection.cursor()
        cursor.execute(
            """
            INSERT INTO trades (pair, exchange, side, amount, price, timestamp)
            VALUES (?, ?, ?, ?, ?, ?)
        """,
            (
                "BTC/USDT",
                "binanceus",
                "buy",
                0.1,
                50000.0,
                datetime.utcnow().isoformat(),
            ),
        )
        db_connection.commit()
        trade_id = cursor.lastrowid

        cursor.execute("DELETE FROM trades WHERE id = ?", (trade_id,))
        db_connection.commit()

        cursor.execute("SELECT * FROM trades WHERE id = ?", (trade_id,))
        assert cursor.fetchone() is None


class TestSignalOperations:
    def test_insert_signal(self, db_connection):
        cursor = db_connection.cursor()
        cursor.execute(
            """
            INSERT INTO signals (pair, signal, score, timestamp)
            VALUES (?, ?, ?, ?)
        """,
            ("BTC/USDT", "buy", 0.85, datetime.utcnow().isoformat()),
        )
        db_connection.commit()
        assert cursor.lastrowid > 0

    def test_query_signals_by_pair(self, db_connection):
        cursor = db_connection.cursor()
        for signal_type in ["buy", "sell", "neutral"]:
            cursor.execute(
                """
                INSERT INTO signals (pair, signal, score, timestamp)
                VALUES (?, ?, ?, ?)
            """,
                ("BTC/USDT", signal_type, 0.5, datetime.utcnow().isoformat()),
            )
        db_connection.commit()

        cursor.execute(
            "SELECT * FROM signals WHERE pair = ? AND signal = ?",
            ("BTC/USDT", "buy"),
        )
        buy_signals = cursor.fetchall()
        assert len(buy_signals) == 1

    def test_query_signals_by_score_range(self, db_connection):
        cursor = db_connection.cursor()
        for score in [0.3, 0.5, 0.7, 0.9]:
            cursor.execute(
                """
                INSERT INTO signals (pair, signal, score, timestamp)
                VALUES (?, ?, ?, ?)
            """,
                ("BTC/USDT", "buy", score, datetime.utcnow().isoformat()),
            )
        db_connection.commit()

        cursor.execute("SELECT * FROM signals WHERE score >= ?", (0.7,))
        high_confidence = cursor.fetchall()
        assert len(high_confidence) == 2


class TestTransactionHandling:
    def test_rollback_on_error(self, temp_db):
        conn = sqlite3.connect(temp_db)
        cursor = conn.cursor()
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS trades (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                pair TEXT NOT NULL,
                exchange TEXT NOT NULL,
                side TEXT NOT NULL,
                amount REAL NOT NULL,
                price REAL NOT NULL,
                timestamp DATETIME DEFAULT CURRENT_TIMESTAMP
            )
        """)
        conn.commit()

        try:
            cursor.execute(
                """
                INSERT INTO trades (pair, exchange, side, amount, price)
                VALUES (?, ?, ?, ?, ?)
            """,
                ("BTC/USDT", "binanceus", "buy", 0.1, 50000.0),
            )
            cursor.execute(
                """
                INSERT INTO trades (pair, exchange, side, amount, price)
                VALUES (?, ?, ?, ?, ?)
            """,
                ("ETH/USDT", "binanceus", "buy", None, 3000.0),
            )
            conn.commit()
        except sqlite3.IntegrityError:
            conn.rollback()

        cursor.execute("SELECT COUNT(*) FROM trades")
        count = cursor.fetchone()[0]
        assert count == 0
        conn.close()

    def test_batch_insert(self, db_connection):
        cursor = db_connection.cursor()
        trades = [
            (
                "BTC/USDT",
                "binanceus",
                "buy",
                0.1,
                50000.0,
                datetime.utcnow().isoformat(),
            ),
            (
                "ETH/USDT",
                "binanceus",
                "buy",
                1.0,
                3000.0,
                datetime.utcnow().isoformat(),
            ),
            (
                "SOL/USDT",
                "binanceus",
                "buy",
                10.0,
                100.0,
                datetime.utcnow().isoformat(),
            ),
        ]
        cursor.executemany(
            """
            INSERT INTO trades (pair, exchange, side, amount, price, timestamp)
            VALUES (?, ?, ?, ?, ?, ?)
        """,
            trades,
        )
        db_connection.commit()

        cursor.execute("SELECT COUNT(*) FROM trades")
        count = cursor.fetchone()[0]
        assert count == 3


class TestQueryPerformance:
    def test_index_on_pair(self, db_connection):
        cursor = db_connection.cursor()
        cursor.execute(
            "CREATE INDEX IF NOT EXISTS idx_trades_pair ON trades(pair)"
        )
        db_connection.commit()
        cursor.execute("PRAGMA index_list(trades)")
        indexes = cursor.fetchall()
        index_names = [idx[1] for idx in indexes]
        assert "idx_trades_pair" in index_names

    def test_index_on_timestamp(self, db_connection):
        cursor = db_connection.cursor()
        cursor.execute(
            "CREATE INDEX IF NOT EXISTS idx_trades_timestamp ON trades(timestamp)"
        )
        db_connection.commit()
        cursor.execute("PRAGMA index_list(trades)")
        indexes = cursor.fetchall()
        index_names = [idx[1] for idx in indexes]
        assert "idx_trades_timestamp" in index_names

    def test_query_with_index(self, db_connection):
        cursor = db_connection.cursor()
        cursor.execute(
            "CREATE INDEX IF NOT EXISTS idx_trades_pair ON trades(pair)"
        )
        db_connection.commit()

        for i in range(100):
            cursor.execute(
                """
                INSERT INTO trades (pair, exchange, side, amount, price, timestamp)
                VALUES (?, ?, ?, ?, ?, ?)
            """,
                (
                    f"COIN{i % 5}/USDT",
                    "binanceus",
                    "buy",
                    0.1,
                    50000.0 + i,
                    datetime.utcnow().isoformat(),
                ),
            )
        db_connection.commit()

        import time

        start = time.time()
        cursor.execute("SELECT * FROM trades WHERE pair = ?", ("COIN0/USDT",))
        results = cursor.fetchall()
        elapsed = time.time() - start
        assert len(results) == 20
        assert elapsed < 0.1


class TestDatabaseConcurrency:
    def test_multiple_connections(self, temp_db):
        conn1 = sqlite3.connect(temp_db)
        conn2 = sqlite3.connect(temp_db)

        cursor1 = conn1.cursor()
        cursor2 = conn2.cursor()

        cursor1.execute(
            """
            INSERT INTO trades (pair, exchange, side, amount, price, timestamp)
            VALUES (?, ?, ?, ?, ?, ?)
        """,
            (
                "BTC/USDT",
                "binanceus",
                "buy",
                0.1,
                50000.0,
                datetime.utcnow().isoformat(),
            ),
        )
        conn1.commit()

        cursor2.execute("SELECT * FROM trades")
        trades = cursor2.fetchall()
        assert len(trades) == 1

        conn1.close()
        conn2.close()

    def test_connection_isolation(self, temp_db):
        conn1 = sqlite3.connect(temp_db)
        conn2 = sqlite3.connect(temp_db)

        cursor1 = conn1.cursor()
        cursor2 = conn2.cursor()

        cursor1.execute(
            """
            INSERT INTO trades (pair, exchange, side, amount, price, timestamp)
            VALUES (?, ?, ?, ?, ?, ?)
        """,
            (
                "BTC/USDT",
                "binanceus",
                "buy",
                0.1,
                50000.0,
                datetime.utcnow().isoformat(),
            ),
        )

        cursor2.execute("SELECT * FROM trades")
        trades_before = cursor2.fetchall()

        conn1.commit()

        cursor2.execute("SELECT * FROM trades")
        trades_after = cursor2.fetchall()

        assert len(trades_before) == 0
        assert len(trades_after) == 1

        conn1.close()
        conn2.close()
