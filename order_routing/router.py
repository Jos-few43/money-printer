"""
Smart Order Routing Module
Provides liquidity analysis and optimal order routing across venues.

Features:
- Order book depth analysis
- Liquidity aggregation across exchanges
- Smart order routing to minimize slippage
- Order size optimization
- Execution quality tracking
"""

import numpy as np
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple
from datetime import datetime
from collections import defaultdict
import logging

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


@dataclass
class LiquiditySnapshot:
    """Represents liquidity at a specific price level"""

    price: float
    volume: float
    side: str  # 'bid' or 'ask'
    exchange: str
    timestamp: datetime = field(default_factory=datetime.now)


@dataclass
class AggregatedLiquidity:
    """Aggregated liquidity across exchanges"""

    bids: List[Tuple[float, float]]  # (price, volume)
    asks: List[Tuple[float, float]]  # (price, volume)
    total_bid_volume: float = 0.0
    total_ask_volume: float = 0.0
    spread: float = 0.0
    timestamp: datetime = field(default_factory=datetime.now)


@dataclass
class ExecutionQuality:
    """Execution quality metrics"""

    order_id: str
    expected_price: float
    actual_price: float
    expected_volume: float
    actual_volume: float
    slippage_bps: float
    market_impact_bps: float
    execution_time_ms: float
    venue: str
    timestamp: datetime = field(default_factory=datetime.now)


class LiquidityAnalyzer:
    """Analyzes order book liquidity and depth"""

    def __init__(self, depth_levels: int = 10):
        self.depth_levels = depth_levels
        self.order_books: Dict[str, Dict] = defaultdict(
            lambda: {"bids": [], "asks": []}
        )
        self.liquidity_history: List[AggregatedLiquidity] = []

    def update_order_book(
        self,
        exchange: str,
        symbol: str,
        bids: List[Tuple[float, float]],
        asks: List[Tuple[float, float]],
    ):
        """Update order book for an exchange"""
        key = f"{exchange}:{symbol}"
        self.order_books[key] = {
            "bids": sorted(bids, key=lambda x: x[0], reverse=True)[
                : self.depth_levels
            ],
            "asks": sorted(asks, key=lambda x: x[0])[: self.depth_levels],
            "timestamp": datetime.now(),
        }

    def aggregate_liquidity(
        self, symbol: str, exchanges: List[str]
    ) -> AggregatedLiquidity:
        """Aggregate liquidity across multiple exchanges"""
        all_bids = []
        all_asks = []

        for exchange in exchanges:
            key = f"{exchange}:{symbol}"
            book = self.order_books.get(key, {"bids": [], "asks": []})
            all_bids.extend(
                [(price, vol, exchange) for price, vol in book["bids"]]
            )
            all_asks.extend(
                [(price, vol, exchange) for price, vol in book["asks"]]
            )

        # Sort and aggregate
        all_bids.sort(key=lambda x: x[0], reverse=True)
        all_asks.sort(key=lambda x: x[0])

        # Merge same-price levels
        merged_bids = self._merge_levels([(p, v) for p, v, _ in all_bids])
        merged_asks = self._merge_levels([(p, v) for p, v, _ in all_asks])

        total_bid = sum(vol for _, vol in merged_bids)
        total_ask = sum(vol for _, vol in merged_asks)
        spread = (
            merged_asks[0][0] - merged_bids[0][0]
            if merged_asks and merged_bids
            else 0
        )

        agg = AggregatedLiquidity(
            bids=merged_bids[: self.depth_levels],
            asks=merged_asks[: self.depth_levels],
            total_bid_volume=total_bid,
            total_ask_volume=total_ask,
            spread=spread,
        )

        self.liquidity_history.append(agg)
        if len(self.liquidity_history) > 1000:
            self.liquidity_history = self.liquidity_history[-1000:]

        return agg

    def _merge_levels(
        self, levels: List[Tuple[float, float]]
    ) -> List[Tuple[float, float]]:
        """Merge price levels with same price"""
        if not levels:
            return []

        merged = []
        current_price, current_vol = levels[0]

        for price, vol in levels[1:]:
            if abs(price - current_price) < 1e-8:
                current_vol += vol
            else:
                merged.append((current_price, current_vol))
                current_price, current_vol = price, vol

        merged.append((current_price, current_vol))
        return merged

    def estimate_market_impact(
        self,
        symbol: str,
        volume: float,
        side: str,
        exchanges: List[str],
        max_slippage_bps: float = 50,
    ) -> Tuple[float, float, List[str]]:
        """
        Estimate market impact for a given order size

        Returns:
            (average_price, total_slippage_bps, venues_used)
        """
        agg = self.aggregate_liquidity(symbol, exchanges)
        levels = agg.asks if side == "buy" else agg.bids

        if not levels:
            return 0.0, 0.0, []

        remaining = volume
        weighted_sum = 0.0
        total_filled = 0.0
        venues_used = set()

        reference_price = levels[0][0]

        for price, vol in levels:
            if remaining <= 0:
                break

            fill_vol = min(remaining, vol)
            weighted_sum += price * fill_vol
            total_filled += fill_vol
            remaining -= fill_vol

            # Track which venues would be hit at this level
            # (In real implementation, track by exchange)

        if total_filled < volume:
            logger.warning(f"Insufficient liquidity for {volume} {symbol}")

        avg_price = weighted_sum / total_filled if total_filled > 0 else 0
        slippage_bps = (
            abs(avg_price - reference_price) / reference_price * 10000
        )

        return avg_price, slippage_bps, list(venues_used)

    def get_liquidity_score(self, symbol: str, exchanges: List[str]) -> float:
        """
        Calculate liquidity score (0-1) based on:
        - Order book depth
        - Spread tightness
        - Volume balance
        """
        agg = self.aggregate_liquidity(symbol, exchanges)

        if not agg.bids or not agg.asks:
            return 0.0

        # Spread score (lower is better)
        mid_price = (agg.bids[0][0] + agg.asks[0][0]) / 2
        spread_pct = agg.spread / mid_price * 100
        spread_score = max(0, 1 - spread_pct / 0.5)  # 0.5% spread = 0 score

        # Depth score (more volume = better)
        total_volume = agg.total_bid_volume + agg.total_ask_volume
        depth_score = min(1.0, total_volume / 100)  # Normalize to 100 BTC

        # Balance score (equal bid/ask = better)
        if agg.total_bid_volume + agg.total_ask_volume > 0:
            balance = min(agg.total_bid_volume, agg.total_ask_volume) / max(
                agg.total_bid_volume, agg.total_ask_volume
            )
        else:
            balance = 0.0

        # Weighted composite
        return spread_score * 0.4 + depth_score * 0.4 + balance * 0.2


