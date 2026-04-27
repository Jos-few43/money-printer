"""
Correlation Matrix Calculator

Calculates price correlations between trading pairs to prevent
taking multiple highly-correlated positions simultaneously.

Usage:
    from risk_management.correlation_matrix import CorrelationMatrix

    corr = CorrelationMatrix(lookback_days=30)
    corr.update(prices_df)  # DataFrame with pair columns

    # Check if pairs are correlated
    if corr.are_correlated('BTC/EUR', 'ETH/EUR', threshold=0.8):
        print("Skip - already have exposure to crypto major")

    # Get correlation matrix
    matrix = corr.get_matrix()
"""

import logging
from typing import Optional
from datetime import datetime, timedelta

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)


class CorrelationMatrix:
    """Calculate and track price correlations between pairs."""

    def __init__(
        self,
        lookback_days: int = 30,
        min_periods: int = 10,
        correlation_threshold: float = 0.8,
    ):
        """Initialize correlation calculator.

        Args:
            lookback_days: Number of days of price history to use
            min_periods: Minimum periods required for calculation
            correlation_threshold: Threshold for considering pairs correlated
        """
        self.lookback_days = lookback_days
        self.min_periods = min_periods
        self.correlation_threshold = correlation_threshold

        self.price_history: pd.DataFrame = pd.DataFrame()
        self.returns: pd.DataFrame = pd.DataFrame()
        self.correlation_matrix: pd.DataFrame = pd.DataFrame()
        self.last_updated: Optional[datetime] = None

    def update(self, prices: pd.DataFrame):
        """Update correlation matrix with new price data.

        Args:
            prices: DataFrame with datetime index and pair columns
        """
        if prices.empty:
            return

        # Merge with existing history
        if not self.price_history.empty:
            combined = pd.concat([self.price_history, prices])
            # Remove duplicates and keep latest
            self.price_history = combined[
                ~combined.index.duplicated(keep="last")
            ]
        else:
            self.price_history = prices.copy()

        # Trim to lookback period
        cutoff = datetime.utcnow() - timedelta(days=self.lookback_days)
        self.price_history = self.price_history[
            self.price_history.index > cutoff
        ]

        # Calculate returns
        self.returns = self.price_history.pct_change().dropna()

        # Calculate correlation matrix
        if len(self.returns) >= self.min_periods:
            self.correlation_matrix = self.returns.corr()
            self.last_updated = datetime.utcnow()

    def get_correlation(self, pair1: str, pair2: str) -> Optional[float]:
        """Get correlation between two pairs.

        Args:
            pair1: First trading pair
            pair2: Second trading pair

        Returns:
            Correlation coefficient or None if unavailable
        """
        if self.correlation_matrix.empty:
            return None

        if pair1 not in self.correlation_matrix.columns:
            return None
        if pair2 not in self.correlation_matrix.columns:
            return None

        return self.correlation_matrix.loc[pair1, pair2]

    def are_correlated(
        self,
        pair1: str,
        pair2: str,
        threshold: Optional[float] = None,
    ) -> bool:
        """Check if two pairs are correlated.

        Args:
            pair1: First trading pair
            pair2: Second trading pair
            threshold: Override correlation threshold

        Returns:
            True if correlation exceeds threshold
        """
        corr = self.get_correlation(pair1, pair2)
        if corr is None:
            return False

        threshold = threshold or self.correlation_threshold
        return abs(corr) >= threshold

    def get_correlated_pairs(
        self, pair: str, threshold: Optional[float] = None
    ) -> list[str]:
        """Get all pairs correlated with given pair.

        Args:
            pair: Trading pair to check
            threshold: Override correlation threshold

        Returns:
            List of correlated pair names
        """
        if self.correlation_matrix.empty:
            return []

        if pair not in self.correlation_matrix.columns:
            return []

        threshold = threshold or self.correlation_threshold
        correlations = self.correlation_matrix[pair].abs()
        correlated = list(correlations[correlations >= threshold].index)
        if pair in correlated:
            correlated.remove(pair)  # Remove self
        return correlated

    def get_matrix(self) -> pd.DataFrame:
        """Get the full correlation matrix."""
        return self.correlation_matrix.copy()

    def get_clustered_pairs(self) -> dict[str, list[str]]:
        """Group pairs into correlation clusters.

        Returns:
            Dict mapping representative pair to correlated group
        """
        if self.correlation_matrix.empty:
            return {}

        clusters = {}
        processed = set()

        for pair in self.correlation_matrix.columns:
            if pair in processed:
                continue

            correlated = self.get_correlated_pairs(pair)
            if correlated:
                cluster = [pair] + correlated
                clusters[pair] = cluster
                processed.update(cluster)
            else:
                clusters[pair] = [pair]
                processed.add(pair)

        return clusters

    def get_diversification_score(self, pairs: list[str]) -> float:
        """Calculate diversification score for a portfolio.

        Args:
            pairs: List of pairs in portfolio

        Returns:
            Diversification score (0 = no diversification, 1 = fully diversified)
        """
        if len(pairs) <= 1:
            return 1.0

        if self.correlation_matrix.empty:
            return 0.5  # Unknown

        # Calculate average correlation
        correlations = []
        for i, p1 in enumerate(pairs):
            for p2 in pairs[i + 1 :]:
                corr = self.get_correlation(p1, p2)
                if corr is not None:
                    correlations.append(abs(corr))

        if not correlations:
            return 0.5

        avg_correlation = np.mean(correlations)
        # Score: 1 - avg_correlation (lower correlation = higher score)
        return 1.0 - avg_correlation

    def recommend_pairs(
        self,
        available_pairs: list[str],
        current_pairs: list[str],
        max_pairs: int = 5,
    ) -> list[str]:
        """Recommend pairs to add for diversification.

        Args:
            available_pairs: List of available trading pairs
            current_pairs: Currently held pairs
            max_pairs: Maximum pairs to hold

        Returns:
            Recommended pairs to add
        """
        if len(current_pairs) >= max_pairs:
            return []

        if not current_pairs:
            # No current positions, can add anything
            return available_pairs[:max_pairs]

        recommendations = []
        for candidate in available_pairs:
            if candidate in current_pairs:
                continue

            # Check correlation with all current pairs
            is_diversified = True
            for held in current_pairs:
                if self.are_correlated(candidate, held):
                    is_diversified = False
                    break

            if is_diversified:
                recommendations.append(candidate)

            if len(current_pairs) + len(recommendations) >= max_pairs:
                break

        return recommendations

    def is_stale(self, max_age_hours: int = 24) -> bool:
        """Check if correlation data is stale.

        Args:
            max_age_hours: Maximum age before considered stale

        Returns:
            True if data needs refresh
        """
        if self.last_updated is None:
            return True

        age = datetime.utcnow() - self.last_updated
        return age > timedelta(hours=max_age_hours)

    def get_status(self) -> dict:
        """Get correlation matrix status."""
        return {
            "pairs_tracked": len(self.correlation_matrix.columns),
            "data_points": len(self.price_history),
            "last_updated": (
                self.last_updated.isoformat() if self.last_updated else None
            ),
            "is_stale": self.is_stale(),
            "correlation_threshold": self.correlation_threshold,
        }
