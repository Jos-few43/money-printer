"""
Risk Management Package

Tools for position sizing, portfolio heat monitoring, and correlation analysis.

Modules:
    position_sizing: Calculate position sizes with various methods
    heat_monitor: Track portfolio heat and exposure limits
    correlation_matrix: Analyze correlations between trading pairs

Usage:
    from risk_management import PositionSizer, PortfolioHeatMonitor

    sizer = PositionSizer(method='fixed_fractional', risk_per_trade=0.02)
    monitor = PortfolioHeatMonitor(max_heat=0.20)
"""

from risk_management.position_sizing import PositionSizer, PositionSizeResult
from risk_management.heat_monitor import (
    PortfolioHeatMonitor,
    HeatStatus,
    Position,
)
from risk_management.correlation_matrix import CorrelationMatrix
from risk_management.circuit_breakers import (
    CircuitBreaker,
    CircuitBreakerState,
)

__all__ = [
    "PositionSizer",
    "PositionSizeResult",
    "PortfolioHeatMonitor",
    "HeatStatus",
    "Position",
    "CorrelationMatrix",
    "CircuitBreaker",
    "CircuitBreakerState",
]