class SmartOrderRouter:
    """Routes orders optimally across venues"""

    def __init__(
        self,
        liquidity_analyzer: LiquidityAnalyzer,
        max_slippage_bps: float = 30,
        min_liquidity_score: float = 0.3,
    ):
        self.analyzer = liquidity_analyzer
        self.max_slippage_bps = max_slippage_bps
        self.min_liquidity_score = min_liquidity_score
        self.venue_priorities: Dict[str, float] = {}
        self.routing_history: List[Dict] = []

    def set_venue_priority(self, venue: str, priority: float):
        """Set routing priority for a venue (0-1)"""
        self.venue_priorities[venue] = priority

    def route_order(
        self,
        symbol: str,
        side: str,
        volume: float,
        order_type: str = "market",
        preferred_venues: Optional[List[str]] = None,
    ) -> Dict:
        """
        Determine optimal routing for an order

        Returns:
            {
                'strategy': 'single_venue' | 'split' | 'sweep',
                'splits': [{'venue': str, 'volume': float, 'price': float}],
                'expected_slippage_bps': float,
                'total_cost': float
            }
        """
        venues = preferred_venues or list(self.venue_priorities.keys())

        # Check if we can execute on single venue
        single_venue_result = self._try_single_venue(
            symbol, side, volume, venues
        )

        if (
            single_venue_result
            and single_venue_result["expected_slippage_bps"]
            <= self.max_slippage_bps
        ):
            return single_venue_result

        # Try splitting across venues
        split_result = self._optimize_split(symbol, side, volume, venues)

        if split_result["expected_slippage_bps"] <= self.max_slippage_bps:
            return split_result

        # Fall back to sweep across all venues
        return self._create_sweep_order(symbol, side, volume, venues)

    def _try_single_venue(
        self, symbol: str, side: str, volume: float, venues: List[str]
    ) -> Optional[Dict]:
        """Try to find a single venue that can handle the order"""
        best_venue = None
        best_slippage = float("inf")
        best_price = 0

        for venue in venues:
            price, slippage, _ = self.analyzer.estimate_market_impact(
                symbol, volume, side, [venue]
            )

            priority = self.venue_priorities.get(venue, 0.5)
            adjusted_slippage = (
                slippage / priority
            )  # Prioritize preferred venues

            if adjusted_slippage < best_slippage:
                best_slippage = adjusted_slippage
                best_venue = venue
                best_price = price

        if best_venue and best_slippage <= self.max_slippage_bps:
            return {
                "strategy": "single_venue",
                "splits": [
                    {
                        "venue": best_venue,
                        "volume": volume,
                        "price": best_price,
                    }
                ],
                "expected_slippage_bps": best_slippage,
                "total_cost": best_slippage,
            }

        return None

    def _optimize_split(
        self, symbol: str, side: str, volume: float, venues: List[str]
    ) -> Dict:
        """Optimize order splitting across venues"""
        # Simple heuristic: split proportional to available liquidity
        liquidity_scores = {}
        total_score = 0

        for venue in venues:
            score = self.analyzer.get_liquidity_score(symbol, [venue])
            priority = self.venue_priorities.get(venue, 0.5)
            weighted_score = score * priority
            liquidity_scores[venue] = weighted_score
            total_score += weighted_score

        if total_score == 0:
            # Equal split if no liquidity data
            splits = [
                {"venue": v, "volume": volume / len(venues), "price": 0}
                for v in venues
            ]
        else:
            splits = []
            remaining = volume

            for venue in sorted(
                venues, key=lambda x: liquidity_scores[x], reverse=True
            ):
                if remaining <= 0:
                    break

                ratio = liquidity_scores[venue] / total_score
                split_volume = min(volume * ratio, remaining)

                price, slippage, _ = self.analyzer.estimate_market_impact(
                    symbol, split_volume, side, [venue]
                )

                splits.append(
                    {
                        "venue": venue,
                        "volume": split_volume,
                        "price": price,
                        "slippage": slippage,
                    }
                )
                remaining -= split_volume

        # Calculate weighted average slippage
        total_slippage = (
            sum(s.get("slippage", 0) * s["volume"] / volume for s in splits)
            if volume > 0
            else 0
        )

        return {
            "strategy": "split",
            "splits": splits,
            "expected_slippage_bps": total_slippage,
            "total_cost": total_slippage,
        }

    def _create_sweep_order(
        self, symbol: str, side: str, volume: float, venues: List[str]
    ) -> Dict:
        """Create a sweep order that hits all venues"""
        # Get aggregated book and create fills
        agg = self.analyzer.aggregate_liquidity(symbol, venues)
        levels = agg.asks if side == "buy" else agg.bids

        splits = []
        remaining = volume
        total_slippage = 0

        for price, vol in levels[:20]:  # Top 20 levels
            if remaining <= 0:
                break

            fill_vol = min(remaining, vol)
            splits.append(
                {"venue": "aggregated", "volume": fill_vol, "price": price}
            )
            remaining -= fill_vol

        if remaining > 0:
            logger.warning(
                f"Sweep cannot fill complete volume, {remaining} remaining"
            )

        return {
            "strategy": "sweep",
            "splits": splits,
            "expected_slippage_bps": self.max_slippage_bps
            * 1.5,  # Assume higher slippage
            "total_cost": self.max_slippage_bps * 1.5,
        }


