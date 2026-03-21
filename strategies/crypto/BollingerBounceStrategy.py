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

# Cross-exchange venue routing
from automation.venue_optimizer import sync_get_best_venue, PAIR_MAP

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


class BollingerBounceStrategy(IStrategy):
    """
    Bollinger Bands Mean Reversion Strategy.

    Entry: Close crosses below lower Bollinger Band (period=20, std=2) AND RSI < 35.
    Exit: Close crosses above middle Bollinger Band (SMA-20) OR RSI > sell_rsi threshold.

    Timeframe: 15m
    """

    INTERFACE_VERSION = 3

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

    # Strategy parameters
    buy_bb_width_min = DecimalParameter(
        0.01, 0.10, default=0.05, decimals=2, space="buy"
    )
    sell_rsi = IntParameter(60, 90, default=70, space="sell")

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

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        bollinger = qtpylib.bollinger_bands(
            qtpylib.typical_price(dataframe), window=20, stds=2
        )
        dataframe["bb_lowerband"] = bollinger["lower"]
        dataframe["bb_middleband"] = bollinger["mid"]
        dataframe["bb_upperband"] = bollinger["upper"]
        dataframe["bb_width"] = (
            dataframe["bb_upperband"] - dataframe["bb_lowerband"]
        ) / dataframe["bb_middleband"]

        dataframe["rsi"] = ta.RSI(dataframe, timeperiod=14)

        return dataframe

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe.loc[
            (
                qtpylib.crossed_below(dataframe["close"], dataframe["bb_lowerband"])
                & (dataframe["rsi"] < 35)
                & (dataframe["bb_width"] >= self.buy_bb_width_min.value)
                & (dataframe["volume"] > 0)
            ),
            "enter_long",
        ] = 1

        return dataframe

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe.loc[
            (
                qtpylib.crossed_above(dataframe["close"], dataframe["bb_middleband"])
                | (dataframe["rsi"] > self.sell_rsi.value)
            )
            & (dataframe["volume"] > 0),
            "exit_long",
        ] = 1

        return dataframe

    def confirm_trade_entry(
        self,
        pair: str,
        trade: Trade,
        order_type: str,
        amount: float,
        rate: float,
        time_in_force: str,
        current_time,
        entry_tag: Optional[str],
        side: str,
        **kwargs,
    ) -> bool:
        """
        Cross-exchange venue routing hook.

        When a pair exists on both Binance.US and Kraken, query both exchanges
        and reject entry on the more expensive venue if the savings exceed
        VENUE_MIN_SAVINGS_BPS.  This lets the Kraken bot instance pick up
        the signal when Kraken is cheaper (or vice versa).

        Both bot instances run the same strategy with the same pairlist.
        Only the instance on the cheapest venue will complete the entry.
        """
        if side != "long":
            return True

        # Only route pairs that exist in the venue optimizer map
        if pair not in PAIR_MAP:
            return True

        try:
            decision = sync_get_best_venue(pair)
        except Exception:
            # On any error (network, API), allow entry on current exchange
            return True

        current_exchange = self.config.get("exchange", {}).get("name", "")

        # If this venue is the cheapest, allow entry
        if decision.best_venue == current_exchange:
            return True

        # If the pair is not on the other exchange, allow entry
        if decision.second_quote is None:
            return True

        # Reject if savings on best venue exceed the minimum threshold
        if decision.savings_bps >= VENUE_MIN_SAVINGS_BPS:
            # Log the routing decision for transparency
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
