"""
Portfolio Heat Monitor

Tracks portfolio-wide risk exposure and prevents over-concentration in correlated assets.
Monitors:
- Total portfolio heat (sum of all position risks)
- Correlated position limits
- Sector/market exposure
- Drawdown tracking

Usage:
    from risk_management.heat_monitor import PortfolioHeatMonitor

    monitor = PortfolioHeatMonitor(max_heat=0.20, max_correlated=3)

    # Check if new trade is allowed
    if monitor.can_add_position('BTC/EUR', heat=0.05):
        monitor.add_position('BTC/EUR', heat=0.05)

    # Get status
    status = monitor.get_status()
    print(f"Current heat: {status['current_heat']:.2%}")
"""

import logging
from dataclasses import dataclass, field
from typing import Optional
from datetime import datetime

logger = logging.getLogger(__name__)

# Correlation groups - assets in same group are considered correlated
CORRELATION_GROUPS = {
    "crypto_major": ["BTC", "ETH"],
    "crypto_alt": ["ADA", "SOL", "DOT", "AVAX", "MATIC"],
    "crypto_meme": ["DOGE", "SHIB"],
    "fiat_eur": ["EUR"],
    "fiat_usd": ["USD", "USDT", "USDC"],
}


def get_correlation_group(symbol: str) -> Optional[str]:
    """Get correlation group for a symbol."""
    for group, symbols in CORRELATION_GROUPS.items():
        if symbol in symbols:
            return group
    return None


@dataclass
class Position:
    """Represents an open position."""

    pair: str
    symbol: str
    heat: float  # Position heat (position size % * stop distance %)
    entry_time: datetime
    correlation_group: Optional[str] = None


@dataclass
class HeatStatus:
    """Current heat status snapshot."""

    current_heat: float
    max_heat: float
    available_heat: float
    open_positions: int
    can_add: bool
    correlated_positions: dict[str, int] = field(default_factory=dict)
    heat_by_group: dict[str, float] = field(default_factory=dict)
    rejection_reason: Optional[str] = None


