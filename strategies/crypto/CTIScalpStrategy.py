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
import pandas_ta


class CTIScalpStrategy(IStrategy):
    """
    CTI-Filtered Stochastic RSI Scalp Strategy.

    Entry: StochRSI crosses up from oversold AND CTI < threshold (downtrend exhaustion).
    Exit: StochRSI reaches overbought OR CTI crosses above zero.

    Core pattern inspired by NostalgiaForInfinity.
    Timeframe: 5m
    """

    INTERFACE_VERSION = 3

    timeframe = "5m"
    can_short: bool = False

    minimal_roi = {
        "60": 0.005,
        "30": 0.01,
        "0": 0.02,
    }

    stoploss = -0.03
    trailing_stop = True
    trailing_stop_positive = 0.005
    trailing_stop_positive_offset = 0.01
    trailing_only_offset_is_reached = True

    process_only_new_candles = True
    use_exit_signal = True
    exit_profit_only = False
    ignore_roi_if_entry_signal = False

    # CTI(20) + StochRSI(14) + buffer
    startup_candle_count: int = 50

    # Hyperopt parameters
    buy_cti_threshold = DecimalParameter(
        -0.8, -0.2, default=-0.5, decimals=1, space="buy"
    )
    buy_stochrsi_threshold = IntParameter(10, 30, default=20, space="buy")
    sell_stochrsi_threshold = IntParameter(70, 95, default=80, space="sell")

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
        return []

    def populate_indicators(
        self, dataframe: DataFrame, metadata: dict
    ) -> DataFrame:
        # Coral Trend Index — correlation-based trend direction [-1, 1]
        dataframe["cti"] = pandas_ta.cti(dataframe["close"], length=20)

        # Stochastic RSI
        stochrsi = ta.STOCHRSI(
            dataframe, timeperiod=14, fastk_period=3, fastd_period=3
        )
        dataframe["stochrsi_k"] = stochrsi["fastk"]
        dataframe["stochrsi_d"] = stochrsi["fastd"]

        # RSI for additional context
        dataframe["rsi"] = ta.RSI(dataframe, timeperiod=14)

        return dataframe

    def populate_entry_trend(
        self, dataframe: DataFrame, metadata: dict
    ) -> DataFrame:
        dataframe.loc[
            (
                # StochRSI was below oversold threshold on previous candle
                (
                    dataframe["stochrsi_k"].shift(1)
                    < self.buy_stochrsi_threshold.value
                )
                &
                # StochRSI K crosses above D (momentum turning up)
                (dataframe["stochrsi_k"] > dataframe["stochrsi_d"])
                &
                # StochRSI K is rising
                (dataframe["stochrsi_k"] > dataframe["stochrsi_k"].shift(1))
                &
                # CTI confirms downtrend exhaustion
                (dataframe["cti"] < self.buy_cti_threshold.value)
                &
                # Volume present
                (dataframe["volume"] > 0)
            ),
            "enter_long",
        ] = 1

        return dataframe

    def populate_exit_trend(
        self, dataframe: DataFrame, metadata: dict
    ) -> DataFrame:
        dataframe.loc[
            (
                # StochRSI reaches overbought
                (dataframe["stochrsi_k"] > self.sell_stochrsi_threshold.value)
                |
                # OR CTI crosses above zero (trend no longer exhausted)
                ((dataframe["cti"] > 0) & (dataframe["cti"].shift(1) <= 0))
            )
            &
            # Volume present
            (dataframe["volume"] > 0),
            "exit_long",
        ] = 1

        return dataframe
