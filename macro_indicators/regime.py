"""
Economic Regime Indicators Module

Provides macroeconomic analysis including Fed policy, yield curve dynamics,
and economic regime detection for crypto trading decisions.

Features:
- Federal Reserve policy tracking (rates, forward guidance)
- Yield curve analysis (spreads, inversion detection)
- Economic regime classification (expansion, recession, etc.)
- Crypto-specific macro impact analysis
- Trading signals based on macro conditions
"""

import numpy as np
import pandas as pd
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple
from datetime import datetime, timedelta
from collections import deque
import logging

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


@dataclass
class FedPolicyState:
    """Federal Reserve policy state"""

    date: datetime
    fed_funds_rate: float
    previous_rate: float
    rate_change: float
    policy_stance: str  # 'hawkish', 'dovish', 'neutral'
    forward_guidance: str
    dot_plot_median: Optional[float] = None
    dot_plot_range: Optional[Tuple[float, float]] = None

    @property
    def is_easing(self) -> bool:
        """Check if Fed is easing (cutting rates)"""
        return self.rate_change < 0

    @property
    def is_tightening(self) -> bool:
        """Check if Fed is tightening (hiking rates)"""
        return self.rate_change > 0


@dataclass
class YieldCurveState:
    """Yield curve state at a point in time"""

    date: datetime
    yields: Dict[str, float]  # tenor -> yield (e.g., '2Y': 4.5)
    spreads: Dict[str, float]  # spread_name -> value (e.g., '2s10s': 1.2)
    curve_shape: str  # 'normal', 'flat', 'inverted'
    inversion_signals: List[str]  # Which spreads are inverted
    steepness_score: float  # 0-1 scale
    recession_probability: float  # Based on yield curve


@dataclass
class EconomicRegime:
    """Economic regime classification"""

    date: datetime
    regime: str  # 'expansion', 'slowdown', 'recession', 'recovery'
    confidence: float
    leading_indicators: Dict[str, float]
    crypto_impact_score: float  # -1 to 1 (negative to positive for crypto)
    recommended_exposure: float  # 0 to 1 (reduced to full)


class FedPolicyTracker:
    """Track and analyze Federal Reserve policy"""

    def __init__(self, history_window: int = 252):
        self.history_window = history_window
        self.rate_history: deque = deque(maxlen=history_window)
        self.policy_changes: List[FedPolicyState] = []
        self.current_policy: Optional[FedPolicyState] = None

    def update_rate(self, date: datetime, rate: float, guidance: str = ""):
        """Update with new Fed funds rate"""
        previous_rate = self.rate_history[-1] if self.rate_history else rate
        rate_change = rate - previous_rate if self.rate_history else 0

        # Determine policy stance
        if rate_change > 0.25:
            stance = "hawkish"
        elif rate_change < -0.25:
            stance = "dovish"
        elif "hawkish" in guidance.lower() or "tightening" in guidance.lower():
            stance = "hawkish"
        elif "dovish" in guidance.lower() or "easing" in guidance.lower():
            stance = "dovish"
        else:
            stance = "neutral"

        state = FedPolicyState(
            date=date,
            fed_funds_rate=rate,
            previous_rate=previous_rate,
            rate_change=rate_change,
            policy_stance=stance,
            forward_guidance=guidance,
        )

        self.rate_history.append(rate)
        self.policy_changes.append(state)
        self.current_policy = state

        if rate_change != 0:
            logger.info(
                f"Fed rate {'hike' if rate_change > 0 else 'cut'} of {abs(rate_change):.2f}% to {rate:.2f}%"
            )

    def get_hiking_cycle(self) -> Dict:
        """Analyze current hiking/easing cycle"""
        if not self.policy_changes:
            return {}

        # Find cycle start
        recent_changes = [p for p in self.policy_changes[-12:]]

        if not recent_changes:
            return {"status": "unknown"}

        total_change = sum(p.rate_change for p in recent_changes)

        if total_change > 0.5:
            return {
                "status": "hiking_cycle",
                "total_change": total_change,
                "num_moves": sum(
                    1 for p in recent_changes if p.rate_change > 0
                ),
                "current_rate": recent_changes[-1].fed_funds_rate,
            }
        elif total_change < -0.5:
            return {
                "status": "easing_cycle",
                "total_change": total_change,
                "num_moves": sum(
                    1 for p in recent_changes if p.rate_change < 0
                ),
                "current_rate": recent_changes[-1].fed_funds_rate,
            }
        else:
            return {
                "status": "pause",
                "total_change": total_change,
                "current_rate": recent_changes[-1].fed_funds_rate,
            }

    def get_crypto_signal(self) -> Dict:
        """Generate crypto trading signal based on Fed policy"""
        cycle = self.get_hiking_cycle()

        if not self.current_policy:
            return {"signal": "neutral", "confidence": 0}

        signal = {
            "fed_rate": self.current_policy.fed_funds_rate,
            "stance": self.current_policy.policy_stance,
            "cycle": cycle.get("status", "unknown"),
        }

        # Rate level impact
        if self.current_policy.fed_funds_rate > 5.0:
            # High rates typically negative for risk assets
            signal["rate_impact"] = "negative"
            signal["exposure_adjustment"] = -0.2
        elif self.current_policy.fed_funds_rate < 2.0:
            # Low rates positive for risk assets
            signal["rate_impact"] = "positive"
            signal["exposure_adjustment"] = 0.1
        else:
            signal["rate_impact"] = "neutral"
            signal["exposure_adjustment"] = 0

        # Policy direction impact
        if cycle.get("status") == "easing_cycle":
            signal["direction_impact"] = "positive"
            signal["exposure_adjustment"] += 0.15
        elif cycle.get("status") == "hiking_cycle":
            signal["direction_impact"] = "negative"
            signal["exposure_adjustment"] -= 0.15
        else:
            signal["direction_impact"] = "neutral"

        # Overall signal
        total_adjustment = signal["exposure_adjustment"]
        if total_adjustment > 0.15:
            signal["signal"] = "bullish"
            signal["confidence"] = min(abs(total_adjustment) * 2, 1.0)
        elif total_adjustment < -0.15:
            signal["signal"] = "bearish"
            signal["confidence"] = min(abs(total_adjustment) * 2, 1.0)
        else:
            signal["signal"] = "neutral"
            signal["confidence"] = 0.5

        return signal


