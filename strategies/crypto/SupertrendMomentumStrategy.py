# pragma pylint: disable=missing-docstring, invalid-name, pointless-string-statement
# flake8: noqa: F401
# isort: skip_file
# --- Do not remove these imports ---
from functools import reduce
import numpy as np
import pandas as pd
from datetime import datetime, timedelta, timezone
from pandas import DataFrame
from typing import Dict, Optional, Union, Tuple

from freqtrade.strategy import (
    IStrategy,
    Trade,
    Order,
    PairLocks,
    informative,  # @informative decorator
    # Hyperopt Parameters
    BooleanParameter,
    CategoricalParameter,
    DecimalParameter,
    IntParameter,
    RealParameter,
    # timeframe helpers
    timeframe_to_minutes,
    timeframe_to_next_date,
    timeframe_to_prev_date,
    # Strategy helper functions
    merge_informative_pair,
    stoploss_from_absolute,
    stoploss_from_open,
    AnnotationType,
)

# --------------------------------
# Add your lib to import here
import talib.abstract as ta
from technical import qtpylib

try:
    from strategies.mixins.telegram_alerts import TelegramAlertsMixin
except ImportError:
    TelegramAlertsMixin = object


def supertrend(
    dataframe: DataFrame, period: int, multiplier: float
) -> DataFrame:
    """Calculate Supertrend indicator."""
    atr = ta.ATR(dataframe, timeperiod=period)
    hl2 = (dataframe["high"] + dataframe["low"]) / 2
    upper_band = hl2 + (multiplier * atr)
    lower_band = hl2 - (multiplier * atr)

    st = pd.Series(index=dataframe.index, dtype=float)
    direction = pd.Series(index=dataframe.index, dtype=int)
    st.iloc[0] = upper_band.iloc[0]
    direction.iloc[0] = 1

    for i in range(1, len(dataframe)):
        if dataframe["close"].iloc[i] > st.iloc[i - 1]:
            st.iloc[i] = (
                max(lower_band.iloc[i], st.iloc[i - 1])
                if direction.iloc[i - 1] == -1
                else lower_band.iloc[i]
            )
            direction.iloc[i] = -1
        else:
            st.iloc[i] = (
                min(upper_band.iloc[i], st.iloc[i - 1])
                if direction.iloc[i - 1] == 1
                else upper_band.iloc[i]
            )
            direction.iloc[i] = 1

    return pd.DataFrame(
        {"supertrend": st, "direction": direction}, index=dataframe.index
    )


