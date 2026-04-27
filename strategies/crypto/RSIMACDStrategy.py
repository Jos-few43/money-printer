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

from strategies.mixins.telegram_alerts import TelegramAlertsMixin

# GPU module imported but disabled for reliability
try:
    from automation.gpu_data_loader import GPUIndicatorEngine, CUPY_AVAILABLE

    GPU_ENGINE = GPUIndicatorEngine() if CUPY_AVAILABLE else None
except ImportError:
    GPU_ENGINE = None

USE_GPU = True  # Enabled - GPU acceleration


class RSIMACDStrategy(TelegramAlertsMixin, IStrategy):
    """
    RSI + MACD Momentum Strategy for 5m timeframe.

    Entry: RSI oversold + MACD line crosses above signal line (bullish momentum)
           + ADX confirms trend is present (avoids choppy markets).
    Exit: RSI overbought OR MACD bearish crossover OR ADX drops (trend exhaustion).

    Timeframe: 5m
    Risk: Tight stoploss (-3%) with trailing stop. Short ROI windows
          to lock in gains quickly on the 5m chart.
    """

    INTERFACE_VERSION = 3

    # Optimal timeframe for the strategy.
    timeframe = "5m"

    # Can this strategy go short?
    can_short: bool = False

    # Hyperopted (2026-03-21, epoch 98/200, OnlyProfitHyperOptLoss)
    # Backtest: 29 trades, +1.12% profit, 55% win, avg 2:01h duration
    minimal_roi = {
        "178": 0,
        "96": 0.026,
        "38": 0.086,
        "0": 0.121,
    }

    # Optimized stoploss for 5m volatility.
    stoploss = -0.133

    # Trailing stop — hyperopted parameters.
    trailing_stop = True
    trailing_stop_positive = 0.036
    trailing_stop_positive_offset = 0.123
    trailing_only_offset_is_reached = False

    # Run "populate_indicators()" only for new candle.
    process_only_new_candles = True

    # These values can be overridden in the config.
    use_exit_signal = True
    exit_profit_only = False
    ignore_roi_if_entry_signal = False

    # Number of candles the strategy requires before producing valid signals.
    # MACD (26) + buffer.
    startup_candle_count: int = 40

    # Strategy parameters — hyperopted 2026-03-21
    buy_rsi_lower = IntParameter(20, 40, default=35, space="buy")  # was 35
    buy_rsi_upper = IntParameter(30, 50, default=37, space="buy")  # was 45
    buy_adx_threshold = IntParameter(15, 30, default=29, space="buy")  # was 20
    sell_rsi_threshold = IntParameter(
        55, 75, default=75, space="sell"
    )  # was 65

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
        rsi_val: float,
        macd_hist: float,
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
            f"📊 RSI+MACD Entry | {pair}\n"
            f"Direction: {direction}\n"
            f"Price: {current_price:.8f}\n"
            f"RSI: {rsi_val:.1f} | MACD Hist: {macd_hist:.6f}"
        )
        self.dp.send_msg(message)
        self.on_telegram_alert(
            message, context={"pair": pair, "direction": direction}
        )

    def informative_pairs(self):
        return []

    def populate_indicators(
        self, dataframe: DataFrame, metadata: dict
    ) -> DataFrame:
        """
        Adds RSI, MACD, and ADX indicators to the DataFrame.

        :param dataframe: Dataframe with data from the exchange.
        :param metadata: Additional information, like the currently traded pair.
        :return: DataFrame with indicators added.
        """
        # Try GPU first, fall back to CPU (talib)
        if GPU_ENGINE is not None and GPU_ENGINE.is_available():
            try:
                indicators_needed = ["rsi", "macd", "adx"]
                dataframe = GPU_ENGINE.process_dataframe(
                    dataframe, indicators_needed
                )
                # Plus DI / Minus DI not in GPU engine yet - compute separately
                dataframe["plus_di"] = ta.PLUS_DI(dataframe, timeperiod=14)
                dataframe["minus_di"] = ta.MINUS_DI(dataframe, timeperiod=14)
                return dataframe
            except Exception:
                pass

        # RSI — measures momentum; oversold < 40, overbought > 60
        dataframe["rsi"] = ta.RSI(dataframe, timeperiod=14)

        # MACD — (12, 26, 9) standard parameters
        # Translates to ~1h equivalent sensitivity when on 5m candles
        macd_result = ta.MACD(
            dataframe, fastperiod=12, slowperiod=26, signalperiod=9
        )
        dataframe["macd"] = macd_result["macd"]
        dataframe["macd_signal"] = macd_result["macdsignal"]
        dataframe["macd_hist"] = macd_result["macdhist"]

        # ADX — measures trend strength; filters out sideways chop
        dataframe["adx"] = ta.ADX(dataframe, timeperiod=14)
        dataframe["plus_di"] = ta.PLUS_DI(dataframe, timeperiod=14)
        dataframe["minus_di"] = ta.MINUS_DI(dataframe, timeperiod=14)

        return dataframe

    def populate_entry_trend(
        self, dataframe: DataFrame, metadata: dict
    ) -> DataFrame:
        """
        Entry signal: RSI in oversold zone + MACD bullish crossover + ADX confirms trend.

        :param dataframe: DataFrame
        :param metadata: Additional information, like the currently traded pair.
        :return: DataFrame with entry columns populated.
        """
        dataframe.loc[
            (
                # RSI is in oversold zone (momentum exhaustion = potential reversal)
                (dataframe["rsi"] > dataframe["rsi"].shift(1))
                & (dataframe["rsi"] < self.buy_rsi_upper.value)
                & (dataframe["rsi"] > self.buy_rsi_lower.value)
            )
            & (
                # MACD line crosses above signal line (bullish momentum)
                qtpylib.crossed_above(
                    dataframe["macd"], dataframe["macd_signal"]
                )
            )
            &
            # ADX confirms trend is present (not sideways chop)
            (dataframe["adx"] > self.buy_adx_threshold.value) &
            # Volume confirms the move
            (dataframe["volume"] > 0),
            "enter_long",
        ] = 1

        if not dataframe.empty and dataframe["enter_long"].iloc[-1] == 1:
            latest = dataframe.iloc[-1]
            self.notify(
                pair=metadata.get("pair", "UNKNOWN"),
                current_price=float(latest["close"]),
                rsi_val=float(latest["rsi"]),
                macd_hist=float(latest["macd_hist"]),
                direction="long",
            )

        return dataframe

    def populate_exit_trend(
        self, dataframe: DataFrame, metadata: dict
    ) -> DataFrame:
        """
        Exit signal: RSI overbought OR MACD bearish crossover OR trend exhaustion.

        :param dataframe: DataFrame
        :param metadata: Additional information, like the currently traded pair.
        :return: DataFrame with exit columns populated.
        """
        dataframe.loc[
            # RSI reaches overbought territory
            (dataframe["rsi"] > self.sell_rsi_threshold.value)
            | (
                # MACD bearish crossover (momentum shifting down)
                qtpylib.crossed_below(
                    dataframe["macd"], dataframe["macd_signal"]
                )
            )  # ADX drops — trend losing strength
            | (dataframe["adx"] < 15) & (dataframe["volume"] > 0),
            "exit_long",
        ] = 1

        return dataframe
