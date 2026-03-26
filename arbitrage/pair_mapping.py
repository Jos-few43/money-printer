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
    "cbBTC": "BTC",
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
            "input_mint": "3NZ9JMVBmGAqocybic2c7LQCJScmgsAZ6vQqTDzcqmJh",   # wBTC (Solana)  # gitleaks:allow
            "output_mint": "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v",  # USDC (Solana)  # gitleaks:allow
            "dex_pair": "WBTC/USDC",
        },
        "ETH/USDT": {
            "input_mint": "7vfCXTUXx5WJV5JADk17DUJ4ksgau7utNKj4b963voxs",   # wETH (Solana)  # gitleaks:allow
            "output_mint": "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v",  # USDC  # gitleaks:allow
            "dex_pair": "WETH/USDC",
        },
        "SOL/USDT": {
            "input_mint": "So11111111111111111111111111111111111111112",       # native SOL  # gitleaks:allow
            "output_mint": "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v",  # USDC  # gitleaks:allow
            "dex_pair": "SOL/USDC",
        },
        "LINK/USDT": {
            "input_mint": "2wpTofQ8SkACrkZWrZDjXPitYa8AwWgX8AfxdeBRRVLX",   # LINK (Solana)  # gitleaks:allow
            "output_mint": "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v",  # USDC  # gitleaks:allow
            "dex_pair": "LINK/USDC",
        },
    },
    "uniswap_eth": {
        # CEX pair → (token_in, token_out, pool_fee) on Ethereum L1
        "BTC/USDT": {
            "token_in": "0x2260FAC5E5542a773Aa44fBCfeDf7C193bc2C599",   # WBTC  # gitleaks:allow
            "token_out": "0xdAC17F958D2ee523a2206206994597C13D831ec7",  # USDT  # gitleaks:allow
            "pool_fee": 3000,  # 0.30% pool
            "dex_pair": "WBTC/USDT",
        },
        "ETH/USDT": {
            "token_in": "0xC02aaA39b223FE8D0A0e5C4F27eAD9083C756Cc2",   # WETH  # gitleaks:allow
            "token_out": "0xdAC17F958D2ee523a2206206994597C13D831ec7",  # USDT  # gitleaks:allow
            "pool_fee": 500,  # 0.05% pool
            "dex_pair": "WETH/USDT",
        },
        "LINK/USDT": {
            "token_in": "0x514910771AF9Ca656af840dff83E8264EcF986CA",   # LINK  # gitleaks:allow
            "token_out": "0xdAC17F958D2ee523a2206206994597C13D831ec7",  # USDT  # gitleaks:allow
            "pool_fee": 3000,
            "dex_pair": "LINK/USDT",
        },
    },
    "uniswap_base": {
        # CEX pair → (token_in, token_out, pool_fee) on Base L2
        "BTC/USDT": {
            "token_in": "0xcbB7C0000aB88B473b1f5aFd9ef808440eed33Bf",   # cbBTC (Base - Coinbase wrapped BTC)  # gitleaks:allow
            "token_out": "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913",  # USDC (Base)  # gitleaks:allow
            "pool_fee": 500,  # 0.05% pool (most liquid for cbBTC)
            "dex_pair": "cbBTC/USDC",
        },
        "ETH/USDT": {
            "token_in": "0x4200000000000000000000000000000000000006",     # WETH (Base)  # gitleaks:allow
            "token_out": "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913",  # USDC  # gitleaks:allow
            "pool_fee": 500,
            "dex_pair": "WETH/USDC",
        },
        "LINK/USDT": {
            "token_in": "0x88Fb150BDc53A65fe94Dea0c9BA0a6dAf8C6e196",   # LINK (Base)  # gitleaks:allow
            "token_out": "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913",  # USDC  # gitleaks:allow
            "pool_fee": 3000,
            "dex_pair": "LINK/USDC",
        },
    },
    "uniswap_arb": {
        # CEX pair → (token_in, token_out, pool_fee) on Arbitrum
        "BTC/USDT": {
            "token_in": "0x2f2a2543B76A4166549F7aaB2e75Bef0aefC5B0f",   # WBTC  # gitleaks:allow
            "token_out": "0xFd086bC7CD5C481DCC9C85ebE478A1C0b69FCbb9",  # USDT  # gitleaks:allow
            "pool_fee": 500,
            "dex_pair": "WBTC/USDT",
        },
        "ETH/USDT": {
            "token_in": "0x82aF49447D8a07e3bd95BD0d56f35241523fBab1",   # WETH  # gitleaks:allow
            "token_out": "0xFd086bC7CD5C481DCC9C85ebE478A1C0b69FCbb9",  # USDT  # gitleaks:allow
            "pool_fee": 500,
            "dex_pair": "WETH/USDT",
        },
        "LINK/USDT": {
            "token_in": "0xf97f4df75117a78c1A5a0DBb814Af92458539FB4",   # LINK  # gitleaks:allow
            "token_out": "0xFd086bC7CD5C481DCC9C85ebE478A1C0b69FCbb9",  # USDT  # gitleaks:allow
            "pool_fee": 3000,
            "dex_pair": "LINK/USDT",
        },
        "ARB/USDT": {
            "token_in": "0x912CE59144191C1204E64559FE8253a0e49E6548",   # ARB  # gitleaks:allow
            "token_out": "0xFd086bC7CD5C481DCC9C85ebE478A1C0b69FCbb9",  # USDT  # gitleaks:allow
            "pool_fee": 500,
            "dex_pair": "ARB/USDT",
        },
    },
    "uniswap_op": {
        # CEX pair → (token_in, token_out, pool_fee) on Optimism
        "BTC/USDT": {
            "token_in": "0x68f180fcCe6836688e9084f035309E29Bf0A2095",   # WBTC  # gitleaks:allow
            "token_out": "0x94b008aA00579c1307B0EF2c499aD98a8ce58e58",  # USDT  # gitleaks:allow
            "pool_fee": 500,
            "dex_pair": "WBTC/USDT",
        },
        "ETH/USDT": {
            "token_in": "0x4200000000000000000000000000000000000006",     # WETH  # gitleaks:allow
            "token_out": "0x94b008aA00579c1307B0EF2c499aD98a8ce58e58",  # USDT  # gitleaks:allow
            "pool_fee": 500,
            "dex_pair": "WETH/USDT",
        },
        "LINK/USDT": {
            "token_in": "0x350a791Bfc2C21F9Ed5d10980Dad2e2638ffa7f6",   # LINK  # gitleaks:allow
            "token_out": "0x94b008aA00579c1307B0EF2c499aD98a8ce58e58",  # USDT  # gitleaks:allow
            "pool_fee": 3000,
            "dex_pair": "LINK/USDT",
        },
        "OP/USDT": {
            "token_in": "0x4200000000000000000000000000000000000042",     # OP  # gitleaks:allow
            "token_out": "0x94b008aA00579c1307B0EF2c499aD98a8ce58e58",  # USDT  # gitleaks:allow
            "pool_fee": 3000,
            "dex_pair": "OP/USDT",
        },
    },
}


def normalize_dex_pair(dex_pair: str) -> str:
    """Convert a DEX pair name to CEX-equivalent for comparison."""
    base, quote = dex_pair.split("/")
    base = TOKEN_ALIASES.get(base, base)
    quote = TOKEN_ALIASES.get(quote, quote)
    return f"{base}/{quote}"
