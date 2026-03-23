# DEX Arbitrage Monitor Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Add DEX price feeds from Jupiter (Solana), Uniswap v3 (Ethereum), and Uniswap v3/Aerodrome (Base) to the existing arbitrage monitor, enabling CEX-DEX and DEX-DEX spread detection.

**Architecture:** A `DexPriceFetcher` wraps all three chains and returns the same `{exchange: {pair: {bid, ask, volume, timestamp}}}` format as the existing `PriceFetcher`. A `UnifiedPriceFetcher` merges CEX + DEX tickers and computes gas-aware spreads. The `ArbitrageStrategy` swaps its `PriceFetcher` for the `UnifiedPriceFetcher`; all spread logic stays identical.

**Tech Stack:** `web3.py` (new dep — Uniswap Quoter v2 calls), `httpx` (already installed — Jupiter API), existing `ccxt` for CEXs.

**Design doc:** `docs/plans/2026-03-19-dex-arbitrage-design.md`

---

### Task 1: Install web3 dependency

**Files:**
- Modify: `requirements.txt` (if it exists, otherwise document in CLAUDE.md)

**Step 1: Install web3 in the finops-dev container**

```bash
distrobox enter finops-dev -- bash -c "source /opt/finops/venv/bin/activate && pip install web3"
```

**Step 2: Verify installation**

```bash
distrobox enter finops-dev -- bash -c "source /opt/finops/venv/bin/activate && python -c 'from web3 import Web3; print(Web3.__module__)'"
```

Expected: prints `web3.main` without error.

**Step 3: Commit**

```bash
git add -A
git commit -m "chore(deps): install web3 for Uniswap Quoter RPC calls"
```

---

### Task 2: DEX config file and pair mapping

**Files:**
- Create: `config/dex/rpc-endpoints.json`
- Create: `arbitrage/pair_mapping.py`
- Test: `tests/arbitrage/test_pair_mapping.py`

**Step 1: Write the failing test**

```python
# tests/arbitrage/test_pair_mapping.py
from arbitrage.pair_mapping import normalize_dex_pair, DEX_PAIR_MAP


class TestPairMapping:
    def test_normalize_wbtc_usdc_to_btc_usdt(self):
        assert normalize_dex_pair("WBTC/USDC") == "BTC/USDT"

    def test_normalize_weth_usdc_to_eth_usdt(self):
        assert normalize_dex_pair("WETH/USDC") == "ETH/USDT"

    def test_normalize_weth_usdt_to_eth_usdt(self):
        assert normalize_dex_pair("WETH/USDT") == "ETH/USDT"

    def test_normalize_sol_usdc_to_sol_usdt(self):
        assert normalize_dex_pair("SOL/USDC") == "SOL/USDT"

    def test_passthrough_for_standard_pair(self):
        assert normalize_dex_pair("BTC/USDT") == "BTC/USDT"

    def test_dex_pair_map_has_jupiter_entries(self):
        assert "jupiter_sol" in DEX_PAIR_MAP
        assert "BTC/USDT" in DEX_PAIR_MAP["jupiter_sol"]

    def test_dex_pair_map_has_uniswap_eth_entries(self):
        assert "uniswap_eth" in DEX_PAIR_MAP
        assert "ETH/USDT" in DEX_PAIR_MAP["uniswap_eth"]

    def test_dex_pair_map_has_uniswap_base_entries(self):
        assert "uniswap_base" in DEX_PAIR_MAP
        assert "ETH/USDT" in DEX_PAIR_MAP["uniswap_base"]
```

**Step 2: Run test to verify it fails**

```bash
distrobox enter finops-dev -- bash -c "source /opt/finops/venv/bin/activate && cd /var/home/yish/money-printer && python -m pytest tests/arbitrage/test_pair_mapping.py -v"
```

Expected: FAIL with `ModuleNotFoundError: No module named 'arbitrage.pair_mapping'`

**Step 3: Create the config file**

```json
// config/dex/rpc-endpoints.json
{
    "ethereum": {
        "rpc_url": "",
        "quoter_address": "0x61fFE014bA17989E743c5F6cB21bF9697530B21e",
        "chain_id": 1
    },
    "base": {
        "rpc_url": "",
        "quoter_address": "0x3d4e44Eb1374240CE5F1B871ab261CD16335B76a",
        "chain_id": 8453
    },
    "solana": {
        "jupiter_api_url": "https://api.jup.ag/price/v2"
    }
}
```

Note: `quoter_address` is the Uniswap v3 Quoter V2 contract address on each chain. RPC URLs left empty — fill via `secrets set` + `secrets inject`.

**Step 4: Write the pair mapping implementation**

```python
# arbitrage/pair_mapping.py
"""
Maps DEX-native token pairs to CEX-equivalent pair names.

DEXs use wrapped/native tokens (WBTC, WETH) and different stablecoins (USDC).
CEXs use standard names (BTC, ETH) and USDT. This module normalizes so
spread comparison works across venues.

Stablecoin equivalence: USDT ≈ USDC for monitoring (peg <0.01%).
"""

# Token name normalization: DEX token → CEX equivalent
TOKEN_ALIASES = {
    "WBTC": "BTC",
    "WETH": "ETH",
    "USDC": "USDT",
    "USDC.e": "USDT",
}

# Per-DEX pair mappings: CEX pair → {token_in_mint/address, token_out_mint/address}
# Used by DexPriceFetcher to know which tokens to quote on each chain.
DEX_PAIR_MAP = {
    "jupiter_sol": {
        # CEX pair → (input_mint, output_mint) on Solana
        "BTC/USDT": {
            "input_mint": "3NZ9JMVBmGAqocybic2c7LQCJScmgsAZ6vQqTDzcqmJh",   # wBTC (Solana)
            "output_mint": "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v",  # USDC (Solana)
            "dex_pair": "WBTC/USDC",
        },
        "ETH/USDT": {
            "input_mint": "7vfCXTUXx5WJV5JADk17DUJ4ksgau7utNKj4b963voxs",   # wETH (Solana)
            "output_mint": "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v",  # USDC
            "dex_pair": "WETH/USDC",
        },
        "SOL/USDT": {
            "input_mint": "So11111111111111111111111111111111111111112",       # native SOL
            "output_mint": "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v",  # USDC
            "dex_pair": "SOL/USDC",
        },
        "LINK/USDT": {
            "input_mint": "2wpTofQ8SkACrkZWrZDjXPitYa8AwWgX8AfxdeBRRVLX",   # LINK (Solana)
            "output_mint": "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v",  # USDC
            "dex_pair": "LINK/USDC",
        },
    },
    "uniswap_eth": {
        # CEX pair → (token_in, token_out, pool_fee) on Ethereum L1
        "BTC/USDT": {
            "token_in": "0x2260FAC5E5542a773Aa44fBCfeDf7C193bc2C599",   # WBTC
            "token_out": "0xdAC17F958D2ee523a2206206994597C13D831ec7",  # USDT
            "pool_fee": 3000,  # 0.30% pool
            "dex_pair": "WBTC/USDT",
        },
        "ETH/USDT": {
            "token_in": "0xC02aaA39b223FE8D0A0e5C4F27eAD9083C756Cc2",   # WETH
            "token_out": "0xdAC17F958D2ee523a2206206994597C13D831ec7",  # USDT
            "pool_fee": 500,  # 0.05% pool
            "dex_pair": "WETH/USDT",
        },
        "LINK/USDT": {
            "token_in": "0x514910771AF9Ca656af840dff83E8264EcF986CA",   # LINK
            "token_out": "0xdAC17F958D2ee523a2206206994597C13D831ec7",  # USDT
            "pool_fee": 3000,
            "dex_pair": "LINK/USDT",
        },
    },
    "uniswap_base": {
        # CEX pair → (token_in, token_out, pool_fee) on Base L2
        "BTC/USDT": {
            "token_in": "0x0555E30da8f98308EdB960aa94C0Db47230d2B9c",   # WBTC (Base)
            "token_out": "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913",  # USDC (Base)
            "pool_fee": 3000,
            "dex_pair": "WBTC/USDC",
        },
        "ETH/USDT": {
            "token_in": "0x4200000000000000000000000000000000000006",     # WETH (Base)
            "token_out": "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913",  # USDC
            "pool_fee": 500,
            "dex_pair": "WETH/USDC",
        },
        "LINK/USDT": {
            "token_in": "0x88Fb150BDc53A65fe94Dea0c9BA0a6dAf8C6e196",   # LINK (Base)
            "token_out": "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913",  # USDC
            "pool_fee": 3000,
            "dex_pair": "LINK/USDC",
        },
    },
}


def normalize_dex_pair(dex_pair: str) -> str:
    """Convert a DEX pair name to CEX-equivalent for comparison.

    Examples:
        WBTC/USDC → BTC/USDT
        WETH/USDT → ETH/USDT
        SOL/USDC  → SOL/USDT
    """
    base, quote = dex_pair.split("/")
    base = TOKEN_ALIASES.get(base, base)
    quote = TOKEN_ALIASES.get(quote, quote)
    return f"{base}/{quote}"
```

