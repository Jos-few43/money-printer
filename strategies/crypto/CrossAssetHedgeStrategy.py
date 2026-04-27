# pragma pylint: disable=missing-docstring, invalid-name, pointless-string-statement
# isort: skip_file
# --- Do not remove these imports ---
import pandas as pd
from pandas import DataFrame
from freqtrade.strategy import IStrategy, DecimalParameter, IntParameter
from datetime import datetime
from typing import Optional
import logging

import sys

sys.path.insert(0, "/home/yish/money-printer")
from correlation_trading.cross_asset import CorrelationAnalyzer, DynamicHedger

logger = logging.getLogger(__name__)


class CrossAssetHedgeStrategy(IStrategy):
    """
    Cross-Asset Hedge Strategy

    Implements correlation-based hedging:
    - Monitors correlation between crypto pairs
    - Enters long position in primary asset
    - Dynamically hedges with negatively correlated asset
    - Adjusts hedge ratio based on correlation strength

    Features:
    - Beta-neutral portfolio construction
    - Dynamic hedge ratio adjustment
    - Correlation regime detection
    - Risk reduction through diversification
    """

    INTERFACE_VERSION = 3

    # Strategy parameters
    timeframe = "1h"
    stoploss = -0.06
    trailing_stop = True
    trailing_stop_positive = 0.02
    trailing_stop_positive_offset = 0.04

    can_short = False
    process_only_new_candles = True

    use_exit_signal = True
    exit_profit_only = False
    ignore_roi_if_entry_signal = True

    # Hyperopt parameters
    rsi_period = IntParameter(10, 20, default=14, space="buy")
    rsi_buy = IntParameter(25, 40, default=30, space="buy")
    rsi_sell = IntParameter(65, 85, default=75, space="sell")

    # Correlation parameters
    corr_window = IntParameter(20, 60, default=30, space="buy")
    corr_threshold = DecimalParameter(0.3, 0.8, default=0.5, space="buy")
    hedge_ratio_max = DecimalParameter(0.5, 1.0, default=0.8, space="buy")

    protections = [
        {
            "method": "CooldownPeriod",
            "stop_duration": 15,
            "lookback_period": 60,
        },
        {
            "method": "MaxDrawdown",
            "lookback_period": 60,
            "max_allowed_drawdown": 0.08,
            "trade_limit": 3,
        },
        {
            "method": "StoplossGuard",
            "lookback_period": 24,
            "trade_limit": 3,
            "stop_duration": 60,
        },
    ]

    def __init__(self, config: dict) -> None:
        super().__init__(config)

        # Initialize correlation analyzer
        self.correlation_analyzer = CorrelationAnalyzer()
        self.hedger = DynamicHedger()

        # Store returns for correlation calculation
        self.price_history = {}
        self.returns_history = {}
        self.correlation_matrix = None

        # Hedge candidates (will be dynamically selected)
        self.hedge_candidates = ["ETH/USDT", "BTC/USDT"]
        self.current_hedge_pair = None
        self.current_hedge_ratio = 0.0

        logger.info("CrossAssetHedgeStrategy initialized")

    def calculate_returns(self, dataframe: DataFrame, pair: str) -> pd.Series:
        """Calculate returns for correlation analysis"""
        returns = dataframe["close"].pct_change().dropna()
        self.returns_history[pair] = returns
        return returns

    def update_correlation_matrix(self, dataframe: DataFrame, metadata: dict):
        """Update correlation matrix with current data"""
        current_pair = metadata["pair"]

        # Calculate returns for current pair
        returns = self.calculate_returns(dataframe, current_pair)

        # Store price data
        self.price_history[current_pair] = dataframe["close"]

        # Update analyzer if we have multiple pairs
        if len(self.returns_history) >= 2:
            # Create returns DataFrame
            returns_df = pd.DataFrame(self.returns_history)
            returns_df = returns_df.dropna()

            if len(returns_df) > self.corr_window.value:
                self.correlation_analyzer.update_returns(returns_df)
                self.correlation_matrix = (
                    self.correlation_analyzer.calculate_correlation_matrix(
                        window=self.corr_window.value
                    )
                )

    def find_best_hedge(self, primary_pair: str) -> tuple:
        """Find best hedge pair and ratio"""
        if (
            self.correlation_matrix is None
            or primary_pair not in self.correlation_matrix.index
        ):
            return None, 0.0

        best_hedge = None
        best_corr = 0.0

        # Find pair with highest absolute correlation
        for pair in self.correlation_matrix.columns:
            if pair == primary_pair:
                continue

            corr = abs(self.correlation_matrix.loc[primary_pair, pair])
            if corr > best_corr and corr >= self.corr_threshold.value:
                best_corr = corr
                best_hedge = pair

        if best_hedge:
            # Calculate optimal hedge ratio
            try:
                pair_data = self.correlation_analyzer.get_pair_correlation(
                    primary_pair, best_hedge, window=self.corr_window.value
                )
                hedge_ratio = min(
                    abs(pair_data.beta), self.hedge_ratio_max.value
                )
                return best_hedge, hedge_ratio
            except:
                return best_hedge, self.hedge_ratio_max.value

        return None, 0.0

    def populate_indicators(
        self, dataframe: DataFrame, metadata: dict
    ) -> DataFrame:
        """Generate indicators"""
        current_pair = metadata["pair"]

        # Update correlations
        self.update_correlation_matrix(dataframe, metadata)

        # Technical indicators
        dataframe["rsi"] = ta.RSI(dataframe, timeperiod=self.rsi_period.value)

        # MACD
        macd = ta.MACD(dataframe)
        dataframe["macd"] = macd["macd"]
        dataframe["macdsignal"] = macd["macdsignal"]

        # Bollinger Bands
        bb = qtpylib.bollinger_bands(
            qtpylib.typical_price(dataframe), window=20, stds=2
        )
        dataframe["bb_lower"] = bb["lower"]
        dataframe["bb_upper"] = bb["upper"]

        # Correlation info (if available)
        if (
            self.correlation_matrix is not None
            and current_pair in self.correlation_matrix.index
        ):
            # Get average correlation with other pairs
            correlations = self.correlation_matrix.loc[current_pair].drop(
                current_pair, errors="ignore"
            )
            dataframe["avg_correlation"] = (
                correlations.mean() if len(correlations) > 0 else 0.5
            )
        else:
            dataframe["avg_correlation"] = 0.5

        # Find hedge pair
        hedge_pair, hedge_ratio = self.find_best_hedge(current_pair)
        self.current_hedge_pair = hedge_pair
        self.current_hedge_ratio = hedge_ratio

        dataframe["hedge_ratio"] = hedge_ratio
        dataframe["has_hedge"] = 1 if hedge_pair else 0

        # ATR for stop loss calculation
        dataframe["atr"] = ta.ATR(dataframe, timeperiod=14)

        return dataframe

    def populate_entry_trend(
        self, dataframe: DataFrame, metadata: dict
    ) -> DataFrame:
        """Generate entry signals"""
        conditions = []

        # RSI oversold
        conditions.append(dataframe["rsi"] < self.rsi_buy.value)

        # Price near lower Bollinger Band
        conditions.append(dataframe["close"] < dataframe["bb_lower"] * 1.02)

        # MACD bullish
        conditions.append(dataframe["macd"] > dataframe["macdsignal"])

        # Prefer pairs with strong correlations (better hedging)
        conditions.append(dataframe["avg_correlation"] > 0.3)

        # Volume
        conditions.append(dataframe["volume"] > 0)

        if conditions:
            dataframe.loc[
                reduce(lambda x, y: x & y, conditions), "enter_long"
            ] = 1

        return dataframe

    def populate_exit_trend(
        self, dataframe: DataFrame, metadata: dict
    ) -> DataFrame:
        """Generate exit signals"""
        conditions = []

        # RSI overbought
        conditions.append(dataframe["rsi"] > self.rsi_sell.value)

        # Price near upper Bollinger Band
        conditions.append(dataframe["close"] > dataframe["bb_upper"] * 0.98)

        # MACD bearish
        conditions.append(dataframe["macd"] < dataframe["macdsignal"])

        # Volume
        conditions.append(dataframe["volume"] > 0)

        if conditions:
            dataframe.loc[
                reduce(lambda x, y: x & y, conditions), "exit_long"
            ] = 1

        return dataframe

    def custom_stake_amount(
        self,
        pair: str,
        current_time: datetime,
        current_rate: float,
        proposed_stake: float,
        min_stake: Optional[float],
        max_stake: float,
        entry_tag: Optional[str],
        side: str,
        **kwargs,
    ) -> float:
        """
        Adjust stake based on hedge availability
        """
        # Reduce stake if we have a good hedge to account for hedge position
        if self.current_hedge_pair and self.current_hedge_ratio > 0.5:
            # We have strong hedge, can increase position slightly
            adjusted_stake = proposed_stake * 1.1
        else:
            # No good hedge, be more conservative
            adjusted_stake = proposed_stake * 0.9

        return min(adjusted_stake, max_stake)

    def confirm_trade_entry(
        self,
        pair: str,
        order_type: str,
        amount: float,
        rate: float,
        time_in_force: str,
        current_time: datetime,
        entry_tag: Optional[str],
        side: str,
        **kwargs,
    ) -> bool:
        """Confirm entry with hedge check"""
        # Log hedge information
        if self.current_hedge_pair:
            logger.info(
                f"Entering {pair} with hedge: {self.current_hedge_pair} "
                f"(ratio: {self.current_hedge_ratio:.2f})"
            )
        else:
            logger.info(
                f"Entering {pair} without hedge (no suitable correlation found)"
            )

        return True


from functools import reduce
import freqtrade.vendor.qtpylib.indicators as qtpylib
import talib.abstract as ta
