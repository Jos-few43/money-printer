"""
Cross-Exchange Arbitrage Module

Detect and analyze arbitrage opportunities across multiple exchanges.

Features:
- Real-time price monitoring across exchanges
- Arbitrage opportunity detection with fee consideration
- Latency arbitrage detection
- Triangular arbitrage for fiat/crypto pairs
- Execution simulation and profit estimation

Usage:
    from cross_exchange.arbitrage import CrossExchangeArbitrage

    arb = CrossExchangeArbitrage()
    opportunities = arb.find_simple_arbitrage(
        exchanges=["kraken", "binance"],
        pair="BTC/USD"
    )
"""

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Optional

import numpy as np

logger = logging.getLogger(__name__)


@dataclass
class PriceSnapshot:
    """Price data from an exchange."""

    exchange: str
    pair: str
    bid: float
    ask: float
    bid_volume: float
    ask_volume: float
    timestamp: datetime
    latency_ms: Optional[float] = None


@dataclass
class ArbitrageOpportunity:
    """Detected arbitrage opportunity."""

    pair: str
    buy_exchange: str
    sell_exchange: str
    buy_price: float
    sell_price: float
    spread_pct: float
    gross_profit_pct: float
    net_profit_pct: float
    buy_fees_pct: float
    sell_fees_pct: float
    max_trade_size: float
    expected_profit: float
    timestamp: datetime
    confidence: str  # high, medium, low


@dataclass
class TriangularArbPath:
    """Triangular arbitrage path."""

    path: list[str]  # e.g., ["BTC", "ETH", "USD", "BTC"]
    exchanges: list[str]
    rates: list[float]
    profit_pct: float
    net_profit_pct: float
    timestamp: datetime


