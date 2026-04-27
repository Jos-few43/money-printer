import time
from unittest.mock import MagicMock
from arbitrage.price_fetcher import PriceFetcher, ArbOpportunity


class TestArbOpportunity:
    def test_fields(self):
        opp = ArbOpportunity(
            timestamp=1710000000.0,
            type="cross",
            route="BTC/USDT:binanceus->bybit",
            spread_pct=0.45,
            net_profit_pct=0.15,
            volume_usd=50000.0,
            exchange_a="binanceus",
            exchange_b="bybit",
        )
        assert opp.type == "cross"
        assert opp.net_profit_pct == 0.15


class TestPriceFetcherInit:
    def test_creates_ccxt_instances(self):
        pf = PriceFetcher(exchanges=["binanceus", "bybit", "kraken"])
        assert len(pf.exchanges) == 3
        assert "binanceus" in pf.exchanges
        assert "bybit" in pf.exchanges
        assert "kraken" in pf.exchanges

    def test_default_fees(self):
        pf = PriceFetcher(exchanges=["binanceus"])
        assert pf.fees["binanceus"]["taker"] == 0.001


def _mock_fetcher(exchange_names=None):
    if exchange_names is None:
        exchange_names = ["binanceus", "bybit"]
    pf = PriceFetcher.__new__(PriceFetcher)
    pf.exchanges = {}
    pf.fees = {}
    pf.slippage_pct = 0.0005  # 0.05%
    for name in exchange_names:
        mock_ex = MagicMock()
        pf.exchanges[name] = mock_ex
        pf.fees[name] = {"maker": 0.001, "taker": 0.001}
    return pf


class TestFetchAllTickers:
    def test_returns_tickers_per_exchange(self):
        pf = _mock_fetcher()
        now_ms = int(time.time() * 1000)
        pf.exchanges["binanceus"].fetch_tickers.return_value = {
            "BTC/USDT": {
                "bid": 60000,
                "ask": 60010,
                "quoteVolume": 1000000,
                "timestamp": now_ms,
            },
        }
        pf.exchanges["bybit"].fetch_tickers.return_value = {
            "BTC/USDT": {
                "bid": 60050,
                "ask": 60060,
                "quoteVolume": 2000000,
                "timestamp": now_ms,
            },
        }
        result = pf.fetch_all_tickers(["BTC/USDT"])
        assert "binanceus" in result
        assert "bybit" in result
        assert result["binanceus"]["BTC/USDT"]["bid"] == 60000

    def test_skips_exchange_on_timeout(self):
        pf = _mock_fetcher()
        now_ms = int(time.time() * 1000)
        pf.exchanges["binanceus"].fetch_tickers.side_effect = Exception(
            "timeout"
        )
        pf.exchanges["binanceus"].fetch_ticker.side_effect = Exception(
            "timeout"
        )
        pf.exchanges["bybit"].fetch_tickers.return_value = {
            "BTC/USDT": {
                "bid": 60050,
                "ask": 60060,
                "quoteVolume": 2000000,
                "timestamp": now_ms,
            },
        }
        result = pf.fetch_all_tickers(["BTC/USDT"])
        assert "binanceus" not in result
        assert "bybit" in result

    def test_discards_stale_tickers(self):
        pf = _mock_fetcher()
        old_ts = int((time.time() - 60) * 1000)  # 60 seconds ago
        pf.exchanges["binanceus"].fetch_tickers.return_value = {
            "BTC/USDT": {
                "bid": 60000,
                "ask": 60010,
                "quoteVolume": 100000,
                "timestamp": old_ts,
            },
        }
        pf.exchanges["bybit"].fetch_tickers.return_value = {}
        result = pf.fetch_all_tickers(["BTC/USDT"])
        assert "BTC/USDT" not in result.get("binanceus", {})


