"""Portfolio Greeks tracking and aggregation."""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

from .greeks import Greeks, GreeksCalculator
from .pricing import BlackScholesPricer


@dataclass
class Position:
    """Options position in portfolio."""

    underlying: str
    option_type: Literal["call", "put"]
    strike: float
    quantity: int
    direction: Literal["long", "short"]
    premium: float
    days_to_expiry: int
    volatility: float
    current_underlying_price: float
    greeks: Greeks | None = None
    position_id: str = ""
    opened_at: datetime = field(default_factory=datetime.utcnow)

    def __post_init__(self):
        if not self.position_id:
            self.position_id = f"{self.underlying}_{self.option_type}_{self.strike}_{self.days_to_expiry}d"

    def calculate_greeks(self, risk_free_rate: float = 0.05) -> Greeks:
        """Calculate Greeks for this position."""
        T = self.days_to_expiry / 365
        greeks = GreeksCalculator.calculate_all(
            S=self.current_underlying_price,
            K=self.strike,
            T=T,
            r=risk_free_rate,
            sigma=self.volatility,
            option_type=self.option_type,
        )

        multiplier = 1 if self.direction == "long" else -1
        self.greeks = Greeks(
            delta=greeks.delta * multiplier * self.quantity * 100,
            gamma=greeks.gamma * multiplier * self.quantity * 100,
            theta=greeks.theta * multiplier * self.quantity * 100,
            vega=greeks.vega * multiplier * self.quantity * 100,
            rho=greeks.rho * multiplier * self.quantity * 100,
        )
        return self.greeks

    def calculate_price(self, risk_free_rate: float = 0.05) -> float:
        """Calculate current option price."""
        T = self.days_to_expiry / 365
        pricer = BlackScholesPricer(risk_free_rate)
        return pricer.price(
            S=self.current_underlying_price,
            K=self.strike,
            T=T,
            sigma=self.volatility,
            option_type=self.option_type,
        )

    @property
    def notional_value(self) -> float:
        """Calculate notional value of position."""
        price = self.calculate_price()
        multiplier = 1 if self.direction == "long" else -1
        return price * abs(self.quantity) * 100 * multiplier


@dataclass
class PortfolioGreeks:
    """Track and aggregate Greeks across portfolio."""

    positions: list[Position] = field(default_factory=list)
    risk_free_rate: float = 0.05

    @property
    def total_delta(self) -> float:
        """Sum of all position deltas."""
        return sum(p.greeks.delta for p in self.positions if p.greeks)

    @property
    def total_gamma(self) -> float:
        """Sum of all position gammas."""
        return sum(p.greeks.gamma for p in self.positions if p.greeks)

    @property
    def total_theta(self) -> float:
        """Sum of all position thetas."""
        return sum(p.greeks.theta for p in self.positions if p.greeks)

    @property
    def total_vega(self) -> float:
        """Sum of all position vegas."""
        return sum(p.greeks.vega for p in self.positions if p.greeks)

    @property
    def total_rho(self) -> float:
        """Sum of all position rhos."""
        return sum(p.greeks.rho for p in self.positions if p.greeks)

    @property
    def net_premium(self) -> float:
        """Net premium paid/received."""
        total = 0.0
        for pos in self.positions:
            multiplier = 1 if pos.direction == "long" else -1
            total -= pos.premium * abs(pos.quantity) * 100 * multiplier
        return total

    def add_position(self, position: Position) -> None:
        """Add position to portfolio."""
        position.calculate_greeks(self.risk_free_rate)
        self.positions.append(position)

    def remove_position(self, position_id: str) -> bool:
        """Remove position from portfolio."""
        for i, pos in enumerate(self.positions):
            if pos.position_id == position_id:
                self.positions.pop(i)
                return True
        return False

    def update_underlying_price(
        self, underlying: str, new_price: float
    ) -> None:
        """Update underlying price and recalculate Greeks."""
        for pos in self.positions:
            if pos.underlying == underlying:
                pos.current_underlying_price = new_price
                pos.calculate_greeks(self.risk_free_rate)

    def get_aggregate_greeks(self) -> Greeks:
        """Get aggregate Greeks for entire portfolio."""
        return Greeks(
            delta=self.total_delta,
            gamma=self.total_gamma,
            theta=self.total_theta,
            vega=self.total_vega,
            rho=self.total_rho,
        )

    def get_greeks_by_underlying(self) -> dict[str, Greeks]:
        """Get Greeks grouped by underlying."""
        result: dict[str, list[Greeks]] = {}

        for pos in self.positions:
            if pos.underlying not in result:
                result[pos.underlying] = []
            if pos.greeks:
                result[pos.underlying].append(pos.greeks)

        return {
            underlying: Greeks(
                delta=sum(g.delta for g in greeks_list),
                gamma=sum(g.gamma for g in greeks_list),
                theta=sum(g.theta for g in greeks_list),
                vega=sum(g.vega for g in greeks_list),
                rho=sum(g.rho for g in greeks_list),
            )
            for underlying, greeks_list in result.items()
        }

    def delta_neutral_adjustment(
        self, underlying: str, target_delta: float = 0.0
    ) -> float:
        """Calculate shares needed to achieve delta neutral.

        Args:
            underlying: Underlying symbol
            target_delta: Target delta (default 0 for neutral)

        Returns:
            Number of shares to buy (positive) or sell (negative)
        """
        underlying_greeks = self.get_greeks_by_underlying()
        if underlying not in underlying_greeks:
            return 0.0

        current_delta = underlying_greeks[underlying].delta
        delta_adjustment = target_delta - current_delta

        return delta_adjustment

    def gamma_scalp_signal(
        self, underlying: str, threshold: float = 100.0
    ) -> float | None:
        """Generate gamma scalping signal.

        Args:
            underlying: Underlying symbol
            threshold: Gamma threshold for rebalancing

        Returns:
            Shares to trade if threshold exceeded, None otherwise
        """
        underlying_greeks = self.get_greeks_by_underlying()
        if underlying not in underlying_greeks:
            return None

        gamma = underlying_greeks[underlying].gamma

        if abs(gamma) > threshold:
            return -self.delta_neutral_adjustment(underlying)

        return None

    def theta_decay_estimate(self, days: int = 1) -> float:
        """Estimate theta decay over time period.

        Args:
            days: Number of days to estimate

        Returns:
            Estimated P&L from theta decay
        """
        return self.total_theta * days

    def vega_impact_estimate(self, vol_change: float = 0.01) -> float:
        """Estimate P&L impact of volatility change.

        Args:
            vol_change: Volatility change (0.01 = 1%)

        Returns:
            Estimated P&L from vega
        """
        return self.total_vega * vol_change * 100

    def risk_summary(self) -> dict:
        """Generate risk summary for portfolio."""
        return {
            "total_positions": len(self.positions),
            "underlyings": list(set(p.underlying for p in self.positions)),
            "aggregate_greeks": {
                "delta": self.total_delta,
                "gamma": self.total_gamma,
                "theta": self.total_theta,
                "vega": self.total_vega,
                "rho": self.total_rho,
            },
            "net_premium": self.net_premium,
            "daily_theta_decay": self.theta_decay_estimate(1),
            "vega_per_1pct_vol": self.vega_impact_estimate(0.01),
        }
