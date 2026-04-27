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


class TTMSqueezeStrategy(IStrategy):
    """
    TTM Squeeze Momentum Strategy (volatility compression breakout).

    Entry: Squeeze releases (BB inside KC) with positive and rising momentum.
    Exit: Momentum crosses below zero.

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
        "120": 0.01,
        "60": 0.02,
        "0": 0.05,
    }

    # Optimal stoploss designed for the strategy.
    # This attribute will be overridden if the config file contains "stoploss".
    stoploss = -0.05

    # Trailing stoploss — lock in profits once offset is reached.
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
    # squeeze uses bb_length=20 + kc_length=20 + mom_length=12; add buffer.
    startup_candle_count: int = 40

    # Strategy parameters
    buy_mom_threshold = DecimalParameter(
        0.0, 2.0, default=0.0, decimals=1, space="buy"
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
        sqz = pandas_ta.squeeze(
            dataframe["high"],
            dataframe["low"],
            dataframe["close"],
            bb_length=20,
            bb_std=2.0,
            kc_length=20,
            kc_scalar=1.5,
            mom_length=12,
            lazybear=True,
        )
        dataframe["sqz_mom"] = sqz.iloc[:, 0]
        dataframe["sqz_on"] = sqz.iloc[:, 1]
        dataframe["sqz_off"] = sqz.iloc[:, 2]

        return dataframe

    def populate_entry_trend(
        self, dataframe: DataFrame, metadata: dict
    ) -> DataFrame:
        dataframe.loc[
            (
                # Squeeze was active on the previous candle
                (dataframe["sqz_on"].shift(1) == 1)
                &
                # Squeeze releases this candle
                (dataframe["sqz_off"] == 1)
                &
                # Momentum is positive (above threshold)
                (dataframe["sqz_mom"] > self.buy_mom_threshold.value)
                &
                # Momentum is rising
                (dataframe["sqz_mom"] > dataframe["sqz_mom"].shift(1))
                &
                # Make sure Volume is not 0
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
                # Momentum crosses below zero
                (dataframe["sqz_mom"] < 0)
                & (dataframe["sqz_mom"].shift(1) >= 0)
                &
                # Make sure Volume is not 0
                (dataframe["volume"] > 0)
            ),
            "exit_long",
        ] = 1

        return dataframe
