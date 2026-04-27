import time
import pytest
from unittest.mock import MagicMock, patch
from arbitrage.dex_price_fetcher import DexPriceFetcher


class TestDexPriceFetcher:
    def _mock_fetcher(self):
        """Create a DexPriceFetcher with mocked chain fetchers."""
        with patch(
            "arbitrage.dex_price_fetcher.JupiterFetcher"
        ) as MockJup, patch(
            "arbitrage.dex_price_fetcher.UniswapFetcher"
        ) as MockUni:

            mock_jup = MagicMock()
            MockJup.return_value = mock_jup
            mock_jup.swap_fee_pct = 0.0025
            mock_jup.gas_cost_usd = 0.001

            fetcher = DexPriceFetcher(
                chains=["solana"],
                rpc_config={
                    "solana": {
                        "jupiter_api_url": "https://api.jup.ag/price/v2"
                    }
                },
            )
            return fetcher, mock_jup

    def test_init_solana_only(self):
        fetcher, mock_jup = self._mock_fetcher()
        assert "jupiter_sol" in fetcher.chain_fetchers

    def test_fetch_all_tickers_merges_venues(self):
        fetcher, mock_jup = self._mock_fetcher()
        now_ms = int(time.time() * 1000)
        mock_jup.fetch_tickers.return_value = {
            "SOL/USDT": {
                "bid": 138.5,
                "ask": 138.5,
                "volume": 0,
                "timestamp": now_ms,
            },
        }
        result = fetcher.fetch_all_tickers(["SOL/USDT"])
        assert "jupiter_sol" in result
        assert result["jupiter_sol"]["SOL/USDT"]["bid"] == 138.5

    def test_fetch_all_tickers_skips_failed_chain(self):
        fetcher, mock_jup = self._mock_fetcher()
        mock_jup.fetch_tickers.side_effect = Exception("API down")
        result = fetcher.fetch_all_tickers(["SOL/USDT"])
        assert result == {}

    def test_get_venue_fees_returns_correct_structure(self):
        fetcher, _ = self._mock_fetcher()
        fees = fetcher.get_venue_fees("jupiter_sol")
        assert "swap_fee_pct" in fees
        assert "gas_cost_usd" in fees
        assert fees["swap_fee_pct"] == 0.0025
        assert fees["gas_cost_usd"] == pytest.approx(0.001)