class ExecutionQualityTracker:
    """Tracks and analyzes execution quality"""

    def __init__(self, window_size: int = 100):
        self.window_size = window_size
        self.executions: List[ExecutionQuality] = []
        self.venue_stats: Dict[str, Dict] = defaultdict(
            lambda: {
                "count": 0,
                "avg_slippage": 0.0,
                "avg_time": 0.0,
                "total_volume": 0.0,
            }
        )

    def record_execution(self, execution: ExecutionQuality):
        """Record an execution for quality tracking"""
        self.executions.append(execution)

        if len(self.executions) > self.window_size:
            self.executions = self.executions[-self.window_size :]

        # Update venue stats
        stats = self.venue_stats[execution.venue]
        stats["count"] += 1
        stats["total_volume"] += execution.actual_volume

        # Update rolling averages
        stats["avg_slippage"] = (
            stats["avg_slippage"] * (stats["count"] - 1)
            + execution.slippage_bps
        ) / stats["count"]

        stats["avg_time"] = (
            stats["avg_time"] * (stats["count"] - 1)
            + execution.execution_time_ms
        ) / stats["count"]

    def get_venue_rankings(self) -> List[Tuple[str, float]]:
        """Get venues ranked by execution quality"""
        rankings = []

        for venue, stats in self.venue_stats.items():
            if stats["count"] < 5:  # Need minimum sample size
                continue

            # Score: lower slippage and time is better
            score = (
                1.0
                / (1 + stats["avg_slippage"] / 10)
                * 1.0
                / (1 + stats["avg_time"] / 1000)
            )

            rankings.append((venue, score))

        return sorted(rankings, key=lambda x: x[1], reverse=True)

    def get_summary_stats(self) -> Dict:
        """Get summary statistics"""
        if not self.executions:
            return {}

        slippages = [e.slippage_bps for e in self.executions]
        times = [e.execution_time_ms for e in self.executions]

        return {
            "total_executions": len(self.executions),
            "avg_slippage_bps": np.mean(slippages),
            "median_slippage_bps": np.median(slippages),
            "max_slippage_bps": max(slippages),
            "avg_execution_time_ms": np.mean(times),
            "venue_count": len(self.venue_stats),
            "venue_rankings": self.get_venue_rankings(),
        }


