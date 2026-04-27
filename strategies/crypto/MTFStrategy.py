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


class MTFStrategy(IStrategy):
    """
    Multi-Timeframe Mean Reversion Strategy.

    Uses 4h EMA trend as regime filter, only taking 15m mean-reversion entries
    when aligned with the macro trend (buying dips in uptrends).

    Regime (4h): EMA(21) slope > 0 AND price > EMA(50)
    Entry (15m): BB bounce + RSI < oversold (only when 4h regime is bullish)
    Exit:  RSI > exit_rsi OR close > middle BB OR 4h trend flips bearish

    Timeframe: 15m (with 4h informative)
    """

    INTERFACE_VERSION = 3

    timeframe = "15m"
    can_short: bool = False

    minimal_roi = {
        "180": 0.005,
        "60": 0.01,
        "30": 0.02,
        "0": 0.035,
    }

    stoploss = -0.04

    trailing_stop = False
    process_only_new_candles = True
    use_exit_signal = True
    exit_profit_only = False
    ignore_roi_if_entry_signal = False

    startup_candle_count: int = 60

    # --- Hyperopt parameters (thresholds only) ---
    rsi_oversold = IntParameter(25, 40, default=35, space="buy")
    exit_rsi = IntParameter(50, 70, default=55, space="sell")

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
        pairs = self.dp.current_whitelist()
        return [(pair, "4h") for pair in pairs]

    @informative("4h")
    def populate_indicators_4h(
        self, dataframe: DataFrame, metadata: dict
    ) -> DataFrame:
        """4h regime indicators — fixed EMA(21) and EMA(50)."""
        dataframe["ema_21"] = ta.EMA(dataframe, timeperiod=21)
        dataframe["ema_50"] = ta.EMA(dataframe, timeperiod=50)
        return dataframe

    def populate_indicators(
        self, dataframe: DataFrame, metadata: dict
    ) -> DataFrame:
        # 15m Bollinger Bands (fixed 20, 2.0)
        bb = qtpylib.bollinger_bands(
            qtpylib.typical_price(dataframe), window=20, stds=2
        )
        dataframe["bb_lowerband"] = bb["lower"]
        dataframe["bb_middleband"] = bb["mid"]
        dataframe["bb_upperband"] = bb["upper"]

        # 15m RSI (fixed 14)
        dataframe["rsi"] = ta.RSI(dataframe, timeperiod=14)

        return dataframe

    def populate_entry_trend(
        self, dataframe: DataFrame, metadata: dict
    ) -> DataFrame:
        # 4h regime: EMA(21) rising AND price above EMA(50)
        # @informative columns are prefixed with "{col}_4h"
        regime_bullish = (
            dataframe["ema_21_4h"] > dataframe["ema_21_4h"].shift(3)
        ) & (dataframe["close"] > dataframe["ema_50_4h"])

        # 15m mean-reversion entry
        entry_signal = (
            (dataframe["rsi"] < self.rsi_oversold.value)
            & (dataframe["close"] < dataframe["bb_lowerband"])
            & (dataframe["volume"] > 0)
        )

        dataframe.loc[
            regime_bullish & entry_signal,
            "enter_long",
        ] = 1

        return dataframe

    def populate_exit_trend(
        self, dataframe: DataFrame, metadata: dict
    ) -> DataFrame:
        # 4h trend flipped bearish
        regime_bearish = (
            dataframe["ema_21_4h"] < dataframe["ema_21_4h"].shift(3)
        ) | (dataframe["close"] < dataframe["ema_50_4h"])

        dataframe.loc[
            (
                (dataframe["rsi"] > self.exit_rsi.value)
                | (dataframe["close"] > dataframe["bb_middleband"])
                | regime_bearish
            )
            & (dataframe["volume"] > 0),
            "exit_long",
        ] = 1

        return dataframe