class YieldCurveAnalyzer:
    """Analyze yield curve dynamics"""

    def __init__(self):
        self.yield_history: List[YieldCurveState] = []
        self.inversion_history: deque = deque(maxlen=252)

    def update_yields(self, date: datetime, yields: Dict[str, float]):
        """
        Update yield curve with new data

        Args:
            yields: Dict of tenor to yield, e.g., {'2Y': 4.5, '10Y': 4.2}
        """
        # Calculate spreads
        spreads = {}

        # Common spreads
        if "10Y" in yields and "2Y" in yields:
            spreads["2s10s"] = yields["10Y"] - yields["2Y"]
        if "10Y" in yields and "3M" in yields:
            spreads["3m10s"] = yields["10Y"] - yields["3M"]
        if "30Y" in yields and "5Y" in yields:
            spreads["5s30s"] = yields["30Y"] - yields["5Y"]

        # Determine curve shape
        inversion_signals = []
        for spread_name, value in spreads.items():
            if value < 0:
                inversion_signals.append(spread_name)

        if inversion_signals:
            curve_shape = "inverted"
        elif all(v < 0.5 for v in spreads.values() if v is not None):
            curve_shape = "flat"
        else:
            curve_shape = "normal"

        # Calculate steepness score (0-1)
        if spreads:
            avg_spread = np.mean(list(spreads.values()))
            steepness = min(1.0, max(0.0, (avg_spread + 1) / 3))
        else:
            steepness = 0.5

        # Estimate recession probability using simplified 2s10s model
        # Based on research: negative spread = higher recession risk
        if "2s10s" in spreads:
            spread = spreads["2s10s"]
            # Simple logistic model approximation
            recession_prob = 1 / (1 + np.exp(5 * spread + 0.5))
        else:
            recession_prob = 0.1  # Default low if no data

        state = YieldCurveState(
            date=date,
            yields=yields,
            spreads=spreads,
            curve_shape=curve_shape,
            inversion_signals=inversion_signals,
            steepness_score=steepness,
            recession_probability=recession_prob,
        )

        self.yield_history.append(state)

        if inversion_signals:
            self.inversion_history.append(date)

        return state

    def get_inversion_duration(self) -> int:
        """Get number of consecutive days with inversion"""
        if not self.inversion_history:
            return 0

        # Count consecutive days up to most recent
        latest = max(self.inversion_history)
        consecutive = 0

        for i in range(1, 252):
            check_date = latest - timedelta(days=i)
            if check_date in self.inversion_history:
                consecutive += 1
            else:
                break

        return consecutive

    def get_crypto_signal(self) -> Dict:
        """Generate crypto signal based on yield curve"""
        if not self.yield_history:
            return {"signal": "neutral", "confidence": 0}

        current = self.yield_history[-1]

        signal = {
            "curve_shape": current.curve_shape,
            "spreads": current.spreads,
            "recession_probability": current.recession_probability,
        }

        # Inversion typically precedes recession (bad for risk assets)
        if current.curve_shape == "inverted":
            duration = self.get_inversion_duration()

            if duration > 30:
                # Persistent inversion = high recession risk
                signal["signal"] = "bearish"
                signal["confidence"] = min(
                    current.recession_probability + 0.3, 0.9
                )
                signal["exposure_adjustment"] = -0.3
                signal["reason"] = f"Persistent inversion ({duration} days)"
            else:
                # Recent inversion
                signal["signal"] = "cautious"
                signal["confidence"] = current.recession_probability
                signal["exposure_adjustment"] = -0.15
                signal["reason"] = "Recent curve inversion"

        elif current.curve_shape == "flat":
            signal["signal"] = "neutral"
            signal["confidence"] = 0.5
            signal["exposure_adjustment"] = -0.05
            signal["reason"] = "Flat yield curve"

        else:  # normal
            if current.steepness_score > 0.7:
                # Steep curve = expansion expected = good for crypto
                signal["signal"] = "bullish"
                signal["confidence"] = 0.7
                signal["exposure_adjustment"] = 0.15
                signal["reason"] = "Steepening yield curve"
            else:
                signal["signal"] = "neutral"
                signal["confidence"] = 0.5
                signal["exposure_adjustment"] = 0
                signal["reason"] = "Normal curve"

        return signal