class TestCrossExchangeSpreads:
    def test_finds_profitable_spread(self):
        pf = _mock_fetcher()
        tickers = {
            "binanceus": {
                "BTC/USDT": {
                    "bid": 60000,
                    "ask": 59800,
                    "volume": 1000000,
                    "timestamp": 1,
                }
            },
            "bybit": {
                "BTC/USDT": {
                    "bid": 60300,
                    "ask": 60100,
                    "volume": 2000000,
                    "timestamp": 1,
                }
            },
        }
        opps = pf.get_cross_exchange_spreads(tickers, min_volume_usd=0)
        assert len(opps) >= 1
        opp = opps[0]
        assert opp.type == "cross"
        assert opp.net_profit_pct > 0
        assert "binanceus" in opp.route
        assert "bybit" in opp.route

    def test_no_spread_when_fees_exceed(self):
        pf = _mock_fetcher()
        tickers = {
            "binanceus": {
                "BTC/USDT": {
                    "bid": 60000,
                    "ask": 59990,
                    "volume": 1000000,
                    "timestamp": 1,
                }
            },
            "bybit": {
                "BTC/USDT": {
                    "bid": 60010,
                    "ask": 60005,
                    "volume": 2000000,
                    "timestamp": 1,
                }
            },
        }
        opps = pf.get_cross_exchange_spreads(tickers, min_volume_usd=0)
        assert len(opps) == 0

    def test_volume_filter(self):
        pf = _mock_fetcher()
        tickers = {
            "binanceus": {
                "BTC/USDT": {
                    "bid": 60000,
                    "ask": 59800,
                    "volume": 500,
                    "timestamp": 1,
                }
            },
            "bybit": {
                "BTC/USDT": {
                    "bid": 60300,
                    "ask": 60100,
                    "volume": 2000000,
                    "timestamp": 1,
                }
            },
        }
        opps = pf.get_cross_exchange_spreads(tickers, min_volume_usd=10000)
        assert len(opps) == 0


class TestTriangularArbitrage:
    def test_finds_triangular_opportunity(self):
        pf = _mock_fetcher()
        pf.fees = {"binanceus": {"maker": 0.001, "taker": 0.001}}
        pf.slippage_pct = 0.0005

        # USDT -> BTC -> ETH -> USDT
        # Buy BTC/USDT at ask=60000, buy ETH/BTC at ask=0.05, sell ETH/USDT at bid=3100
        # Product = (1/60000) * (1/0.05) * 3100 = 1.0333
        tickers = {
            "BTC/USDT": {
                "bid": 59990,
                "ask": 60000,
                "volume": 5000000,
                "timestamp": 1,
            },
            "ETH/BTC": {
                "bid": 0.0499,
                "ask": 0.05,
                "volume": 100000,
                "timestamp": 1,
            },
            "ETH/USDT": {
                "bid": 3100,
                "ask": 3105,
                "volume": 2000000,
                "timestamp": 1,
            },
        }
        opps = pf.get_triangular_opportunities(
            tickers, "binanceus", min_volume_usd=0
        )
        assert len(opps) >= 1
        opp = opps[0]
        assert opp.type == "triangular"
        assert opp.net_profit_pct > 0
        assert "USDT" in opp.route

    def test_no_opportunity_when_unprofitable(self):
        pf = _mock_fetcher()
        pf.fees = {"binanceus": {"maker": 0.001, "taker": 0.001}}
        pf.slippage_pct = 0.0005

        tickers = {
            "BTC/USDT": {
                "bid": 60000,
                "ask": 60000,
                "volume": 5000000,
                "timestamp": 1,
            },
            "ETH/BTC": {
                "bid": 0.05,
                "ask": 0.05,
                "volume": 100000,
                "timestamp": 1,
            },
            "ETH/USDT": {
                "bid": 3000,
                "ask": 3000,
                "volume": 2000000,
                "timestamp": 1,
            },
        }
        opps = pf.get_triangular_opportunities(
            tickers, "binanceus", min_volume_usd=0
        )
        assert len(opps) == 0