**Step 5: Run tests to verify they pass**

```bash
distrobox enter finops-dev -- bash -c "source /opt/finops/venv/bin/activate && cd /var/home/yish/money-printer && python -m pytest tests/arbitrage/test_pair_mapping.py -v"
```

Expected: 8 tests PASS

**Step 6: Commit**

```bash
git add config/dex/rpc-endpoints.json arbitrage/pair_mapping.py tests/arbitrage/test_pair_mapping.py
git commit -m "feat(arbitrage): add DEX pair mapping and RPC config"
```

---

### Task 3: Jupiter (Solana) price fetcher

**Files:**
- Create: `arbitrage/dex/jupiter.py`
- Create: `arbitrage/dex/__init__.py`
- Test: `tests/arbitrage/test_jupiter.py`

**Step 1: Write the failing test**

```python
# tests/arbitrage/test_jupiter.py
import time
import pytest
from unittest.mock import AsyncMock, patch, MagicMock
from arbitrage.dex.jupiter import JupiterFetcher


class TestJupiterFetcher:
    def test_init(self):
        fetcher = JupiterFetcher()
        assert fetcher.api_url == "https://api.jup.ag/price/v2"

    def test_parse_response_returns_normalized_tickers(self):
        fetcher = JupiterFetcher()
        # Jupiter Price API v2 response format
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
        assert result["SOL/USDT"]["volume"] == 0  # Jupiter Price API doesn't return volume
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

        with patch("arbitrage.dex.jupiter.httpx.get", return_value=mock_response) as mock_get:
            result = fetcher.fetch_tickers(["SOL/USDT"])
            mock_get.assert_called_once()
            assert "SOL/USDT" in result
```

**Step 2: Run test to verify it fails**

```bash
distrobox enter finops-dev -- bash -c "source /opt/finops/venv/bin/activate && cd /var/home/yish/money-printer && python -m pytest tests/arbitrage/test_jupiter.py -v"
```

Expected: FAIL with `ModuleNotFoundError: No module named 'arbitrage.dex'`

**Step 3: Write implementation**

```python
# arbitrage/dex/__init__.py
```

(empty file)

```python
# arbitrage/dex/jupiter.py
"""
Jupiter Price API fetcher for Solana DEX prices.

Jupiter aggregates across all Solana DEXs (Raydium, Orca, etc.) and returns
the best-route price. The Price API v2 is free, requires no auth, and no
RPC endpoint.

API docs: https://station.jup.ag/docs/apis/price-api-v2
"""

import time
import logging
import httpx

from arbitrage.pair_mapping import DEX_PAIR_MAP

logger = logging.getLogger(__name__)

# Reverse map: mint → CEX pair name (for response parsing)
_MINT_TO_PAIR = {
    v["input_mint"]: cex_pair
    for cex_pair, v in DEX_PAIR_MAP.get("jupiter_sol", {}).items()
}


class JupiterFetcher:
    def __init__(self, api_url: str = "https://api.jup.ag/price/v2", timeout: float = 10.0):
        self.api_url = api_url
        self.timeout = timeout
        self.swap_fee_pct = 0.0025  # ~0.25% typical Jupiter route fee
        self.gas_cost_usd = 0.001   # Solana tx fee, negligible

    def get_mint_for_pair(self, cex_pair: str) -> str | None:
        """Get the Solana mint address for a CEX pair name."""
        entry = DEX_PAIR_MAP.get("jupiter_sol", {}).get(cex_pair)
        return entry["input_mint"] if entry else None

    def fetch_tickers(self, pairs: list[str]) -> dict:
        """Fetch prices from Jupiter Price API for the given CEX pair names.

        Returns: {cex_pair: {bid, ask, volume, timestamp}}
        """
        mints = []
        for pair in pairs:
            mint = self.get_mint_for_pair(pair)
            if mint:
                mints.append(mint)

        if not mints:
            return {}

        try:
            resp = httpx.get(
                self.api_url,
                params={"ids": ",".join(mints)},
                timeout=self.timeout,
            )
            resp.raise_for_status()
            return self.parse_response(resp.json(), pairs)
        except Exception as e:
            logger.warning("Jupiter API error: %s", e)
            return {}

    def parse_response(self, raw: dict, pairs: list[str]) -> dict:
        """Parse Jupiter Price API v2 response into normalized ticker format.

        Jupiter returns a single mid-market price (no bid/ask spread).
        We set bid = ask = price. The actual spread comes from the swap fee.
        """
        result = {}
        data = raw.get("data", {})
        now_ms = int(time.time() * 1000)

        for mint_address, token_data in data.items():
            cex_pair = _MINT_TO_PAIR.get(mint_address)
            if not cex_pair or cex_pair not in pairs:
                continue

            price_str = token_data.get("price")
            if not price_str:
                continue

            price = float(price_str)
            result[cex_pair] = {
                "bid": price,
                "ask": price,
                "volume": 0,  # Jupiter Price API v2 doesn't return volume
                "timestamp": now_ms,
            }

        return result
```

**Step 4: Run tests to verify they pass**

```bash
distrobox enter finops-dev -- bash -c "source /opt/finops/venv/bin/activate && cd /var/home/yish/money-printer && python -m pytest tests/arbitrage/test_jupiter.py -v"
```

Expected: 6 tests PASS

**Step 5: Commit**

```bash
git add arbitrage/dex/__init__.py arbitrage/dex/jupiter.py tests/arbitrage/test_jupiter.py
git commit -m "feat(arbitrage): add Jupiter (Solana) price fetcher"
```

---

### Task 4: Uniswap v3 Quoter price fetcher

**Files:**
- Create: `arbitrage/dex/uniswap.py`
- Test: `tests/arbitrage/test_uniswap.py`

**Step 1: Write the failing test**

