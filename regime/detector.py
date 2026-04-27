"""
Market Regime Detection Module

Identify market regimes for dynamic strategy selection.

Features:
- Volatility regime classification (low, normal, high)
- Trend regime detection (trending, mean-reverting, ranging)
- Regime transition probability
- Dynamic strategy recommendation
- Hidden Markov Model (simplified) for regime persistence

Usage:
    from regime.detector import RegimeDetector

    detector = RegimeDetector()
    regime = detector.detect_regime(prices, volumes)
    print(f"Current regime: {regime['type']}")

    # Get strategy recommendation
    strategy = detector.recommend_strategy(regime)
"""

import logging
from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from typing import Optional

import numpy as np

logger = logging.getLogger(__name__)


class RegimeType(Enum):
    """Market regime types."""

    TRENDING_UP = "trending_up"
    TRENDING_DOWN = "trending_down"
    MEAN_REVERTING = "mean_reverting"
    RANGING = "ranging"
    HIGH_VOLATILITY = "high_volatility"
    LOW_VOLATILITY = "low_volatility"


class VolatilityRegime(Enum):
    """Volatility regime classification."""

    LOW = "low"
    NORMAL = "normal"
    HIGH = "high"
    EXTREME = "extreme"


@dataclass
class RegimeState:
    """Current market regime state."""

    timestamp: datetime
    primary_regime: RegimeType
    volatility_regime: VolatilityRegime
    trend_strength: float  # -1 to 1
    volatility_percentile: float  # 0 to 1
    momentum: float
    mean_reversion_score: float
    duration_bars: int
    confidence: float


@dataclass
class RegimeTransition:
    """Regime transition information."""

    from_regime: RegimeType
    to_regime: RegimeType
    probability: float
    avg_duration: int  # Average bars in previous regime


