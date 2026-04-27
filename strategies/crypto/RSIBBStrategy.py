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
    Order,
    PairLocks,
    informative,
    BooleanParameter,
    CategoricalParameter,
    DecimalParameter,
    IntParameter,
    RealParameter,
    timeframe_to_minutes,
    timeframe_to_next_date,
    timeframe_to_prev_date,
    merge_informative_pair,
    stoploss_from_absolute,
    stoploss_from_open,
    AnnotationType,
)

import talib.abstract as ta
from technical import qtpylib


class RSIBBStrategy(IStrategy):
    """
    RSI + Bollinger Band Mean Reversion Strategy.

    Adds RSI momentum confirmation to BB band-touch entry, filtering out
    "falling knife" scenarios. Volume filter ensures entries happen during
    active market conditions.

    Entry: RSI < oversold AND close < lower BB AND volume > volume_sma * factor
    Exit:  RSI crosses above neutral OR close > upper BB

    Timeframe: 15m
    """

    INTERFACE_VERSION = 3

    timeframe = "15m"
    can_short: bool = False

    minimal_roi = {
        "120": 0.005,
        "60": 0.01,
        "30": 0.015,
        "0": 0.03,
    }

    stoploss = -0.04

    trailing_stop = False
    process_only_new_candles = True
    use_exit_signal = True
    exit_profit_only = False
    ignore_roi_if_entry_signal = False

    startup_candle_count: int = 30

    # --- Hyperopt parameters (thresholds only — indicators use fixed params) ---
    rsi_oversold = IntParameter(20, 40, default=30, space="buy")
    rsi_neutral = IntParameter(45, 65, default=50, space="sell")
    buy_bb_width_min = DecimalParameter(
        0.01, 0.10, default=0.03, decimals=2, space="buy"
    )
    volume_factor = DecimalParameter(
        0.8, 2.0, default=1.0, decimals=1, space="buy"
    )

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
        # Fixed BB(20, 2.0) — same as BollingerBounce
        bollinger = qtpylib.bollinger_bands(
            qtpylib.typical_price(dataframe), window=20, stds=2
        )
        dataframe["bb_lowerband"] = bollinger["lower"]
        dataframe["bb_middleband"] = bollinger["mid"]
        dataframe["bb_upperband"] = bollinger["upper"]
        dataframe["bb_width"] = (
            dataframe["bb_upperband"] - dataframe["bb_lowerband"]
        ) / dataframe["bb_middleband"]

        # Fixed RSI(14)
        dataframe["rsi"] = ta.RSI(dataframe, timeperiod=14)

        # Volume SMA for volume filter
        dataframe["volume_sma_20"] = ta.SMA(dataframe["volume"], timeperiod=20)

        return dataframe

    def populate_entry_trend(
        self, dataframe: DataFrame, metadata: dict
    ) -> DataFrame:
        dataframe.loc[
            (
                (dataframe["rsi"] < self.rsi_oversold.value)
                & (dataframe["close"] < dataframe["bb_lowerband"])
                & (dataframe["bb_width"] >= self.buy_bb_width_min.value)
                & (
                    dataframe["volume"]
                    > dataframe["volume_sma_20"] * self.volume_factor.value
                )
                & (dataframe["volume"] > 0)
            ),
            "enter_long",
        ] = 1

        return dataframe

    def populate_exit_trend(
        self, dataframe: DataFrame, metadata: dict
    ) -> DataFrame:
        dataframe.loc[
            (
                (
                    qtpylib.crossed_above(
                        dataframe["rsi"], self.rsi_neutral.value
                    )
                )
                | (dataframe["close"] > dataframe["bb_upperband"])
            )
            & (dataframe["volume"] > 0),
            "exit_long",
        ] = 1

        return dataframe
