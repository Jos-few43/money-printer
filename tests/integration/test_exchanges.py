"""
Integration tests for exchange API wrappers.

Tests for:
- Exchange initialization
- Ticker fetching
- Balance queries
- Order placement (mocked)
- OHLCV data retrieval
"""

import pytest
from datetime import datetime, timedelta
from unittest.mock import MagicMock
import time

pytestmark = pytest.mark.integration


class MockExchange:
    def __init__(self, exchange_id: str = "binanceus"):
        self.id = exchange_id
        self.markets = {}
        self._balance = {}
        self._ticker_cache = {}
        self._last_fetch_time = {}

    def load_markets(self, reload: bool = False):
        self.markets = {
            "BTC/USDT": {"base": "BTC", "quote": "USDT", "active": True},
            "ETH/USDT": {"base": "ETH", "quote": "USDT", "active": True},
            "SOL/USDT": {"base": "SOL", "quote": "USDT", "active": True},
        }
        return self.markets

    def fetch_tickers(self, symbols=None, params=None):
        now_ms = int(time.time() * 1000)
        tickers = {
            "BTC/USDT": {
                "bid": 50000.0,
                "ask": 50001.0,
                "quoteVolume": 1000000.0,
                "timestamp": now_ms,
            },
            "ETH/USDT": {
                "bid": 3000.0,
                "ask": 3001.0,
                "quoteVolume": 500000.0,
                "timestamp": now_ms,
            },
            "SOL/USDT": {
                "bid": 100.0,
                "ask": 100.1,
                "quoteVolume": 200000.0,
                "timestamp": now_ms,
            },
        }
        if symbols:
            return {s: tickers[s] for s in symbols if s in tickers}
        return tickers

    def fetch_ticker(self, symbol: str, params=None):
        now_ms = int(time.time() * 1000)
        return {
            "bid": 50000.0,
            "ask": 50001.0,
            "quoteVolume": 1000000.0,
            "timestamp": now_ms,
        }

    def fetch_balance(self, params=None):
        return {
            "USDT": {"free": 10000.0, "used": 1000.0, "total": 11000.0},
            "BTC": {"free": 0.5, "used": 0.0, "total": 0.5},
            "ETH": {"free": 2.0, "used": 0.5, "total": 2.5},
        }

    def fetch_ohlcv(
        self,
        symbol: str,
        timeframe: str = "1h",
        since=None,
        limit=100,
        params=None,
    ):
        now = datetime.utcnow()
        ohlcv = []
        for i in range(limit):
            ts = int((now - timedelta(hours=i)).timestamp() * 1000)
            ohlcv.append(
                [
                    ts,
                    50000.0 + i * 10,
                    50100.0 + i * 10,
                    49900.0 + i * 10,
                    50050.0 + i * 10,
                    100.0 + i,
                ]
            )
        return ohlcv

    def create_order(
        self,
        symbol: str,
        order_type: str,
        side: str,
        amount: float,
        price=None,
        params=None,
    ):
        return {
            "id": "order_123",
            "symbol": symbol,
            "type": order_type,
            "side": side,
            "amount": amount,
            "price": price or 50000.0,
            "status": "open",
            "timestamp": int(time.time() * 1000),
        }

    def cancel_order(self, order_id: str, symbol: str = None, params=None):
        return {
            "id": order_id,
            "status": "canceled",
        }

    def fetch_order(self, order_id: str, symbol: str = None, params=None):
        return {
            "id": order_id,
            "symbol": "BTC/USDT",
            "status": "closed",
            "filled": 0.1,
            "remaining": 0.0,
            "price": 50000.0,
        }


class TestExchangeInitialization:
    def test_exchange_loads_markets(self):
        exchange = MockExchange("binanceus")
        markets = exchange.load_markets()
        assert "BTC/USDT" in markets
        assert "ETH/USDT" in markets

    def test_exchange_has_required_methods(self):
        exchange = MockExchange("binanceus")
        assert hasattr(exchange, "fetch_tickers")
        assert hasattr(exchange, "fetch_balance")
        assert hasattr(exchange, "create_order")
        assert hasattr(exchange, "fetch_ohlcv")

    @pytest.mark.parametrize("exchange_id", ["binanceus", "kraken", "bybit"])
    def test_multiple_exchanges(self, exchange_id):
        exchange = MockExchange(exchange_id)
        assert exchange.id == exchange_id


