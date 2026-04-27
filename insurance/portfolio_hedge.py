"""
Portfolio Insurance Module

Downside protection strategies for portfolio risk management.

Features:
- Protective put calculations (insurance puts)
- Collar strategy construction (covered call + protective put)
- Trailing stop-loss with volatility adjustment
- Dynamic hedging (delta hedging)
- Options Greeks estimation

Usage:
    from insurance.portfolio_hedge import PortfolioHedger

    hedger = PortfolioHedger()
    put_strike = hedger.calculate_protective_put_strike(
        current_price=50000,
        protection_level=0.95  # 5% max loss
    )
"""

import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Optional

import numpy as np
from scipy import stats

logger = logging.getLogger(__name__)


@dataclass
class OptionContract:
    """Options contract specification."""

    underlying: str
    strike: float
    expiry: datetime
    option_type: str  # "call" or "put"
    quantity: int = 1


@dataclass
class Greeks:
    """Option Greeks."""

    delta: float
    gamma: float
    theta: float
    vega: float
    rho: float


@dataclass
class HedgePosition:
    """Hedging position details."""

    instrument: str
    position_type: str  # "put", "call", "short", "future"
    quantity: float
    entry_price: float
    strike: Optional[float] = None
    expiry: Optional[datetime] = None
    greeks: Optional[Greeks] = None


class OptionsPricer:
    """Black-Scholes option pricing and Greeks."""

    @staticmethod
    def black_scholes(
        S: float,  # Current price
        K: float,  # Strike
        T: float,  # Time to expiry (years)
        r: float,  # Risk-free rate
        sigma: float,  # Volatility
        option_type: str = "call",
    ) -> float:
        """Calculate option price using Black-Scholes.

        Args:
            S: Current underlying price
            K: Strike price
            T: Time to expiry in years
            r: Risk-free interest rate
            sigma: Implied volatility
            option_type: "call" or "put"

        Returns:
            Option price
        """
        if T <= 0:
            # At expiry
            if option_type == "call":
                return max(0, S - K)
            else:
                return max(0, K - S)

        d1 = (np.log(S / K) + (r + 0.5 * sigma**2) * T) / (sigma * np.sqrt(T))
        d2 = d1 - sigma * np.sqrt(T)

        if option_type == "call":
            price = S * stats.norm.cdf(d1) - K * np.exp(
                -r * T
            ) * stats.norm.cdf(d2)
        else:
            price = K * np.exp(-r * T) * stats.norm.cdf(
                -d2
            ) - S * stats.norm.cdf(-d1)

        return price

    @staticmethod
    def calculate_greeks(
        S: float,
        K: float,
        T: float,
        r: float,
        sigma: float,
        option_type: str = "call",
    ) -> Greeks:
        """Calculate option Greeks.

        Args:
            S, K, T, r, sigma: Same as black_scholes
            option_type: "call" or "put"

        Returns:
            Greeks object
        """
        if T <= 0:
            return Greeks(0, 0, 0, 0, 0)

        d1 = (np.log(S / K) + (r + 0.5 * sigma**2) * T) / (sigma * np.sqrt(T))
        d2 = d1 - sigma * np.sqrt(T)

        # Delta
        if option_type == "call":
            delta = stats.norm.cdf(d1)
        else:
            delta = stats.norm.cdf(d1) - 1

        # Gamma (same for calls and puts)
        gamma = stats.norm.pdf(d1) / (S * sigma * np.sqrt(T))

        # Theta
        if option_type == "call":
            theta = -S * stats.norm.pdf(d1) * sigma / (
                2 * np.sqrt(T)
            ) - r * K * np.exp(-r * T) * stats.norm.cdf(d2)
        else:
            theta = -S * stats.norm.pdf(d1) * sigma / (
                2 * np.sqrt(T)
            ) + r * K * np.exp(-r * T) * stats.norm.cdf(-d2)
        theta = theta / 365  # Convert to daily

        # Vega
        vega = S * stats.norm.pdf(d1) * np.sqrt(T) / 100  # Per 1% vol change

        # Rho
        if option_type == "call":
            rho = K * T * np.exp(-r * T) * stats.norm.cdf(d2) / 100
        else:
            rho = -K * T * np.exp(-r * T) * stats.norm.cdf(-d2) / 100

        return Greeks(delta, gamma, theta, vega, rho)