class CrossExchangeArbitrage:
    """Cross-exchange arbitrage detector."""

    # Default fees (maker/taker) - should be configured per exchange
    DEFAULT_FEES = {
        "kraken": {"maker": 0.0016, "taker": 0.0026},
        "binance": {"maker": 0.001, "taker": 0.001},
        "binance_us": {"maker": 0.001, "taker": 0.001},
        "coinbase": {"maker": 0.005, "taker": 0.006},
        "kucoin": {"maker": 0.001, "taker": 0.001},
        "bybit": {"maker": 0.001, "taker": 0.001},
    }

    def __init__(
        self,
        min_spread_pct: float = 0.5,  # Minimum 0.5% spread
        min_profit_pct: float = 0.1,  # Minimum 0.1% after fees
        max_latency_ms: int = 1000,  # Max acceptable latency
    ):
        """Initialize arbitrage detector.

        Args:
            min_spread_pct: Minimum spread to consider
            min_profit_pct: Minimum profit after fees
            max_latency_ms: Maximum acceptable latency difference
        """
        self.min_spread_pct = min_spread_pct
        self.min_profit_pct = min_profit_pct
        self.max_latency_ms = max_latency_ms
        self.price_cache: dict[str, PriceSnapshot] = {}
        self.opportunity_history: list[ArbitrageOpportunity] = []

    def update_price(
        self,
        exchange: str,
        pair: str,
        bid: float,
        ask: float,
        bid_vol: float = 0,
        ask_vol: float = 0,
        latency_ms: Optional[float] = None,
    ):
        """Update price cache with new data.

        Args:
            exchange: Exchange name
            pair: Trading pair
            bid: Best bid price
            ask: Best ask price
            bid_vol: Bid volume
            ask_vol: Ask volume
            latency_ms: API latency
        """
        key = f"{exchange}:{pair}"
        self.price_cache[key] = PriceSnapshot(
            exchange=exchange,
            pair=pair,
            bid=bid,
            ask=ask,
            bid_volume=bid_vol,
            ask_volume=ask_vol,
            timestamp=datetime.utcnow(),
            latency_ms=latency_ms,
        )

    def find_simple_arbitrage(
        self,
        pair: str,
        exchanges: Optional[list[str]] = None,
    ) -> list[ArbitrageOpportunity]:
        """Find simple arbitrage opportunities for a pair.

        Args:
            pair: Trading pair (e.g., "BTC/USD")
            exchanges: List of exchanges to check (None = all cached)

        Returns:
            List of arbitrage opportunities
        """
        opportunities = []

        # Get relevant price snapshots
        snapshots = []
        for key, snapshot in self.price_cache.items():
            if snapshot.pair == pair:
                if exchanges is None or snapshot.exchange in exchanges:
                    # Check if data is fresh (< 30 seconds)
                    age = (
                        datetime.utcnow() - snapshot.timestamp
                    ).total_seconds()
                    if age < 30:
                        snapshots.append(snapshot)

        if len(snapshots) < 2:
            return opportunities

        # Compare all pairs
        for i, buy_snap in enumerate(snapshots):
            for sell_snap in snapshots[i + 1 :]:
                # Try both directions
                opp1 = self._calculate_opportunity(buy_snap, sell_snap, pair)
                if opp1 and opp1.net_profit_pct >= self.min_profit_pct:
                    opportunities.append(opp1)

                opp2 = self._calculate_opportunity(sell_snap, buy_snap, pair)
                if opp2 and opp2.net_profit_pct >= self.min_profit_pct:
                    opportunities.append(opp2)

        # Sort by profit
        opportunities.sort(key=lambda x: x.net_profit_pct, reverse=True)

        # Store history
        self.opportunity_history.extend(opportunities)
        if len(self.opportunity_history) > 1000:
            self.opportunity_history = self.opportunity_history[-1000:]

        return opportunities

    def _calculate_opportunity(
        self,
        buy_snap: PriceSnapshot,
        sell_snap: PriceSnapshot,
        pair: str,
    ) -> Optional[ArbitrageOpportunity]:
        """Calculate arbitrage opportunity between two exchanges."""
        # Buy low, sell high
        buy_price = buy_snap.ask  # Buy at ask
        sell_price = sell_snap.bid  # Sell at bid

        if buy_price <= 0 or sell_price <= 0:
            return None

        spread_pct = (sell_price - buy_price) / buy_price * 100

        if spread_pct < self.min_spread_pct:
            return None

        # Get fees
        buy_fees = self.DEFAULT_FEES.get(buy_snap.exchange, {}).get(
            "taker", 0.002
        )
        sell_fees = self.DEFAULT_FEES.get(sell_snap.exchange, {}).get(
            "taker", 0.002
        )

        # Calculate max trade size (limited by available liquidity)
        max_size = min(buy_snap.ask_volume, sell_snap.bid_volume)

        # Calculate profits
        gross_profit = spread_pct
        total_fees = (buy_fees + sell_fees) * 100
        net_profit = gross_profit - total_fees

        # Determine confidence
        latency_diff = 0
        if buy_snap.latency_ms and sell_snap.latency_ms:
            latency_diff = abs(buy_snap.latency_ms - sell_snap.latency_ms)

        if net_profit > 1.0 and latency_diff < 100:
            confidence = "high"
        elif net_profit > 0.5:
            confidence = "medium"
        else:
            confidence = "low"

        return ArbitrageOpportunity(
            pair=pair,
            buy_exchange=buy_snap.exchange,
            sell_exchange=sell_snap.exchange,
            buy_price=buy_price,
            sell_price=sell_price,
            spread_pct=spread_pct,
            gross_profit_pct=gross_profit,
            net_profit_pct=net_profit,
            buy_fees_pct=buy_fees * 100,
            sell_fees_pct=sell_fees * 100,
            max_trade_size=max_size,
            expected_profit=net_profit / 100 * max_size * buy_price,
            timestamp=datetime.utcnow(),
            confidence=confidence,
        )

    def find_triangular_arbitrage(
        self,
        base_currency: str = "BTC",
        quote_currency: str = "USD",
        exchanges: Optional[list[str]] = None,
    ) -> list[TriangularArbPath]:
        """Find triangular arbitrage opportunities.

        Example path: BTC -> ETH -> USD -> BTC

        Args:
            base_currency: Starting currency
            quote_currency: Target currency for conversion
            exchanges: Exchanges to check

        Returns:
            List of profitable triangular paths
        """
        opportunities = []

        # Common intermediate currencies for crypto
        intermediates = ["ETH", "USDT", "USDC", "BNB"]

        for exchange in exchanges or ["kraken", "binance"]:
            for intermediate in intermediates:
                # Path: base -> intermediate -> quote -> base
                pair1 = f"{base_currency}/{intermediate}"
                pair2 = f"{intermediate}/{quote_currency}"
                pair3 = f"{base_currency}/{quote_currency}"

                # Get rates (simplified - would need actual order book)
                rate1 = self._get_rate(exchange, pair1, "ask")
                rate2 = self._get_rate(exchange, pair2, "ask")
                rate3 = self._get_rate(exchange, pair3, "bid")

                if rate1 and rate2 and rate3:
                    # Calculate implied rate vs direct rate
                    implied_rate = rate1 * rate2

                    # Profit opportunity
                    if implied_rate < rate3:
                        profit_pct = (
                            (rate3 - implied_rate) / implied_rate * 100
                        )

                        fees = self.DEFAULT_FEES.get(exchange, {}).get(
                            "taker", 0.002
                        )
                        net_profit = profit_pct - (fees * 3 * 100)

                        if net_profit > self.min_profit_pct:
                            opportunities.append(
                                TriangularArbPath(
                                    path=[
                                        base_currency,
                                        intermediate,
                                        quote_currency,
                                        base_currency,
                                    ],
                                    exchanges=[exchange],
                                    rates=[rate1, rate2, rate3],
                                    profit_pct=profit_pct,
                                    net_profit_pct=net_profit,
                                    timestamp=datetime.utcnow(),
                                )
                            )

        return sorted(
            opportunities, key=lambda x: x.net_profit_pct, reverse=True
        )

    def _get_rate(
        self,
        exchange: str,
        pair: str,
        side: str = "ask",
    ) -> Optional[float]:
        """Get cached rate for pair."""
        key = f"{exchange}:{pair}"
        snapshot = self.price_cache.get(key)

        if not snapshot:
            return None

        # Check freshness
        age = (datetime.utcnow() - snapshot.timestamp).total_seconds()
        if age > 30:
            return None

        return snapshot.ask if side == "ask" else snapshot.bid

    def estimate_execution_profit(
        self,
        opportunity: ArbitrageOpportunity,
        trade_size: float,
        slippage_pct: float = 0.1,
    ) -> dict:
        """Estimate realistic profit including slippage.

        Args:
            opportunity: Arbitrage opportunity
            trade_size: Trade size in base currency
            slippage_pct: Expected slippage per leg

        Returns:
            Profit estimation details
        """
        buy_cost = trade_size * opportunity.buy_price
        sell_revenue = trade_size * opportunity.sell_price

        # Apply slippage
        buy_cost *= 1 + slippage_pct / 100
        sell_revenue *= 1 - slippage_pct / 100

        # Apply fees
        buy_fees = buy_cost * (opportunity.buy_fees_pct / 100)
        sell_fees = sell_revenue * (opportunity.sell_fees_pct / 100)

        gross_profit = sell_revenue - buy_cost
        total_fees = buy_fees + sell_fees
        net_profit = gross_profit - total_fees

        return {
            "trade_size": trade_size,
            "buy_cost": buy_cost,
            "sell_revenue": sell_revenue,
            "gross_profit": gross_profit,
            "total_fees": total_fees,
            "net_profit": net_profit,
            "net_profit_pct": (net_profit / buy_cost) * 100,
            "break_even": buy_cost + total_fees,
        }

    def get_arbitrage_statistics(self, hours: int = 24) -> dict:
        """Get arbitrage statistics for recent period.

        Args:
            hours: Lookback period

        Returns:
            Statistics dictionary
        """
        cutoff = datetime.utcnow() - timedelta(hours=hours)
        recent = [
            opp for opp in self.opportunity_history if opp.timestamp > cutoff
        ]

        if not recent:
            return {"opportunities_found": 0}

        profits = [opp.net_profit_pct for opp in recent]
        high_conf = [opp for opp in recent if opp.confidence == "high"]

        return {
            "opportunities_found": len(recent),
            "high_confidence": len(high_conf),
            "avg_profit_pct": np.mean(profits),
            "max_profit_pct": max(profits),
            "min_profit_pct": min(profits),
            "profitable_opportunities": sum(1 for p in profits if p > 0),
            "top_pairs": self._get_top_pairs(recent),
        }

    def _get_top_pairs(
        self, opportunities: list[ArbitrageOpportunity], n: int = 5
    ) -> list:
        """Get top pairs by opportunity count."""
        pair_counts = {}
        for opp in opportunities:
            pair_counts[opp.pair] = pair_counts.get(opp.pair, 0) + 1

        sorted_pairs = sorted(
            pair_counts.items(), key=lambda x: x[1], reverse=True
        )
        return sorted_pairs[:n]


