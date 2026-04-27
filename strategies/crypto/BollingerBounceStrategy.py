# pragma pylint: disable=missing-docstring, invalid-name, pointless-string-statement
# flake8: noqa: F401
# isort: skip_file
# --- Do not remove these imports ---
from functools import reduce
import numpy as np
import pandas as pd
from datetime import datetime, timedelta, timezone
from pandas import DataFrame
from typing import Dict, Optional, Union, Tuple

from freqtrade.strategy import (
    IStrategy,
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

try:
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).parent.parent))
    from automation.venue_optimizer import sync_get_best_venue, PAIR_MAP

    VENUE_ROUTING_AVAILABLE = True
except ImportError:
    VENUE_ROUTING_AVAILABLE = False
    sync_get_best_venue = lambda x: None
    PAIR_MAP = {}

try:
    sys.path.insert(0, str(Path(__file__).parent.parent))
    from strategies.mixins.onchain_signals import OnChainSignalMixin

    ONCHAIN_AVAILABLE = True
except ImportError:
    ONCHAIN_AVAILABLE = False

    # Dummy mixin if not available
    class OnChainSignalMixin:
        use_onchain_signals = False


# Minimum savings (in bps) required to reject entry on a more expensive venue.
# Set to 1 bps — avoids rejection thrashing on negligible differences.
VENUE_MIN_SAVINGS_BPS = 1.0

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _logVenueRouting(
    pair: str,
    current: str,
    best: str,
    best_symbol: str,
    best_cost: float,
    this_cost: float,
    savings: float,
) -> None:
    """Log venue routing decision for debugging/auditing."""
    import logging

    logger = logging.getLogger("freqtrade.strategy.BollingerBounceStrategy")
    logger.info(
        "[venue] %s: rejecting %s on %s (cost %.1f bps) "
        "-- routing to %s/%s (cost %.1f bps, savings %.1f bps)",
        pair,
        pair,
        current,
        this_cost,
        best,
        best_symbol,
        best_cost,
        savings,
    )