class PortfolioHedger:
    """Portfolio insurance and hedging strategies."""

    def __init__(
        self,
        risk_free_rate: float = 0.05,
        trading_days_per_year: int = 365,
    ):
        """Initialize hedger.

        Args:
            risk_free_rate: Annual risk-free rate
            trading_days_per_year: Days per year for calculations
        """
        self.r = risk_free_rate
        self.days_per_year = trading_days_per_year
        self.pricer = OptionsPricer()

    def calculate_protective_put_strike(
        self,
        current_price: float,
        protection_level: float = 0.95,
        volatility: Optional[float] = None,
        days_to_expiry: int = 30,
    ) -> dict:
        """Calculate optimal protective put strike.

        Args:
            current_price: Current underlying price
            protection_level: % of current price to protect (0.95 = 5% max loss)
            volatility: Annual volatility estimate
            days_to_expiry: Days until option expiry

        Returns:
            Dictionary with strike and cost estimate
        """
        strike = current_price * protection_level

        cost_estimate = None
        if volatility:
            T = days_to_expiry / self.days_per_year
            cost_estimate = self.pricer.black_scholes(
                S=current_price,
                K=strike,
                T=T,
                r=self.r,
                sigma=volatility,
                option_type="put",
            )

        return {
            "strike": strike,
            "protection_level": (1 - protection_level) * 100,
            "max_loss_pct": (1 - protection_level) * 100,
            "cost_estimate": cost_estimate,
            "days_to_expiry": days_to_expiry,
        }

    def calculate_collar(
        self,
        current_price: float,
        position_size: float,
        floor_pct: float = 0.90,  # 10% max loss
        cap_pct: float = 1.15,  # 15% max gain
        volatility: Optional[float] = None,
        days_to_expiry: int = 30,
    ) -> dict:
        """Calculate collar strategy (protective put + covered call).

        Args:
            current_price: Current underlying price
            position_size: Position size in base currency
            floor_pct: Protection floor (0.90 = 10% max loss)
            cap_pct: Profit cap (1.15 = 15% max gain)
            volatility: Annual volatility
            days_to_expiry: Days until expiry

        Returns:
            Collar configuration
        """
        put_strike = current_price * floor_pct
        call_strike = current_price * cap_pct

        put_cost = 0
        call_premium = 0

        if volatility:
            T = days_to_expiry / self.days_per_year

            put_cost = self.pricer.black_scholes(
                S=current_price,
                K=put_strike,
                T=T,
                r=self.r,
                sigma=volatility,
                option_type="put",
            )

            call_premium = self.pricer.black_scholes(
                S=current_price,
                K=call_strike,
                T=T,
                r=self.r,
                sigma=volatility,
                option_type="call",
            )

        net_cost = put_cost - call_premium

        return {
            "put_strike": put_strike,
            "call_strike": call_strike,
            "max_loss_pct": (1 - floor_pct) * 100,
            "max_gain_pct": (cap_pct - 1) * 100,
            "put_cost": put_cost,
            "call_premium": call_premium,
            "net_cost": net_cost,
            "breakeven": current_price + net_cost,
            "contracts_needed": int(position_size),  # Assuming 1:1 hedging
        }

    def calculate_trailing_stop(
        self,
        entry_price: float,
        current_price: float,
        highest_price: float,
        atr: float,
        method: str = "fixed",
        fixed_pct: float = 0.10,
        atr_multiplier: float = 2.0,
    ) -> dict:
        """Calculate trailing stop level.

        Args:
            entry_price: Entry price
            current_price: Current price
            highest_price: Highest price since entry
            atr: Average True Range
            method: "fixed" or "atr"
            fixed_pct: Fixed % distance for stop
            atr_multiplier: ATR multiplier for stop distance

        Returns:
            Trailing stop configuration
        """
        if method == "fixed":
            stop_distance = highest_price * fixed_pct
            stop_price = highest_price - stop_distance
        else:  # ATR-based
            stop_distance = atr * atr_multiplier
            stop_price = highest_price - stop_distance

        current_drawdown = (highest_price - current_price) / highest_price
        pct_to_stop = (current_price - stop_price) / current_price

        return {
            "stop_price": stop_price,
            "stop_distance": stop_distance,
            "highest_price": highest_price,
            "current_drawdown_pct": current_drawdown * 100,
            "pct_to_stop": pct_to_stop * 100,
            "should_exit": current_price <= stop_price,
            "method": method,
        }

    def calculate_delta_hedge(
        self,
        portfolio_value: float,
        portfolio_beta: float,
        index_price: float,
        target_delta: float = 0,  # Fully hedged
    ) -> dict:
        """Calculate delta hedge position.

        Args:
            portfolio_value: Current portfolio value
            portfolio_beta: Portfolio beta to index
            index_price: Current index price (e.g., BTC price)
            target_delta: Target portfolio delta (0 = neutral)

        Returns:
            Hedge position details
        """
        # Current portfolio delta
        current_delta = portfolio_beta * portfolio_value / index_price

        # Required hedge
        hedge_delta_needed = target_delta - current_delta

        # Short futures or buy puts to achieve target
        # Assuming futures delta = 1, put delta = -0.5 (OTM)

        futures_contracts = -hedge_delta_needed  # Short to reduce delta

        # Alternative: OTM puts
        put_contracts = (
            -hedge_delta_needed / 0.5 if hedge_delta_needed < 0 else 0
        )

        return {
            "current_delta": current_delta,
            "target_delta": target_delta,
            "hedge_delta_needed": hedge_delta_needed,
            "futures_hedge": futures_contracts,
            "put_hedge_contracts": put_contracts,
            "hedge_ratio": (
                abs(hedge_delta_needed) / current_delta if current_delta else 0
            ),
        }

    def calculate_portfolio_insurance_cost(
        self,
        portfolio_value: float,
        protection_level: float = 0.95,
        volatility: float = 0.60,
        days_to_expiry: int = 30,
    ) -> dict:
        """Estimate cost of portfolio-wide insurance.

        Args:
            portfolio_value: Total portfolio value
            protection_level: % of value to protect
            volatility: Expected volatility
            days_to_expiry: Insurance duration

        Returns:
            Insurance cost breakdown
        """
        # Simplified: treat portfolio as single index option
        notional_at_risk = portfolio_value * (1 - protection_level)

        T = days_to_expiry / self.days_per_year

        # Approximate put price (simplified ATM assumption)
        put_price = self.pricer.black_scholes(
            S=portfolio_value,
            K=portfolio_value * protection_level,
            T=T,
            r=self.r,
            sigma=volatility,
            option_type="put",
        )

        # Annualized cost
        annual_cost = put_price * (self.days_per_year / days_to_expiry)
        cost_pct = (put_price / portfolio_value) * 100

        return {
            "portfolio_value": portfolio_value,
            "notional_at_risk": notional_at_risk,
            "insurance_cost": put_price,
            "cost_pct_of_portfolio": cost_pct,
            "annualized_cost": annual_cost,
            "annualized_cost_pct": (annual_cost / portfolio_value) * 100,
            "break_even_move": cost_pct,  # Market needs to move this much to justify cost
        }


