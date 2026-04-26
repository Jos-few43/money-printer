"""
Jupiter Price API fetcher for Solana DEX prices.

Jupiter aggregates across all Solana DEXs (Raydium, Orca, etc.) and returns
the best-route price. Free tier requires an API key (get one at portal.jup.ag).

API docs: https://dev.jup.ag/docs/api-setup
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
    def __init__(
        self,
        api_url: str = "https://api.jup.ag/price/v3",
        api_key: str = "",
        timeout: float = 10.0,
    ):
        self.api_url = api_url
        self.api_key = api_key
        self.timeout = timeout
        self.swap_fee_pct = 0.0025  # ~0.25% typical Jupiter route fee
        self.gas_cost_usd = 0.001  # Solana tx fee, negligible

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
            headers = {}
            if self.api_key:
                headers["x-api-key"] = self.api_key
            resp = httpx.get(
                self.api_url,
                params={"ids": ",".join(mints)},
                headers=headers,
                timeout=self.timeout,
            )
            resp.raise_for_status()
            return self.parse_response(resp.json(), pairs)
        except Exception as e:
            logger.warning("Jupiter API error: %s", e)
            return {}

    def parse_response(self, raw: dict, pairs: list[str]) -> dict:
        """Parse Jupiter Price API response into normalized ticker format.

        Supports both v2 ({data: {mint: {price}}}) and v3 ({mint: {usdPrice}}).
        Jupiter returns a single mid-market price (no bid/ask spread).
        We set bid = ask = price. The actual spread comes from the swap fee.
        """
        result = {}
        now_ms = int(time.time() * 1000)

        # v3 format: {mint: {usdPrice: float, ...}} (top-level)
        # v2 format: {data: {mint: {price: "string", ...}}}
        data = raw.get("data", raw)

        for mint_address, token_data in data.items():
            if mint_address in ("timeTaken",):
                continue

            cex_pair = _MINT_TO_PAIR.get(mint_address)
            if not cex_pair or cex_pair not in pairs:
                continue

            # v3 uses "usdPrice" (float), v2 uses "price" (string)
            price_val = token_data.get("usdPrice") or token_data.get("price")
            if not price_val:
                continue

            price = float(price_val)
            result[cex_pair] = {
                "bid": price,
                "ask": price,
                "volume": 0,
                "timestamp": now_ms,
            }

        return result
