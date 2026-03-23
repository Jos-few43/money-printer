"""
On-Chain Signal Mixin for Trading Strategies

Allows strategies to incorporate whale tracking, exchange flows,
and funding rates into entry/exit decisions.

Usage:
    class MyStrategy(IStrategy, OnChainSignalMixin):
        use_onchain_signals = True
        onchain_confidence = "medium"  # low, medium, high

        def populate_entry_trend(self, dataframe, metadata):
            # Check on-chain signals
            if self.should_enter_by_onchain(metadata['pair']):
                # On-chain confirms entry
                ...
            elif self.should_avoid_by_onchain(metadata['pair']):
                # Skip this entry
                return dataframe
"""

import logging
from typing import Optional

from freqtrade.strategy import IStrategy

logger = logging.getLogger(__name__)


class OnChainSignalMixin:
    """Mixin to add on-chain signal capabilities to strategies."""

    # Configuration parameters (override in strategy class)
    use_onchain_signals: bool = False
    onchain_confidence: str = "medium"  # low, medium, high
    onchain_min_score: float = 0.3  # Minimum combined score for entry
    onchain_block_score: float = -0.3  # Score below which entries are blocked

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._signal_provider = None
        self._onchain_initialized = False

    def init_onchain_signals(self, config: dict):
        """Initialize on-chain signal provider with API keys."""
        if not self.use_onchain_signals:
            return

        try:
            from onchain import OnChainSignalProvider

            # Load API keys from config or secrets
            whale_key = config.get("whale_alert_api_key", "")
            glassnode_key = config.get("glassnode_api_key", "")

            self._signal_provider = OnChainSignalProvider(
                whale_api_key=whale_key,
                glassnode_api_key=glassnode_key,
                min_whale_usd=1000000,  # $1M threshold
            )
            self._onchain_initialized = True
            logger.info("On-chain signals initialized")
        except Exception as e:
            logger.error("Failed to initialize on-chain signals: %s", e)
            self._signal_provider = None

    def get_onchain_signal(
        self, pair: str, force_refresh: bool = False
    ) -> Optional[dict]:
        """Get on-chain signal for a trading pair.

        Returns:
            Signal dict or None if unavailable
        """
        if not self.use_onchain_signals or not self._signal_provider:
            return None

        try:
            signal = self._signal_provider.get_signal(pair, force_refresh)
            return {
                "symbol": signal.symbol,
                "whale_signal": signal.whale_signal,
                "flow_signal": signal.flow_signal,
                "funding_signal": signal.funding_signal,
                "combined_score": signal.combined_score,
                "confidence": signal.confidence,
            }
        except Exception as e:
            logger.warning("Failed to get on-chain signal for %s: %s", pair, e)
            return None

    def should_enter_by_onchain(self, pair: str) -> bool:
        """Check if on-chain signals support entry.

        Returns True if:
        - On-chain signals are disabled
        - Signal provider is unavailable
        - Combined score >= onchain_min_score
        """
        if not self.use_onchain_signals:
            return True  # Neutral when disabled

        signal = self.get_onchain_signal(pair)
        if signal is None:
            return True  # Neutral when unavailable

        confidence_levels = {"low": 0, "medium": 1, "high": 2}
        min_conf = confidence_levels.get(self.onchain_confidence, 1)
        signal_conf = confidence_levels.get(signal["confidence"], 0)

        if signal_conf < min_conf:
            return False

        return signal["combined_score"] >= self.onchain_min_score

    def should_avoid_by_onchain(self, pair: str) -> bool:
        """Check if on-chain signals suggest avoiding entry.

        Returns True if signals are strongly bearish.
        """
        if not self.use_onchain_signals:
            return False

        signal = self.get_onchain_signal(pair)
        if signal is None:
            return False

        return signal["combined_score"] <= self.onchain_block_score

    def get_onchain_position_modifier(self, pair: str) -> float:
        """Get position size modifier based on on-chain signals.

        Returns:
            Multiplier for position size (0.5 = half size, 2.0 = double)
        """
        if not self.use_onchain_signals:
            return 1.0

        signal = self.get_onchain_signal(pair)
        if signal is None:
            return 1.0

        score = signal["combined_score"]

        # Reduce size on bearish signals, increase on bullish
        if score > 0.7:
            return 1.5  # Very bullish
        elif score > 0.3:
            return 1.25  # Bullish
        elif score < -0.7:
            return 0.5  # Very bearish
        elif score < -0.3:
            return 0.75  # Bearish
        else:
            return 1.0  # Neutral

    def populate_onchain_indicators(self, dataframe, metadata) -> dict:
        """Add on-chain signal columns to dataframe.

        Returns dict with signal values for the current bar.
        """
        if not self.use_onchain_signals:
            return {
                "onchain_signal": 0,
                "onchain_confidence": 0,
                "onchain_whale": 0,
                "onchain_flow": 0,
            }

        signal = self.get_onchain_signal(metadata["pair"])
        if signal is None:
            return {
                "onchain_signal": 0,
                "onchain_confidence": 0,
                "onchain_whale": 0,
                "onchain_flow": 0,
            }

        # Map signals to numeric values
        whale_map = {"buy": 1, "neutral": 0, "sell": -1}
        flow_map = {"accumulation": 1, "neutral": 0, "distribution": -1}
        conf_map = {"low": 1, "medium": 2, "high": 3}

        return {
            "onchain_signal": signal["combined_score"],
            "onchain_confidence": conf_map.get(signal["confidence"], 0),
            "onchain_whale": whale_map.get(signal["whale_signal"], 0),
            "onchain_flow": flow_map.get(signal["flow_signal"], 0),
        }