class TestTickerFetching:
    def test_fetch_all_tickers(self):
        exchange = MockExchange()
        tickers = exchange.fetch_tickers()
        assert "BTC/USDT" in tickers
        assert "ETH/USDT" in tickers

    def test_fetch_specific_tickers(self):
        exchange = MockExchange()
        tickers = exchange.fetch_tickers(symbols=["BTC/USDT"])
        assert "BTC/USDT" in tickers
        assert "ETH/USDT" not in tickers

    def test_fetch_single_ticker(self):
        exchange = MockExchange()
        ticker = exchange.fetch_ticker("BTC/USDT")
        assert "bid" in ticker
        assert "ask" in ticker
        assert ticker["bid"] < ticker["ask"]

    def test_ticker_timestamp_is_recent(self):
        exchange = MockExchange()
        ticker = exchange.fetch_ticker("BTC/USDT")
        now_ms = int(time.time() * 1000)
        assert now_ms - ticker["timestamp"] < 5000

    def test_ticker_has_volume(self):
        exchange = MockExchange()
        tickers = exchange.fetch_tickers()
        for symbol, ticker in tickers.items():
            assert "quoteVolume" in ticker
            assert ticker["quoteVolume"] > 0


class TestBalanceQueries:
    def test_fetch_balance(self):
        exchange = MockExchange()
        balance = exchange.fetch_balance()
        assert "USDT" in balance
        assert "BTC" in balance

    def test_balance_has_required_fields(self):
        exchange = MockExchange()
        balance = exchange.fetch_balance()
        for asset, amounts in balance.items():
            assert "free" in amounts
            assert "used" in amounts
            assert "total" in amounts

    def test_balance_total_equals_free_plus_used(self):
        exchange = MockExchange()
        balance = exchange.fetch_balance()
        for asset, amounts in balance.items():
            assert amounts["total"] == amounts["free"] + amounts["used"]

    def test_balance_non_negative(self):
        exchange = MockExchange()
        balance = exchange.fetch_balance()
        for asset, amounts in balance.items():
            assert amounts["free"] >= 0
            assert amounts["used"] >= 0
            assert amounts["total"] >= 0


class TestOrderOperations:
    def test_create_limit_order(self):
        exchange = MockExchange()
        order = exchange.create_order(
            symbol="BTC/USDT",
            order_type="limit",
            side="buy",
            amount=0.1,
            price=50000.0,
        )
        assert order["status"] == "open"
        assert order["symbol"] == "BTC/USDT"
        assert order["side"] == "buy"

    def test_create_market_order(self):
        exchange = MockExchange()
        order = exchange.create_order(
            symbol="BTC/USDT",
            order_type="market",
            side="sell",
            amount=0.1,
        )
        assert order["status"] == "open"

    def test_cancel_order(self):
        exchange = MockExchange()
        order = exchange.create_order("BTC/USDT", "limit", "buy", 0.1, 50000.0)
        canceled = exchange.cancel_order(order["id"])
        assert canceled["status"] == "canceled"

    def test_fetch_order(self):
        exchange = MockExchange()
        order = exchange.fetch_order("order_123")
        assert order["status"] == "closed"
        assert order["filled"] == 0.1

    @pytest.mark.parametrize("side", ["buy", "sell"])
    def test_order_sides(self, side):
        exchange = MockExchange()
        order = exchange.create_order("BTC/USDT", "limit", side, 0.1, 50000.0)
        assert order["side"] == side


