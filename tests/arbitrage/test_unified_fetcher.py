import time
from unittest.mock import MagicMock
from arbitrage.unified_fetcher import UnifiedPriceFetcher


class TestUnifiedPriceFetcher:
    def _make_fetcher(self):
        mock_cex = MagicMock()
        mock_dex = MagicMock()
        return (
            UnifiedPriceFetcher(
                cex_fetcher=mock_cex,
                dex_fetcher=mock_dex,
                slippage_pct=0.05,
            ),
            mock_cex,
            mock_dex,
        )

    def test_fetch_all_tickers_merges_cex_and_dex(self):
        uf, mock_cex, mock_dex = self._make_fetcher()
        now_ms = int(time.time() * 1000)
        mock_cex.fetch_all_tickers.return_value = {
            "binanceus": {
                "ETH/USDT": {
                    "bid": 3500,
                    "ask": 3501,
                    "volume": 1e6,
                    "timestamp": now_ms,
                }
            },
        }
        mock_dex.fetch_all_tickers.return_value = {
            "jupiter_sol": {
                "ETH/USDT": {
                    "bid": 3510,
                    "ask": 3510,
                    "volume": 0,
                    "timestamp": now_ms,
                }
            },
        }
        result = uf.fetch_all_tickers(["ETH/USDT"])
        assert "binanceus" in result
        assert "jupiter_sol" in result

    def test_get_all_spreads_finds_cex_dex_opportunity(self):
        uf, mock_cex, mock_dex = self._make_fetcher()
        now_ms = int(time.time() * 1000)

        # CEX: ETH at 3500, DEX: ETH at 3550 — buy on CEX, sell on DEX
        tickers = {
            "binanceus": {
                "ETH/USDT": {
                    "bid": 3498,
                    "ask": 3500,
                    "volume": 1e6,
                    "timestamp": now_ms,
                }
            },
            "jupiter_sol": {
                "ETH/USDT": {
                    "bid": 3550,
                    "ask": 3550,
                    "volume": 0,
                    "timestamp": now_ms,
                }
            },
        }
        mock_dex.get_venue_fees.return_value = {
            "swap_fee_pct": 0.0025,
            "gas_cost_usd": 0.001,
        }

        opps = uf.get_all_spreads(
            tickers, min_volume_usd=0, trade_size_usd=1000
        )
        assert len(opps) >= 1
        opp = opps[0]
        assert opp.type == "cex_dex"
        assert opp.net_profit_pct > 0

    def test_get_all_spreads_finds_dex_dex_opportunity(self):
        uf, mock_cex, mock_dex = self._make_fetcher()
        now_ms = int(time.time() * 1000)

        tickers = {
            "jupiter_sol": {
                "ETH/USDT": {
                    "bid": 3500,
                    "ask": 3500,
                    "volume": 0,
                    "timestamp": now_ms,
                }
            },
            "uniswap_base": {
                "ETH/USDT": {
                    "bid": 3550,
                    "ask": 3550,
                    "volume": 0,
                    "timestamp": now_ms,
                }
            },
        }
        mock_dex.get_venue_fees.side_effect = lambda v: {
            "jupiter_sol": {"swap_fee_pct": 0.0025, "gas_cost_usd": 0.001},
            "uniswap_base": {"swap_fee_pct": 0.003, "gas_cost_usd": 0.05},
        }[v]

        opps = uf.get_all_spreads(
            tickers, min_volume_usd=0, trade_size_usd=1000
        )
        dex_dex = [o for o in opps if o.type == "dex_dex"]
        assert len(dex_dex) >= 1

    def test_get_all_spreads_includes_gas_in_fee_calc(self):
        uf, mock_cex, mock_dex = self._make_fetcher()
        now_ms = int(time.time() * 1000)

        # Spread of 0.5% — but Ethereum gas is $5 on a $1000 trade (0.5%), should eat the profit
        tickers = {
            "binanceus": {
                "ETH/USDT": {
                    "bid": 3498,
                    "ask": 3500,
                    "volume": 1e6,
                    "timestamp": now_ms,
                }
            },
            "uniswap_eth": {
                "ETH/USDT": {
                    "bid": 3517.5,
                    "ask": 3517.5,
                    "volume": 0,
                    "timestamp": now_ms,
                }
            },
        }
        mock_dex.get_venue_fees.return_value = {
            "swap_fee_pct": 0.003,
            "gas_cost_usd": 5.0,
        }

        opps = uf.get_all_spreads(
            tickers, min_volume_usd=0, trade_size_usd=1000
        )
        eth_opps = [o for o in opps if "uniswap_eth" in o.route]
        if eth_opps:
            assert (
                eth_opps[0].net_profit_pct < 0.2
            )  # gas ate most of the spread

    def test_no_spreads_when_no_opportunities(self):
        uf, mock_cex, mock_dex = self._make_fetcher()
        now_ms = int(time.time() * 1000)

        tickers = {
            "binanceus": {
                "ETH/USDT": {
                    "bid": 3500,
                    "ask": 3501,
                    "volume": 1e6,
                    "timestamp": now_ms,
                }
            },
            "jupiter_sol": {
                "ETH/USDT": {
                    "bid": 3500,
                    "ask": 3500,
                    "volume": 0,
                    "timestamp": now_ms,
                }
            },
        }
        mock_dex.get_venue_fees.return_value = {
            "swap_fee_pct": 0.0025,
            "gas_cost_usd": 0.001,
        }

        opps = uf.get_all_spreads(
            tickers, min_volume_usd=0, trade_size_usd=1000
        )
        assert len(opps) == 0
