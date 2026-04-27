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


class SqueezeRevStrategy(IStrategy):
    """
    Volatility Squeeze Mean Reversion Strategy.

    Trades mean reversion during volatility compression (BB inside KC = squeeze
    active). Exits when the squeeze releases (volatility expands).

    Entry: Squeeze active (BB inside KC) AND close < lower BB AND RSI < rsi_entry
    Exit:  Squeeze releases OR close > upper BB OR RSI > rsi_exit

    Timeframe: 1h
    """

    INTERFACE_VERSION = 3

    timeframe = "1h"
    can_short: bool = False

    minimal_roi = {
        "240": 0.005,
        "120": 0.01,
        "60": 0.015,
        "0": 0.025,
    }

    stoploss = -0.035

    trailing_stop = False
    process_only_new_candles = True
    use_exit_signal = True
    exit_profit_only = False
    ignore_roi_if_entry_signal = False

    startup_candle_count: int = 30

    # --- Hyperopt parameters (thresholds only) ---
    rsi_entry = IntParameter(30, 45, default=40, space="buy")
    rsi_exit = IntParameter(55, 75, default=65, space="sell")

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
        typical = qtpylib.typical_price(dataframe)

        # Bollinger Bands (fixed 20, 2.0)
        bb = qtpylib.bollinger_bands(typical, window=20, stds=2)
        dataframe["bb_lowerband"] = bb["lower"]
        dataframe["bb_middleband"] = bb["mid"]
        dataframe["bb_upperband"] = bb["upper"]

        # Keltner Channel (fixed EMA 20, ATR mult 1.5)
        dataframe["kc_ema"] = ta.EMA(dataframe, timeperiod=20)
        dataframe["kc_atr"] = ta.ATR(dataframe, timeperiod=20)
        dataframe["kc_upper"] = dataframe["kc_ema"] + 1.5 * dataframe["kc_atr"]
        dataframe["kc_lower"] = dataframe["kc_ema"] - 1.5 * dataframe["kc_atr"]

        # Squeeze detection: BB inside KC
        dataframe["squeeze_on"] = (
            dataframe["bb_lowerband"] > dataframe["kc_lower"]
        ) & (dataframe["bb_upperband"] < dataframe["kc_upper"])

        # RSI (fixed 14)
        dataframe["rsi"] = ta.RSI(dataframe, timeperiod=14)

        return dataframe

    def populate_entry_trend(
        self, dataframe: DataFrame, metadata: dict
    ) -> DataFrame:
        dataframe.loc[
            (
                dataframe["squeeze_on"]
                & (dataframe["close"] < dataframe["bb_lowerband"])
                & (dataframe["rsi"] < self.rsi_entry.value)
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
                (~dataframe["squeeze_on"])
                | (dataframe["close"] > dataframe["bb_upperband"])
                | (dataframe["rsi"] > self.rsi_exit.value)
            )
            & (dataframe["volume"] > 0),
            "exit_long",
        ] = 1

        return dataframe
