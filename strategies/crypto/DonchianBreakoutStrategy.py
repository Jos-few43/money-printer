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


class DonchianBreakoutStrategy(IStrategy):
    """
    Donchian Channel Breakout Strategy.

    Entry: Close breaks above the previous candle's Donchian upper channel AND ADX confirms
    trend strength AND volume is above its 20-period SMA.
    Exit: Close falls below the previous candle's Donchian lower channel.

    Timeframe: 4h
    """

    INTERFACE_VERSION = 3

    # Optimal timeframe for the strategy.
    timeframe = "4h"

    # Can this strategy go short?
    can_short: bool = False

    # Minimal ROI designed for the strategy.
    # This attribute will be overridden if the config file contains "minimal_roi".
    minimal_roi = {
        "720": 0.005,
        "360": 0.02,
        "120": 0.04,
        "0": 0.08,
    }

    # Optimal stoploss designed for the strategy.
    # This attribute will be overridden if the config file contains "stoploss".
    stoploss = -0.10

    # Trailing stoploss — locks in gains once the positive offset is reached.
    trailing_stop = True
    trailing_stop_positive = 0.03
    trailing_stop_positive_offset = 0.05
    trailing_only_offset_is_reached = True

    # Run "populate_indicators()" only for new candle.
    process_only_new_candles = True

    # These values can be overridden in the config.
    use_exit_signal = True
    exit_profit_only = False
    ignore_roi_if_entry_signal = False

    # Number of candles the strategy requires before producing valid signals.
    # Donchian max window=30; add a buffer.
    startup_candle_count: int = 40

    # Strategy parameters
    buy_channel_length = IntParameter(10, 30, default=20, space="buy")
    sell_channel_length = IntParameter(5, 15, default=10, space="sell")
    buy_adx_threshold = IntParameter(15, 30, default=20, space="buy")
    buy_volume_factor = DecimalParameter(
        1.0, 3.0, default=1.5, decimals=1, space="buy"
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
        # Donchian channels for all hyperopt-searchable lengths (5–30)
        for length in range(5, 31):
            dataframe[f"dc_upper_{length}"] = (
                dataframe["high"].rolling(window=length).max()
            )
            dataframe[f"dc_lower_{length}"] = (
                dataframe["low"].rolling(window=length).min()
            )

        # ADX (period=14) — trend strength filter
        dataframe["adx"] = ta.ADX(dataframe, timeperiod=14)

        # Volume SMA (period=20) — volume confirmation baseline
        dataframe["volume_sma"] = dataframe["volume"].rolling(window=20).mean()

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
        buy_upper = f"dc_upper_{self.buy_channel_length.value}"

        dataframe.loc[
            (
                # Close breaks above the previous candle's Donchian upper channel
                (dataframe["close"] > dataframe[buy_upper].shift(1))
                &
                # ADX confirms a trending market
                (dataframe["adx"] > self.buy_adx_threshold.value)
                &
                # Volume exceeds the scaled SMA threshold
                (
                    dataframe["volume"]
                    > dataframe["volume_sma"] * self.buy_volume_factor.value
                )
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
        """
        Based on TA indicators, populates the exit signal for the given dataframe
        :param dataframe: DataFrame
        :param metadata: Additional information, like the currently traded pair
        :return: DataFrame with exit columns populated
        """
        sell_lower = f"dc_lower_{self.sell_channel_length.value}"

        dataframe.loc[
            (
                # Close falls below the previous candle's Donchian lower channel
                (dataframe["close"] < dataframe[sell_lower].shift(1))
                &
                # Make sure Volume is not 0
                (dataframe["volume"] > 0)
            ),
            "exit_long",
        ] = 1

        return dataframe
