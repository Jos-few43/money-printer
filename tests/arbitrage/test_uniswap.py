import pytest
from unittest.mock import MagicMock, patch
from arbitrage.dex.uniswap import UniswapFetcher


class TestUniswapFetcher:
    def test_init_ethereum(self):
        with patch("arbitrage.dex.uniswap.Web3") as MockWeb3:
            mock_w3 = MagicMock()
            mock_w3.is_connected.return_value = True
            MockWeb3.return_value = mock_w3
            fetcher = UniswapFetcher(
                chain="ethereum",
                rpc_url="https://eth-mainnet.example.com",
                quoter_address="0x61fFE014bA17989E743c5F6cB21bF9697530B21e",
            )
            assert fetcher.chain == "ethereum"
            assert fetcher.swap_fee_pct == 0.003  # default 0.30%

    def test_init_base(self):
        with patch("arbitrage.dex.uniswap.Web3") as MockWeb3:
            mock_w3 = MagicMock()
            mock_w3.is_connected.return_value = True
            MockWeb3.return_value = mock_w3
            fetcher = UniswapFetcher(
                chain="base",
                rpc_url="https://base-mainnet.example.com",
                quoter_address="0x3d4e44Eb1374240CE5F1B871ab261CD16335B76a",
            )
            assert fetcher.chain == "base"

    def test_get_quote_amount_calls_contract(self):
        with patch("arbitrage.dex.uniswap.Web3") as MockWeb3:
            mock_w3 = MagicMock()
            mock_w3.is_connected.return_value = True
            MockWeb3.return_value = mock_w3

            fetcher = UniswapFetcher(
                chain="ethereum",
                rpc_url="https://eth-mainnet.example.com",
                quoter_address="0x61fFE014bA17989E743c5F6cB21bF9697530B21e",
            )

            mock_contract = MagicMock()
            fetcher.quoter_contract = mock_contract
            mock_contract.functions.quoteExactInputSingle.return_value.call.return_value = [
                3500_000000,  # 3500 USDT (6 decimals)
                0,
                0,
                150000,
            ]

            amount_out = fetcher.get_quote(
                token_in="0xC02aaA39b223FE8D0A0e5C4F27eAD9083C756Cc2",  # gitleaks:allow
                token_out="0xdAC17F958D2ee523a2206206994597C13D831ec7",  # gitleaks:allow
                amount_in=1_000000000000000000,
                pool_fee=500,
            )
            assert amount_out == 3500_000000
            mock_contract.functions.quoteExactInputSingle.assert_called_once()

    def test_fetch_tickers_returns_normalized_pairs(self):
        with patch("arbitrage.dex.uniswap.Web3") as MockWeb3:
            mock_w3 = MagicMock()
            mock_w3.is_connected.return_value = True
            MockWeb3.return_value = mock_w3

            fetcher = UniswapFetcher(
                chain="ethereum",
                rpc_url="https://eth-mainnet.example.com",
                quoter_address="0x61fFE014bA17989E743c5F6cB21bF9697530B21e",
            )

            fetcher.get_quote = MagicMock(return_value=3500_000000)

            result = fetcher.fetch_tickers(["ETH/USDT"])
            assert "ETH/USDT" in result
            assert result["ETH/USDT"]["bid"] == pytest.approx(3500.0)
            assert result["ETH/USDT"]["ask"] == pytest.approx(3500.0)

    def test_fetch_tickers_skips_unmapped_pairs(self):
        with patch("arbitrage.dex.uniswap.Web3") as MockWeb3:
            mock_w3 = MagicMock()
            mock_w3.is_connected.return_value = True
            MockWeb3.return_value = mock_w3

            fetcher = UniswapFetcher(
                chain="ethereum",
                rpc_url="https://eth-mainnet.example.com",
                quoter_address="0x61fFE014bA17989E743c5F6cB21bF9697530B21e",
            )

            result = fetcher.fetch_tickers(["DOGE/USDT"])
            assert result == {}

    def test_fetch_tickers_handles_rpc_error(self):
        with patch("arbitrage.dex.uniswap.Web3") as MockWeb3:
            mock_w3 = MagicMock()
            mock_w3.is_connected.return_value = True
            MockWeb3.return_value = mock_w3

            fetcher = UniswapFetcher(
                chain="ethereum",
                rpc_url="https://eth-mainnet.example.com",
                quoter_address="0x61fFE014bA17989E743c5F6cB21bF9697530B21e",
            )

            fetcher.get_quote = MagicMock(side_effect=Exception("RPC timeout"))
            result = fetcher.fetch_tickers(["ETH/USDT"])
            assert result == {}
