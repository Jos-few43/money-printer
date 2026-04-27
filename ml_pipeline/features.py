"""
ML Feature Engineering Pipeline

Generates features for machine learning models to predict trade outcomes.
Combines price action, volume, technical indicators, and on-chain data.

Usage:
    from ml_pipeline.features import FeatureEngineer

    engineer = FeatureEngineer()
    features = engineer.generate_features(ohlcv_df)

    # For training
    X, y = engineer.prepare_training_data(trades_df, features_df)
"""

import logging
from typing import Optional
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)


@dataclass
class FeatureConfig:
    """Configuration for feature engineering."""

    # Price features
    lookback_windows: list[int] = field(
        default_factory=lambda: [5, 10, 20, 50]
    )
    return_periods: list[int] = field(default_factory=lambda: [1, 5, 10, 20])

    # Volume features
    volume_ma_windows: list[int] = field(default_factory=lambda: [10, 20, 50])

    # Technical indicators
    rsi_period: int = 14
    macd_fast: int = 12
    macd_slow: int = 26
    macd_signal: int = 9
    bb_period: int = 20
    bb_std: float = 2.0
    atr_period: int = 14

    # On-chain
    include_onchain: bool = False


class FeatureEngineer:
    """Generate machine learning features from price and volume data."""

    def __init__(self, config: Optional[FeatureConfig] = None):
        """Initialize feature engineer.

        Args:
            config: Feature configuration
        """
        self.config = config or FeatureConfig()

    def generate_features(self, df: pd.DataFrame) -> pd.DataFrame:
        """Generate all features from OHLCV data.

        Args:
            df: DataFrame with columns [open, high, low, close, volume]

        Returns:
            DataFrame with original data + features
        """
        features = df.copy()

        # Price-based features
        features = self._add_price_features(features)

        # Volume features
        features = self._add_volume_features(features)

        # Technical indicators
        features = self._add_technical_indicators(features)

        # Candlestick patterns
        features = self._add_candlestick_patterns(features)

        # Time features
        features = self._add_time_features(features)

        return features

    def _add_price_features(self, df: pd.DataFrame) -> pd.DataFrame:
        """Add price-based features."""
        # Returns over different periods
        for period in self.config.return_periods:
            df[f"return_{period}d"] = df["close"].pct_change(period)

        # Log returns
        df["log_return"] = np.log(df["close"] / df["close"].shift(1))

        # Volatility (rolling std of returns)
        for window in self.config.lookback_windows:
            df[f"volatility_{window}d"] = (
                df["close"].pct_change().rolling(window).std()
            )

        # Price relative to moving averages
        for window in self.config.lookback_windows:
            ma = df["close"].rolling(window).mean()
            df[f"price_to_ma_{window}"] = df["close"] / ma - 1

        # High-Low range
        df["hl_range"] = (df["high"] - df["low"]) / df["close"]
        df["body_size"] = abs(df["close"] - df["open"]) / df["close"]

        return df

    def _add_volume_features(self, df: pd.DataFrame) -> pd.DataFrame:
        """Add volume-based features."""
        # Volume moving averages
        for window in self.config.volume_ma_windows:
            df[f"volume_ma_{window}"] = df["volume"].rolling(window).mean()
            df[f"volume_ratio_{window}"] = (
                df["volume"] / df[f"volume_ma_{window}"]
            )

        # On-balance volume
        df["obv"] = (np.sign(df["close"].diff()) * df["volume"]).cumsum()

        # Volume trend
        df["volume_trend"] = df["volume"].diff()

        # Price-volume correlation
        df["price_volume_corr_20d"] = (
            df["close"].rolling(20).corr(df["volume"])
        )

        return df

    def _add_technical_indicators(self, df: pd.DataFrame) -> pd.DataFrame:
        """Add technical indicator features."""
        # RSI
        delta = df["close"].diff()
        gain = (
            (delta.where(delta > 0, 0))
            .rolling(window=self.config.rsi_period)
            .mean()
        )
        loss = (
            (-delta.where(delta < 0, 0))
            .rolling(window=self.config.rsi_period)
            .mean()
        )
        rs = gain / loss
        df["rsi"] = 100 - (100 / (1 + rs))

        # MACD
        ema_fast = df["close"].ewm(span=self.config.macd_fast).mean()
        ema_slow = df["close"].ewm(span=self.config.macd_slow).mean()
        df["macd"] = ema_fast - ema_slow
        df["macd_signal"] = df["macd"].ewm(span=self.config.macd_signal).mean()
        df["macd_hist"] = df["macd"] - df["macd_signal"]

        # Bollinger Bands
        ma = df["close"].rolling(window=self.config.bb_period).mean()
        std = df["close"].rolling(window=self.config.bb_period).std()
        df["bb_upper"] = ma + (std * self.config.bb_std)
        df["bb_lower"] = ma - (std * self.config.bb_std)
        df["bb_position"] = (df["close"] - df["bb_lower"]) / (
            df["bb_upper"] - df["bb_lower"]
        )
        df["bb_width"] = (df["bb_upper"] - df["bb_lower"]) / ma

        # ATR (Average True Range)
        high_low = df["high"] - df["low"]
        high_close = np.abs(df["high"] - df["close"].shift())
        low_close = np.abs(df["low"] - df["close"].shift())
        tr = np.maximum(high_low, np.maximum(high_close, low_close))
        df["atr"] = tr.rolling(window=self.config.atr_period).mean()
        df["atr_pct"] = df["atr"] / df["close"]

        return df

    def _add_candlestick_patterns(self, df: pd.DataFrame) -> pd.DataFrame:
        """Add candlestick pattern features."""
        # Doji (small body)
        body = abs(df["close"] - df["open"])
        range_ = df["high"] - df["low"]
        df["is_doji"] = (body / range_ < 0.1).astype(int)

        # Hammer/Hanging man (small body at top/bottom)
        upper_shadow = df["high"] - df[["close", "open"]].max(axis=1)
        lower_shadow = df[["close", "open"]].min(axis=1) - df["low"]
        df["lower_shadow_ratio"] = lower_shadow / range_
        df["upper_shadow_ratio"] = upper_shadow / range_

        # Engulfing patterns
        prev_body = abs(df["close"].shift(1) - df["open"].shift(1))
        df["is_engulfing_bullish"] = (
            (df["close"] > df["open"])  # Current green
            & (df["close"].shift(1) < df["open"].shift(1))  # Previous red
            & (df["open"] < df["close"].shift(1))
            & (df["close"] > df["open"].shift(1))
        ).astype(int)

        df["is_engulfing_bearish"] = (
            (df["close"] < df["open"])  # Current red
            & (df["close"].shift(1) > df["open"].shift(1))  # Previous green
            & (df["open"] > df["close"].shift(1))
            & (df["close"] < df["open"].shift(1))
        ).astype(int)

        return df

    def _add_time_features(self, df: pd.DataFrame) -> pd.DataFrame:
        """Add time-based features."""
        df["hour"] = df.index.hour
        df["day_of_week"] = df.index.dayofweek
        df["month"] = df.index.month

        # Is weekend
        df["is_weekend"] = (df["day_of_week"] >= 5).astype(int)

        return df

    def prepare_training_data(
        self,
        trades_df: pd.DataFrame,
        features_df: pd.DataFrame,
        forward_periods: int = 5,
    ) -> tuple[pd.DataFrame, pd.Series]:
        """Prepare training data from historical trades.

        Args:
            trades_df: DataFrame with trade data (entry_time, exit_time, pnl, etc.)
            features_df: DataFrame with features aligned by time
            forward_periods: Number of periods to look forward for target

        Returns:
            (X, y) tuple where X is features and y is target
        """
        # Merge features with trade outcomes
        # For each trade entry, get features at entry time
        X_list = []
        y_list = []

        for _, trade in trades_df.iterrows():
            entry_time = trade["entry_time"]

            # Find features at entry time
            if entry_time in features_df.index:
                features = features_df.loc[entry_time]

                # Target: 1 if profitable, 0 if not
                target = 1 if trade.get("pnl", 0) > 0 else 0

                X_list.append(features)
                y_list.append(target)

        X = pd.DataFrame(X_list)
        y = pd.Series(y_list, name="profitable")

        return X, y

    def select_features(
        self,
        df: pd.DataFrame,
        target: pd.Series,
        method: str = "correlation",
        top_n: int = 20,
    ) -> list[str]:
        """Select most important features.

        Args:
            df: Feature DataFrame
            target: Target variable
            method: Selection method ('correlation', 'mutual_info', etc.)
            top_n: Number of features to select

        Returns:
            List of selected feature names
        """
        if method == "correlation":
            # Calculate correlation with target
            correlations = (
                df.corrwith(target).abs().sort_values(ascending=False)
            )
            selected = correlations.head(top_n).index.tolist()
        else:
            # Default: select all numeric columns
            selected = df.select_dtypes(include=[np.number]).columns.tolist()

        return selected

    def normalize_features(
        self,
        df: pd.DataFrame,
        method: str = "zscore",
    ) -> pd.DataFrame:
        """Normalize features.

        Args:
            df: Feature DataFrame
            method: 'zscore', 'minmax', or 'robust'

        Returns:
            Normalized DataFrame
        """
        numeric_cols = df.select_dtypes(include=[np.number]).columns

        if method == "zscore":
            df[numeric_cols] = (
                df[numeric_cols] - df[numeric_cols].mean()
            ) / df[numeric_cols].std()
        elif method == "minmax":
            df[numeric_cols] = (df[numeric_cols] - df[numeric_cols].min()) / (
                df[numeric_cols].max() - df[numeric_cols].min()
            )
        elif method == "robust":
            median = df[numeric_cols].median()
            iqr = df[numeric_cols].quantile(0.75) - df[numeric_cols].quantile(
                0.25
            )
            df[numeric_cols] = (df[numeric_cols] - median) / iqr

        return df
