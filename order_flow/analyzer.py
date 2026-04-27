"""
Order Flow Analysis Module

Market microstructure analysis for footprint-style volume and order book imbalance.

Features:
- Order book imbalance (bid/ask depth ratio)
- Delta volume (buy vs sell pressure)
- Bid-ask spread analysis
- Footprint-style volume profile per price level
- Liquidity depth tracking

Usage:
    from order_flow.analyzer import OrderFlowAnalyzer

    analyzer = OrderFlowAnalyzer()
    imbalance = analyzer.calculate_order_book_imbalance(
        bids=[(100, 10), (99, 20)],
        asks=[(101, 5), (102, 15)]
    )
"""

import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Optional

import numpy as np

logger = logging.getLogger(__name__)


@dataclass
class OrderBookLevel:
    """Single order book level."""

    price: float
    volume: float
    count: int = 1


@dataclass
class OrderBookSnapshot:
    """Complete order book state."""

    timestamp: datetime
    bids: list[OrderBookLevel]
    asks: list[OrderBookLevel]
    spread: float = 0.0
    mid_price: float = 0.0

    def __post_init__(self):
        if self.bids and self.asks:
            best_bid = self.bids[0].price
            best_ask = self.asks[0].price
            self.spread = best_ask - best_bid
            self.mid_price = (best_bid + best_ask) / 2


@dataclass
class DeltaVolume:
    """Volume delta analysis (buy vs sell pressure)."""

    timestamp: datetime
    buy_volume: float  # Market orders hitting asks
    sell_volume: float  # Market orders hitting bids
    delta: float  # buy - sell
    cumulative_delta: float
    buy_imbalance: float  # buy / (buy + sell)


@dataclass
class FootprintBar:
    """Footprint-style volume profile per price level."""

    timestamp: datetime
    open: float
    high: float
    low: float
    close: float
    volume_by_price: dict[float, dict]  # price -> {buy_vol, sell_vol, total}
    delta: float
    imbalance: float


@dataclass
class LiquidityProfile:
    """Liquidity depth analysis."""

    timestamp: datetime
    bid_depth_1pct: float  # Volume within 1% of best bid
    ask_depth_1pct: float
    bid_depth_5pct: float
    ask_depth_5pct: float
    total_depth_ratio: float  # bid_depth / ask_depth
    slippage_estimate: float  # Estimated slippage for market order