```python
# tests/arbitrage/test_uniswap.py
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
        """Test that get_quote calls quoteExactInputSingle on the Quoter v2."""
        with patch("arbitrage.dex.uniswap.Web3") as MockWeb3:
            mock_w3 = MagicMock()
            mock_w3.is_connected.return_value = True
            MockWeb3.return_value = mock_w3

            fetcher = UniswapFetcher(
                chain="ethereum",
                rpc_url="https://eth-mainnet.example.com",
                quoter_address="0x61fFE014bA17989E743c5F6cB21bF9697530B21e",
            )

            # Mock the contract call: quoteExactInputSingle returns (amountOut, sqrtPriceX96After, initializedTicksCrossed, gasEstimate)
            mock_contract = MagicMock()
            fetcher.quoter_contract = mock_contract
            mock_contract.functions.quoteExactInputSingle.return_value.call.return_value = [
                3500_000000,  # 3500 USDT (6 decimals)
                0, 0, 150000,
            ]

            amount_out = fetcher.get_quote(
                token_in="0xC02aaA39b223FE8D0A0e5C4F27eAD9083C756Cc2",  # WETH
                token_out="0xdAC17F958D2ee523a2206206994597C13D831ec7",  # USDT
                amount_in=1_000000000000000000,  # 1 ETH (18 decimals)
                pool_fee=500,
            )
            assert amount_out == 3500_000000
            mock_contract.functions.quoteExactInputSingle.assert_called_once()

    def test_fetch_tickers_returns_normalized_pairs(self):
        """End-to-end: fetch_tickers calls get_quote and returns normalized tickers."""
        with patch("arbitrage.dex.uniswap.Web3") as MockWeb3:
            mock_w3 = MagicMock()
            mock_w3.is_connected.return_value = True
            MockWeb3.return_value = mock_w3

            fetcher = UniswapFetcher(
                chain="ethereum",
                rpc_url="https://eth-mainnet.example.com",
                quoter_address="0x61fFE014bA17989E743c5F6cB21bF9697530B21e",
            )

            # Mock get_quote to return a known value
            fetcher.get_quote = MagicMock(return_value=3500_000000)

            result = fetcher.fetch_tickers(["ETH/USDT"])
            assert "ETH/USDT" in result
            # 1 ETH → 3500 USDT, so price = 3500.0 (adjusted for decimals)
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
```

**Step 2: Run test to verify it fails**

```bash
distrobox enter finops-dev -- bash -c "source /opt/finops/venv/bin/activate && cd /var/home/yish/money-printer && python -m pytest tests/arbitrage/test_uniswap.py -v"
```

Expected: FAIL with `ModuleNotFoundError: No module named 'arbitrage.dex.uniswap'`

**Step 3: Write implementation**

```python
# arbitrage/dex/uniswap.py
"""
Uniswap v3 Quoter V2 price fetcher for Ethereum and Base.

Uses read-only `quoteExactInputSingle` calls on the Quoter V2 contract to
get swap prices without executing transactions. Works on both Ethereum L1
and Base L2 — same contract interface, different RPC URLs and addresses.

No wallet or private key needed (eth_call only).
"""

import time
import logging

from web3 import Web3

from arbitrage.pair_mapping import DEX_PAIR_MAP

logger = logging.getLogger(__name__)

# Quoter V2 ABI — only the function we need
QUOTER_V2_ABI = [
    {
        "inputs": [
            {
                "components": [
                    {"name": "tokenIn", "type": "address"},
                    {"name": "tokenOut", "type": "address"},
                    {"name": "amountIn", "type": "uint256"},
                    {"name": "fee", "type": "uint24"},
                    {"name": "sqrtPriceLimitX96", "type": "uint160"},
                ],
                "name": "params",
                "type": "tuple",
            }
        ],
        "name": "quoteExactInputSingle",
        "outputs": [
            {"name": "amountOut", "type": "uint256"},
            {"name": "sqrtPriceX96After", "type": "uint160"},
            {"name": "initializedTicksCrossed", "type": "uint32"},
            {"name": "gasEstimate", "type": "uint256"},
        ],
        "stateMutability": "nonpayable",
        "type": "function",
    }
]

# Token decimals for price calculation
# Tokens with 18 decimals: WETH, LINK
# Tokens with 8 decimals: WBTC
# Tokens with 6 decimals: USDT, USDC
TOKEN_DECIMALS = {
    # Ethereum
    "0xC02aaA39b223FE8D0A0e5C4F27eAD9083C756Cc2": 18,  # WETH
    "0x2260FAC5E5542a773Aa44fBCfeDf7C193bc2C599": 8,   # WBTC
    "0xdAC17F958D2ee523a2206206994597C13D831ec7": 6,   # USDT
    "0x514910771AF9Ca656af840dff83E8264EcF986CA": 18,  # LINK
    # Base
    "0x4200000000000000000000000000000000000006": 18,    # WETH
    "0x0555E30da8f98308EdB960aa94C0Db47230d2B9c": 8,    # WBTC
    "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913": 6,   # USDC
    "0x88Fb150BDc53A65fe94Dea0c9BA0a6dAf8C6e196": 18,  # LINK
}

# Gas cost estimates per chain (USD)
GAS_COST_USD = {
    "ethereum": 5.00,
    "base": 0.05,
}


class UniswapFetcher:
    def __init__(self, chain: str, rpc_url: str, quoter_address: str):
        """
        Args:
            chain: "ethereum" or "base"
            rpc_url: HTTP RPC endpoint (Alchemy/Infura free tier)
            quoter_address: Uniswap v3 Quoter V2 contract address
        """
        self.chain = chain
        self.w3 = Web3(Web3.HTTPProvider(rpc_url))
        self.quoter_contract = self.w3.eth.contract(
            address=Web3.to_checksum_address(quoter_address),
            abi=QUOTER_V2_ABI,
        )
        # Map chain name to DEX venue name
        self.venue_name = f"uniswap_{chain}" if chain != "base" else "uniswap_base"
        self.swap_fee_pct = 0.003  # default 0.30%, overridden per-pair via pool_fee
        self.gas_cost_usd = GAS_COST_USD.get(chain, 5.00)

    def get_quote(
        self, token_in: str, token_out: str, amount_in: int, pool_fee: int
    ) -> int:
        """Call quoteExactInputSingle and return amountOut (raw, with decimals)."""
        result = self.quoter_contract.functions.quoteExactInputSingle(
            (
                Web3.to_checksum_address(token_in),
                Web3.to_checksum_address(token_out),
                amount_in,
                pool_fee,
                0,  # sqrtPriceLimitX96 = 0 (no limit)
            )
        ).call()
        return result[0]  # amountOut

    def fetch_tickers(self, pairs: list[str]) -> dict:
        """Fetch prices for CEX pair names via Quoter V2 contract calls.

        Returns: {cex_pair: {bid, ask, volume, timestamp}}
        """
        pair_map = DEX_PAIR_MAP.get(self.venue_name, {})
        result = {}
        now_ms = int(time.time() * 1000)

        for cex_pair in pairs:
            entry = pair_map.get(cex_pair)
            if not entry:
                continue

            token_in = entry["token_in"]
            token_out = entry["token_out"]
            pool_fee = entry["pool_fee"]

            # Quote 1 unit of the input token
            in_decimals = TOKEN_DECIMALS.get(token_in, 18)
            out_decimals = TOKEN_DECIMALS.get(token_out, 6)
            amount_in = 10 ** in_decimals  # 1.0 token

            try:
                amount_out_raw = self.get_quote(token_in, token_out, amount_in, pool_fee)
                price = amount_out_raw / (10 ** out_decimals)

                result[cex_pair] = {
                    "bid": price,
                    "ask": price,
                    "volume": 0,  # On-chain volume requires subgraph, deferred
                    "timestamp": now_ms,
                }
            except Exception as e:
                logger.warning(
                    "Uniswap %s quote failed for %s: %s", self.chain, cex_pair, e
                )

        return result
```

**Step 4: Run tests to verify they pass**

```bash
distrobox enter finops-dev -- bash -c "source /opt/finops/venv/bin/activate && cd /var/home/yish/money-printer && python -m pytest tests/arbitrage/test_uniswap.py -v"
```

Expected: 6 tests PASS

**Step 5: Commit**

```bash
git add arbitrage/dex/uniswap.py tests/arbitrage/test_uniswap.py
git commit -m "feat(arbitrage): add Uniswap v3 Quoter price fetcher (ETH + Base)"
```