class OrderSizeOptimizer:
    """Optimizes order sizes to minimize market impact"""

    def __init__(
        self,
        liquidity_analyzer: LiquidityAnalyzer,
        max_participation_rate: float = 0.1,  # Max 10% of volume
        target_slippage_bps: float = 20,
    ):
        self.analyzer = liquidity_analyzer
        self.max_participation = max_participation_rate
        self.target_slippage = target_slippage_bps

    def optimize_size(
        self,
        symbol: str,
        side: str,
        total_volume: float,
        time_horizon_minutes: int,
        venues: List[str],
    ) -> List[Dict]:
        """
        Optimize order sizing over time

        Returns list of child orders with timing
        """
        # Check liquidity
        agg = self.analyzer.aggregate_liquidity(symbol, venues)
        available_liquidity = (
            agg.total_ask_volume if side == "buy" else agg.total_bid_volume
        )

        # Estimate single-shot impact
        _, slippage, _ = self.analyzer.estimate_market_impact(
            symbol, total_volume, side, venues
        )

        # If acceptable, single order
        if slippage <= self.target_slippage:
            return [
                {
                    "volume": total_volume,
                    "delay_minutes": 0,
                    "reason": "acceptable_liquidity",
                }
            ]

        # Calculate number of slices needed
        # Use square root law for market impact
        # Impact ~ sqrt(volume)
        n_slices = int(np.ceil((slippage / self.target_slippage) ** 2))
        n_slices = min(n_slices, time_horizon_minutes)  # At most 1 per minute

        # Create schedule
        slice_volume = total_volume / n_slices
        interval = time_horizon_minutes / n_slices

        schedule = []
        for i in range(n_slices):
            schedule.append(
                {
                    "volume": slice_volume,
                    "delay_minutes": i * interval,
                    "reason": f"slice_{i + 1}_of_{n_slices}",
                }
            )

        return schedule

    def twap_schedule(
        self,
        total_volume: float,
        time_horizon_minutes: int,
        n_slices: int = 12,
    ) -> List[Dict]:
        """Create TWAP (Time-Weighted Average Price) schedule"""
        slice_volume = total_volume / n_slices
        interval = time_horizon_minutes / n_slices

        return [
            {
                "volume": slice_volume,
                "delay_minutes": i * interval,
                "type": "TWAP",
            }
            for i in range(n_slices)
        ]

    def vwap_schedule(
        self,
        total_volume: float,
        time_horizon_minutes: int,
        volume_profile: Optional[List[float]] = None,
    ) -> List[Dict]:
        """Create VWAP (Volume-Weighted Average Price) schedule"""
        if volume_profile is None:
            # Default: U-shaped profile (more volume at open/close)
            n = 12
            volume_profile = [
                0.8,
                0.6,
                0.5,
                0.4,
                0.3,
                0.25,
                0.25,
                0.3,
                0.4,
                0.5,
                0.6,
                0.8,
            ]

        # Normalize profile
        total_profile = sum(volume_profile)
        normalized = [v / total_profile for v in volume_profile]

        schedule = []
        for i, weight in enumerate(normalized):
            schedule.append(
                {
                    "volume": total_volume * weight,
                    "delay_minutes": i
                    * (time_horizon_minutes / len(volume_profile)),
                    "type": "VWAP",
                    "weight": weight,
                }
            )

        return schedule


# Freqtrade Integration Functions


