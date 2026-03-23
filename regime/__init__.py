"""
Regime Detection Package

Market regime classification for dynamic strategy selection.

Modules:
    detector: Regime detection with ADX, Hurst exponent, volatility

Usage:
    from regime import RegimeDetector

    detector = RegimeDetector()
    regime = detector.detect_regime(prices, highs, lows)
    recommendation = detector.recommend_strategy(regime)
"""

from regime.detector import (
    RegimeDetector,
    RegimeState,
    RegimeTransition,
    RegimeType,
    VolatilityRegime,
)

__all__ = [
    "RegimeDetector",
    "RegimeState",
    "RegimeTransition",
    "RegimeType",
    "VolatilityRegime",
]
