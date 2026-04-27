import time
import pytest
from unittest.mock import AsyncMock, patch, MagicMock
from arbitrage.dex.jupiter import JupiterFetcher


class TestJupiterFetcher:
    def test_init(self):
        fetcher = JupiterFetcher()
        assert fetcher.api_url == "https://api.jup.ag/price/v3"

    def test_parse_response_returns_normalized_tickers(self):
        fetcher = JupiterFetcher()
        raw = {
            "data": {
                "So11111111111111111111111111111111111111112": {
                    "id": "So11111111111111111111111111111111111111112",
                    "type": "derivedPrice",
                    "price": "138.50",
                },
                "7vfCXTUXx5WJV5JADk17DUJ4ksgau7utNKj4b963voxs": {
                    "id": "7vfCXTUXx5WJV5JADk17DUJ4ksgau7utNKj4b963voxs",
                    "type": "derivedPrice",
                    "price": "3500.00",
                },
            },
            "timeTaken": 0.003,
        }
        pairs = ["SOL/USDT", "ETH/USDT"]
        result = fetcher.parse_response(raw, pairs)

        assert "SOL/USDT" in result
        assert result["SOL/USDT"]["bid"] == pytest.approx(138.50)
        assert result["SOL/USDT"]["ask"] == pytest.approx(138.50)
        assert result["SOL/USDT"]["volume"] == 0
        assert result["SOL/USDT"]["timestamp"] > 0

        assert "ETH/USDT" in result
        assert result["ETH/USDT"]["bid"] == pytest.approx(3500.00)

    def test_parse_response_skips_missing_tokens(self):
        fetcher = JupiterFetcher()
        raw = {"data": {}, "timeTaken": 0.001}
        result = fetcher.parse_response(raw, ["SOL/USDT"])
        assert result == {}

    def test_get_mint_for_pair(self):
        fetcher = JupiterFetcher()
        mint = fetcher.get_mint_for_pair("SOL/USDT")
        assert mint == "So11111111111111111111111111111111111111112"

    def test_get_mint_returns_none_for_unknown(self):
        fetcher = JupiterFetcher()
        mint = fetcher.get_mint_for_pair("DOGE/USDT")
        assert mint is None

    def test_fetch_tickers_calls_api(self):
        fetcher = JupiterFetcher()
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "data": {
                "So11111111111111111111111111111111111111112": {
                    "id": "So11111111111111111111111111111111111111112",
                    "type": "derivedPrice",
                    "price": "138.50",
                },
            },
            "timeTaken": 0.003,
        }

        with patch(
            "arbitrage.dex.jupiter.httpx.get", return_value=mock_response
        ) as mock_get:
            result = fetcher.fetch_tickers(["SOL/USDT"])
            mock_get.assert_called_once()
            assert "SOL/USDT" in result