class SupertrendMomentumStrategy(IStrategy):
    """
    Supertrend Momentum Strategy.

    Entry: Supertrend flips bullish (direction crosses from 1 to -1) AND RSI > buy_rsi_threshold.
    Exit: Supertrend flips bearish (direction crosses from -1 to 1) OR RSI < sell_rsi_threshold.

    Timeframe: 1h
    """

    INTERFACE_VERSION = 3

    # Optimal timeframe for the strategy.
    timeframe = "1h"

    # Can this strategy go short?
    can_short: bool = False

    # Minimal ROI designed for the strategy.
    # This attribute will be overridden if the config file contains "minimal_roi".
    minimal_roi = {
        "360": 0.005,
        "120": 0.02,
        "60": 0.03,
        "0": 0.05,
    }

    # Optimal stoploss designed for the strategy.
    # This attribute will be overridden if the config file contains "stoploss".
    stoploss = -0.08

    # Trailing stoploss — lock in profits once positive offset is reached.
    trailing_stop = True
    trailing_stop_positive = 0.02
    trailing_stop_positive_offset = 0.04
    trailing_only_offset_is_reached = True

    # Run "populate_indicators()" only for new candle.
    process_only_new_candles = True

    # These values can be overridden in the config.
    use_exit_signal = True
    exit_profit_only = False
    ignore_roi_if_entry_signal = False

    # Number of candles the strategy requires before producing valid signals.
    # ATR period up to 20; add buffer for Supertrend direction stability.
    startup_candle_count: int = 40

    # Strategy parameters - hyperopt optimized
    buy_supertrend_period = IntParameter(7, 20, default=10, space="buy")
    buy_supertrend_multiplier = DecimalParameter(
        1.5, 4.0, default=3.0, decimals=1, space="buy"
    )
    buy_rsi_period = IntParameter(7, 21, default=14, space="buy")
    buy_rsi_threshold = IntParameter(45, 60, default=50, space="buy")
    buy_use_adx = BooleanParameter(default=False, space="buy")
    buy_adx_threshold = IntParameter(20, 40, default=25, space="buy")

    sell_rsi_threshold = IntParameter(30, 45, default=40, space="sell")
    sell_use_supertrend_exit = BooleanParameter(default=True, space="sell")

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
    ]

    def notify(
        self,
        pair: str,
        current_price: float,
        supertrend_value: float,
        st_direction: int,
        rsi_value: float,
        direction: str,
    ) -> None:
        strategy_msg_enabled = (
            self.config.get("notification_settings", {})
            .get("notification_config", {})
            .get("strategy_msg", {})
            .get("alert:strategy_msg")
        )

        if not strategy_msg_enabled or not getattr(self, "dp", None):
            return

        message = (
            f"📊 Supertrend Entry Signal | {pair}\n"
            f"Direction: {direction}\n"
            f"Price: {current_price:.8f}\n"
            f"Supertrend: {supertrend_value:.8f} | ST Dir: {st_direction} | RSI: {rsi_value:.2f}"
        )
        self.dp.send_msg(message)
        self.on_telegram_alert(
            message, context={"pair": pair, "direction": direction}
        )

    def informative_pairs(self):
        """
        Define additional, informative pair/interval combinations to be cached from the exchange.
        These pair/interval combinations are non-tradeable, unless they are part
        of the whitelist as well.
        For more information, please consult the documentation
        :return: List of tuples in the format (pair, interval)
            Sample: return [("ETH/USDT", "5m"),
                            ("BTC/USDT", "15m"),
                            ]
        """
        return []

    def populate_indicators(
        self, dataframe: DataFrame, metadata: dict
    ) -> DataFrame:
        """
        Adds several different TA indicators to the given DataFrame

        Performance Note: For the best performance be frugal on the number of indicators
        you are using. Let uncomment only the indicator you are using in your strategies
        or your hyperopt configuration, otherwise you will waste your memory and CPU usage.
        :param dataframe: Dataframe with data from the exchange
        :param metadata: Additional information, like the currently traded pair
        :return: a Dataframe with all mandatory indicators for the strategies
        """
        # Supertrend — ATR-based trend filter with direction signal
        st_result = supertrend(
            dataframe,
            self.buy_supertrend_period.value,
            self.buy_supertrend_multiplier.value,
        )
        dataframe["supertrend"] = st_result["supertrend"]
        dataframe["st_direction"] = st_result["direction"]

        # RSI — momentum confirmation with configurable period
        dataframe["rsi"] = ta.RSI(
            dataframe, timeperiod=self.buy_rsi_period.value
        )

        # ADX — trend strength filter (optional)
        if self.buy_use_adx.value:
            dataframe["adx"] = ta.ADX(dataframe, timeperiod=14)

        return dataframe

    def populate_entry_trend(
        self, dataframe: DataFrame, metadata: dict
    ) -> DataFrame:
        """
        Based on TA indicators, populates the entry signal for the given dataframe
        :param dataframe: DataFrame
        :param metadata: Additional information, like the currently traded pair
        :return: DataFrame with entry columns populated
        """
        # Build entry conditions
        conditions = [
            # Supertrend flips bullish: direction changes from 1 (bearish) to -1 (bullish)
            (dataframe["st_direction"] == -1)
            & (dataframe["st_direction"].shift(1) == 1),
            # RSI momentum confirmation — avoid entering weak moves
            (dataframe["rsi"] > self.buy_rsi_threshold.value),
            # Volume check
            (dataframe["volume"] > 0),
        ]

        # Optional ADX trend strength filter
        if self.buy_use_adx.value:
            conditions.append(dataframe["adx"] > self.buy_adx_threshold.value)

        dataframe.loc[reduce(lambda x, y: x & y, conditions), "enter_long"] = 1

        if not dataframe.empty and dataframe["enter_long"].iloc[-1] == 1:
            latest = dataframe.iloc[-1]
            self.notify(
                pair=metadata.get("pair", "UNKNOWN"),
                current_price=float(latest["close"]),
                supertrend_value=float(latest["supertrend"]),
                st_direction=int(latest["st_direction"]),
                rsi_value=float(latest["rsi"]),
                direction="long",
            )

        return dataframe

    def populate_exit_trend(
        self, dataframe: DataFrame, metadata: dict
    ) -> DataFrame:
        """
        Based on TA indicators, populates the exit signal for the given dataframe
        :param dataframe: DataFrame
        :param metadata: Additional information, like the currently traded pair
        :return: DataFrame with exit columns populated
        """
        # Build exit conditions
        exit_conditions = [
            # RSI drops below sell threshold — momentum exhausted
            dataframe["rsi"]
            < self.sell_rsi_threshold.value
        ]

        # Optional Supertrend flip exit
        if self.sell_use_supertrend_exit.value:
            exit_conditions.append(
                (dataframe["st_direction"] == 1)
                & (dataframe["st_direction"].shift(1) == -1)
            )

        dataframe.loc[
            reduce(lambda x, y: x | y, exit_conditions)
            & (dataframe["volume"] > 0),
            "exit_long",
        ] = 1

        return dataframe
