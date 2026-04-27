"""
Position Sizing and Risk Management Framework

Provides multiple position sizing methods:
- Fixed Fractional: Risk fixed % of portfolio per trade
- Kelly Criterion: Optimal bet sizing based on win rate and R/R
- Volatility-Based: Adjust size based on ATR or standard deviation
- Heat-Based: Limit total portfolio exposure

Usage:
    from risk_management.position_sizing import PositionSizer

    sizer = PositionSizer(
        method='fixed_fractional',
        risk_per_trade=0.02,  # 2% risk
        max_portfolio_heat=0.20,  # 20% total exposure
    )

    size = sizer.calculate(
        portfolio_value=1000,
        entry_price=50000,
        stop_loss=49000,
        pair='BTC/EUR',
    )
"""

import logging
from dataclasses import dataclass
from typing import Literal, Optional

logger = logging.getLogger(__name__)


@dataclass
class PositionSizeResult:
    """Result of position size calculation."""

    size: float  # Position size in base currency
    position_value: float  # Position value in quote currency
    risk_amount: float  # Risk amount in quote currency
    risk_pct: float  # Risk as percentage of portfolio
    heat_contribution: float  # Contribution to portfolio heat
    method_used: str  # Which sizing method was used
    rejected: bool  # True if sizing constraints violated
    rejection_reason: Optional[str] = None


