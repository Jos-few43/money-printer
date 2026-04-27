"""
Integration test: verify the full DEX pipeline wires up correctly.

Does NOT make real network calls — all external I/O is mocked.
Tests the full flow: DexPriceFetcher → UnifiedPriceFetcher → spreads.
"""

import time
from unittest.mock import MagicMock
from arbitrage.price_fetcher import PriceFetcher
from arbitrage.dex_price_fetcher import DexPriceFetcher
from arbitrage.unified_fetcher import UnifiedPriceFetcher


class TestDexIntegrationSmoke:
    def test_full_pipeline_cex_dex_spread(self):
        """CEX has ETH at 3500, Jupiter has ETH at 3550 → should find cex_dex opportunity."""
        now_ms = int(time.time() * 1000)

        mock_cex = MagicMock(spec=PriceFetcher)
        mock_cex.fetch_all_tickers.return_value = {
            "binanceus": {
                "ETH/USDT": {
                    "bid": 3498,
                    "ask": 3500,
                    "volume": 1e6,
                    "timestamp": now_ms,
                },
                "BTC/USDT": {
                    "bid": 60000,
                    "ask": 60010,
                    "volume": 5e6,
                    "timestamp": now_ms,
                },
            },
        }

        mock_dex = MagicMock(spec=DexPriceFetcher)
        mock_dex.fetch_all_tickers.return_value = {
            "jupiter_sol": {
                "ETH/USDT": {
                    "bid": 3550,
                    "ask": 3550,
                    "volume": 0,
                    "timestamp": now_ms,
                },
                "BTC/USDT": {
                    "bid": 60010,
                    "ask": 60010,
                    "volume": 0,
                    "timestamp": now_ms,
                },
            },
        }
        mock_dex.get_venue_fees.return_value = {
            "swap_fee_pct": 0.0025,
            "gas_cost_usd": 0.001,
        }

        uf = UnifiedPriceFetcher(
            cex_fetcher=mock_cex, dex_fetcher=mock_dex, slippage_pct=0.05
        )

        tickers = uf.fetch_all_tickers(["ETH/USDT", "BTC/USDT"])
        assert "binanceus" in tickers
        assert "jupiter_sol" in tickers

        opps = uf.get_all_spreads(
            tickers, min_volume_usd=0, trade_size_usd=1000
        )

        eth_opps = [o for o in opps if "ETH" in o.route]
        assert len(eth_opps) >= 1
        assert eth_opps[0].type == "cex_dex"
        assert eth_opps[0].net_profit_pct > 0

    def test_full_pipeline_dex_dex_spread(self):
        """Jupiter has ETH at 3500, Uniswap Base has ETH at 3560 → dex_dex."""
        now_ms = int(time.time() * 1000)

        mock_cex = MagicMock(spec=PriceFetcher)
        mock_cex.fetch_all_tickers.return_value = {}

        mock_dex = MagicMock(spec=DexPriceFetcher)
        mock_dex.fetch_all_tickers.return_value = {
            "jupiter_sol": {
                "ETH/USDT": {
                    "bid": 3500,
                    "ask": 3500,
                    "volume": 0,
                    "timestamp": now_ms,
                },
            },
            "uniswap_base": {
                "ETH/USDT": {
                    "bid": 3560,
                    "ask": 3560,
                    "volume": 0,
                    "timestamp": now_ms,
                },
            },
        }
        mock_dex.get_venue_fees.side_effect = lambda v: {
            "jupiter_sol": {"swap_fee_pct": 0.0025, "gas_cost_usd": 0.001},
            "uniswap_base": {"swap_fee_pct": 0.003, "gas_cost_usd": 0.05},
        }[v]

        uf = UnifiedPriceFetcher(
            cex_fetcher=mock_cex, dex_fetcher=mock_dex, slippage_pct=0.05
        )
        tickers = uf.fetch_all_tickers(["ETH/USDT"])
        opps = uf.get_all_spreads(
            tickers, min_volume_usd=0, trade_size_usd=1000
        )

        dex_dex = [o for o in opps if o.type == "dex_dex"]
        assert len(dex_dex) >= 1
        assert dex_dex[0].net_profit_pct > 0

    def test_graceful_degradation_when_dex_fails(self):
        """If DEX fetcher fails, CEX spreads still work."""
        now_ms = int(time.time() * 1000)

        mock_cex = MagicMock(spec=PriceFetcher)
        mock_cex.fetch_all_tickers.return_value = {
            "binanceus": {
                "ETH/USDT": {
                    "bid": 3498,
                    "ask": 3500,
                    "volume": 1e6,
                    "timestamp": now_ms,
                }
            },
            "bybit": {
                "ETH/USDT": {
                    "bid": 3550,
                    "ask": 3555,
                    "volume": 1e6,
                    "timestamp": now_ms,
                }
            },
        }

        mock_dex = MagicMock(spec=DexPriceFetcher)
        mock_dex.fetch_all_tickers.return_value = {}

        uf = UnifiedPriceFetcher(
            cex_fetcher=mock_cex, dex_fetcher=mock_dex, slippage_pct=0.05
        )
        tickers = uf.fetch_all_tickers(["ETH/USDT"])
        assert "binanceus" in tickers
        assert "bybit" in tickers

        opps = uf.get_all_spreads(
            tickers, min_volume_usd=0, trade_size_usd=1000
        )
        cex_cex = [o for o in opps if o.type == "cex_cex"]
        assert len(cex_cex) >= 1