class LatencyArbitrageDetector:
    """Detect latency arbitrage opportunities."""

    def __init__(self, speed_advantage_ms: float = 50):
        """Initialize latency arb detector.

        Args:
            speed_advantage_ms: Speed advantage in milliseconds
        """
        self.speed_advantage = speed_advantage_ms

    def analyze_market_impact(
        self,
        large_order_size: float,
        order_book_depth: dict,
        current_price: float,
    ) -> dict:
        """Analyze impact of large order for latency arb.

        Args:
            large_order_size: Size of incoming order
            order_book_depth: Order book depth data
            current_price: Current market price

        Returns:
            Impact analysis
        """
        # Calculate expected price impact
        bids = order_book_depth.get("bids", [])
        asks = order_book_depth.get("asks", [])

        # Simulate fill
        remaining = large_order_size
        avg_fill_price = 0
        total_filled = 0

        for price, volume in asks:  # Buying
            fill = min(volume, remaining)
            avg_fill_price += price * fill
            total_filled += fill
            remaining -= fill
            if remaining <= 0:
                break

        if total_filled > 0:
            avg_fill_price /= total_filled
            impact_pct = (avg_fill_price - current_price) / current_price * 100
        else:
            impact_pct = 0
            avg_fill_price = current_price

        return {
            "expected_impact_pct": impact_pct,
            "avg_fill_price": avg_fill_price,
            "executable_size": total_filled,
            "latency_advantage_needed_ms": self.speed_advantage,
        }
