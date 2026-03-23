"""
Portfolio Insurance Package

Downside protection strategies and hedging tools.

Modules:
    portfolio_hedge: Protective puts, collars, delta hedging

Usage:
    from insurance import PortfolioHedger, OptionsPricer

    hedger = PortfolioHedger()
    collar = hedger.calculate_collar(
        current_price=50000,
        position_size=1.0,
        floor_pct=0.90,
        cap_pct=1.15
    )
"""

from insurance.portfolio_hedge import (
    PortfolioHedger,
    OptionsPricer,
    DynamicHedgeManager,
    OptionContract,
    Greeks,
    HedgePosition,
)

__all__ = [
    "PortfolioHedger",
    "OptionsPricer",
    "DynamicHedgeManager",
    "OptionContract",
    "Greeks",
    "HedgePosition",
]
