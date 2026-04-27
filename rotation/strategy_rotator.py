"""
Automated Strategy Rotation Engine

Dynamically allocates capital between strategies based on performance.

Features:
- Performance tracking (Sharpe ratio, Sortino, win rate, drawdown)
- Capital allocation using Kelly Criterion + risk adjustment
- Automatic rebalancing at set intervals
- Circuit breakers for underperforming strategies

Usage:
    from rotation.strategy_rotator import StrategyRotator

    rotator = StrategyRotator(rotation_interval_hours=24)
    rotator.update_allocations()
"""

import json
import logging
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

import numpy as np

logger = logging.getLogger(__name__)


@dataclass
class StrategyPerformance:
    """Strategy performance metrics."""

    strategy: str
    period_return: float
    sharpe_ratio: float
    sortino_ratio: float
    max_drawdown: float
    win_rate: float
    avg_trade: float
    num_trades: int
    volatility: float


@dataclass
class StrategyAllocation:
    """Capital allocation for a strategy."""

    strategy: str
    target_weight: float
    current_weight: float
    kelly_fraction: float
    adjustment_reason: str


class StrategyRotator:
    """Rotates capital between strategies based on performance."""

    def __init__(
        self,
        db_path: str = "trades.sqlite",
        rotation_interval_hours: int = 24,
        lookback_days: int = 30,
        kelly_fraction: float = 0.5,  # Half-Kelly for safety
        max_allocation_pct: float = 50.0,  # Max 50% per strategy
        min_allocation_pct: float = 5.0,  # Min 5% per strategy
    ):
        """Initialize strategy rotator.

        Args:
            db_path: Path to trade database
            rotation_interval_hours: How often to rebalance
            lookback_days: Performance lookback period
            kelly_fraction: Fraction of full Kelly to use (0-1)
            max_allocation_pct: Maximum allocation per strategy
            min_allocation_pct: Minimum allocation per strategy
        """
        self.db_path = Path(db_path)
        self.rotation_interval = timedelta(hours=rotation_interval_hours)
        self.lookback_days = lookback_days
        self.kelly_fraction = kelly_fraction
        self.max_allocation = max_allocation_pct / 100
        self.min_allocation = min_allocation_pct / 100

        self.last_rotation: Optional[datetime] = None
        self.current_allocations: dict[str, float] = {}

    def _connect(self) -> sqlite3.Connection:
        """Create database connection."""
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        return conn

    def get_strategy_performance(
        self, strategy: str, since: datetime
    ) -> Optional[StrategyPerformance]:
        """Calculate performance metrics for a strategy."""
        conn = self._connect()
        cursor = conn.cursor()

        try:
            cursor.execute(
                """
                SELECT 
                    pnl,
                    pnl_pct,
                    exit_time,
                    entry_time
                FROM trades
                WHERE strategy = ?
                    AND exit_time IS NOT NULL
                    AND exit_time >= ?
                ORDER BY exit_time
            """,
                (strategy, since.isoformat()),
            )

            rows = cursor.fetchall()
            if not rows or len(rows) < 5:  # Need minimum trades
                logger.warning(
                    "Insufficient trades for %s (need 5, got %d)",
                    strategy,
                    len(rows),
                )
                return None

            pnls = np.array([r["pnl"] for r in rows])
            returns = np.array(
                [r["pnl_pct"] for r in rows if r["pnl_pct"] is not None]
            )

            if len(returns) < 5:
                return None

            # Calculate metrics
            period_return = pnls.sum()
            win_rate = (pnls > 0).sum() / len(pnls)
            avg_trade = pnls.mean()
            volatility = returns.std()

            # Sharpe ratio (daily, assuming 252 trading days)
            if volatility > 0:
                sharpe = (returns.mean() / volatility) * np.sqrt(252)
            else:
                sharpe = 0

            # Sortino ratio
            downside = returns[returns < 0]
            if len(downside) > 0 and downside.std() > 0:
                sortino = (returns.mean() / downside.std()) * np.sqrt(252)
            else:
                sortino = 0

            # Max drawdown from equity curve
            equity = np.cumsum(pnls)
            running_max = np.maximum.accumulate(equity)
            drawdowns = (equity - running_max) / running_max
            max_dd = abs(drawdowns.min()) if len(drawdowns) > 0 else 0

            return StrategyPerformance(
                strategy=strategy,
                period_return=period_return,
                sharpe_ratio=sharpe,
                sortino_ratio=sortino,
                max_drawdown=max_dd,
                win_rate=win_rate,
                avg_trade=avg_trade,
                num_trades=len(rows),
                volatility=volatility,
            )
        finally:
            conn.close()

    def calculate_kelly_weight(self, perf: StrategyPerformance) -> float:
        """Calculate Kelly Criterion optimal allocation.

        Kelly = (p*b - q) / b
        where p = win rate, q = loss rate, b = avg win / avg loss
        """
        if perf.num_trades < 10 or perf.win_rate == 0:
            return 0

        # Get average win and loss
        conn = self._connect()
        cursor = conn.cursor()

        try:
            since = datetime.utcnow() - timedelta(days=self.lookback_days)
            cursor.execute(
                """
                SELECT 
                    AVG(CASE WHEN pnl > 0 THEN pnl END) as avg_win,
                    AVG(CASE WHEN pnl < 0 THEN pnl END) as avg_loss
                FROM trades
                WHERE strategy = ?
                    AND exit_time IS NOT NULL
                    AND exit_time >= ?
            """,
                (perf.strategy, since.isoformat()),
            )

            row = cursor.fetchone()
            if not row or row["avg_win"] is None or row["avg_loss"] is None:
                return 0

            avg_win = abs(row["avg_win"])
            avg_loss = abs(row["avg_loss"])

            if avg_loss == 0:
                return 0

            # Kelly formula
            p = perf.win_rate
            q = 1 - p
            b = avg_win / avg_loss

            kelly = (p * b - q) / b if b > 0 else 0

            # Apply fraction and bounds
            kelly = max(
                0, min(kelly * self.kelly_fraction, self.max_allocation)
            )

            return kelly
        finally:
            conn.close()

    def calculate_allocations(self) -> list[StrategyAllocation]:
        """Calculate target allocations for all strategies."""
        since = datetime.utcnow() - timedelta(days=self.lookback_days)

        conn = self._connect()
        cursor = conn.cursor()

        try:
            # Get all strategies with trades
            cursor.execute(
                """
                SELECT DISTINCT strategy
                FROM trades
                WHERE exit_time IS NOT NULL
                    AND exit_time >= ?
            """,
                (since.isoformat(),),
            )

            strategies = [r["strategy"] for r in cursor.fetchall()]
        finally:
            conn.close()

        if not strategies:
            logger.warning("No strategies found with trades")
            return []

        allocations = []
        total_kelly = 0

        # Calculate Kelly weights
        for strategy in strategies:
            perf = self.get_strategy_performance(strategy, since)
            if not perf:
                continue

            kelly = self.calculate_kelly_weight(perf)

            # Apply circuit breakers
            if perf.max_drawdown > 0.30:  # 30% max DD
                kelly = 0
                reason = "Circuit breaker: Max drawdown > 30%"
            elif perf.sharpe_ratio < 0.5:  # Poor risk-adjusted return
                kelly = max(kelly * 0.5, self.min_allocation)
                reason = f"Reduced: Low Sharpe ({perf.sharpe_ratio:.2f})"
            elif perf.num_trades < 10:
                kelly = max(kelly * 0.5, self.min_allocation)
                reason = f"Reduced: Low sample size ({perf.num_trades} trades)"
            else:
                reason = f"Kelly optimal ({kelly * 100:.1f}%)"

            allocations.append(
                StrategyAllocation(
                    strategy=strategy,
                    target_weight=kelly,
                    current_weight=self.current_allocations.get(strategy, 0),
                    kelly_fraction=(
                        kelly / self.kelly_fraction
                        if self.kelly_fraction > 0
                        else 0
                    ),
                    adjustment_reason=reason,
                )
            )
            total_kelly += kelly

        # Normalize to sum to 1.0
        if total_kelly > 0:
            for alloc in allocations:
                alloc.target_weight = alloc.target_weight / total_kelly

        return allocations

    def update_allocations(self) -> list[StrategyAllocation]:
        """Update strategy allocations and return changes."""
        now = datetime.utcnow()

        # Check if rotation needed
        if (
            self.last_rotation
            and (now - self.last_rotation) < self.rotation_interval
        ):
            logger.info("Rotation not due yet (last: %s)", self.last_rotation)
            return []

        allocations = self.calculate_allocations()

        # Log changes
        for alloc in allocations:
            delta = alloc.target_weight - alloc.current_weight
            if abs(delta) > 0.05:  # 5% threshold for rebalancing
                logger.info(
                    "%s: %.1f%% -> %.1f%% (Δ%+.1f%%) - %s",
                    alloc.strategy,
                    alloc.current_weight * 100,
                    alloc.target_weight * 100,
                    delta * 100,
                    alloc.adjustment_reason,
                )

        # Update current allocations
        self.current_allocations = {
            alloc.strategy: alloc.target_weight for alloc in allocations
        }
        self.last_rotation = now

        return allocations

    def get_rotation_summary(self) -> dict:
        """Get summary of current rotation state."""
        allocations = self.calculate_allocations()

        return {
            "last_rotation": (
                self.last_rotation.isoformat() if self.last_rotation else None
            ),
            "next_rotation": (
                (self.last_rotation + self.rotation_interval).isoformat()
                if self.last_rotation
                else None
            ),
            "total_strategies": len(allocations),
            "allocations": [
                {
                    "strategy": a.strategy,
                    "target_weight": f"{a.target_weight * 100:.1f}%",
                    "kelly_fraction": f"{a.kelly_fraction * 100:.1f}%",
                    "reason": a.adjustment_reason,
                }
                for a in allocations
            ],
        }

    def save_state(self, path: str = "rotation_state.json"):
        """Save rotation state to file."""
        state = {
            "last_rotation": (
                self.last_rotation.isoformat() if self.last_rotation else None
            ),
            "current_allocations": self.current_allocations,
            "config": {
                "rotation_interval_hours": self.rotation_interval.total_seconds()
                / 3600,
                "lookback_days": self.lookback_days,
                "kelly_fraction": self.kelly_fraction,
                "max_allocation": self.max_allocation,
                "min_allocation": self.min_allocation,
            },
        }

        Path(path).write_text(json.dumps(state, indent=2))
        logger.info("Rotation state saved to %s", path)

    def load_state(self, path: str = "rotation_state.json"):
        """Load rotation state from file."""
        if not Path(path).exists():
            logger.warning("State file not found: %s", path)
            return

        state = json.loads(Path(path).read_text())

        if state.get("last_rotation"):
            self.last_rotation = datetime.fromisoformat(state["last_rotation"])
        self.current_allocations = state.get("current_allocations", {})

        logger.info("Rotation state loaded from %s", path)
