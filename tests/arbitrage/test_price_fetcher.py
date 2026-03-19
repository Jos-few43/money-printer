import pytest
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
