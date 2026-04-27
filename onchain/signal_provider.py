"""
On-Chain Signal Provider for Trading Strategies

Integrates whale tracking, exchange flows, and funding rates into
 trading signals that strategies can consume.

Usage in strategy:
    from onchain.signal_provider import OnChainSignalProvider

    def __init__(self):
        self.signal_provider = OnChainSignalProvider()

    def populate_entry_trend(self, dataframe, metadata):
        signal = self.signal_provider.get_signal(metadata['pair'])
        if signal == 'strong_buy':
            # More aggressive entry
            ...
"""

import logging
from dataclasses import dataclass

from onchain import WhaleTracker
from onchain import ExchangeFlowTracker
from onchain import FundingRateFetcher

logger = logging.getLogger(__name__)


@dataclass
class OnChainSignal:
    """Combined on-chain signal for a trading pair."""

    symbol: str
    whale_signal: str  # buy, sell, neutral
    flow_signal: str  # accumulation, distribution, neutral
    funding_signal: str  # positive, negative, neutral
    combined_score: float  # -1.0 to 1.0
    confidence: str  # high, medium, low
    timestamp: int


class OnChainSignalProvider:
    """Provides on-chain signals for trading strategies."""

    def __init__(
        self,
        whale_api_key: str = "",
        glassnode_api_key: str = "",
        min_whale_usd: float = 1000000,
    ):
        self.whale_tracker = WhaleTracker(
            api_key=whale_api_key, min_usd_value=min_whale_usd
        )
        self.flow_tracker = ExchangeFlowTracker(
            glassnode_api_key=glassnode_api_key
        )
        self.funding_fetcher = FundingRateFetcher()
        self._cache: dict[str, OnChainSignal] = {}
        self._cache_ttl = 300  # 5 minutes

    def _get_symbol_from_pair(self, pair: str) -> str:
        """Extract base symbol from trading pair."""
        # BTC/EUR -> BTC
        return pair.split("/")[0]

    def _calculate_combined_score(
        self,
        whale: str,
        flow: str,
        funding: str,
    ) -> float:
        """Calculate combined signal score (-1.0 to 1.0)."""
        score = 0.0

        # Whale signal weight: 0.4
        if whale == "buy":
            score += 0.4
        elif whale == "sell":
            score -= 0.4

        # Flow signal weight: 0.4
        if flow == "accumulation":
            score += 0.4
        elif flow == "distribution":
            score -= 0.4

        # Funding signal weight: 0.2
        if funding == "positive":
            score -= 0.2  # Negative funding = bullish
        elif funding == "negative":
            score += 0.2

        return max(-1.0, min(1.0, score))

    def _determine_confidence(self, score: float) -> str:
        """Determine confidence level based on score magnitude."""
        abs_score = abs(score)
        if abs_score >= 0.7:
            return "high"
        elif abs_score >= 0.4:
            return "medium"
        else:
            return "low"

    def get_signal(
        self, pair: str, force_refresh: bool = False
    ) -> OnChainSignal:
        """Get on-chain signal for a trading pair.

        Args:
            pair: Trading pair (e.g., "BTC/EUR")
            force_refresh: Ignore cache and fetch fresh data

        Returns:
            OnChainSignal with combined score
        """
        import time

        # Check cache
        if not force_refresh and pair in self._cache:
            cached = self._cache[pair]
            if time.time() - cached.timestamp < self._cache_ttl:
                return cached

        symbol = self._get_symbol_from_pair(pair)

        try:
            # Fetch whale transactions (last hour)
            whale_txs = self.whale_tracker.fetch_recent_transactions(
                symbols=[symbol], hours=1.0, limit=50
            )
            # Simple heuristic: more outflows than inflows = buy signal
            outflows = sum(1 for tx in whale_txs if tx.amount > 0)
            inflows = len(whale_txs) - outflows
            if outflows > inflows * 1.5:
                whale_signal = "buy"
            elif inflows > outflows * 1.5:
                whale_signal = "sell"
            else:
                whale_signal = "neutral"
        except Exception as e:
            logger.warning("Whale signal failed for %s: %s", pair, e)
            whale_signal = "neutral"

        try:
            # Fetch exchange flows
            flow = self.flow_tracker.fetch_glassnode_flows(symbol.lower())
            if flow:
                flow_signal = self.flow_tracker.get_trading_signal(flow)
            else:
                flow_signal = "neutral"
        except Exception as e:
            logger.warning("Flow signal failed for %s: %s", pair, e)
            flow_signal = "neutral"

        try:
            # Fetch funding rates
            funding_rates = self.funding_fetcher.fetch_all_funding([pair])
            if funding_rates:
                avg_rate = sum(r.rate_8h for r in funding_rates) / len(
                    funding_rates
                )
                if avg_rate > 0.001:  # > 0.1% per 8h
                    funding_signal = "positive"
                elif avg_rate < -0.001:
                    funding_signal = "negative"
                else:
                    funding_signal = "neutral"
            else:
                funding_signal = "neutral"
        except Exception as e:
            logger.warning("Funding signal failed for %s: %s", pair, e)
            funding_signal = "neutral"

        # Calculate combined score
        score = self._calculate_combined_score(
            whale_signal, flow_signal, funding_signal
        )
        confidence = self._determine_confidence(score)

        signal = OnChainSignal(
            symbol=symbol,
            whale_signal=whale_signal,
            flow_signal=flow_signal,
            funding_signal=funding_signal,
            combined_score=score,
            confidence=confidence,
            timestamp=int(time.time()),
        )

        # Cache result
        self._cache[pair] = signal
        return signal

    def should_enter(self, pair: str, min_confidence: str = "medium") -> bool:
        """Check if on-chain signals suggest entry.

        Args:
            pair: Trading pair
            min_confidence: Minimum confidence level required

        Returns:
            True if entry recommended
        """
        signal = self.get_signal(pair)

        confidence_levels = {"low": 0, "medium": 1, "high": 2}
        if confidence_levels.get(signal.confidence, 0) < confidence_levels.get(
            min_confidence, 1
        ):
            return False

        return signal.combined_score > 0.3  # Bullish threshold

    def should_exit(self, pair: str) -> bool:
        """Check if on-chain signals suggest exit.

        Args:
            pair: Trading pair

        Returns:
            True if exit recommended
        """
        signal = self.get_signal(pair)
        return signal.combined_score < -0.3  # Bearish threshold
