"""
Funding Rate Arbitrage Strategy

Exploits discrepancies between perpetual swap funding rates and spot prices.

Strategy:
1. When funding rate is highly negative: Long perpetual + Short spot
   (earn funding payments while delta-neutral)
2. When funding rate is highly positive: Short perpetual + Long spot
   (earn funding payments while delta-neutral)

Exchanges: Binance, Bybit, dYdX, GMX, etc.
"""

import logging
import time
from dataclasses import dataclass

import httpx

logger = logging.getLogger(__name__)

# Funding rate thresholds for entry (% per 8-hour period)
FUNDING_ENTRY_THRESHOLD = 0.01  # 1%
FUNDING_EXIT_THRESHOLD = 0.005  # 0.5%


@dataclass
class FundingRate:
    symbol: str
    exchange: str
    rate_8h: float  # 8-hour funding rate
    rate_annual: float  # Annualized rate
    next_funding_time: int
    timestamp: int


@dataclass
class FundingArbOpportunity:
    symbol: str
    long_exchange: str  # Where to long (negative funding)
    short_exchange: str  # Where to short (positive funding)
    funding_diff: float  # Rate difference
    est_annual_return: float
    timestamp: int


class FundingRateFetcher:
    """Fetch funding rates from multiple perpetual exchanges."""

    def __init__(self):
        self.client = httpx.Client(timeout=30.0)

    def fetch_binance_funding(self, symbols: list[str]) -> list[FundingRate]:
        """Fetch funding rates from Binance."""
        rates = []

        for symbol in symbols:
            try:
                # Convert BTC/EUR to BTCEUR
                binance_symbol = symbol.replace("/", "")
                resp = self.client.get(
                    "https://fapi.binance.com/fapi/v1/premiumIndex",
                    params={"symbol": binance_symbol},
                )
                resp.raise_for_status()
                data = resp.json()

                rate_8h = float(data.get("lastFundingRate", 0))
                rates.append(
                    FundingRate(
                        symbol=symbol,
                        exchange="binance_perp",
                        rate_8h=rate_8h,
                        rate_annual=rate_8h * 3 * 365,  # 3 periods per day
                        next_funding_time=int(
                            data.get("nextFundingTime", 0) / 1000
                        ),
                        timestamp=int(time.time()),
                    )
                )
            except Exception as e:
                logger.warning(
                    "Binance funding fetch failed for %s: %s", symbol, e
                )

        return rates

    def fetch_bybit_funding(self, symbols: list[str]) -> list[FundingRate]:
        """Fetch funding rates from Bybit."""
        rates = []

        for symbol in symbols:
            try:
                resp = self.client.get(
                    "https://api.bybit.com/v5/market/tickers",
                    params={
                        "category": "linear",
                        "symbol": symbol.replace("/", ""),
                    },
                )
                resp.raise_for_status()
                data = resp.json()

                if data.get("result") and data["result"].get("list"):
                    ticker = data["result"]["list"][0]
                    rate_8h = float(ticker.get("fundingRate", 0))
                    rates.append(
                        FundingRate(
                            symbol=symbol,
                            exchange="bybit_perp",
                            rate_8h=rate_8h,
                            rate_annual=rate_8h * 3 * 365,
                            next_funding_time=int(
                                ticker.get("nextFundingTime", 0) / 1000
                            ),
                            timestamp=int(time.time()),
                        )
                    )
            except Exception as e:
                logger.warning(
                    "Bybit funding fetch failed for %s: %s", symbol, e
                )

        return rates

    def fetch_all_funding(self, symbols: list[str]) -> list[FundingRate]:
        """Fetch funding rates from all supported exchanges."""
        all_rates = []
        all_rates.extend(self.fetch_binance_funding(symbols))
        all_rates.extend(self.fetch_bybit_funding(symbols))
        return all_rates


class FundingArbitrageStrategy:
    """
    Funding rate arbitrage strategy.

    Captures funding rate payments while maintaining delta-neutral position.
    """

    def __init__(self, min_rate_diff: float = 0.005):
        """
        Args:
            min_rate_diff: Minimum funding rate difference to trigger trade (0.5%)
        """
        self.fetcher = FundingRateFetcher()
        self.min_rate_diff = min_rate_diff
        self._positions: dict[str, dict] = {}  # Track open positions

    def find_opportunities(
        self, symbols: list[str]
    ) -> list[FundingArbOpportunity]:
        """Find funding rate arbitrage opportunities.

        Args:
            symbols: List of trading pairs (e.g., ["BTC/USDT", "ETH/USDT"])

        Returns:
            List of FundingArbOpportunity objects
        """
        rates = self.fetcher.fetch_all_funding(symbols)
        opportunities = []

        # Group by symbol
        by_symbol: dict[str, list[FundingRate]] = {}
        for rate in rates:
            if rate.symbol not in by_symbol:
                by_symbol[rate.symbol] = []
            by_symbol[rate.symbol].append(rate)

        # Find cross-exchange spreads
        for symbol, symbol_rates in by_symbol.items():
            if len(symbol_rates) < 2:
                continue

            # Sort by rate
            sorted_rates = sorted(symbol_rates, key=lambda x: x.rate_8h)
            lowest = sorted_rates[0]
            highest = sorted_rates[-1]

            diff = highest.rate_8h - lowest.rate_8h

            if abs(diff) >= self.min_rate_diff:
                opportunities.append(
                    FundingArbOpportunity(
                        symbol=symbol,
                        long_exchange=lowest.exchange,  # Long where funding is negative
                        short_exchange=highest.exchange,  # Short where funding is positive
                        funding_diff=diff,
                        est_annual_return=abs(diff) * 3 * 365,
                        timestamp=int(time.time()),
                    )
                )

        return sorted(
            opportunities, key=lambda x: x.est_annual_return, reverse=True
        )

    def calculate_position_size(
        self,
        opportunity: FundingArbOpportunity,
        capital_usd: float,
        max_position_pct: float = 0.1,
    ) -> dict:
        """Calculate position sizes for funding arb.

        Args:
            opportunity: The arb opportunity
            capital_usd: Total capital available
            max_position_pct: Max % of capital per trade

        Returns:
            Dict with position details
        """
        position_size = min(capital_usd * max_position_pct, 10000)

        return {
            "symbol": opportunity.symbol,
            "long_exchange": opportunity.long_exchange,
            "short_exchange": opportunity.short_exchange,
            "position_size_usd": position_size,
            "est_daily_funding": position_size * opportunity.funding_diff,
            "est_annual_return_usd": position_size
            * opportunity.est_annual_return
            / 100,
        }

    def should_enter(self, opportunity: FundingArbOpportunity) -> bool:
        """Determine if we should enter the trade."""
        # Enter if funding diff is significant
        return abs(opportunity.funding_diff) >= FUNDING_ENTRY_THRESHOLD

    def should_exit(self, current_rate_diff: float) -> bool:
        """Determine if we should exit the trade."""
        # Exit if funding diff narrows
        return abs(current_rate_diff) < FUNDING_EXIT_THRESHOLD