class DynamicHedgeManager:
    """Manage dynamic delta hedging over time."""

    def __init__(
        self, target_delta: float = 0.0, rebalance_threshold: float = 0.1
    ):
        """Initialize hedge manager.

        Args:
            target_delta: Target portfolio delta
            rebalance_threshold: Rebalance when delta deviates by this much
        """
        self.target_delta = target_delta
        self.rebalance_threshold = rebalance_threshold
        self.hedge_history: list[dict] = []

    def check_rebalance_needed(
        self,
        current_delta: float,
        current_price: float,
    ) -> tuple[bool, float]:
        """Check if hedge needs rebalancing.

        Returns:
            (needs_rebalance, delta_adjustment_needed)
        """
        delta_deviation = abs(current_delta - self.target_delta)
        needs_rebalance = delta_deviation > self.rebalance_threshold
        adjustment = self.target_delta - current_delta

        return needs_rebalance, adjustment

    def record_hedge_action(
        self,
        action: str,
        contracts: float,
        price: float,
        reason: str,
    ):
        """Record hedge adjustment."""
        self.hedge_history.append(
            {
                "timestamp": datetime.utcnow(),
                "action": action,
                "contracts": contracts,
                "price": price,
                "reason": reason,
            }
        )

    def get_hedge_summary(self) -> dict:
        """Get summary of hedge activity."""
        if not self.hedge_history:
            return {"total_adjustments": 0}

        total_contracts = sum(abs(h["contracts"]) for h in self.hedge_history)

        return {
            "total_adjustments": len(self.hedge_history),
            "total_contracts_traded": total_contracts,
            "avg_adjustment_size": total_contracts / len(self.hedge_history),
            "last_adjustment": self.hedge_history[-1]["timestamp"],
        }
