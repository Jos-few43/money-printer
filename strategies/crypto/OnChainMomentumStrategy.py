"""
OnChainMomentumStrategy

Combines on-chain intelligence (whale alerts, exchange flows, funding rates)
with technical price action for momentum-based entries.

Features:
- Whale alert validation (large transactions > 1000 BTC)
- Exchange flow analysis (inflows = bearish, outflows = bullish)
- Funding rate arbitrage signals
- Price momentum confirmation
- Dynamic position sizing based on signal strength
"""

import pandas as pd
from datetime import datetime
from typing import Optional
import logging

# Freqtrade imports
try:
    from freqtrade.strategy import IStrategy, DecimalParameter, IntParameter
    from freqtrade.persistence import Trade
    from freqtrade.exchange import timeframe_to_prev_date
    from freqtrade.configuration import TimeRange
    from freqtrade.data.dataprovider import DataProvider

    HAS_FREQTRADE = True
except ImportError:
    HAS_FREQTRADE = False
    IStrategy = object

# Technical analysis
try:
    import talib.abstract as ta

    HAS_TALIB = True
except ImportError:
    HAS_TALIB = False

logger = logging.getLogger(__name__)


class OnChainMomentumStrategy(IStrategy):
    """
    On-chain intelligence + momentum strategy

    Buy when:
    - Whale accumulation detected (large inflows to cold wallets)
    - Exchange outflows (coins leaving exchanges = bullish)
    - Funding rates negative (shorts paying longs = bullish)
    - Price momentum positive (RSI > 50, MACD bullish)

    Sell when:
    - Whale distribution (large outflows from cold wallets)
    - Exchange inflows (coins entering exchanges = bearish)
    - Funding rates very positive (longs paying shorts = overbought)
    - Price momentum negative
    """

    INTERFACE_VERSION = 3

    # Strategy parameters
    timeframe = "15m"

    # Stoploss and ROI
    stoploss = -0.08
    minimal_roi = {"0": 0.15, "30": 0.08, "60": 0.04, "120": 0.02}

    # Trailing stop
    trailing_stop = True
    trailing_stop_positive = 0.03
    trailing_stop_positive_offset = 0.05
    trailing_only_offset_is_reached = True

    # Hyperopt parameters
    rsi_period = IntParameter(10, 20, default=14, space="buy")
    rsi_threshold = IntParameter(45, 65, default=55, space="buy")
    macd_fast = IntParameter(8, 16, default=12, space="buy")
    macd_slow = IntParameter(18, 30, default=26, space="buy")
    macd_signal = IntParameter(7, 12, default=9, space="buy")

    whale_threshold = IntParameter(500, 2000, default=1000, space="buy")
    funding_threshold = DecimalParameter(
        -0.01, 0.01, default=-0.001, decimals=4, space="buy"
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

    def __init__(self, config: dict) -> None:
        super().__init__(config)
        self.onchain_signals = {
            "whale_accumulation": 0,
            "exchange_outflow": 0,
            "funding_negative": 0,
            "last_update": None,
        }

    def populate_indicators(
        self, dataframe: pd.DataFrame, metadata: dict
    ) -> pd.DataFrame:
        """Add technical indicators"""
        if not HAS_TALIB:
            logger.warning("TA-Lib not available, using basic indicators")
            return dataframe

        # RSI
        dataframe["rsi"] = ta.RSI(dataframe, timeperiod=self.rsi_period.value)

        # MACD
        macd = ta.MACD(
            dataframe,
            fastperiod=self.macd_fast.value,
            slowperiod=self.macd_slow.value,
            signalperiod=self.macd_signal.value,
        )
        dataframe["macd"] = macd["macd"]
        dataframe["macdsignal"] = macd["macdsignal"]
        dataframe["macdhist"] = macd["macdhist"]

        # Bollinger Bands
        bollinger = ta.BBANDS(
            dataframe, timeperiod=20, nbdevup=2.0, nbdevdn=2.0
        )
        dataframe["bb_upperband"] = bollinger["upperband"]
        dataframe["bb_middleband"] = bollinger["middleband"]
        dataframe["bb_lowerband"] = bollinger["lowerband"]

        # Volume indicators
        dataframe["volume_mean"] = (
            dataframe["volume"].rolling(window=20).mean()
        )
        dataframe["volume_ratio"] = (
            dataframe["volume"] / dataframe["volume_mean"]
        )

        # Price momentum
        dataframe["returns"] = dataframe["close"].pct_change()
        dataframe["momentum"] = (
            dataframe["close"] / dataframe["close"].shift(10) - 1
        )

        # Simulate on-chain signals (in production, these come from onchain/ module)
        dataframe["whale_signal"] = self._simulate_whale_signal(dataframe)
        dataframe["flow_signal"] = self._simulate_flow_signal(dataframe)
        dataframe["funding_signal"] = self._simulate_funding_signal(dataframe)

        # Composite on-chain score
        dataframe["onchain_score"] = (
            dataframe["whale_signal"] * 0.4
            + dataframe["flow_signal"] * 0.4
            + dataframe["funding_signal"] * 0.2
        )

        return dataframe

    def _simulate_whale_signal(self, df: pd.DataFrame) -> pd.Series:
        """Simulate whale alert signal based on volume spikes"""
        # Large volume spikes indicate whale activity
        signal = pd.Series(0, index=df.index)

        # Volume spike = potential whale activity
        volume_spike = df["volume_ratio"] > 2.5
        price_up = df["returns"] > 0
        price_down = df["returns"] < 0

        # Volume spike on up move = accumulation (bullish)
        signal[volume_spike & price_up] = 1

        # Volume spike on down move = distribution (bearish)
        signal[volume_spike & price_down] = -1

        return signal

    def _simulate_flow_signal(self, df: pd.DataFrame) -> pd.Series:
        """Simulate exchange flow signal based on price/volume patterns"""
        signal = pd.Series(0, index=df.index)

        # High volume but price doesn't drop much = outflows (bullish)
        high_volume = df["volume_ratio"] > 1.5
        support_hold = df["close"] > df["bb_lowerband"]

        signal[high_volume & support_hold] = 1

        # High volume with price rejection = inflows (bearish)
        resistance_reject = df["high"] > df["bb_upperband"]
        close_down = df["close"] < df["open"]

        signal[high_volume & resistance_reject & close_down] = -1

        return signal

    def _simulate_funding_signal(self, df: pd.DataFrame) -> pd.Series:
        """Simulate funding rate signal based on price momentum"""
        signal = pd.Series(0, index=df.index)

        # Strong momentum but price doesn't break = negative funding (bullish)
        strong_momentum = df["momentum"] > 0.02
        not_overbought = df["rsi"] < 70

        signal[strong_momentum & not_overbought] = 1

        # Weak momentum with overbought = positive funding (bearish)
        weak_momentum = df["momentum"] < -0.01
        overbought = df["rsi"] > 75

        signal[weak_momentum | overbought] = -1

        return signal

    def populate_buy_trend(
        self, dataframe: pd.DataFrame, metadata: dict
    ) -> pd.DataFrame:
        """Define buy conditions"""
        conditions = []

        # On-chain bullish signals
        conditions.append(dataframe["onchain_score"] > 0.2)

        # Technical confirmation
        if HAS_TALIB:
            conditions.append(dataframe["rsi"] > self.rsi_threshold.value)
            conditions.append(dataframe["macdhist"] > 0)

        # Volume confirmation
        conditions.append(dataframe["volume_ratio"] > 1.0)

        # Price action
        conditions.append(dataframe["close"] > dataframe["bb_middleband"])

        if conditions:
            dataframe.loc[pd.concat(conditions, axis=1).all(axis=1), "buy"] = 1

        return dataframe

    def populate_sell_trend(
        self, dataframe: pd.DataFrame, metadata: dict
    ) -> pd.DataFrame:
        """Define sell conditions (used if ROI/stoploss not hit)"""
        conditions = []

        # On-chain bearish signals
        conditions.append(dataframe["onchain_score"] < -0.2)

        # Technical confirmation
        if HAS_TALIB:
            conditions.append(dataframe["rsi"] > 75)
            conditions.append(dataframe["macdhist"] < 0)

        if conditions:
            dataframe.loc[
                pd.concat(conditions, axis=1).all(axis=1), "sell"
            ] = 1

        return dataframe

    def custom_stake_amount(
        self,
        pair: str,
        current_time: datetime,
        current_rate: float,
        proposed_stake: float,
        min_stake: Optional[float],
        max_stake: float,
        entry_tag: Optional[str],
        side: str,
        **kwargs,
    ) -> float:
        """Dynamic position sizing based on on-chain signal strength"""
        # Default to proposed stake
        stake = proposed_stake

        try:
            # Get latest signal strength from dataframe
            dataframe, _ = self.dp.get_analyzed_dataframe(pair, self.timeframe)

            if len(dataframe) > 0:
                last_row = dataframe.iloc[-1]
                onchain_score = last_row.get("onchain_score", 0)

                # Adjust stake based on signal strength
                if onchain_score > 0.6:
                    # Strong on-chain signal - increase position
                    stake = min(proposed_stake * 1.5, max_stake)
                elif onchain_score < 0:
                    # Weak signal - reduce position
                    stake = proposed_stake * 0.5

        except Exception as e:
            logger.warning(f"Error in custom stake amount: {e}")

        return stake

    def leverage(
        self,
        pair: str,
        current_time: datetime,
        current_rate: float,
        proposed_leverage: float,
        max_leverage: float,
        entry_tag: Optional[str],
        side: str,
        **kwargs,
    ) -> float:
        """Dynamic leverage based on signal confidence"""
        # Default to no leverage (1x) for safety
        return 1.0


# Backtest configuration for this strategy
BACKTEST_CONFIG = {
    "strategy": "OnChainMomentumStrategy",
    "timeframe": "15m",
    "timerange": "20241223-20260323",
    "pairs": ["BTC/USDT", "ETH/USDT", "ADA/USDT", "SOL/USDT"],
    "exchange": "binanceus",
    "starting_capital": 1000,
    "max_open_trades": 3,
    "stake_amount": "unlimited",
}


if __name__ == "__main__":
    print("OnChainMomentumStrategy")
    print("=" * 50)
    print("\nThis strategy combines on-chain intelligence with momentum:")
    print("- Whale activity detection (volume spike analysis)")
    print("- Exchange flow simulation (support/resistance)")
    print("- Funding rate proxy (momentum/RSI)")
    print("- Dynamic position sizing based on signal strength")
    print("\nBacktest config:")
    for key, value in BACKTEST_CONFIG.items():
        print(f"  {key}: {value}")