class OrderFlowAnalyzer:
    """Analyze order flow and market microstructure."""

    def __init__(
        self,
        depth_levels: int = 10,
        delta_lookback: int = 20,
    ):
        """Initialize order flow analyzer.

        Args:
            depth_levels: Number of order book levels to analyze
            delta_lookback: Bars for cumulative delta calculation
        """
        self.depth_levels = depth_levels
        self.delta_lookback = delta_lookback
        self.delta_history: list[DeltaVolume] = []

    def calculate_order_book_imbalance(
        self,
        bids: list[tuple[float, float]],
        asks: list[tuple[float, float]],
        depth: int = 5,
    ) -> dict:
        """Calculate order book imbalance ratio.

        Args:
            bids: List of (price, volume) for bids
            asks: List of (price, volume) for asks
            depth: Number of levels to include

        Returns:
            Dictionary with imbalance metrics
        """
        if not bids or not asks:
            return {"imbalance": 0.5, "bid_volume": 0, "ask_volume": 0}

        # Sum volumes up to depth levels
        bid_volume = sum(vol for _, vol in bids[:depth])
        ask_volume = sum(vol for _, vol in asks[:depth])

        total = bid_volume + ask_volume
        if total == 0:
            return {"imbalance": 0.5, "bid_volume": 0, "ask_volume": 0}

        # Imbalance: 0 = all asks, 1 = all bids, 0.5 = balanced
        imbalance = bid_volume / total

        return {
            "imbalance": imbalance,
            "bid_volume": bid_volume,
            "ask_volume": ask_volume,
            "ratio": (
                bid_volume / ask_volume if ask_volume > 0 else float("inf")
            ),
            "signal": self._interpret_imbalance(imbalance),
        }

    def _interpret_imbalance(self, imbalance: float) -> str:
        """Interpret imbalance level."""
        if imbalance > 0.7:
            return "strong_buy"
        elif imbalance > 0.6:
            return "moderate_buy"
        elif imbalance < 0.3:
            return "strong_sell"
        elif imbalance < 0.4:
            return "moderate_sell"
        else:
            return "neutral"

    def calculate_delta_volume(
        self,
        trades: list[dict],
        timestamp: Optional[datetime] = None,
    ) -> DeltaVolume:
        """Calculate delta volume from tick data.

        Args:
            trades: List of trades with price, volume, side
            timestamp: Bar timestamp

        Returns:
            DeltaVolume analysis
        """
        buy_volume = sum(t["volume"] for t in trades if t.get("side") == "buy")
        sell_volume = sum(
            t["volume"] for t in trades if t.get("side") == "sell"
        )

        # Estimate from price movement if side not available
        if buy_volume == 0 and sell_volume == 0:
            # Use aggressive assumption: price up = buying pressure
            buy_volume = sum(t["volume"] for t in trades) * 0.5
            sell_volume = buy_volume

        delta = buy_volume - sell_volume
        total = buy_volume + sell_volume

        # Calculate cumulative delta
        cumulative = delta
        if self.delta_history:
            cumulative += self.delta_history[-1].cumulative_delta

        result = DeltaVolume(
            timestamp=timestamp or datetime.utcnow(),
            buy_volume=buy_volume,
            sell_volume=sell_volume,
            delta=delta,
            cumulative_delta=cumulative,
            buy_imbalance=buy_volume / total if total > 0 else 0.5,
        )

        self.delta_history.append(result)
        if len(self.delta_history) > self.delta_lookback:
            self.delta_history.pop(0)

        return result

    def create_footprint_bar(
        self,
        ohlcv: dict,
        bid_volumes: dict[float, float],
        ask_volumes: dict[float, float],
    ) -> FootprintBar:
        """Create footprint-style volume profile.

        Args:
            ohlcv: OHLCV data
            bid_volumes: Volume at bid per price level
            ask_volumes: Volume at ask per price level

        Returns:
            FootprintBar with volume profile
        """
        all_prices = set(bid_volumes.keys()) | set(ask_volumes.keys())

        volume_by_price = {}
        total_buy = 0
        total_sell = 0

        for price in sorted(all_prices):
            buy_vol = ask_volumes.get(price, 0)  # Hitting ask = buying
            sell_vol = bid_volumes.get(price, 0)  # Hitting bid = selling
            total = buy_vol + sell_vol

            volume_by_price[price] = {
                "buy_volume": buy_vol,
                "sell_volume": sell_vol,
                "total": total,
                "delta": buy_vol - sell_vol,
                "imbalance": buy_vol / total if total > 0 else 0.5,
            }

            total_buy += buy_vol
            total_sell += sell_vol

        return FootprintBar(
            timestamp=ohlcv.get("timestamp", datetime.utcnow()),
            open=ohlcv["open"],
            high=ohlcv["high"],
            low=ohlcv["low"],
            close=ohlcv["close"],
            volume_by_price=volume_by_price,
            delta=total_buy - total_sell,
            imbalance=(
                total_buy / (total_buy + total_sell)
                if (total_buy + total_sell) > 0
                else 0.5
            ),
        )

    def analyze_liquidity(
        self,
        bids: list[tuple[float, float]],
        asks: list[tuple[float, float]],
        mid_price: float,
        order_size: float = 1.0,
    ) -> LiquidityProfile:
        """Analyze liquidity depth and estimate slippage.

        Args:
            bids: List of (price, volume) for bids
            asks: List of (price, volume) for asks
            mid_price: Current mid price
            order_size: Hypothetical market order size

        Returns:
            LiquidityProfile with depth analysis
        """
        # Calculate depth at various price distances
        bid_1pct = self._calculate_depth(bids, mid_price, 0.01)
        ask_1pct = self._calculate_depth(asks, mid_price, 0.01, is_ask=True)
        bid_5pct = self._calculate_depth(bids, mid_price, 0.05)
        ask_5pct = self._calculate_depth(asks, mid_price, 0.05, is_ask=True)

        # Estimate slippage for market order
        slippage = self._estimate_slippage(
            asks if order_size > 0 else bids, abs(order_size)
        )

        return LiquidityProfile(
            timestamp=datetime.utcnow(),
            bid_depth_1pct=bid_1pct,
            ask_depth_1pct=ask_1pct,
            bid_depth_5pct=bid_5pct,
            ask_depth_5pct=ask_5pct,
            total_depth_ratio=(
                bid_1pct / ask_1pct if ask_1pct > 0 else float("inf")
            ),
            slippage_estimate=slippage,
        )

    def _calculate_depth(
        self,
        levels: list[tuple[float, float]],
        mid_price: float,
        pct_distance: float,
        is_ask: bool = False,
    ) -> float:
        """Calculate total volume within price distance."""
        if not levels:
            return 0

        limit_price = mid_price * (
            1 + pct_distance if is_ask else 1 - pct_distance
        )

        total = 0
        for price, volume in levels:
            if is_ask:
                if price <= limit_price:
                    total += volume
            else:
                if price >= limit_price:
                    total += volume

        return total

    def _estimate_slippage(
        self,
        levels: list[tuple[float, float]],
        order_size: float,
    ) -> float:
        """Estimate slippage for market order."""
        if not levels or order_size <= 0:
            return 0

        remaining = order_size
        weighted_sum = 0
        total_filled = 0

        for price, volume in levels:
            fill = min(volume, remaining)
            weighted_sum += price * fill
            total_filled += fill
            remaining -= fill

            if remaining <= 0:
                break

        if total_filled == 0:
            return 0

        avg_price = weighted_sum / total_filled
        best_price = levels[0][0]

        return abs(avg_price - best_price) / best_price * 100  # As percentage

    def detect_absorption(
        self,
        footprint_bar: FootprintBar,
        threshold: float = 3.0,
    ) -> list[dict]:
        """Detect absorption (large volume at single price without breaking).

        Args:
            footprint_bar: Footprint bar to analyze
            threshold: Volume threshold as multiple of average

        Returns:
            List of absorption events
        """
        if not footprint_bar.volume_by_price:
            return []

        volumes = [v["total"] for v in footprint_bar.volume_by_price.values()]
        avg_volume = np.mean(volumes)

        absorptions = []
        for price, data in footprint_bar.volume_by_price.items():
            if data["total"] > avg_volume * threshold:
                # Check if price didn't break through
                at_high = abs(price - footprint_bar.high) < 0.01
                at_low = abs(price - footprint_bar.low) < 0.01

                if at_high or at_low:
                    absorptions.append(
                        {
                            "price": price,
                            "volume": data["total"],
                            "buy_volume": data["buy_volume"],
                            "sell_volume": data["sell_volume"],
                            "type": (
                                "ask_absorption"
                                if at_high
                                else "bid_absorption"
                            ),
                            "ratio": data["total"] / avg_volume,
                        }
                    )

        return absorptions

    def get_delta_divergence(
        self,
        price: float,
        delta: float,
        lookback: int = 10,
    ) -> Optional[str]:
        """Detect delta divergence (price vs delta disagreement).

        Args:
            price: Current price
            delta: Current delta
            lookback: Number of bars to compare

        Returns:
            Divergence type or None
        """
        if len(self.delta_history) < lookback:
            return None

        recent_deltas = [d.delta for d in self.delta_history[-lookback:]]
        prev_delta = recent_deltas[0]

        # Bullish divergence: price lower, delta higher
        # Bearish divergence: price higher, delta lower

        # Simplified check - would need price history for full analysis
        if delta > prev_delta * 1.5:
            return "bullish"
        elif delta < prev_delta * 0.5:
            return "bearish"

        return None