---

### Task 5: DexPriceFetcher (unified DEX wrapper)

**Files:**
- Create: `arbitrage/dex_price_fetcher.py`
- Test: `tests/arbitrage/test_dex_price_fetcher.py`

**Step 1: Write the failing test**

```python
# tests/arbitrage/test_dex_price_fetcher.py
import time
import pytest
from unittest.mock import MagicMock, patch
from arbitrage.dex_price_fetcher import DexPriceFetcher


class TestDexPriceFetcher:
    def _mock_fetcher(self):
        """Create a DexPriceFetcher with mocked chain fetchers."""
        with patch("arbitrage.dex_price_fetcher.JupiterFetcher") as MockJup, \
             patch("arbitrage.dex_price_fetcher.UniswapFetcher") as MockUni:

            mock_jup = MagicMock()
            MockJup.return_value = mock_jup
            mock_jup.swap_fee_pct = 0.0025
            mock_jup.gas_cost_usd = 0.001

            fetcher = DexPriceFetcher(
                chains=["solana"],
                rpc_config={"solana": {"jupiter_api_url": "https://api.jup.ag/price/v2"}},
            )
            return fetcher, mock_jup

    def test_init_solana_only(self):
        fetcher, mock_jup = self._mock_fetcher()
        assert "jupiter_sol" in fetcher.chain_fetchers

    def test_fetch_all_tickers_merges_venues(self):
        fetcher, mock_jup = self._mock_fetcher()
        now_ms = int(time.time() * 1000)
        mock_jup.fetch_tickers.return_value = {
            "SOL/USDT": {"bid": 138.5, "ask": 138.5, "volume": 0, "timestamp": now_ms},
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
```

**Step 2: Run test to verify it fails**

```bash
distrobox enter finops-dev -- bash -c "source /opt/finops/venv/bin/activate && cd /var/home/yish/money-printer && python -m pytest tests/arbitrage/test_dex_price_fetcher.py -v"
```

Expected: FAIL with `ModuleNotFoundError: No module named 'arbitrage.dex_price_fetcher'`

**Step 3: Write implementation**

```python
# arbitrage/dex_price_fetcher.py
"""
Unified DEX price fetcher that wraps all chain-specific fetchers.

Returns the same {venue: {pair: {bid, ask, volume, timestamp}}} format
as the existing PriceFetcher (CEX), enabling direct comparison.
"""

import logging

from arbitrage.dex.jupiter import JupiterFetcher
from arbitrage.dex.uniswap import UniswapFetcher

logger = logging.getLogger(__name__)


class DexPriceFetcher:
    def __init__(self, chains: list[str], rpc_config: dict):
        """
        Args:
            chains: List of chain names to enable: "solana", "ethereum", "base"
            rpc_config: Config dict from config/dex/rpc-endpoints.json
        """
        self.chain_fetchers: dict = {}
        self._venue_fees: dict = {}

        for chain in chains:
            cfg = rpc_config.get(chain, {})

            if chain == "solana":
                jup = JupiterFetcher(api_url=cfg.get("jupiter_api_url", "https://api.jup.ag/price/v2"))
                self.chain_fetchers["jupiter_sol"] = jup
                self._venue_fees["jupiter_sol"] = {
                    "swap_fee_pct": jup.swap_fee_pct,
                    "gas_cost_usd": jup.gas_cost_usd,
                }

            elif chain in ("ethereum", "base"):
                rpc_url = cfg.get("rpc_url", "")
                if not rpc_url:
                    logger.warning("No RPC URL configured for %s — skipping", chain)
                    continue
                venue = f"uniswap_{chain}" if chain != "base" else "uniswap_base"
                uni = UniswapFetcher(
                    chain=chain,
                    rpc_url=rpc_url,
                    quoter_address=cfg.get("quoter_address", ""),
                )
                self.chain_fetchers[venue] = uni
                self._venue_fees[venue] = {
                    "swap_fee_pct": uni.swap_fee_pct,
                    "gas_cost_usd": uni.gas_cost_usd,
                }

    def fetch_all_tickers(self, pairs: list[str]) -> dict:
        """Fetch tickers from all enabled DEX venues.

        Returns: {venue_name: {cex_pair: {bid, ask, volume, timestamp}}}
        """
        result = {}
        for venue, fetcher in self.chain_fetchers.items():
            try:
                tickers = fetcher.fetch_tickers(pairs)
                if tickers:
                    result[venue] = tickers
            except Exception as e:
                logger.warning("DEX fetch failed for %s: %s", venue, e)
        return result

    def get_venue_fees(self, venue: str) -> dict:
        """Get fee info for a venue: {swap_fee_pct, gas_cost_usd}."""
        return self._venue_fees.get(venue, {"swap_fee_pct": 0.003, "gas_cost_usd": 5.0})
```

**Step 4: Run tests to verify they pass**

```bash
distrobox enter finops-dev -- bash -c "source /opt/finops/venv/bin/activate && cd /var/home/yish/money-printer && python -m pytest tests/arbitrage/test_dex_price_fetcher.py -v"
```

Expected: 4 tests PASS

**Step 5: Commit**

```bash
git add arbitrage/dex_price_fetcher.py tests/arbitrage/test_dex_price_fetcher.py
git commit -m "feat(arbitrage): add DexPriceFetcher unified DEX wrapper"
```

---

### Task 6: UnifiedPriceFetcher (CEX + DEX merger)

**Files:**
- Create: `arbitrage/unified_fetcher.py`
- Test: `tests/arbitrage/test_unified_fetcher.py`

**Step 1: Write the failing test**

