"""
Uniswap v3 Quoter V2 price fetcher for Ethereum, Base, Arbitrum, and Optimism.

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
TOKEN_DECIMALS = {
    # Ethereum
    "0xC02aaA39b223FE8D0A0e5C4F27eAD9083C756Cc2": 18,  # WETH  # gitleaks:allow
    "0x2260FAC5E5542a773Aa44fBCfeDf7C193bc2C599": 8,  # WBTC  # gitleaks:allow
    "0xdAC17F958D2ee523a2206206994597C13D831ec7": 6,  # USDT  # gitleaks:allow
    "0x514910771AF9Ca656af840dff83E8264EcF986CA": 18,  # LINK  # gitleaks:allow
    # Base
    "0x4200000000000000000000000000000000000006": 18,  # WETH  # gitleaks:allow
    "0xcbB7C0000aB88B473b1f5aFd9ef808440eed33Bf": 8,  # cbBTC  # gitleaks:allow
    "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913": 6,  # USDC  # gitleaks:allow
    "0x88Fb150BDc53A65fe94Dea0c9BA0a6dAf8C6e196": 18,  # LINK  # gitleaks:allow
    # Arbitrum
    "0x82aF49447D8a07e3bd95BD0d56f35241523fBab1": 18,  # WETH  # gitleaks:allow
    "0x2f2a2543B76A4166549F7aaB2e75Bef0aefC5B0f": 8,  # WBTC  # gitleaks:allow
    "0xaf88d065e77c8cC2239327C5EDb3A432268e5831": 6,  # USDC  # gitleaks:allow
    "0xFd086bC7CD5C481DCC9C85ebE478A1C0b69FCbb9": 6,  # USDT  # gitleaks:allow
    "0xf97f4df75117a78c1A5a0DBb814Af92458539FB4": 18,  # LINK  # gitleaks:allow
    "0x912CE59144191C1204E64559FE8253a0e49E6548": 18,  # ARB   # gitleaks:allow
    # Optimism
    "0x68f180fcCe6836688e9084f035309E29Bf0A2095": 8,  # WBTC  # gitleaks:allow
    "0x0b2C639c533813f4Aa9D7837CAf62653d097Ff85": 6,  # USDC  # gitleaks:allow
    "0x94b008aA00579c1307B0EF2c499aD98a8ce58e58": 6,  # USDT  # gitleaks:allow
    "0x350a791Bfc2C21F9Ed5d10980Dad2e2638ffa7f6": 18,  # LINK  # gitleaks:allow
    "0x4200000000000000000000000000000000000042": 18,  # OP    # gitleaks:allow
}

# Gas cost estimates per chain (USD)
GAS_COST_USD = {
    "ethereum": 5.00,
    "base": 0.05,
    "arbitrum": 0.02,
    "optimism": 0.01,
}


class UniswapFetcher:
    def __init__(self, chain: str, rpc_url: str, quoter_address: str):
        self.chain = chain
        self.w3 = Web3(Web3.HTTPProvider(rpc_url))
        self.quoter_contract = self.w3.eth.contract(
            address=Web3.to_checksum_address(quoter_address),
            abi=QUOTER_V2_ABI,
        )
        # Map chain names to DEX_PAIR_MAP keys
        _chain_key = {
            "ethereum": "eth",
            "base": "base",
            "arbitrum": "arb",
            "optimism": "op",
        }.get(chain, chain)
        self.venue_name = f"uniswap_{_chain_key}"
        self.swap_fee_pct = (
            0.003  # default 0.30%, overridden per-pair via pool_fee
        )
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
        return result[0]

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

            in_decimals = TOKEN_DECIMALS.get(token_in, 18)
            out_decimals = TOKEN_DECIMALS.get(token_out, 6)
            amount_in = 10**in_decimals  # 1.0 token

            try:
                amount_out_raw = self.get_quote(
                    token_in, token_out, amount_in, pool_fee
                )
                price = amount_out_raw / (10**out_decimals)

                result[cex_pair] = {
                    "bid": price,
                    "ask": price,
                    "volume": 0,
                    "timestamp": now_ms,
                }
            except Exception as e:
                logger.warning(
                    "Uniswap %s quote failed for %s: %s",
                    self.chain,
                    cex_pair,
                    e,
                )

        return result
