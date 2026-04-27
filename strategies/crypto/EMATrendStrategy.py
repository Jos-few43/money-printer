# pragma pylint: disable=missing-docstring, invalid-name, pointless-string-statement
# flake8: noqa: F401
# isort: skip_file
# --- Do not remove these imports ---
import logging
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

from strategies.mixins.telegram_alerts import TelegramAlertsMixin

# GPU-accelerated indicators - imported but disabled for reliability
# To enable: set USE_GPU = True and ensure GPU module works with live data
try:
    from automation.gpu_data_loader import GPUIndicatorEngine, CUPY_AVAILABLE

    GPU_ENGINE = GPUIndicatorEngine() if CUPY_AVAILABLE else None
except ImportError:
    GPU_ENGINE = None

USE_GPU = True  # Enabled - GPU acceleration


class EMATrendStrategy(TelegramAlertsMixin, IStrategy):
    """
    EMA Crossover Trend-Following Strategy.

    Entry: Fast EMA crosses above Slow EMA AND ADX > threshold (trend strength filter).
    Exit: Fast EMA crosses below Slow EMA OR ADX drops below 20 (trend exhaustion).

    Timeframe: 1h
    """

    INTERFACE_VERSION = 3

    # Optimal timeframe for the strategy.
    timeframe = "1h"

    # Can this strategy go short?
    can_short: bool = False

    # Hyperopted (2026-03-21, epoch 298/300, OnlyProfitHyperOptLoss)
    # Backtest: 30 trades, +3.57% profit, 50% win, avg 8:58h duration
    minimal_roi = {
        "1972": 0,
        "855": 0.037,
        "331": 0.17,
        "0": 0.379,
    }

    stoploss = -0.14

    # Trailing stoploss — locks in gains as trend extends.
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
    # Slow EMA max period=50; add a small buffer.
    startup_candle_count: int = 40

    # Strategy parameters — hyperopted 2026-03-21
    buy_fast_ema = IntParameter(5, 15, default=10, space="buy")  # was 8
    buy_slow_ema = IntParameter(15, 50, default=15, space="buy")  # was 21
    buy_adx_threshold = IntParameter(20, 35, default=34, space="buy")  # was 25
    sell_adx_threshold = IntParameter(
        15, 30, default=26, space="sell"
    )  # was 20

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
        fast_ema: float,
        slow_ema: float,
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
            f"📊 EMA Entry Signal | {pair}\n"
            f"Direction: {direction}\n"
            f"Price: {current_price:.8f}\n"
            f"EMA Fast: {fast_ema:.8f} | EMA Slow: {slow_ema:.8f}"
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
        # Try GPU first if enabled
        if USE_GPU and GPU_ENGINE is not None and GPU_ENGINE.is_available():
            try:
                # Use GPU for batch processing of key indicators
                gpu_indicators = [f"ema_{p}" for p in range(5, 51)] + ["adx"]
                dataframe = GPU_ENGINE.process_dataframe(
                    dataframe, gpu_indicators
                )
                print(
                    f"[GPU] Computed {len(gpu_indicators)} indicators on GPU for {len(dataframe)} rows"
                )
                return dataframe
            except Exception as e:
                print(f"[GPU] Failed: {e}, falling back to CPU")

        # CPU fallback - EMA for all periods 5-50 — hyperopt selects fast/slow from this range
        for period in range(5, 51):
            dataframe[f"ema_{period}"] = ta.EMA(dataframe, timeperiod=period)

        # ADX (period=14) — measures trend strength; filters out choppy sideways markets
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
        dataframe.loc[
            (
                # Fast EMA crosses above Slow EMA (trend direction signal)
                qtpylib.crossed_above(
                    dataframe[f"ema_{self.buy_fast_ema.value}"],
                    dataframe[f"ema_{self.buy_slow_ema.value}"],
                )
                &
                # ADX confirms trend is strong enough to trade
                (dataframe["adx"] > self.buy_adx_threshold.value)
                &
                # Make sure Volume is not 0
                (dataframe["volume"] > 0)
            ),
            "enter_long",
        ] = 1

        if not dataframe.empty and dataframe["enter_long"].iloc[-1] == 1:
            latest = dataframe.iloc[-1]
            self.notify(
                pair=metadata.get("pair", "UNKNOWN"),
                current_price=float(latest["close"]),
                fast_ema=float(latest[f"ema_{self.buy_fast_ema.value}"]),
                slow_ema=float(latest[f"ema_{self.buy_slow_ema.value}"]),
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
        dataframe.loc[
            (
                # Exit when fast EMA crosses below slow EMA (trend reversal) …
                qtpylib.crossed_below(
                    dataframe[f"ema_{self.buy_fast_ema.value}"],
                    dataframe[f"ema_{self.buy_slow_ema.value}"],
                )
                |
                # … or ADX drops below threshold (trend losing momentum)
                (dataframe["adx"] < self.sell_adx_threshold.value)
            )
            &
            # Make sure Volume is not 0
            (dataframe["volume"] > 0),
            "exit_long",
        ] = 1

        return dataframe