class RegimeDetector:
    """Detect market regimes for strategy selection."""

    def __init__(
        self,
        lookback_periods: int = 20,
        volatility_window: int = 20,
        adx_threshold: float = 25.0,
        vol_percentile_low: float = 0.25,
        vol_percentile_high: float = 0.75,
    ):
        """Initialize regime detector.

        Args:
            lookback_periods: Periods for trend analysis
            volatility_window: Window for volatility calculation
            adx_threshold: ADX threshold for trending detection
            vol_percentile_low: Low volatility percentile
            vol_percentile_high: High volatility percentile
        """
        self.lookback = lookback_periods
        self.vol_window = volatility_window
        self.adx_threshold = adx_threshold
        self.vol_low = vol_percentile_low
        self.vol_high = vol_percentile_high

        self.regime_history: list[RegimeState] = []
        self.volatility_history: list[float] = []

    def calculate_adx(
        self, highs: np.ndarray, lows: np.ndarray, closes: np.ndarray
    ) -> float:
        """Calculate Average Directional Index.

        Args:
            highs: High prices
            lows: Low prices
            closes: Close prices

        Returns:
            ADX value (0-100)
        """
        if len(closes) < self.lookback + 1:
            return 25.0  # Default

        # True Range
        tr1 = highs[1:] - lows[1:]
        tr2 = np.abs(highs[1:] - closes[:-1])
        tr3 = np.abs(lows[1:] - closes[:-1])
        tr = np.maximum(np.maximum(tr1, tr2), tr3)

        # +DM and -DM
        plus_dm = highs[1:] - highs[:-1]
        minus_dm = lows[:-1] - lows[1:]

        plus_dm = np.where((plus_dm > minus_dm) & (plus_dm > 0), plus_dm, 0)
        minus_dm = np.where((minus_dm > plus_dm) & (minus_dm > 0), minus_dm, 0)

        # Smoothed averages using numpy
        def rolling_mean(arr, window):
            cumsum = np.cumsum(np.insert(arr, 0, 0))
            return (cumsum[window:] - cumsum[:-window]) / window

        if len(tr) >= self.lookback:
            atr = rolling_mean(tr, self.lookback)[-1]
            plus_di = (
                100 * rolling_mean(plus_dm, self.lookback)[-1] / atr
                if atr > 0
                else 0
            )
            minus_di = (
                100 * rolling_mean(minus_dm, self.lookback)[-1] / atr
                if atr > 0
                else 0
            )
        else:
            atr = np.mean(tr) if len(tr) > 0 else 0
            plus_di = 0
            minus_di = 0

        # DX and ADX
        dx = (
            100 * np.abs(plus_di - minus_di) / (plus_di + minus_di)
            if (plus_di + minus_di) > 0
            else 0
        )

        return dx

    def calculate_hurst_exponent(self, prices: np.ndarray) -> float:
        """Calculate Hurst exponent for mean reversion vs trending.

        H < 0.5: Mean reverting
        H = 0.5: Random walk
        H > 0.5: Trending

        Args:
            prices: Price series

        Returns:
            Hurst exponent (0-1)
        """
        if len(prices) < 100:
            return 0.5

        # Use R/S analysis
        lags = range(2, min(20, len(prices) // 4))
        tau = [
            np.std(np.subtract(prices[lag:], prices[:-lag])) for lag in lags
        ]

        if len(tau) < 2 or min(tau) <= 0:
            return 0.5

        # Linear fit on log-log scale
        log_lags = np.log(list(lags))
        log_tau = np.log(tau)

        slope, _ = np.polyfit(log_lags, log_tau, 1)
        hurst = slope / 2

        return max(0.0, min(1.0, hurst))

    def calculate_volatility_regime(
        self,
        returns: np.ndarray,
    ) -> tuple[VolatilityRegime, float]:
        """Determine volatility regime.

        Args:
            returns: Price returns

        Returns:
            (VolatilityRegime, percentile)
        """
        if len(returns) < self.vol_window:
            return VolatilityRegime.NORMAL, 0.5

        current_vol = np.std(returns[-self.vol_window :]) * np.sqrt(365)

        # Update history
        self.volatility_history.append(current_vol)
        if len(self.volatility_history) > 252:  # 1 year
            self.volatility_history.pop(0)

        if len(self.volatility_history) < 30:
            return VolatilityRegime.NORMAL, 0.5

        # Calculate percentile
        percentile = sum(
            1 for v in self.volatility_history if v < current_vol
        ) / len(self.volatility_history)

        # Classify regime
        if percentile < self.vol_low:
            regime = VolatilityRegime.LOW
        elif percentile < self.vol_high:
            regime = VolatilityRegime.NORMAL
        elif percentile < 0.90:
            regime = VolatilityRegime.HIGH
        else:
            regime = VolatilityRegime.EXTREME

        return regime, percentile

    def detect_regime(
        self,
        closes: np.ndarray,
        highs: Optional[np.ndarray] = None,
        lows: Optional[np.ndarray] = None,
        volumes: Optional[np.ndarray] = None,
    ) -> dict:
        """Detect current market regime.

        Args:
            closes: Close prices
            highs: High prices (optional)
            lows: Low prices (optional)
            volumes: Volume data (optional)

        Returns:
            Regime detection result
        """
        if len(closes) < self.lookback:
            return {"type": RegimeType.RANGING, "confidence": 0.0}

        # Calculate returns
        returns = np.diff(closes) / closes[:-1]

        # Trend detection
        def rolling_mean(arr, window):
            cumsum = np.cumsum(np.insert(arr, 0, 0))
            return (cumsum[window:] - cumsum[:-window]) / window

        sma_short_arr = rolling_mean(closes, 10)
        sma_short = sma_short_arr[-1] if len(sma_short_arr) > 0 else closes[-1]
        sma_long_arr = rolling_mean(closes, self.lookback)
        sma_long = sma_long_arr[-1] if len(sma_long_arr) > 0 else closes[-1]

        trend_direction = (
            1
            if closes[-1] > sma_short > sma_long
            else (-1 if closes[-1] < sma_short < sma_long else 0)
        )

        # ADX for trend strength
        if highs is not None and lows is not None:
            adx = self.calculate_adx(highs, lows, closes)
            is_trending = adx > self.adx_threshold
        else:
            adx = 25
            is_trending = (
                abs(trend_direction) > 0 and abs(returns[-10:].sum()) > 0.1
            )

        # Hurst exponent for mean reversion
        hurst = self.calculate_hurst_exponent(closes)
        is_mean_reverting = hurst < 0.45

        # Volatility regime
        vol_regime, vol_percentile = self.calculate_volatility_regime(returns)

        # Momentum
        momentum = returns[-5:].sum() if len(returns) >= 5 else 0

        # Determine primary regime
        if vol_regime == VolatilityRegime.EXTREME:
            primary = RegimeType.HIGH_VOLATILITY
            confidence = 0.9
        elif vol_regime == VolatilityRegime.LOW:
            primary = RegimeType.LOW_VOLATILITY
            confidence = 0.7
        elif is_mean_reverting and not is_trending:
            primary = RegimeType.MEAN_REVERTING
            confidence = 1 - hurst
        elif is_trending:
            if trend_direction > 0:
                primary = RegimeType.TRENDING_UP
            else:
                primary = RegimeType.TRENDING_DOWN
            confidence = min(adx / 50, 1.0)
        else:
            primary = RegimeType.RANGING
            confidence = 0.6

        # Track regime duration
        duration = 1
        if (
            self.regime_history
            and self.regime_history[-1].primary_regime == primary
        ):
            duration = self.regime_history[-1].duration_bars + 1

        regime_state = RegimeState(
            timestamp=datetime.utcnow(),
            primary_regime=primary,
            volatility_regime=vol_regime,
            trend_strength=adx / 100 * trend_direction,
            volatility_percentile=vol_percentile,
            momentum=momentum,
            mean_reversion_score=1 - hurst,
            duration_bars=duration,
            confidence=confidence,
        )

        self.regime_history.append(regime_state)
        if len(self.regime_history) > 1000:
            self.regime_history = self.regime_history[-1000:]

        return {
            "type": primary,
            "volatility_regime": vol_regime,
            "trend_strength": adx,
            "hurst_exponent": hurst,
            "momentum": momentum,
            "confidence": confidence,
            "duration_bars": duration,
            "recommended_strategies": self._get_strategy_recommendations(
                primary, vol_regime
            ),
        }

    def _get_strategy_recommendations(
        self,
        regime: RegimeType,
        vol_regime: VolatilityRegime,
    ) -> list[str]:
        """Get strategy recommendations for regime."""
        recommendations = {
            RegimeType.TRENDING_UP: [
                "SupertrendMomentumStrategy",
                "MACDCrossStrategy",
            ],
            RegimeType.TRENDING_DOWN: [
                "ShortStrategy",
                "MeanReversionStrategy",
            ],
            RegimeType.MEAN_REVERTING: [
                "BollingerBounceStrategy",
                "RSIBBStrategy",
            ],
            RegimeType.RANGING: [
                "BollingerBounceStrategy",
                "ArbitrageStrategy",
            ],
            RegimeType.HIGH_VOLATILITY: [
                "VolatilityBreakoutStrategy",
                "CollarStrategy",
            ],
            RegimeType.LOW_VOLATILITY: [
                "ThetaSellingStrategy",
                "CarryStrategy",
            ],
        }

        base = recommendations.get(regime, ["BollingerBounceStrategy"])

        # Adjust for volatility
        if vol_regime == VolatilityRegime.HIGH:
            base = [s for s in base if "Volatility" in s or "Bounce" in s]
        elif vol_regime == VolatilityRegime.LOW:
            base = [s for s in base if "Arbitrage" in s or "Bounce" in s]

        return base

    def get_regime_transitions(self) -> list[RegimeTransition]:
        """Analyze regime transition probabilities."""
        if len(self.regime_history) < 20:
            return []

        transitions = {}
        regime_durations = {}

        for i in range(1, len(self.regime_history)):
            prev = self.regime_history[i - 1].primary_regime
            curr = self.regime_history[i].primary_regime

            if prev != curr:
                key = (prev, curr)
                transitions[key] = transitions.get(key, 0) + 1

                # Track previous regime duration
                if prev not in regime_durations:
                    regime_durations[prev] = []
                regime_durations[prev].append(
                    self.regime_history[i - 1].duration_bars
                )

        # Calculate probabilities
        result = []
        for (from_r, to_r), count in transitions.items():
            total_from = sum(
                1
                for i in range(1, len(self.regime_history))
                if self.regime_history[i - 1].primary_regime == from_r
            )
            prob = count / total_from if total_from > 0 else 0

            avg_duration = np.mean(regime_durations.get(from_r, [10]))

            result.append(
                RegimeTransition(from_r, to_r, prob, int(avg_duration))
            )

        return sorted(result, key=lambda x: x.probability, reverse=True)

    def recommend_strategy(self, regime_data: dict) -> dict:
        """Generate detailed strategy recommendation.

        Args:
            regime_data: Output from detect_regime()

        Returns:
            Strategy recommendation with rationale
        """
        regime = regime_data["type"]
        strategies = regime_data["recommended_strategies"]
        confidence = regime_data["confidence"]

        # Risk adjustment
        if regime_data["volatility_regime"] == VolatilityRegime.HIGH:
            risk_level = "low"
            position_size_pct = 0.5
        elif regime_data["volatility_regime"] == VolatilityRegime.LOW:
            risk_level = "medium"
            position_size_pct = 1.0
        else:
            risk_level = "medium"
            position_size_pct = 0.75

        return {
            "primary_strategy": (
                strategies[0] if strategies else "BollingerBounceStrategy"
            ),
            "backup_strategies": (
                strategies[1:3] if len(strategies) > 1 else []
            ),
            "confidence": confidence,
            "risk_level": risk_level,
            "recommended_position_size_pct": position_size_pct,
            "rationale": f"Detected {regime.value} regime with {confidence:.0%} confidence",
            "avoid_strategies": self._get_avoid_strategies(regime),
        }

    def _get_avoid_strategies(self, regime: RegimeType) -> list[str]:
        """Get strategies to avoid in current regime."""
        avoid = {
            RegimeType.TRENDING_UP: ["BollingerBounceStrategy"],
            RegimeType.TRENDING_DOWN: ["SupertrendMomentumStrategy"],
            RegimeType.MEAN_REVERTING: [
                "MACDCrossStrategy",
                "SupertrendMomentumStrategy",
            ],
            RegimeType.RANGING: ["SupertrendMomentumStrategy"],
            RegimeType.HIGH_VOLATILITY: ["ArbitrageStrategy"],
            RegimeType.LOW_VOLATILITY: ["VolatilityBreakoutStrategy"],
        }
        return avoid.get(regime, [])

    def get_regime_summary(self, lookback_bars: int = 100) -> dict:
        """Get summary of recent regime history."""
        if not self.regime_history:
            return {"error": "No regime data"}

        recent = self.regime_history[-lookback_bars:]

        regime_counts = {}
        for r in recent:
            regime_counts[r.primary_regime.value] = (
                regime_counts.get(r.primary_regime.value, 0) + 1
            )

        total = len(recent)
        regime_pct = {k: v / total * 100 for k, v in regime_counts.items()}

        return {
            "period_bars": total,
            "regime_distribution": regime_pct,
            "current_regime": recent[-1].primary_regime.value,
            "current_duration": recent[-1].duration_bars,
            "avg_confidence": np.mean([r.confidence for r in recent]),
            "transitions": len(self.get_regime_transitions()),
        }