class EconomicRegimeClassifier:
    """Classify economic regime based on multiple indicators"""

    def __init__(self):
        self.fed_tracker = FedPolicyTracker()
        self.yield_analyzer = YieldCurveAnalyzer()
        self.regime_history: List[EconomicRegime] = []
        self.current_regime: Optional[EconomicRegime] = None

    def update_indicators(
        self,
        date: datetime,
        fed_rate: Optional[float] = None,
        yields: Optional[Dict[str, float]] = None,
        leading_indicators: Optional[Dict[str, float]] = None,
    ):
        """Update all economic indicators"""
        if fed_rate is not None:
            self.fed_tracker.update_rate(date, fed_rate)

        if yields is not None:
            self.yield_analyzer.update_yields(date, yields)

        # Classify regime
        regime = self._classify_regime(leading_indicators or {})
        self.current_regime = regime
        self.regime_history.append(regime)

        return regime

    def _classify_regime(self, indicators: Dict[str, float]) -> EconomicRegime:
        """Classify current economic regime"""
        date = datetime.now()

        # Get signals from components
        fed_signal = (
            self.fed_tracker.get_crypto_signal()
            if self.fed_tracker.current_policy
            else {"signal": "neutral"}
        )
        yield_signal = (
            self.yield_analyzer.get_crypto_signal()
            if self.yield_analyzer.yield_history
            else {"signal": "neutral"}
        )

        # Scoring system
        score = 0
        confidence = 0.5

        # Fed policy contribution
        if fed_signal.get("signal") == "hawkish":
            score -= 2
        elif fed_signal.get("signal") == "dovish":
            score += 2

        # Yield curve contribution
        if yield_signal.get("signal") == "bearish":
            score -= 3
        elif yield_signal.get("signal") == "bullish":
            score += 1
        elif yield_signal.get("signal") == "cautious":
            score -= 1

        # Leading indicators
        if indicators.get("pmi", 50) > 55:
            score += 1
        elif indicators.get("pmi", 50) < 45:
            score -= 1

        if indicators.get("unemployment", 5) < 4:
            score += 1
        elif indicators.get("unemployment", 5) > 6:
            score -= 2

        # Classify regime
        if score <= -3:
            regime_name = "recession_risk"
            crypto_impact = -0.6
            exposure = 0.3
            confidence = 0.7
        elif score <= -1:
            regime_name = "slowdown"
            crypto_impact = -0.3
            exposure = 0.5
            confidence = 0.6
        elif score >= 2:
            regime_name = "expansion"
            crypto_impact = 0.4
            exposure = 0.9
            confidence = 0.7
        else:
            regime_name = "uncertain"
            crypto_impact = 0
            exposure = 0.6
            confidence = 0.4

        return EconomicRegime(
            date=date,
            regime=regime_name,
            confidence=confidence,
            leading_indicators=indicators,
            crypto_impact_score=crypto_impact,
            recommended_exposure=exposure,
        )

    def get_trading_recommendation(self) -> Dict:
        """Get trading recommendation based on current regime"""
        if not self.current_regime:
            return {
                "action": "hold",
                "exposure": 0.5,
                "reason": "No regime data available",
            }

        regime = self.current_regime

        recommendations = {
            "expansion": {
                "action": "increase_exposure",
                "exposure": regime.recommended_exposure,
                "favored_strategies": ["momentum", "growth", "high_beta"],
                "reason": "Economic expansion favorable for risk assets",
            },
            "slowdown": {
                "action": "reduce_exposure",
                "exposure": regime.recommended_exposure,
                "favored_strategies": [
                    "quality",
                    "low_volatility",
                    "defensive",
                ],
                "reason": "Economic slowdown requires caution",
            },
            "recession_risk": {
                "action": "defensive",
                "exposure": regime.recommended_exposure,
                "favored_strategies": ["cash", "stablecoins", "short_bias"],
                "reason": "High recession risk - capital preservation",
            },
            "uncertain": {
                "action": "maintain",
                "exposure": regime.recommended_exposure,
                "favored_strategies": ["balanced", "market_neutral"],
                "reason": "Regime unclear - maintain diversification",
            },
        }

        return recommendations.get(regime.regime, recommendations["uncertain"])