class BollingerBounceStrategy(IStrategy, OnChainSignalMixin):
    """
    Bollinger Bands Mean Reversion Strategy with On-Chain Intelligence.

    Entry: Close crosses below lower Bollinger Band (period=20, std=2) AND RSI < 35.
    Exit: Close crosses above middle Bollinger Band (SMA-20) OR RSI > sell_rsi threshold.

    On-Chain Enhancement: Uses whale tracking and exchange flows to confirm entries.
    - Requires medium confidence on-chain signal
    - Blocks entries when whales are distributing
    - Increases position size when whales are accumulating

    Timeframe: 15m
    """

    INTERFACE_VERSION = 3

    # On-chain signal configuration
    use_onchain_signals = True
    onchain_confidence = "medium"
    onchain_min_score = 0.2  # Slightly lower threshold for mean reversion
    onchain_block_score = -0.3

    # Optimal timeframe for the strategy.
    timeframe = "15m"

    # Can this strategy go short?
    can_short: bool = False

    # Minimal ROI designed for the strategy.
    # This attribute will be overridden if the config file contains "minimal_roi".
    minimal_roi = {
        "120": 0.005,
        "30": 0.015,
        "0": 0.03,
    }

    # Optimal stoploss designed for the strategy.
    # This attribute will be overridden if the config file contains "stoploss".
    stoploss = -0.05

    # Trailing stoploss — disabled for mean-reversion; exits are signal-driven.
    trailing_stop = False
    # trailing_only_offset_is_reached = False
    # trailing_stop_positive = 0.01
    # trailing_stop_positive_offset = 0.0  # Disabled / not configured

    # Run "populate_indicators()" only for new candle.
    process_only_new_candles = True

    # These values can be overridden in the config.
    use_exit_signal = True
    exit_profit_only = False
    ignore_roi_if_entry_signal = False

    startup_candle_count: int = 30

    # Strategy parameters - optimized via hyperopt
    buy_bb_period = IntParameter(10, 30, default=20, space="buy")
    buy_bb_std = DecimalParameter(
        1.5, 3.0, default=2.0, decimals=1, space="buy"
    )
    buy_bb_width_min = DecimalParameter(
        0.01, 0.10, default=0.05, decimals=2, space="buy"
    )
    buy_rsi_period = IntParameter(7, 21, default=14, space="buy")
    buy_rsi_threshold = IntParameter(20, 45, default=35, space="buy")

    sell_rsi = IntParameter(60, 90, default=70, space="sell")
    sell_use_middle_band = BooleanParameter(default=True, space="sell")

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
        bollinger = qtpylib.bollinger_bands(
            qtpylib.typical_price(dataframe),
            window=self.buy_bb_period.value,
            stds=int(self.buy_bb_std.value),
        )
        dataframe["bb_lowerband"] = bollinger["lower"]
        dataframe["bb_middleband"] = bollinger["mid"]
        dataframe["bb_upperband"] = bollinger["upper"]
        dataframe["bb_width"] = (
            dataframe["bb_upperband"] - dataframe["bb_lowerband"]
        ) / dataframe["bb_middleband"]

        dataframe["rsi"] = ta.RSI(
            dataframe, timeperiod=self.buy_rsi_period.value
        )

        return dataframe

    def populate_entry_trend(
        self, dataframe: DataFrame, metadata: dict
    ) -> DataFrame:
        dataframe.loc[
            (
                qtpylib.crossed_below(
                    dataframe["close"], dataframe["bb_lowerband"]
                )
                & (dataframe["rsi"] < self.buy_rsi_threshold.value)
                & (dataframe["bb_width"] >= self.buy_bb_width_min.value)
                & (dataframe["volume"] > 0)
            ),
            "enter_long",
        ] = 1

        return dataframe

    def populate_exit_trend(
        self, dataframe: DataFrame, metadata: dict
    ) -> DataFrame:
        conditions = [dataframe["rsi"] > self.sell_rsi.value]

        if self.sell_use_middle_band.value:
            conditions.append(
                qtpylib.crossed_above(
                    dataframe["close"], dataframe["bb_middleband"]
                )
            )

        dataframe.loc[
            (reduce(lambda x, y: x | y, conditions))
            & (dataframe["volume"] > 0),
            "exit_long",
        ] = 1

        return dataframe

    def confirm_trade_entry(
        self,
        pair: str,
        order_type: str,
        amount: float,
        rate: float,
        time_in_force: str,
        current_time,
        entry_tag,
        side: str,
        **kwargs,
    ) -> bool:
        # Initialize on-chain signals if not done
        if ONCHAIN_AVAILABLE and not self._onchain_initialized:
            self.init_onchain_signals(self.config)

        # Check on-chain signals
        if ONCHAIN_AVAILABLE and self.use_onchain_signals:
            if self.should_avoid_by_onchain(pair):
                self.logger.info(
                    "[onchain] Rejecting entry for %s: whale distribution detected",
                    pair,
                )
                return False

            if not self.should_enter_by_onchain(pair):
                self.logger.info(
                    "[onchain] Rejecting entry for %s: on-chain signals not bullish",
                    pair,
                )
                return False

        # Venue routing check
        if not VENUE_ROUTING_AVAILABLE or side != "long":
            return True

        if pair not in PAIR_MAP:
            return True

        try:
            decision = sync_get_best_venue(pair)
            if decision is None:
                return True
        except Exception:
            return True

        current_exchange = self.config.get("exchange", {}).get("name", "")

        if decision.best_venue == current_exchange:
            return True

        if decision.second_quote is None:
            return True

        if decision.savings_bps >= VENUE_MIN_SAVINGS_BPS:
            _logVenueRouting(
                pair=pair,
                current=current_exchange,
                best=decision.best_venue,
                best_symbol=decision.best_symbol,
                best_cost=decision.best_quote.all_in_cost_bps,
                this_cost=(
                    decision.second_quote.all_in_cost_bps
                    if decision.second_quote
                    else 0.0
                ),
                savings=decision.savings_bps,
            )
            return False

        return True

    def custom_stake_amount(
        self,
        pair: str,
        current_time,
        current_rate: float,
        proposed_stake: float,
        min_stake: float,
        max_stake: float,
        leverage: float,
        entry_tag: str,
        side: str,
        **kwargs,
    ) -> float:
        """Adjust stake size based on on-chain signal strength.

        Returns:
            Modified stake amount (can be higher or lower than proposed)
        """
        if not ONCHAIN_AVAILABLE or not self.use_onchain_signals:
            return proposed_stake

        try:
            modifier = self.get_onchain_position_modifier(pair)
            adjusted = proposed_stake * modifier

            # Log adjustment
            if modifier != 1.0:
                self.logger.info(
                    "[onchain] %s position adjusted by %.2fx: %.4f → %.4f",
                    pair,
                    modifier,
                    proposed_stake,
                    adjusted,
                )

            # Respect min/max bounds
            return max(min_stake, min(adjusted, max_stake))
        except Exception as e:
            self.logger.warning("[onchain] Position sizing failed: %s", e)
            return proposed_stake
