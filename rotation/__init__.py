"""
Strategy Rotation Package

Automated capital allocation between strategies based on performance.

Modules:
    strategy_rotator: Kelly Criterion-based rotation engine

Usage:
    from rotation import StrategyRotator

    rotator = StrategyRotator(rotation_interval_hours=24)
    allocations = rotator.update_allocations()
"""

from rotation.strategy_rotator import StrategyRotator

__all__ = [
    "StrategyRotator",
]