class PortfolioHeatMonitor:
    """Monitor and enforce portfolio heat limits."""

    def __init__(
        self,
        max_heat: float = 0.20,
        max_correlated: int = 3,
        max_heat_per_group: float = 0.10,
        drawdown_threshold: float = 0.10,  # 10% DD = reduce size
    ):
        """Initialize heat monitor.

        Args:
            max_heat: Maximum total portfolio heat (0.20 = 20%)
            max_correlated: Maximum positions in same correlation group
            max_heat_per_group: Maximum heat per correlation group
            drawdown_threshold: Drawdown level to trigger risk reduction
        """
        self.max_heat = max_heat
        self.max_correlated = max_correlated
        self.max_heat_per_group = max_heat_per_group
        self.drawdown_threshold = drawdown_threshold

        self.positions: dict[str, Position] = {}
        self.current_heat = 0.0
        self.peak_portfolio_value: Optional[float] = None
        self.current_drawdown = 0.0

    def _extract_symbol(self, pair: str) -> str:
        """Extract base symbol from trading pair."""
        return pair.split("/")[0]

    def can_add_position(
        self,
        pair: str,
        heat: float,
        check_correlation: bool = True,
    ) -> tuple[bool, Optional[str]]:
        """Check if a new position can be added.

        Args:
            pair: Trading pair
            heat: Position heat contribution
            check_correlation: Whether to check correlation limits

        Returns:
            (allowed, reason) tuple
        """
        symbol = self._extract_symbol(pair)
        group = get_correlation_group(symbol)

        # Check total heat
        new_heat = self.current_heat + heat
        if new_heat > self.max_heat:
            return (
                False,
                f"Exceeds max heat: {new_heat:.2%} > {self.max_heat:.2%}",
            )

        # Check correlation group limits
        if check_correlation and group:
            group_positions = [
                p
                for p in self.positions.values()
                if p.correlation_group == group
            ]
            if len(group_positions) >= self.max_correlated:
                return (
                    False,
                    f"Max correlated positions in {group}: {self.max_correlated}",
                )

            # Check heat per group
            group_heat = sum(p.heat for p in group_positions) + heat
            if group_heat > self.max_heat_per_group:
                return (
                    False,
                    f"Exceeds heat limit for {group}: {group_heat:.2%}",
                )

        # Check drawdown
        if self.current_drawdown > self.drawdown_threshold:
            return False, f"High drawdown: {self.current_drawdown:.2%}"

        return True, None

    def add_position(self, pair: str, heat: float) -> bool:
        """Add a position to monitoring.

        Args:
            pair: Trading pair
            heat: Position heat contribution

        Returns:
            True if added successfully
        """
        allowed, reason = self.can_add_position(pair, heat)
        if not allowed:
            logger.warning("Position rejected for %s: %s", pair, reason)
            return False

        symbol = self._extract_symbol(pair)
        group = get_correlation_group(symbol)

        position = Position(
            pair=pair,
            symbol=symbol,
            heat=heat,
            entry_time=datetime.utcnow(),
            correlation_group=group,
        )

        self.positions[pair] = position
        self._recalculate_heat()

        logger.info(
            "Position added: %s (heat: %.2f%%, group: %s)",
            pair,
            heat * 100,
            group,
        )
        return True

    def remove_position(self, pair: str) -> bool:
        """Remove a position from monitoring.

        Args:
            pair: Trading pair

        Returns:
            True if removed
        """
        if pair not in self.positions:
            return False

        del self.positions[pair]
        self._recalculate_heat()

        logger.info("Position removed: %s", pair)
        return True

    def update_position_heat(self, pair: str, new_heat: float):
        """Update position heat (e.g., as stop moves)."""
        if pair in self.positions:
            self.positions[pair].heat = new_heat
            self._recalculate_heat()

    def _recalculate_heat(self):
        """Recalculate total portfolio heat."""
        self.current_heat = sum(p.heat for p in self.positions.values())

    def update_portfolio_value(self, current_value: float):
        """Update portfolio value and calculate drawdown."""
        if self.peak_portfolio_value is None:
            self.peak_portfolio_value = current_value

        if current_value > self.peak_portfolio_value:
            self.peak_portfolio_value = current_value
            self.current_drawdown = 0.0
        else:
            self.current_drawdown = (
                self.peak_portfolio_value - current_value
            ) / self.peak_portfolio_value

    def get_heat_multiplier(self) -> float:
        """Get position size multiplier based on current heat and drawdown.

        Returns:
            Multiplier (1.0 = normal, 0.5 = reduce size by half)
        """
        multiplier = 1.0

        # Reduce size as heat increases
        heat_usage = (
            self.current_heat / self.max_heat if self.max_heat > 0 else 0
        )
        if heat_usage > 0.75:
            multiplier *= 0.75
        elif heat_usage > 0.50:
            multiplier *= 0.90

        # Reduce size in drawdown
        if self.current_drawdown > self.drawdown_threshold:
            multiplier *= 0.50
            logger.warning(
                "Drawdown risk reduction: %.2f%% DD, multiplier: %.2f",
                self.current_drawdown * 100,
                multiplier,
            )

        return multiplier

    def get_status(self) -> HeatStatus:
        """Get current heat status."""
        # Calculate heat by correlation group
        heat_by_group: dict[str, float] = {}
        correlated_positions: dict[str, int] = {}

        for pos in self.positions.values():
            if pos.correlation_group:
                heat_by_group[pos.correlation_group] = (
                    heat_by_group.get(pos.correlation_group, 0) + pos.heat
                )
                correlated_positions[pos.correlation_group] = (
                    correlated_positions.get(pos.correlation_group, 0) + 1
                )

        available = self.max_heat - self.current_heat
        can_add = (
            available > 0 and self.current_drawdown <= self.drawdown_threshold
        )

        return HeatStatus(
            current_heat=self.current_heat,
            max_heat=self.max_heat,
            available_heat=available,
            open_positions=len(self.positions),
            correlated_positions=correlated_positions,
            heat_by_group=heat_by_group,
            can_add=can_add,
        )

    def get_position_sizing_guidance(self) -> dict:
        """Get guidance for position sizing."""
        status = self.get_status()
        multiplier = self.get_heat_multiplier()

        return {
            "current_heat": status.current_heat,
            "max_heat": status.max_heat,
            "available_heat": status.available_heat,
            "position_size_multiplier": multiplier,
            "recommended_max_heat_per_trade": min(
                0.05 * multiplier,  # 5% default
                status.available_heat * 0.5,  # Half of available
            ),
            "drawdown": self.current_drawdown,
            "risk_level": "high" if multiplier < 0.75 else "normal",
        }