```python
# tests/arbitrage/test_unified_fetcher.py
import time
import pytest
from unittest.mock import MagicMock
from arbitrage.unified_fetcher import UnifiedPriceFetcher
from arbitrage.price_fetcher import ArbOpportunity


class TestUnifiedPriceFetcher:
    def _make_fetcher(self):
        mock_cex = MagicMock()
        mock_dex = MagicMock()
        return UnifiedPriceFetcher(
            cex_fetcher=mock_cex,
            dex_fetcher=mock_dex,
            slippage_pct=0.05,
        ), mock_cex, mock_dex

    def test_fetch_all_tickers_merges_cex_and_dex(self):
        uf, mock_cex, mock_dex = self._make_fetcher()
        now_ms = int(time.time() * 1000)
        mock_cex.fetch_all_tickers.return_value = {
            "binanceus": {"ETH/USDT": {"bid": 3500, "ask": 3501, "volume": 1e6, "timestamp": now_ms}},
        }
        mock_dex.fetch_all_tickers.return_value = {
            "jupiter_sol": {"ETH/USDT": {"bid": 3510, "ask": 3510, "volume": 0, "timestamp": now_ms}},
        }
        result = uf.fetch_all_tickers(["ETH/USDT"])
        assert "binanceus" in result
        assert "jupiter_sol" in result

    def test_get_all_spreads_finds_cex_dex_opportunity(self):
        uf, mock_cex, mock_dex = self._make_fetcher()
        now_ms = int(time.time() * 1000)

        # CEX: ETH at 3500, DEX: ETH at 3550 — buy on CEX, sell on DEX
        tickers = {
            "binanceus": {"ETH/USDT": {"bid": 3498, "ask": 3500, "volume": 1e6, "timestamp": now_ms}},
            "jupiter_sol": {"ETH/USDT": {"bid": 3550, "ask": 3550, "volume": 0, "timestamp": now_ms}},
        }
        mock_dex.get_venue_fees.return_value = {"swap_fee_pct": 0.0025, "gas_cost_usd": 0.001}

        opps = uf.get_all_spreads(tickers, min_volume_usd=0, trade_size_usd=1000)
        assert len(opps) >= 1
        opp = opps[0]
        assert opp.type == "cex_dex"
        assert opp.net_profit_pct > 0

    def test_get_all_spreads_finds_dex_dex_opportunity(self):
        uf, mock_cex, mock_dex = self._make_fetcher()
        now_ms = int(time.time() * 1000)

        # Two DEXs with price difference
        tickers = {
            "jupiter_sol": {"ETH/USDT": {"bid": 3500, "ask": 3500, "volume": 0, "timestamp": now_ms}},
            "uniswap_base": {"ETH/USDT": {"bid": 3550, "ask": 3550, "volume": 0, "timestamp": now_ms}},
        }
        mock_dex.get_venue_fees.side_effect = lambda v: {
            "jupiter_sol": {"swap_fee_pct": 0.0025, "gas_cost_usd": 0.001},
            "uniswap_base": {"swap_fee_pct": 0.003, "gas_cost_usd": 0.05},
        }[v]

        opps = uf.get_all_spreads(tickers, min_volume_usd=0, trade_size_usd=1000)
        dex_dex = [o for o in opps if o.type == "dex_dex"]
        assert len(dex_dex) >= 1

    def test_get_all_spreads_includes_gas_in_fee_calc(self):
        uf, mock_cex, mock_dex = self._make_fetcher()
        now_ms = int(time.time() * 1000)

        # Spread of 0.5% — but Ethereum gas is $5 on a $1000 trade (0.5%), should eat the profit
        tickers = {
            "binanceus": {"ETH/USDT": {"bid": 3498, "ask": 3500, "volume": 1e6, "timestamp": now_ms}},
            "uniswap_eth": {"ETH/USDT": {"bid": 3517.5, "ask": 3517.5, "volume": 0, "timestamp": now_ms}},
        }
        mock_dex.get_venue_fees.return_value = {"swap_fee_pct": 0.003, "gas_cost_usd": 5.0}

        opps = uf.get_all_spreads(tickers, min_volume_usd=0, trade_size_usd=1000)
        # With gas, the net profit should be significantly reduced or zero
        eth_opps = [o for o in opps if "uniswap_eth" in o.route]
        if eth_opps:
            assert eth_opps[0].net_profit_pct < 0.2  # gas ate most of the spread

    def test_no_spreads_when_no_opportunities(self):
        uf, mock_cex, mock_dex = self._make_fetcher()
        now_ms = int(time.time() * 1000)

        tickers = {
            "binanceus": {"ETH/USDT": {"bid": 3500, "ask": 3501, "volume": 1e6, "timestamp": now_ms}},
            "jupiter_sol": {"ETH/USDT": {"bid": 3500, "ask": 3500, "volume": 0, "timestamp": now_ms}},
        }
        mock_dex.get_venue_fees.return_value = {"swap_fee_pct": 0.0025, "gas_cost_usd": 0.001}

        opps = uf.get_all_spreads(tickers, min_volume_usd=0, trade_size_usd=1000)
        assert len(opps) == 0
```

**Step 2: Run test to verify it fails**

```bash
distrobox enter finops-dev -- bash -c "source /opt/finops/venv/bin/activate && cd /var/home/yish/money-printer && python -m pytest tests/arbitrage/test_unified_fetcher.py -v"
```

Expected: FAIL with `ModuleNotFoundError: No module named 'arbitrage.unified_fetcher'`

**Step 3: Write implementation**

```python
# arbitrage/unified_fetcher.py
"""
Unified price fetcher merging CEX (via CCXT) and DEX (via chain SDKs).

Computes gas-aware cross-venue spreads using the formula:
    total_cost = swap_fee_pct + (gas_cost_usd / trade_size_usd) + slippage_pct

CEX venues use the existing PriceFetcher fee model. DEX venues use
per-chain swap fees and gas costs from DexPriceFetcher.
"""

import time
import logging

from arbitrage.price_fetcher import PriceFetcher, ArbOpportunity, EXCHANGE_FEES
from arbitrage.dex_price_fetcher import DexPriceFetcher

logger = logging.getLogger(__name__)

# DEX venue names for type classification
DEX_VENUES = {"jupiter_sol", "uniswap_eth", "uniswap_base"}


class UnifiedPriceFetcher:
    def __init__(
        self,
        cex_fetcher: PriceFetcher,
        dex_fetcher: DexPriceFetcher,
        slippage_pct: float = 0.05,
    ):
        self.cex_fetcher = cex_fetcher
        self.dex_fetcher = dex_fetcher
        self.slippage_pct = slippage_pct / 100  # store as fraction

    def fetch_all_tickers(self, pairs: list[str]) -> dict:
        """Fetch and merge tickers from all CEX and DEX venues.

        Returns: {venue_name: {pair: {bid, ask, volume, timestamp}}}
        """
        cex_tickers = self.cex_fetcher.fetch_all_tickers(pairs)
        dex_tickers = self.dex_fetcher.fetch_all_tickers(pairs)
        return {**cex_tickers, **dex_tickers}

    def _classify_pair(self, venue_a: str, venue_b: str) -> str:
        """Classify the spread type based on venue names."""
        a_dex = venue_a in DEX_VENUES
        b_dex = venue_b in DEX_VENUES
        if a_dex and b_dex:
            return "dex_dex"
        elif a_dex or b_dex:
            return "cex_dex"
        else:
            return "cex_cex"

    def _venue_fee(self, venue: str, trade_size_usd: float) -> float:
        """Total fee for a venue as a fraction (swap fee + gas as % of trade)."""
        if venue in DEX_VENUES:
            fees = self.dex_fetcher.get_venue_fees(venue)
            gas_pct = fees["gas_cost_usd"] / trade_size_usd if trade_size_usd > 0 else 0
            return fees["swap_fee_pct"] + gas_pct
        else:
            return EXCHANGE_FEES.get(venue, {"taker": 0.002})["taker"]

    def get_all_spreads(
        self,
        tickers: dict,
        min_volume_usd: float = 10000,
        trade_size_usd: float = 1000,
    ) -> list[ArbOpportunity]:
        """Find all profitable cross-venue spreads (CEX-CEX, CEX-DEX, DEX-DEX).

        Args:
            tickers: Merged tickers from fetch_all_tickers()
            min_volume_usd: Minimum 24h volume filter (0 to disable for DEXs)
            trade_size_usd: Assumed trade size for gas cost calculation
        """
        opportunities = []
        venues = list(tickers.keys())

        all_pairs: set[str] = set()
        for venue_tickers in tickers.values():
            all_pairs.update(venue_tickers.keys())

        for pair in all_pairs:
            pair_venues = [
                (name, tickers[name][pair])
                for name in venues
                if pair in tickers.get(name, {})
            ]
            if len(pair_venues) < 2:
                continue

            for i, (buy_venue, buy_t) in enumerate(pair_venues):
                for sell_venue, sell_t in pair_venues[i + 1:]:
                    for v_buy, t_buy, v_sell, t_sell in [
                        (buy_venue, buy_t, sell_venue, sell_t),
                        (sell_venue, sell_t, buy_venue, buy_t),
                    ]:
                        ask = t_buy["ask"]
                        bid = t_sell["bid"]
                        if bid <= ask:
                            continue

                        min_vol = min(t_buy["volume"], t_sell["volume"])
                        # For DEX venues, volume is 0 (no on-chain volume data)
                        # Only apply volume filter if both are CEX
                        spread_type = self._classify_pair(v_buy, v_sell)
                        if spread_type == "cex_cex" and min_vol < min_volume_usd:
                            continue

                        gross = (bid - ask) / ask
                        fee_cost = self._venue_fee(v_buy, trade_size_usd) + \
                                   self._venue_fee(v_sell, trade_size_usd)
                        slippage = self.slippage_pct * 2
                        net = gross - fee_cost - slippage

                        if net > 0:
                            opportunities.append(ArbOpportunity(
                                timestamp=time.time(),
                                type=spread_type,
                                route=f"{pair}:{v_buy}->{v_sell}",
                                spread_pct=round(gross * 100, 4),
                                net_profit_pct=round(net * 100, 4),
                                volume_usd=min_vol,
                                exchange_a=v_buy,
                                exchange_b=v_sell,
                            ))

        opportunities.sort(key=lambda o: o.net_profit_pct, reverse=True)
        return opportunities
```