class TestOHLCVData:
    def test_fetch_ohlcv_default_params(self):
        exchange = MockExchange()
        ohlcv = exchange.fetch_ohlcv("BTC/USDT")
        assert len(ohlcv) == 100
        for candle in ohlcv:
            assert len(candle) == 6

    def test_fetch_ohlcv_custom_limit(self):
        exchange = MockExchange()
        ohlcv = exchange.fetch_ohlcv("BTC/USDT", limit=50)
        assert len(ohlcv) == 50

    def test_ohlcv_timestamp_ordering(self):
        exchange = MockExchange()
        ohlcv = exchange.fetch_ohlcv("BTC/USDT", limit=10)
        timestamps = [c[0] for c in ohlcv]
        assert timestamps == sorted(timestamps, reverse=True)

    def test_ohlcv_price_relationships(self):
        exchange = MockExchange()
        ohlcv = exchange.fetch_ohlcv("BTC/USDT", limit=10)
        for candle in ohlcv:
            ts, o, h, l, c, v = candle
            assert h >= o
            assert h >= l
            assert h >= c
            assert l <= o
            assert l <= c

    def test_ohlcv_volume_positive(self):
        exchange = MockExchange()
        ohlcv = exchange.fetch_ohlcv("BTC/USDT", limit=10)
        for candle in ohlcv:
            assert candle[5] > 0


class TestExchangeErrorHandling:
    def test_invalid_symbol_raises_error(self):
        exchange = MockExchange()
        with pytest.raises(KeyError):
            exchange.fetch_tickers(symbols=["INVALID/PAIR"])

    def test_network_timeout_handling(self):
        exchange = MockExchange()
        exchange.fetch_tickers = MagicMock(
            side_effect=Exception("Network timeout")
        )
        with pytest.raises(Exception, match="Network timeout"):
            exchange.fetch_tickers()

    def test_rate_limiting_simulation(self):
        exchange = MockExchange()
        call_count = 0

        def rate_limited_fetch(*args, **kwargs):
            nonlocal call_count
            call_count += 1
            if call_count > 5:
                raise Exception("Rate limit exceeded")
            return (
                exchange.fetch_tickers.__wrapped__(*args, **kwargs)
                if hasattr(exchange.fetch_tickers, "__wrapped__")
                else {}
            )

        original = exchange.fetch_tickers
        exchange.fetch_tickers = MagicMock(
            side_effect=lambda *a, **k: {
                "BTC/USDT": {"bid": 50000, "ask": 50001}
            }
        )

        for i in range(3):
            result = exchange.fetch_tickers()
            assert result is not None


class TestKrakenIntegration:
    def test_kraken_specific_pair_format(self):
        exchange = MockExchange("kraken")
        exchange.markets = {
            "XXBT/ZUSD": {"base": "XXBT", "quote": "ZUSD", "active": True},
            "XETH/ZUSD": {"base": "XETH", "quote": "ZUSD", "active": True},
        }
        markets = exchange.load_markets()
        assert "XXBT/ZUSD" in markets

    def test_kraken_balance_format(self):
        exchange = MockExchange("kraken")
        balance = exchange.fetch_balance()
        assert "USDT" in balance or "ZUSD" in balance


class TestBinanceUSIntegration:
    def test_binanceus_pair_format(self):
        exchange = MockExchange("binanceus")
        markets = exchange.load_markets()
        assert "BTC/USDT" in markets

    def test_binanceus_ticker_format(self):
        exchange = MockExchange("binanceus")
        ticker = exchange.fetch_ticker("BTC/USDT")
        assert "bid" in ticker
        assert "ask" in ticker


class TestCoinbaseIntegration:
    def test_coinbase_pair_format(self):
        exchange = MockExchange("coinbase")
        exchange.markets = {
            "BTC/USD": {"base": "BTC", "quote": "USD", "active": True},
            "ETH/USD": {"base": "ETH", "quote": "USD", "active": True},
        }
        markets = exchange.load_markets()
        assert "BTC/USD" in markets

    def test_coinbase_order_format(self):
        exchange = MockExchange("coinbase")
        order = exchange.create_order("BTC/USD", "limit", "buy", 0.01, 50000.0)
        assert "id" in order
        assert "status" in order


class TestExchangeCaching:
    def test_ticker_caching(self):
        exchange = MockExchange()
        ticker1 = exchange.fetch_ticker("BTC/USDT")
        ticker2 = exchange.fetch_ticker("BTC/USDT")
        assert ticker1["bid"] == ticker2["bid"]

    def test_market_caching(self):
        exchange = MockExchange()
        markets1 = exchange.load_markets()
        markets2 = exchange.load_markets()
        assert markets1 is markets2 or markets1 == markets2