# Freqtrade Integration


def create_macro_filter(
    classifier: EconomicRegimeClassifier,
    max_recession_exposure: float = 0.3,
    min_expansion_exposure: float = 0.7,
):
    """Create a pairlist filter based on macro conditions"""

    def filter_pair(pair: str, **kwargs) -> bool:
        if not classifier.current_regime:
            return True

        # During recession risk, only allow high-quality pairs
        if classifier.current_regime.regime == "recession_risk":
            # Only BTC and ETH during recession
            return any(x in pair for x in ["BTC", "ETH"])

        # During expansion, allow more pairs
        return True

    return filter_pair


def adjust_position_size_for_macro(
    classifier: EconomicRegimeClassifier, base_size: float, pair: str
) -> float:
    """Adjust position size based on macro regime"""
    if not classifier.current_regime:
        return base_size

    regime = classifier.current_regime

    # Scale by recommended exposure
    adjusted = base_size * regime.recommended_exposure

    # Additional adjustments
    if regime.regime == "recession_risk":
        # Reduce altcoin exposure more than BTC
        if "BTC" not in pair:
            adjusted *= 0.5

    return adjusted


# Example usage
if __name__ == "__main__":
    print("=== Economic Regime Analysis ===\n")

    # Initialize classifier
    classifier = EconomicRegimeClassifier()

    # Simulate data updates
    dates = pd.date_range(end=datetime.now(), periods=30, freq="D")

    for i, date in enumerate(dates):
        # Simulate Fed rate (hiking cycle)
        fed_rate = 5.5 if i > 15 else 5.25

        # Simulate yield curve (inverting then recovering)
        if i < 20:
            yields = {"2Y": 5.0, "10Y": 4.5}  # Inverted
        else:
            yields = {"2Y": 4.5, "10Y": 4.8}  # Normalizing

        # Update classifier
        regime = classifier.update_indicators(
            date=date,
            fed_rate=fed_rate,
            yields=yields,
            leading_indicators={"pmi": 48 if i < 20 else 52},
        )

    print(f"Current regime: {classifier.current_regime.regime}")
    print(f"Confidence: {classifier.current_regime.confidence:.2f}")
    print(
        f"Crypto impact: {classifier.current_regime.crypto_impact_score:.2f}"
    )
    print(
        f"Recommended exposure: {classifier.current_regime.recommended_exposure:.0%}"
    )

    # Get trading recommendation
    print("\n=== Trading Recommendation ===")
    rec = classifier.get_trading_recommendation()
    print(f"Action: {rec['action']}")
    print(f"Target exposure: {rec['exposure']:.0%}")
    print(f"Favored strategies: {', '.join(rec['favored_strategies'])}")
    print(f"Reason: {rec['reason']}")

    # Fed tracker
    print("\n=== Fed Policy ===")
    fed_signal = classifier.fed_tracker.get_crypto_signal()
    print(f"Fed stance: {fed_signal.get('stance', 'unknown')}")
    print(f"Cycle: {fed_signal.get('cycle', 'unknown')}")
    print(f"Signal: {fed_signal.get('signal', 'neutral')}")

    # Yield curve
    print("\n=== Yield Curve ===")
    if classifier.yield_analyzer.yield_history:
        curve = classifier.yield_analyzer.yield_history[-1]
        print(f"Shape: {curve.curve_shape}")
        print(f"Recession prob: {curve.recession_probability:.1%}")
        if curve.inversion_signals:
            print(f"Inversions: {', '.join(curve.inversion_signals)}")