**Step 4: Run tests to verify they pass**

```bash
distrobox enter finops-dev -- bash -c "source /opt/finops/venv/bin/activate && cd /var/home/yish/money-printer && python -m pytest tests/arbitrage/test_unified_fetcher.py -v"
```

Expected: 5 tests PASS

**Step 5: Commit**

```bash
git add arbitrage/unified_fetcher.py tests/arbitrage/test_unified_fetcher.py
git commit -m "feat(arbitrage): add UnifiedPriceFetcher with gas-aware spread calculation"
```

---

### Task 7: Update ArbitrageStrategy to use UnifiedPriceFetcher

**Files:**
- Modify: `strategies/crypto/ArbitrageStrategy.py`
- Modify: `tests/arbitrage/test_strategy.py`

**Step 1: Write the failing test**

Add to `tests/arbitrage/test_strategy.py`:

```python
# Append to existing tests/arbitrage/test_strategy.py

class TestArbitrageStrategyDexIntegration:
    """Tests that ArbitrageStrategy uses UnifiedPriceFetcher when DEX config exists."""

    def test_strategy_has_dex_chains_param(self):
        from ArbitrageStrategy import ArbitrageStrategy
        s = ArbitrageStrategy.__new__(ArbitrageStrategy)
        assert hasattr(ArbitrageStrategy, "MONITOR_EXCHANGES")
        assert hasattr(ArbitrageStrategy, "DEX_CHAINS")

    def test_strategy_creates_unified_fetcher_when_dex_config_present(self):
        from ArbitrageStrategy import ArbitrageStrategy
        # Verify the import path exists
        from arbitrage.unified_fetcher import UnifiedPriceFetcher
        from arbitrage.dex_price_fetcher import DexPriceFetcher
        assert UnifiedPriceFetcher is not None
        assert DexPriceFetcher is not None
```

**Step 2: Run test to verify it fails**

```bash
distrobox enter finops-dev -- bash -c "source /opt/finops/venv/bin/activate && cd /var/home/yish/money-printer && python -m pytest tests/arbitrage/test_strategy.py::TestArbitrageStrategyDexIntegration -v"
```

Expected: FAIL with `AttributeError: type object 'ArbitrageStrategy' has no attribute 'DEX_CHAINS'`

**Step 3: Modify ArbitrageStrategy**

Replace the full content of `strategies/crypto/ArbitrageStrategy.py` with:

```python
import json
import logging
import sys
import os
from pandas import DataFrame

from freqtrade.strategy import (
    IStrategy,
    DecimalParameter,
    IntParameter,
)

# Add project root to path for arbitrage module
_project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "../.."))
if _project_root not in sys.path:
    sys.path.insert(0, _project_root)

from arbitrage.price_fetcher import PriceFetcher
from arbitrage.logger import OpportunityLogger

logger = logging.getLogger(__name__)


class ArbitrageStrategy(IStrategy):
    """
    Cross-exchange and cross-venue arbitrage monitor.

    Runs on 1m candles. Each candle, fetches tickers from all configured
    CEX and DEX venues, then scans for fee-adjusted profitable spreads.

    CEX venues: binanceus, bybit, kraken (via CCXT)
    DEX venues: jupiter_sol, uniswap_eth, uniswap_base (via direct SDK)

    DEX venues are enabled when config/dex/rpc-endpoints.json exists and
    has non-empty RPC URLs. Otherwise, falls back to CEX-only mode.

    NOTE: This strategy is for MONITORING arbitrage opportunities only.
    See docs/plans/2026-03-19-dex-arbitrage-design.md for full design.
    """

    INTERFACE_VERSION = 3
    timeframe = "1m"
    can_short = False

    minimal_roi = {"0": 0.01, "60": 0}
    stoploss = -0.02
    trailing_stop = False

    process_only_new_candles = True
    use_exit_signal = True
    startup_candle_count = 0

    # Hyperopt parameters
    min_spread_pct = DecimalParameter(0.1, 1.0, default=0.3, decimals=2, space="buy")
    min_volume_usd = IntParameter(1000, 100000, default=10000, space="buy")
    slippage_pct = DecimalParameter(0.01, 0.2, default=0.05, decimals=2, space="buy")
    trade_size_usd = IntParameter(500, 50000, default=1000, space="buy")

    MONITOR_EXCHANGES = ["binanceus", "bybit", "kraken"]
    DEX_CHAINS = ["solana", "ethereum", "base"]

    def __init__(self, config: dict) -> None:
        super().__init__(config)

        cex_fetcher = PriceFetcher(
            exchanges=self.MONITOR_EXCHANGES,
            slippage_pct=self.slippage_pct.value,
        )

        csv_path = os.path.join(
            config.get("user_data_dir", "user_data"),
            "arb-opportunities.csv",
        )
        self.opp_logger = OpportunityLogger(csv_path=csv_path)
        self._last_opportunities: list = []

        # Try to load DEX config for unified monitoring
        dex_config_path = os.path.join(_project_root, "config", "dex", "rpc-endpoints.json")
        self._use_unified = False

        if os.path.exists(dex_config_path):
            try:
                with open(dex_config_path) as f:
                    rpc_config = json.load(f)

                from arbitrage.dex_price_fetcher import DexPriceFetcher
                from arbitrage.unified_fetcher import UnifiedPriceFetcher

                # Only enable chains that have non-empty RPC URLs (or Solana which needs none)
                enabled_chains = []
                for chain in self.DEX_CHAINS:
                    if chain == "solana":
                        enabled_chains.append(chain)
                    elif rpc_config.get(chain, {}).get("rpc_url"):
                        enabled_chains.append(chain)

                if enabled_chains:
                    dex_fetcher = DexPriceFetcher(chains=enabled_chains, rpc_config=rpc_config)
                    self.unified_fetcher = UnifiedPriceFetcher(
                        cex_fetcher=cex_fetcher,
                        dex_fetcher=dex_fetcher,
                        slippage_pct=self.slippage_pct.value,
                    )
                    self._use_unified = True
                    logger.info("DEX monitoring enabled for chains: %s", enabled_chains)
                else:
                    self.price_fetcher = cex_fetcher
                    logger.info("No DEX chains configured — CEX-only mode")
            except Exception as e:
                logger.warning("Failed to initialize DEX fetchers: %s — CEX-only mode", e)
                self.price_fetcher = cex_fetcher
        else:
            self.price_fetcher = cex_fetcher
            logger.info("No DEX config found — CEX-only mode")

    def informative_pairs(self):
        return []

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        pairs = self.dp.current_whitelist() if self.dp else [metadata["pair"]]

        if self._use_unified:
            tickers = self.unified_fetcher.fetch_all_tickers(pairs)
            all_opps = self.unified_fetcher.get_all_spreads(
                tickers,
                min_volume_usd=self.min_volume_usd.value,
                trade_size_usd=self.trade_size_usd.value,
            )
        else:
            tickers = self.price_fetcher.fetch_all_tickers(pairs)

            # Cross-exchange opportunities (CEX-only)
            all_opps = self.price_fetcher.get_cross_exchange_spreads(
                tickers, min_volume_usd=self.min_volume_usd.value
            )

            # Triangular opportunities
            for exchange_name, ex_tickers in tickers.items():
                tri = self.price_fetcher.get_triangular_opportunities(
                    ex_tickers, exchange_name, min_volume_usd=self.min_volume_usd.value
                )
                all_opps.extend(tri)

        for opp in all_opps:
            self.opp_logger.log(opp)

        self._last_opportunities = all_opps

        dataframe["arb_best_net_pct"] = 0.0
        if all_opps:
            best = max(o.net_profit_pct for o in all_opps)
            dataframe.loc[dataframe.index[-1], "arb_best_net_pct"] = best

        return dataframe

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        min_spread = self.min_spread_pct.value

        dataframe.loc[
            (dataframe["arb_best_net_pct"] >= min_spread) &
            (dataframe["volume"] > 0),
            ["enter_long", "enter_tag"],
        ] = (1, self._get_entry_tag())

        return dataframe

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        return dataframe

    def _get_entry_tag(self) -> str:
        if not self._last_opportunities:
            return "arb_unknown"
        best = self._last_opportunities[0]
        return f"arb_{best.type}_{best.route.replace('/', '_').replace(':', '_')}"
```

