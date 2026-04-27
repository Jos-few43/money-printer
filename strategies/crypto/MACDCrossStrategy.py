# pragma pylint: disable=missing-docstring, invalid-name, pointless-string-statement
# flake8: noqa: F401
# isort: skip_file
# --- Do not remove these imports ---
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

# GPU module imported but disabled for reliability
try:
    from automation.gpu_data_loader import GPUIndicatorEngine, CUPY_AVAILABLE

    GPU_ENGINE = GPUIndicatorEngine() if CUPY_AVAILABLE else None
except ImportError:
    GPU_ENGINE = None

USE_GPU = True  # Enabled - GPU acceleration


class MACDCrossStrategy(IStrategy):
    """
    MACD Crossover Momentum Strategy.

    Entry: MACD line crosses above signal line and histogram > 0.
    Exit: MACD line crosses below signal line.
    Optional EMA-200 trend filter controlled via hyperopt bool parameter.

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
        "180": 0.01,
        "60": 0.03,
        "0": 0.05,
    }

    # Optimal stoploss designed for the strategy.
    # This attribute will be overridden if the config file contains "stoploss".
    stoploss = -0.08

    # Trailing stoploss
    trailing_stop = True
    trailing_stop_positive = 0.01
    trailing_stop_positive_offset = 0.03
    trailing_only_offset_is_reached = True

    # Run "populate_indicators()" only for new candle.
    process_only_new_candles = True

    # These values can be overridden in the config.
    use_exit_signal = True
    exit_profit_only = False
    ignore_roi_if_entry_signal = False

    # Number of candles the strategy requires before producing valid signals.
    # EMA-200 needs at least 200 candles; add a small buffer.
    startup_candle_count: int = 210

    # Strategy parameters
    buy_macd_enabled = BooleanParameter(default=True, space="buy")
    sell_macd_enabled = BooleanParameter(default=True, space="sell")
    buy_ema_trend_filter = BooleanParameter(default=False, space="buy")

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
        # Try GPU first, fall back to CPU (talib)
        if GPU_ENGINE is not None and GPU_ENGINE.is_available():
            try:
                indicators_needed = [
                    "macd",
                    "ema_21",
                ]  # ema_21 as proxy for ema200 range
                dataframe = GPU_ENGINE.process_dataframe(
                    dataframe, indicators_needed
                )
                # Calculate EMA200 specifically
                dataframe["ema200"] = ta.EMA(dataframe, timeperiod=200)
                return dataframe
            except Exception:
                pass

        # MACD (fast=12, slow=26, signal=9)
        macd = ta.MACD(dataframe, fastperiod=12, slowperiod=26, signalperiod=9)
        dataframe["macd"] = macd["macd"]
        dataframe["macdsignal"] = macd["macdsignal"]
        dataframe["macdhist"] = macd["macdhist"]

        # EMA-200 trend filter (optional, controlled by hyperopt param)
        dataframe["ema200"] = ta.EMA(dataframe, timeperiod=200)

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
        conditions = []

        if self.buy_macd_enabled.value:
            # MACD line crosses above signal line
            conditions.append(
                qtpylib.crossed_above(
                    dataframe["macd"], dataframe["macdsignal"]
                )
            )
            # Histogram is positive (momentum confirmation)
            conditions.append(dataframe["macdhist"] > 0)

        # Optional EMA-200 trend filter: only enter when price is above EMA-200
        if self.buy_ema_trend_filter.value:
            conditions.append(dataframe["close"] > dataframe["ema200"])

        # Always require non-zero volume
        conditions.append(dataframe["volume"] > 0)

        if conditions:
            dataframe.loc[
                (pd.concat(conditions, axis=1).all(axis=1)),
                "enter_long",
            ] = 1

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
        conditions = []

        if self.sell_macd_enabled.value:
            # MACD line crosses below signal line
            conditions.append(
                qtpylib.crossed_below(
                    dataframe["macd"], dataframe["macdsignal"]
                )
            )

        # Always require non-zero volume
        conditions.append(dataframe["volume"] > 0)

        if conditions:
            dataframe.loc[
                (pd.concat(conditions, axis=1).all(axis=1)),
                "exit_long",
            ] = 1

        return dataframe
