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


class VATSMStrategy(IStrategy):
    """
    Volatility-Adjusted Time-Series Momentum Strategy.

    Entry: Normalized momentum (ROC / realized volatility) exceeds threshold
           and has been positive for 2 consecutive candles.
    Exit: Normalized momentum crosses below zero.

    Timeframe: 4h
    """

    INTERFACE_VERSION = 3

    timeframe = "4h"
    can_short: bool = False

    minimal_roi = {
        "240": 0.01,
        "120": 0.03,
        "0": 0.08,
    }

    stoploss = -0.06
    trailing_stop = True
    trailing_stop_positive = 0.03
    trailing_stop_positive_offset = 0.05
    trailing_only_offset_is_reached = True

    process_only_new_candles = True
    use_exit_signal = True
    exit_profit_only = False
    ignore_roi_if_entry_signal = False

    # ROC lookback(24) + vol window(20) + buffer
    startup_candle_count: int = 50

    # Hyperopt parameters
    buy_lookback = IntParameter(12, 24, default=18, space="buy")
    buy_vol_window = IntParameter(14, 30, default=20, space="buy")
    buy_mom_threshold = DecimalParameter(
        0.5, 3.0, default=1.0, decimals=1, space="buy"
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
        # Precompute ROC for all lookback values (12-24)
        for lookback in range(12, 25):
            dataframe[f"roc_{lookback}"] = (
                dataframe["close"] - dataframe["close"].shift(lookback)
            ) / dataframe["close"].shift(lookback)

        # Precompute realized volatility for all window values (14-30)
        pct_change = dataframe["close"].pct_change()
        for vol_win in range(14, 31):
            dataframe[f"vol_{vol_win}"] = pct_change.rolling(vol_win).std()

        # ATR for trailing stop reference
        dataframe["atr"] = ta.ATR(dataframe, timeperiod=14)

        return dataframe

    def populate_entry_trend(
        self, dataframe: DataFrame, metadata: dict
    ) -> DataFrame:
        lookback = self.buy_lookback.value
        vol_win = self.buy_vol_window.value
        threshold = self.buy_mom_threshold.value

        roc_col = f"roc_{lookback}"
        vol_col = f"vol_{vol_win}"

        # Normalized momentum: ROC / realized volatility
        norm_mom = dataframe[roc_col] / dataframe[vol_col].replace(0, np.nan)

        dataframe.loc[
            (
                # Normalized momentum exceeds threshold
                (norm_mom > threshold)
                &
                # Momentum was positive on previous candle too (confirmation)
                (norm_mom.shift(1) > 0)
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
        lookback = self.buy_lookback.value
        vol_win = self.buy_vol_window.value

        roc_col = f"roc_{lookback}"
        vol_col = f"vol_{vol_win}"

        norm_mom = dataframe[roc_col] / dataframe[vol_col].replace(0, np.nan)

        dataframe.loc[
            (
                # Normalized momentum crosses below zero
                (norm_mom < 0)
                & (norm_mom.shift(1) >= 0)
                &
                # Volume present
                (dataframe["volume"] > 0)
            ),
            "exit_long",
        ] = 1

        return dataframe