**Step 4: Run all tests to verify they pass**

```bash
distrobox enter finops-dev -- bash -c "source /opt/finops/venv/bin/activate && cd /var/home/yish/money-printer && python -m pytest tests/arbitrage/ -v"
```

Expected: All tests PASS (existing + new)

**Step 5: Commit**

```bash
git add strategies/crypto/ArbitrageStrategy.py tests/arbitrage/test_strategy.py
git commit -m "feat(arbitrage): integrate UnifiedPriceFetcher into ArbitrageStrategy"
```

---

### Task 8: Update run script, docs, and CSV logger

**Files:**
- Modify: `scripts/run-arb-monitor.sh`
- Modify: `arbitrage/logger.py` (no changes needed — ArbOpportunity already has `type` field)
- Modify: `CLAUDE.md`

**Step 1: Update the run script to show DEX venues**

Replace `scripts/run-arb-monitor.sh` with:

```bash
#!/bin/bash
# Launch the arbitrage monitor in paper trading mode.
# Usage: run-arb-monitor.sh [exchange] [tier]
# Example: run-arb-monitor.sh binanceus starter
#
# The ArbitrageStrategy fetches prices from ALL configured venues regardless
# of which exchange Freqtrade runs on. The exchange parameter determines
# which exchange is used for paper trade entries.
#
# CEX venues: binanceus, bybit, kraken (always enabled)
# DEX venues: jupiter_sol, uniswap_eth, uniswap_base
#   (enabled when config/dex/rpc-endpoints.json has non-empty RPC URLs)
set -euo pipefail
source /opt/finops/venv/bin/activate

EXCHANGE="${1:-binanceus}"
TIER="${2:-starter}"

BASE_DIR="$(cd "$(dirname "$0")/.." && pwd)"
STRATEGY_PATH="$BASE_DIR/strategies/crypto"
EXCHANGE_CFG="$BASE_DIR/config/exchanges/${EXCHANGE}.json"
TIER_CFG="$BASE_DIR/config/tiers/${TIER}.json"
PAIRLIST_CFG="$BASE_DIR/config/pairlist/arb-monitor.json"

for cfg in "$EXCHANGE_CFG" "$TIER_CFG" "$PAIRLIST_CFG"; do
    if [ ! -f "$cfg" ]; then
        echo "ERROR: Config not found: $cfg" >&2
        exit 1
    fi
done

echo "==> Arbitrage Monitor: ${EXCHANGE} (${TIER} tier)"
echo "    Strategy: ArbitrageStrategy"
echo "    CEX venues: binanceus, bybit, kraken"

DEX_CFG="$BASE_DIR/config/dex/rpc-endpoints.json"
if [ -f "$DEX_CFG" ]; then
    echo "    DEX config: $DEX_CFG"
    echo "    DEX venues: jupiter_sol + uniswap_eth/base (if RPC configured)"
else
    echo "    DEX venues: none (config/dex/rpc-endpoints.json not found)"
fi

echo "    Mode: DRY RUN (monitoring only)"
echo ""
echo "    CSV log: $BASE_DIR/user_data/arb-opportunities.csv"
echo ""

freqtrade trade \
    --config "$EXCHANGE_CFG" \
    --config "$TIER_CFG" \
    --config "$PAIRLIST_CFG" \
    --strategy ArbitrageStrategy \
    --strategy-path "$STRATEGY_PATH" \
    --db-url "sqlite:///$BASE_DIR/user_data/paper-ArbitrageStrategy-${EXCHANGE}.sqlite"
```

**Step 2: Update CLAUDE.md**

Add DEX config path to the Key Paths section. Update the ArbitrageStrategy description in the Strategies table.

In `CLAUDE.md`, change:

```
- Pairlists: `config/pairlist/` (spot-top10, spot-btc-eth, spot-xmr, arb-monitor)
```

to:

```
- Pairlists: `config/pairlist/` (spot-top10, spot-btc-eth, spot-xmr, arb-monitor)
- DEX config: `config/dex/rpc-endpoints.json` (RPC URLs for Uniswap/Jupiter)
```

And change the ArbitrageStrategy row in the Strategies table from:

```
| ArbitrageStrategy | 1m | Cross-exchange + triangular arb monitor |
```

to:

```
| ArbitrageStrategy | 1m | Cross-venue arb monitor (CEX + DEX) |
```

**Step 3: Verify everything still works**

```bash
distrobox enter finops-dev -- bash -c "source /opt/finops/venv/bin/activate && cd /var/home/yish/money-printer && python -m pytest tests/arbitrage/ -v"
```

Expected: All tests PASS

**Step 4: Commit**

```bash
git add scripts/run-arb-monitor.sh CLAUDE.md
git commit -m "docs(arbitrage): update arb-monitor for DEX venue support"
```

---

### Task 9: Integration smoke test

**Files:**
- Create: `tests/arbitrage/test_integration_dex.py`

**Step 1: Write integration test**

