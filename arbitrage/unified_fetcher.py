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
DEX_VENUES = {
    "jupiter_sol",
    "uniswap_eth",
    "uniswap_base",
    "uniswap_arb",
    "uniswap_op",
}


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
        """Fetch and merge tickers from all CEX and DEX venues."""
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
            gas_pct = (
                fees["gas_cost_usd"] / trade_size_usd
                if trade_size_usd > 0
                else 0
            )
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
                for sell_venue, sell_t in pair_venues[i + 1 :]:
                    for v_buy, t_buy, v_sell, t_sell in [
                        (buy_venue, buy_t, sell_venue, sell_t),
                        (sell_venue, sell_t, buy_venue, buy_t),
                    ]:
                        ask = t_buy["ask"]
                        bid = t_sell["bid"]
                        if bid <= ask:
                            continue

                        min_vol = min(t_buy["volume"], t_sell["volume"])
                        spread_type = self._classify_pair(v_buy, v_sell)
                        # Only apply volume filter if both are CEX
                        if (
                            spread_type == "cex_cex"
                            and min_vol < min_volume_usd
                        ):
                            continue

                        gross = (bid - ask) / ask
                        fee_cost = self._venue_fee(
                            v_buy, trade_size_usd
                        ) + self._venue_fee(v_sell, trade_size_usd)
                        slippage = self.slippage_pct * 2
                        net = gross - fee_cost - slippage

                        if net > 0:
                            opportunities.append(
                                ArbOpportunity(
                                    timestamp=time.time(),
                                    type=spread_type,
                                    route=f"{pair}:{v_buy}->{v_sell}",
                                    spread_pct=round(gross * 100, 4),
                                    net_profit_pct=round(net * 100, 4),
                                    volume_usd=min_vol,
                                    exchange_a=v_buy,
                                    exchange_b=v_sell,
                                )
                            )

        opportunities.sort(key=lambda o: o.net_profit_pct, reverse=True)
        return opportunities
