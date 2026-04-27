# pragma pylint: disable=missing-docstring, invalid-name, pointless-string-statement
# isort: skip_file
# --- Do not remove these imports ---
from pandas import DataFrame
from freqtrade.strategy import IStrategy, DecimalParameter, IntParameter
from freqtrade.persistence import Trade
from datetime import datetime, timedelta
from typing import Optional
import logging

# Import our macro indicators
import sys

sys.path.insert(0, "/home/yish/money-printer")
from macro_indicators.regime import (
    EconomicRegimeClassifier,
)

logger = logging.getLogger(__name__)


class RegimeAdaptiveStrategy(IStrategy):
    """
    Regime-Adaptive Strategy

    Dynamically adjusts trading parameters based on macroeconomic regime:
    - Fed policy stance (hawkish/dovish/neutral)
    - Yield curve shape (normal/flat/inverted)
    - Economic regime (expansion/slowdown/recession risk)

    Features:
    - Adapts position sizing based on macro risk
    - Adjusts entry thresholds based on regime
    - Reduces exposure during recession risk
    - Increases exposure during expansion
    """

    INTERFACE_VERSION = 3

    # Strategy parameters
    timeframe = "1h"
    stoploss = -0.08
    trailing_stop = True
    trailing_stop_positive = 0.03
    trailing_stop_positive_offset = 0.05
    trailing_only_offset_is_reached = True

    # Can go long only (set to True for long/short)
    can_short = False

    # Run "populate_indicators" only for new candle
    process_only_new_candles = True

    # These values can be overridden in the config
    use_exit_signal = True
    exit_profit_only = False
    ignore_roi_if_entry_signal = True

    # Position sizing
    max_entry_position_adjustment = 3

    # Hyperopt parameters
    # MACD
    macd_fast = IntParameter(8, 16, default=12, space="buy")
    macd_slow = IntParameter(18, 30, default=26, space="buy")
    macd_signal = IntParameter(7, 11, default=9, space="buy")

    # RSI
    rsi_period = IntParameter(10, 20, default=14, space="buy")
    rsi_buy_threshold = IntParameter(25, 40, default=35, space="buy")
    rsi_sell_threshold = IntParameter(60, 80, default=70, space="sell")

    # Bollinger Bands
    bb_period = IntParameter(15, 25, default=20, space="buy")
    bb_std = DecimalParameter(1.5, 3.0, default=2.0, space="buy")

    # ATR for position sizing
    atr_period = IntParameter(10, 20, default=14, space="buy")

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

        # Initialize macro indicator classifier
        self.regime_classifier = EconomicRegimeClassifier()
        self.fed_tracker = self.regime_classifier.fed_tracker
        self.yield_analyzer = self.regime_classifier.yield_analyzer

        # Regime state
        self.current_regime = None
        self.last_regime_update = None
        self.regime_adjustment_factor = 1.0

        logger.info("RegimeAdaptiveStrategy initialized with macro indicators")

    def update_regime(self, current_time: datetime):
        """Update economic regime classification"""
        # Update only every hour
        if (
            self.last_regime_update
            and current_time - self.last_regime_update < timedelta(hours=1)
        ):
            return

        try:
            # Simulate regime data (in production, fetch from API)
            # Fed rate (example: 5.25-5.50% range)
            fed_rate = 5.5

            # Yield curve (example: slightly inverted)
            yields = {"2Y": 4.8, "10Y": 4.5, "3M": 5.4}

            # Leading indicators
            indicators = {
                "pmi": 48.5,  # Slightly contractionary
                "unemployment": 3.8,
            }

            # Update classifier
            self.current_regime = self.regime_classifier.update_indicators(
                date=current_time,
                fed_rate=fed_rate,
                yields=yields,
                leading_indicators=indicators,
            )

            self.last_regime_update = current_time

            # Calculate adjustment factor
            self._calculate_regime_adjustment()

            logger.info(
                f"Regime updated: {self.current_regime.regime}, "
                f"adjustment: {self.regime_adjustment_factor:.2f}"
            )

        except Exception as e:
            logger.error(f"Error updating regime: {e}")
            # Default to neutral
            self.regime_adjustment_factor = 1.0

    def _calculate_regime_adjustment(self):
        """Calculate position sizing adjustment based on regime"""
        if not self.current_regime:
            self.regime_adjustment_factor = 1.0
            return

        regime = self.current_regime.regime

        adjustments = {
            "expansion": 1.2,  # Increase exposure
            "recovery": 1.1,  # Slight increase
            "slowdown": 0.7,  # Reduce exposure
            "recession_risk": 0.4,  # Significantly reduce
            "uncertain": 0.8,  # Cautious
        }

        self.regime_adjustment_factor = adjustments.get(regime, 1.0)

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
        Customize stake amount based on macro regime
        """
        # Update regime
        self.update_regime(current_time)

        # Apply regime adjustment
        adjusted_stake = proposed_stake * self.regime_adjustment_factor

        # Additional adjustment for volatility regime
        if (
            self.current_regime
            and self.current_regime.crypto_impact_score < -0.3
        ):
            # High risk regime, further reduce
            adjusted_stake *= 0.8

        # Ensure within bounds
        adjusted_stake = max(min_stake or 0, min(max_stake, adjusted_stake))

        logger.info(
            f"Stake adjusted: {proposed_stake:.2f} -> {adjusted_stake:.2f} "
            f"(factor: {self.regime_adjustment_factor:.2f})"
        )

        return adjusted_stake

    def populate_indicators(
        self, dataframe: DataFrame, metadata: dict
    ) -> DataFrame:
        """
        Generate indicators based on current regime
        """
        # MACD
        macd = ta.MACD(
            dataframe,
            fast=self.macd_fast.value,
            slow=self.macd_slow.value,
            signal=self.macd_signal.value,
        )
        dataframe["macd"] = macd["macd"]
        dataframe["macdsignal"] = macd["macdsignal"]
        dataframe["macdhist"] = macd["macdhist"]

        # RSI
        dataframe["rsi"] = ta.RSI(dataframe, timeperiod=self.rsi_period.value)

        # Bollinger Bands
        bollinger = qtpylib.bollinger_bands(
            qtpylib.typical_price(dataframe),
            window=self.bb_period.value,
            stds=self.bb_std.value,
        )
        dataframe["bb_lower"] = bollinger["lower"]
        dataframe["bb_middle"] = bollinger["mid"]
        dataframe["bb_upper"] = bollinger["upper"]
        dataframe["bb_width"] = (
            dataframe["bb_upper"] - dataframe["bb_lower"]
        ) / dataframe["bb_middle"]

        # ATR
        dataframe["atr"] = ta.ATR(dataframe, timeperiod=self.atr_period.value)

        # Regime-adjusted thresholds
        # Adjust buy/sell thresholds based on regime
        regime_mult = self.regime_adjustment_factor

        dataframe["rsi_buy_threshold"] = (
            self.rsi_buy_threshold.value * regime_mult
        )
        dataframe["rsi_sell_threshold"] = (
            self.rsi_sell_threshold.value / regime_mult
        )

        return dataframe

    def populate_entry_trend(
        self, dataframe: DataFrame, metadata: dict
    ) -> DataFrame:
        """
        Generate entry signals with regime awareness
        """
        conditions = []

        # Dynamic entry based on regime
        if (
            self.current_regime
            and self.current_regime.regime == "recession_risk"
        ):
            # Very conservative - only strongest signals
            conditions.append(dataframe["rsi"] < 25)
            conditions.append(
                dataframe["close"] < dataframe["bb_lower"] * 0.99
            )
            conditions.append(dataframe["macdhist"] > 0)
        elif self.current_regime and self.current_regime.regime == "slowdown":
            # Conservative
            conditions.append(dataframe["rsi"] < self.rsi_buy_threshold.value)
            conditions.append(dataframe["close"] < dataframe["bb_lower"])
            conditions.append(dataframe["macd"] > dataframe["macdsignal"])
        else:
            # Normal/Expansion - standard signals
            conditions.append(dataframe["rsi"] < self.rsi_buy_threshold.value)
            conditions.append(dataframe["close"] < dataframe["bb_lower"])
            conditions.append(dataframe["macd"] > dataframe["macdsignal"])
            conditions.append(
                dataframe["macdhist"] > -0.5
            )  # MACD not too negative

        # Volume filter
        conditions.append(dataframe["volume"] > 0)

        if conditions:
            dataframe.loc[
                reduce(lambda x, y: x & y, conditions), "enter_long"
            ] = 1

        return dataframe

    def populate_exit_trend(
        self, dataframe: DataFrame, metadata: dict
    ) -> DataFrame:
        """
        Generate exit signals
        """
        conditions = []

        # RSI overbought
        conditions.append(dataframe["rsi"] > self.rsi_sell_threshold.value)

        # Price above upper BB
        conditions.append(dataframe["close"] > dataframe["bb_upper"])

        # MACD bearish
        conditions.append(dataframe["macd"] < dataframe["macdsignal"])

        # Volume filter
        conditions.append(dataframe["volume"] > 0)

        if conditions:
            dataframe.loc[
                reduce(lambda x, y: x & y, conditions), "exit_long"
            ] = 1

        return dataframe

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
        """
        Confirm trade entry with regime check
        """
        # Update regime
        self.update_regime(current_time)

        # Block new entries in high-risk regimes if exposure is already high
        if (
            self.current_regime
            and self.current_regime.regime == "recession_risk"
            and len(Trade.get_open_trades()) >= 2
        ):
            logger.info(
                f"Blocking entry for {pair}: recession risk and max exposure reached"
            )
            return False

        return True


# Required for pandas operations
from functools import reduce
import freqtrade.vendor.qtpylib.indicators as qtpylib
import talib.abstract as ta