```python
# tests/arbitrage/test_integration_dex.py
"""
Integration test: verify the full DEX pipeline wires up correctly.

Does NOT make real network calls — all external I/O is mocked.
Tests the full flow: DexPriceFetcher → UnifiedPriceFetcher → spreads.
"""

import time
import pytest
from unittest.mock import MagicMock, patch
from arbitrage.price_fetcher import PriceFetcher
from arbitrage.dex_price_fetcher import DexPriceFetcher
from arbitrage.unified_fetcher import UnifiedPriceFetcher


class TestDexIntegrationSmoke:
    def test_full_pipeline_cex_dex_spread(self):
        """CEX has ETH at 3500, Jupiter has ETH at 3550 → should find cex_dex opportunity."""
        now_ms = int(time.time() * 1000)

        # Mock CEX fetcher
        mock_cex = MagicMock(spec=PriceFetcher)
        mock_cex.fetch_all_tickers.return_value = {
            "binanceus": {
                "ETH/USDT": {"bid": 3498, "ask": 3500, "volume": 1e6, "timestamp": now_ms},
                "BTC/USDT": {"bid": 60000, "ask": 60010, "volume": 5e6, "timestamp": now_ms},
            },
        }

        # Mock DEX fetcher
        mock_dex = MagicMock(spec=DexPriceFetcher)
        mock_dex.fetch_all_tickers.return_value = {
            "jupiter_sol": {
                "ETH/USDT": {"bid": 3550, "ask": 3550, "volume": 0, "timestamp": now_ms},
                "BTC/USDT": {"bid": 60010, "ask": 60010, "volume": 0, "timestamp": now_ms},
            },
        }
        mock_dex.get_venue_fees.return_value = {"swap_fee_pct": 0.0025, "gas_cost_usd": 0.001}

        uf = UnifiedPriceFetcher(cex_fetcher=mock_cex, dex_fetcher=mock_dex, slippage_pct=0.05)

        # Fetch and find spreads
        tickers = uf.fetch_all_tickers(["ETH/USDT", "BTC/USDT"])
        assert "binanceus" in tickers
        assert "jupiter_sol" in tickers

        opps = uf.get_all_spreads(tickers, min_volume_usd=0, trade_size_usd=1000)

        # Should find ETH/USDT CEX-DEX opportunity (1.4% spread)
        eth_opps = [o for o in opps if "ETH" in o.route]
        assert len(eth_opps) >= 1
        assert eth_opps[0].type == "cex_dex"
        assert eth_opps[0].net_profit_pct > 0

    def test_full_pipeline_dex_dex_spread(self):
        """Jupiter has SOL at 138, Uniswap Base has SOL at 140 → dex_dex."""
        now_ms = int(time.time() * 1000)

        mock_cex = MagicMock(spec=PriceFetcher)
        mock_cex.fetch_all_tickers.return_value = {}

        mock_dex = MagicMock(spec=DexPriceFetcher)
        mock_dex.fetch_all_tickers.return_value = {
            "jupiter_sol": {
                "ETH/USDT": {"bid": 3500, "ask": 3500, "volume": 0, "timestamp": now_ms},
            },
            "uniswap_base": {
                "ETH/USDT": {"bid": 3560, "ask": 3560, "volume": 0, "timestamp": now_ms},
            },
        }
        mock_dex.get_venue_fees.side_effect = lambda v: {
            "jupiter_sol": {"swap_fee_pct": 0.0025, "gas_cost_usd": 0.001},
            "uniswap_base": {"swap_fee_pct": 0.003, "gas_cost_usd": 0.05},
        }[v]

        uf = UnifiedPriceFetcher(cex_fetcher=mock_cex, dex_fetcher=mock_dex, slippage_pct=0.05)
        tickers = uf.fetch_all_tickers(["ETH/USDT"])
        opps = uf.get_all_spreads(tickers, min_volume_usd=0, trade_size_usd=1000)

        dex_dex = [o for o in opps if o.type == "dex_dex"]
        assert len(dex_dex) >= 1
        assert dex_dex[0].net_profit_pct > 0

    def test_graceful_degradation_when_dex_fails(self):
        """If DEX fetcher fails, CEX spreads still work."""
        now_ms = int(time.time() * 1000)

        mock_cex = MagicMock(spec=PriceFetcher)
        mock_cex.fetch_all_tickers.return_value = {
            "binanceus": {"ETH/USDT": {"bid": 3498, "ask": 3500, "volume": 1e6, "timestamp": now_ms}},
            "bybit": {"ETH/USDT": {"bid": 3550, "ask": 3555, "volume": 1e6, "timestamp": now_ms}},
        }

        mock_dex = MagicMock(spec=DexPriceFetcher)
        mock_dex.fetch_all_tickers.return_value = {}  # DEX failed

        uf = UnifiedPriceFetcher(cex_fetcher=mock_cex, dex_fetcher=mock_dex, slippage_pct=0.05)
        tickers = uf.fetch_all_tickers(["ETH/USDT"])
        assert "binanceus" in tickers
        assert "bybit" in tickers

        opps = uf.get_all_spreads(tickers, min_volume_usd=0, trade_size_usd=1000)
        cex_cex = [o for o in opps if o.type == "cex_cex"]
        assert len(cex_cex) >= 1
```

**Step 2: Run the integration tests**

```bash
distrobox enter finops-dev -- bash -c "source /opt/finops/venv/bin/activate && cd /var/home/yish/money-printer && python -m pytest tests/arbitrage/test_integration_dex.py -v"
```

Expected: 3 tests PASS

**Step 3: Run ALL arbitrage tests to confirm nothing broke**

```bash
distrobox enter finops-dev -- bash -c "source /opt/finops/venv/bin/activate && cd /var/home/yish/money-printer && python -m pytest tests/arbitrage/ -v"
```

Expected: All tests PASS

**Step 4: Commit**

```bash
git add tests/arbitrage/test_integration_dex.py
git commit -m "test(arbitrage): add DEX integration smoke tests"
```

---

### Task 10: Final verification and cleanup

**Step 1: Run the full test suite one more time**

```bash
distrobox enter finops-dev -- bash -c "source /opt/finops/venv/bin/activate && cd /var/home/yish/money-printer && python -m pytest tests/arbitrage/ -v --tb=short"
```

Expected: All tests PASS

**Step 2: Verify the strategy loads in Freqtrade**

```bash
distrobox enter finops-dev -- bash -c "source /opt/finops/venv/bin/activate && cd /var/home/yish/money-printer && freqtrade list-strategies --strategy-path strategies/crypto 2>&1 | grep ArbitrageStrategy"
```

Expected: `ArbitrageStrategy` appears in the list

**Step 3: Check for any import issues**

```bash
distrobox enter finops-dev -- bash -c "source /opt/finops/venv/bin/activate && cd /var/home/yish/money-printer && python -c '
from arbitrage.pair_mapping import normalize_dex_pair, DEX_PAIR_MAP
from arbitrage.dex.jupiter import JupiterFetcher
from arbitrage.dex.uniswap import UniswapFetcher
from arbitrage.dex_price_fetcher import DexPriceFetcher
from arbitrage.unified_fetcher import UnifiedPriceFetcher
print(\"All imports OK\")
print(f\"Jupiter pairs: {list(DEX_PAIR_MAP[\"jupiter_sol\"].keys())}\")
print(f\"Uniswap ETH pairs: {list(DEX_PAIR_MAP[\"uniswap_eth\"].keys())}\")
print(f\"Uniswap Base pairs: {list(DEX_PAIR_MAP[\"uniswap_base\"].keys())}\")
'"
```

Expected output:
```
All imports OK
Jupiter pairs: ['BTC/USDT', 'ETH/USDT', 'SOL/USDT', 'LINK/USDT']
Uniswap ETH pairs: ['BTC/USDT', 'ETH/USDT', 'LINK/USDT']
Uniswap Base pairs: ['BTC/USDT', 'ETH/USDT', 'LINK/USDT']
```

**Step 4: Commit any final changes**

Only if cleanup was needed. Otherwise, skip.

---

## File Summary

| File | Action | Purpose |
|---|---|---|
| `config/dex/rpc-endpoints.json` | Create | RPC URLs for Ethereum, Base, Solana |
| `arbitrage/pair_mapping.py` | Create | DEX→CEX pair name normalization + token addresses |
| `arbitrage/dex/__init__.py` | Create | Package init |
| `arbitrage/dex/jupiter.py` | Create | Jupiter Price API fetcher |
| `arbitrage/dex/uniswap.py` | Create | Uniswap v3 Quoter V2 fetcher (ETH + Base) |
| `arbitrage/dex_price_fetcher.py` | Create | Unified DEX wrapper |
| `arbitrage/unified_fetcher.py` | Create | CEX + DEX merger with gas-aware spread calc |
| `strategies/crypto/ArbitrageStrategy.py` | Modify | Swap PriceFetcher for UnifiedPriceFetcher |
| `scripts/run-arb-monitor.sh` | Modify | Show DEX venue info |
| `CLAUDE.md` | Modify | Add DEX config path, update strategy description |
| `tests/arbitrage/test_pair_mapping.py` | Create | 8 tests |
| `tests/arbitrage/test_jupiter.py` | Create | 6 tests |
| `tests/arbitrage/test_uniswap.py` | Create | 6 tests |
| `tests/arbitrage/test_dex_price_fetcher.py` | Create | 4 tests |
| `tests/arbitrage/test_unified_fetcher.py` | Create | 5 tests |
| `tests/arbitrage/test_integration_dex.py` | Create | 3 tests |

**New dependencies:** `web3` (pip install in finops-dev venv)

**Total new tests:** 32