class PositionSizer:
    """Calculate position sizes with risk management constraints."""

    def __init__(
        self,
        method: Literal[
            "fixed_fractional", "kelly", "volatility", "heat_based"
        ] = "fixed_fractional",
        risk_per_trade: float = 0.02,
        max_portfolio_heat: float = 0.20,
        kelly_fraction: float = 0.25,
        atr_multiplier: float = 2.0,
        min_position_pct: float = 0.005,  # 0.5% minimum
        max_position_pct: float = 0.10,  # 10% maximum
    ):
        """Initialize position sizer.

        Args:
            method: Sizing method to use
            risk_per_trade: Risk per trade as decimal (0.02 = 2%)
            max_portfolio_heat: Maximum total portfolio exposure
            kelly_fraction: Fraction of full Kelly to use (0.25 = quarter Kelly)
            atr_multiplier: ATR multiplier for volatility-based stops
            min_position_pct: Minimum position size as % of portfolio
            max_position_pct: Maximum position size as % of portfolio
        """
        self.method = method
        self.risk_per_trade = risk_per_trade
        self.max_portfolio_heat = max_portfolio_heat
        self.kelly_fraction = kelly_fraction
        self.atr_multiplier = atr_multiplier
        self.min_position_pct = min_position_pct
        self.max_position_pct = max_position_pct

        # Track current portfolio heat
        self.current_heat = 0.0
        self.open_positions: dict[str, float] = {}

    def calculate(
        self,
        portfolio_value: float,
        entry_price: float,
        stop_loss: Optional[float] = None,
        atr: Optional[float] = None,
        pair: Optional[str] = None,
        win_rate: Optional[float] = None,
        avg_win: Optional[float] = None,
        avg_loss: Optional[float] = None,
    ) -> PositionSizeResult:
        """Calculate position size based on method and constraints.

        Args:
            portfolio_value: Current portfolio value
            entry_price: Entry price for the trade
            stop_loss: Stop loss price (optional, uses ATR if not provided)
            atr: Average True Range for volatility-based sizing
            pair: Trading pair (for tracking heat)
            win_rate: Historical win rate (for Kelly criterion)
            avg_win: Average winning trade R multiple
            avg_loss: Average losing trade R multiple

        Returns:
            PositionSizeResult with calculated size and metadata
        """
        if self.method == "fixed_fractional":
            return self._fixed_fractional(
                portfolio_value, entry_price, stop_loss, atr, pair
            )
        elif self.method == "kelly":
            return self._kelly_criterion(
                portfolio_value,
                entry_price,
                stop_loss,
                win_rate,
                avg_win,
                avg_loss,
                pair,
            )
        elif self.method == "volatility":
            return self._volatility_based(
                portfolio_value, entry_price, atr, pair
            )
        elif self.method == "heat_based":
            return self._heat_based(
                portfolio_value, entry_price, stop_loss, pair
            )
        else:
            raise ValueError(f"Unknown sizing method: {self.method}")

    def _calculate_stop_distance(
        self,
        entry_price: float,
        stop_loss: Optional[float],
        atr: Optional[float],
    ) -> float:
        """Calculate stop loss distance."""
        if stop_loss:
            return abs(entry_price - stop_loss) / entry_price
        elif atr:
            return (self.atr_multiplier * atr) / entry_price
        else:
            # Default 2% stop if nothing provided
            return 0.02

    def _apply_constraints(
        self,
        size: float,
        position_value: float,
        portfolio_value: float,
        risk_amount: float,
        pair: Optional[str],
    ) -> PositionSizeResult:
        """Apply position size constraints and check portfolio heat."""
        risk_pct = (
            risk_amount / portfolio_value if portfolio_value > 0 else 1.0
        )

        # Check minimum position size
        position_pct = (
            position_value / portfolio_value if portfolio_value > 0 else 1.0
        )
        if position_pct < self.min_position_pct:
            return PositionSizeResult(
                size=0,
                position_value=0,
                risk_amount=0,
                risk_pct=0,
                heat_contribution=0,
                method_used=self.method,
                rejected=True,
                rejection_reason=f"Position too small: {position_pct:.2%} < {self.min_position_pct:.2%}",
            )

        # Check maximum position size
        if position_pct > self.max_position_pct:
            # Cap at maximum
            scale_factor = self.max_position_pct / position_pct
            size *= scale_factor
            position_value *= scale_factor
            risk_amount *= scale_factor
            risk_pct *= scale_factor
            position_pct = self.max_position_pct
            logger.info(
                "Position capped at max %s: scaled to %.4f",
                self.max_position_pct,
                size,
            )

        # Check portfolio heat
        new_heat = self.current_heat + position_pct
        if new_heat > self.max_portfolio_heat:
            # Reduce size to fit within heat limit
            available_heat = self.max_portfolio_heat - self.current_heat
            if available_heat <= 0:
                return PositionSizeResult(
                    size=0,
                    position_value=0,
                    risk_amount=0,
                    risk_pct=0,
                    heat_contribution=0,
                    method_used=self.method,
                    rejected=True,
                    rejection_reason=f"Portfolio at max heat: {self.current_heat:.2%}",
                )
            scale_factor = available_heat / position_pct
            size *= scale_factor
            position_value *= scale_factor
            risk_amount *= scale_factor
            risk_pct *= scale_factor
            position_pct = available_heat
            logger.info(
                "Position scaled to fit heat limit: %.4f (%.2f%% heat)",
                size,
                position_pct * 100,
            )

        return PositionSizeResult(
            size=size,
            position_value=position_value,
            risk_amount=risk_amount,
            risk_pct=risk_pct,
            heat_contribution=position_pct,
            method_used=self.method,
            rejected=False,
        )

    def _fixed_fractional(
        self,
        portfolio_value: float,
        entry_price: float,
        stop_loss: Optional[float],
        atr: Optional[float],
        pair: Optional[str],
    ) -> PositionSizeResult:
        """Fixed fractional position sizing."""
        stop_distance = self._calculate_stop_distance(
            entry_price, stop_loss, atr
        )
        risk_amount = portfolio_value * self.risk_per_trade
        position_value = (
            risk_amount / stop_distance if stop_distance > 0 else 0
        )
        size = position_value / entry_price if entry_price > 0 else 0

        return self._apply_constraints(
            size, position_value, portfolio_value, risk_amount, pair
        )

    def _kelly_criterion(
        self,
        portfolio_value: float,
        entry_price: float,
        stop_loss: Optional[float],
        win_rate: Optional[float],
        avg_win: Optional[float],
        avg_loss: Optional[float],
        pair: Optional[str],
    ) -> PositionSizeResult:
        """Kelly criterion position sizing."""
        if win_rate is None or avg_win is None or avg_loss is None:
            # Fall back to fixed fractional if no stats
            logger.warning(
                "Kelly criterion requires win_rate, avg_win, avg_loss. Using fixed fractional."
            )
            return self._fixed_fractional(
                portfolio_value, entry_price, stop_loss, None, pair
            )

        # Kelly formula: f* = (p*b - q) / b
        # where p = win rate, q = loss rate, b = avg_win/avg_loss
        p = win_rate
        q = 1 - win_rate
        b = avg_win / avg_loss if avg_loss > 0 else 1.0

        kelly_pct = (p * b - q) / b if b > 0 else 0
        kelly_pct = max(0, kelly_pct)  # Can't be negative

        # Use fractional Kelly
        adjusted_kelly = kelly_pct * self.kelly_fraction

        stop_distance = self._calculate_stop_distance(
            entry_price, stop_loss, None
        )
        risk_amount = portfolio_value * adjusted_kelly
        position_value = (
            risk_amount / stop_distance if stop_distance > 0 else 0
        )
        size = position_value / entry_price if entry_price > 0 else 0

        return self._apply_constraints(
            size, position_value, portfolio_value, risk_amount, pair
        )

    def _volatility_based(
        self,
        portfolio_value: float,
        entry_price: float,
        atr: Optional[float],
        pair: Optional[str],
    ) -> PositionSizeResult:
        """Volatility-based position sizing using ATR."""
        if atr is None:
            logger.warning(
                "Volatility-based sizing requires ATR. Using default 2% stop."
            )
            atr = entry_price * 0.02

        stop_distance = self._calculate_stop_distance(entry_price, None, atr)
        risk_amount = portfolio_value * self.risk_per_trade
        position_value = (
            risk_amount / stop_distance if stop_distance > 0 else 0
        )
        size = position_value / entry_price if entry_price > 0 else 0

        return self._apply_constraints(
            size, position_value, portfolio_value, risk_amount, pair
        )

    def _heat_based(
        self,
        portfolio_value: float,
        entry_price: float,
        stop_loss: Optional[float],
        pair: Optional[str],
    ) -> PositionSizeResult:
        """Heat-based sizing that maximizes position within heat limit."""
        available_heat = self.max_portfolio_heat - self.current_heat
        if available_heat <= 0:
            return PositionSizeResult(
                size=0,
                position_value=0,
                risk_amount=0,
                risk_pct=0,
                heat_contribution=0,
                method_used="heat_based",
                rejected=True,
                rejection_reason=f"Portfolio at max heat: {self.current_heat:.2%}",
            )

        # Use available heat as position size
        position_value = portfolio_value * available_heat
        size = position_value / entry_price if entry_price > 0 else 0

        stop_distance = self._calculate_stop_distance(
            entry_price, stop_loss, None
        )
        risk_amount = position_value * stop_distance

        return self._apply_constraints(
            size, position_value, portfolio_value, risk_amount, pair
        )

    def add_position(self, pair: str, heat_contribution: float):
        """Add an open position to heat tracking."""
        self.open_positions[pair] = heat_contribution
        self._recalculate_heat()

    def remove_position(self, pair: str):
        """Remove a closed position from heat tracking."""
        if pair in self.open_positions:
            del self.open_positions[pair]
        self._recalculate_heat()

    def _recalculate_heat(self):
        """Recalculate total portfolio heat."""
        self.current_heat = sum(self.open_positions.values())

    def get_heat_status(self) -> dict:
        """Get current heat status."""
        return {
            "current_heat": self.current_heat,
            "max_heat": self.max_portfolio_heat,
            "available_heat": self.max_portfolio_heat - self.current_heat,
            "open_positions": len(self.open_positions),
            "positions": self.open_positions.copy(),
        }
