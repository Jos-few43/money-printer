"""
Unified DEX price fetcher that wraps all chain-specific fetchers.

Returns the same {venue: {pair: {bid, ask, volume, timestamp}}} format
as the existing PriceFetcher (CEX), enabling direct comparison.
"""

import logging
import os

from arbitrage.dex.jupiter import JupiterFetcher
from arbitrage.dex.uniswap import UniswapFetcher

logger = logging.getLogger(__name__)

# Map chain names to venue keys matching DEX_PAIR_MAP and UniswapFetcher.venue_name
_UNISWAP_VENUE = {
    "ethereum": "uniswap_eth",
    "base": "uniswap_base",
    "arbitrum": "uniswap_arb",
    "optimism": "uniswap_op",
}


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
                api_key = cfg.get("api_key", "") or os.environ.get(
                    "JUPITER_API_KEY", ""
                )
                jup = JupiterFetcher(
                    api_url=cfg.get(
                        "jupiter_api_url", "https://api.jup.ag/price/v3"
                    ),
                    api_key=api_key,
                )
                self.chain_fetchers["jupiter_sol"] = jup
                self._venue_fees["jupiter_sol"] = {
                    "swap_fee_pct": jup.swap_fee_pct,
                    "gas_cost_usd": jup.gas_cost_usd,
                }

            elif chain in ("ethereum", "base", "arbitrum", "optimism"):
                rpc_url = cfg.get("rpc_url", "")
                # Prefer Alchemy if API key is available (higher rate limits)
                alchemy_key = os.environ.get("ALCHEMY_API_KEY", "")
                alchemy_urls = {
                    "ethereum": f"https://eth-mainnet.g.alchemy.com/v2/{alchemy_key}",
                    "base": f"https://base-mainnet.g.alchemy.com/v2/{alchemy_key}",
                    "arbitrum": f"https://arb-mainnet.g.alchemy.com/v2/{alchemy_key}",
                    "optimism": f"https://opt-mainnet.g.alchemy.com/v2/{alchemy_key}",
                }
                if alchemy_key and chain in alchemy_urls:
                    rpc_url = alchemy_urls[chain]
                if not rpc_url:
                    logger.warning(
                        "No RPC URL configured for %s — skipping", chain
                    )
                    continue
                venue = _UNISWAP_VENUE[chain]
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
        return self._venue_fees.get(
            venue, {"swap_fee_pct": 0.003, "gas_cost_usd": 5.0}
        )