def create_liquidity_filter(
    liquidity_analyzer: LiquidityAnalyzer,
    min_liquidity_score: float = 0.3,
    max_spread_bps: float = 50,
):
    """
    Create a pair filter based on liquidity for freqtrade

    Usage in freqtrade:
        from order_routing.router import create_liquidity_filter

        class MyStrategy(IStrategy):
            def __init__(self, config):
                self.liquidity_filter = create_liquidity_filter(
                    liquidity_analyzer, min_liquidity_score=0.3
                )
    """

    def filter_pair(pair: str, **kwargs) -> bool:
        score = liquidity_analyzer.get_liquidity_score(
            pair, ["kraken", "binance"]
        )
        agg = liquidity_analyzer.aggregate_liquidity(
            pair, ["kraken", "binance"]
        )
        spread_bps = (
            (agg.spread / ((agg.bids[0][0] + agg.asks[0][0]) / 2)) * 10000
            if agg.bids and agg.asks
            else float("inf")
        )

        return score >= min_liquidity_score and spread_bps <= max_spread_bps

    return filter_pair


def optimize_entry_with_routing(
    router: SmartOrderRouter,
    pair: str,
    side: str,
    stake_amount: float,
    current_price: float,
) -> Dict:
    """
    Optimize entry execution with smart routing

    Returns:
        {
            'entry_price': float,
            'slippage_bps': float,
            'routing_strategy': str,
            'splits': List[Dict]
        }
    """
    volume = stake_amount / current_price if current_price > 0 else 0

    route = router.route_order(
        symbol=pair, side=side, volume=volume, order_type="market"
    )

    # Calculate weighted average price
    total_value = sum(s["price"] * s["volume"] for s in route["splits"])
    total_volume = sum(s["volume"] for s in route["splits"])

    avg_price = (
        total_value / total_volume if total_volume > 0 else current_price
    )
    slippage = (
        abs(avg_price - current_price) / current_price * 10000
        if current_price > 0
        else 0
    )

    return {
        "entry_price": avg_price,
        "slippage_bps": slippage,
        "routing_strategy": route["strategy"],
        "splits": route["splits"],
        "expected_total_cost": route["total_cost"],
    }


# Example usage
if __name__ == "__main__":
    # Initialize components
    analyzer = LiquidityAnalyzer(depth_levels=10)

    # Simulate order book updates
    analyzer.update_order_book(
        "kraken",
        "BTC/EUR",
        bids=[(30000, 2.5), (29990, 3.0), (29980, 5.0)],
        asks=[(30010, 1.5), (30020, 2.0), (30030, 4.0)],
    )

    analyzer.update_order_book(
        "binance",
        "BTC/EUR",
        bids=[(30005, 1.0), (29995, 2.5), (29985, 4.0)],
        asks=[(30015, 2.0), (30025, 3.0), (30035, 3.5)],
    )

    # Aggregate liquidity
    agg = analyzer.aggregate_liquidity("BTC/EUR", ["kraken", "binance"])
    print(f"Aggregated spread: {agg.spread:.2f}")
    print(f"Total bid volume: {agg.total_bid_volume:.2f}")
    print(f"Total ask volume: {agg.total_ask_volume:.2f}")

    # Estimate market impact
    price, slippage, venues = analyzer.estimate_market_impact(
        "BTC/EUR", 5.0, "buy", ["kraken", "binance"]
    )
    print("\nMarket impact for 5 BTC:")
    print(f"  Average price: {price:.2f}")
    print(f"  Slippage: {slippage:.2f} bps")

    # Smart order routing
    router = SmartOrderRouter(analyzer)
    router.set_venue_priority("kraken", 0.8)
    router.set_venue_priority("binance", 0.7)

    route = router.route_order("BTC/EUR", "buy", 3.0)
    print(f"\nRouting strategy: {route['strategy']}")
    print(f"Expected slippage: {route['expected_slippage_bps']:.2f} bps")
    for split in route["splits"]:
        print(
            f"  {split['venue']}: {split['volume']:.4f} @ {split.get('price', 0):.2f}"
        )

    # Order size optimization
    optimizer = OrderSizeOptimizer(analyzer)
    schedule = optimizer.optimize_size(
        "BTC/EUR", "buy", 10.0, 60, ["kraken", "binance"]
    )
    print(f"\nOptimized order schedule ({len(schedule)} slices):")
    for order in schedule[:3]:
        print(
            f"  Volume: {order['volume']:.4f}, Delay: {order['delay_minutes']:.1f}min"
        )
