"""
Options Strategies Module

Comprehensive options pricing, Greeks calculation, and strategy construction.

Features:
- Black-Scholes pricing for calls/puts
- Greeks calculation: delta, gamma, theta, vega, rho
- Strategy builders: protective put, covered call, straddle, strangle, iron condor
- Risk analysis: max profit/loss, breakeven points
- Portfolio Greeks tracking and aggregation

Usage:
    from options import BlackScholesPricer, GreeksCalculator
    from options import StrategyBuilder, RiskAnalyzer, PortfolioGreeks

    # Price an option
    pricer = BlackScholesPricer()
    price = pricer.price(S=100, K=105, T=0.25, r=0.05, sigma=0.2, option_type="call")

    # Calculate Greeks
    greeks = GreeksCalculator.calculate_all(S=100, K=105, T=0.25, r=0.05, sigma=0.2)

    # Build a strategy
    builder = StrategyBuilder()
    iron_condor = builder.iron_condor(
        underlying="BTC",
        current_price=50000,
        put_strike_low=48000,
        put_strike_high=49000,
        call_strike_low=51000,
        call_strike_high=52000,
        days_to_expiry=30,
        volatility=0.6,
    )
"""

from .pricing import BlackScholesPricer, OptionPrice
from .greeks import GreeksCalculator, Greeks
from .strategies import StrategyBuilder, Strategy, StrategyType
from .risk import RiskAnalyzer, StrategyRisk
from .portfolio import PortfolioGreeks, Position

__all__ = [
    # Pricing
    "BlackScholesPricer",
    "OptionPrice",
    # Greeks
    "GreeksCalculator",
    "Greeks",
    # Strategies
    "StrategyBuilder",
    "Strategy",
    "StrategyType",
    # Risk
    "RiskAnalyzer",
    "StrategyRisk",
    # Portfolio
    "PortfolioGreeks",
    "Position",
]

__version__ = "1.0.0"