class OrderFlowSignalProvider:
    """Generate trading signals from order flow analysis."""

    def __init__(self, analyzer: Optional[OrderFlowAnalyzer] = None):
        """Initialize signal provider."""
        self.analyzer = analyzer or OrderFlowAnalyzer()

    def generate_signal(
        self,
        order_book: dict,
        recent_trades: list[dict],
        threshold: float = 0.65,
    ) -> dict:
        """Generate trading signal from order flow.

        Args:
            order_book: Current order book state
            recent_trades: Recent trade data
            threshold: Imbalance threshold for signal

        Returns:
            Signal dictionary with strength and confidence
        """
        # Calculate order book imbalance
        imbalance = self.analyzer.calculate_order_book_imbalance(
            bids=order_book.get("bids", []),
            asks=order_book.get("asks", []),
        )

        # Calculate delta
        delta = self.analyzer.calculate_delta_volume(recent_trades)

        # Combine signals
        ob_signal = imbalance["imbalance"]
        delta_signal = delta.buy_imbalance

        # Weighted average (order book slightly more reliable)
        combined = ob_signal * 0.6 + delta_signal * 0.4

        # Determine signal
        if combined > threshold and ob_signal > 0.6:
            signal = "buy"
            strength = (combined - 0.5) * 2  # Normalize to 0-1
        elif combined < (1 - threshold) and ob_signal < 0.4:
            signal = "sell"
            strength = (0.5 - combined) * 2
        else:
            signal = "neutral"
            strength = 0

        return {
            "signal": signal,
            "strength": min(strength, 1.0),
            "order_book_imbalance": ob_signal,
            "delta_imbalance": delta_signal,
            "combined_score": combined,
            "bid_volume": imbalance["bid_volume"],
            "ask_volume": imbalance["ask_volume"],
            "timestamp": datetime.utcnow().isoformat(),
        }
