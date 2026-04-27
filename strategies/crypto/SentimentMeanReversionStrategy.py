"""
SentimentMeanReversionStrategy - Sentiment-based mean reversion
"""

import numpy as np
import pandas as pd
from datetime import datetime
import logging

try:
    from freqtrade.strategy import IStrategy, DecimalParameter, IntParameter

    HAS_FREQTRADE = True
except ImportError:
    HAS_FREQTRADE = False
    IStrategy = object

try:
    import talib.abstract as ta

    HAS_TALIB = True
except ImportError:
    HAS_TALIB = False

logger = logging.getLogger(__name__)


class SentimentMeanReversionStrategy(IStrategy):
    INTERFACE_VERSION = 3

    timeframe = "1h"

    stoploss = -0.06
    minimal_roi = {"0": 0.12, "60": 0.06, "120": 0.03, "240": 0.01}

    trailing_stop = True
    trailing_stop_positive = 0.02
    trailing_stop_positive_offset = 0.04

    bb_period = IntParameter(15, 25, default=20, space="buy")
    bb_std = DecimalParameter(1.5, 2.5, default=2.0, decimals=1, space="buy")
    rsi_period = IntParameter(10, 20, default=14, space="buy")
    rsi_oversold = IntParameter(25, 40, default=30, space="buy")
    rsi_overbought = IntParameter(60, 80, default=70, space="buy")

    sentiment_threshold = DecimalParameter(
        -0.5, 0.5, default=0.0, decimals=2, space="buy"
    )
    fear_greed_threshold = IntParameter(20, 40, default=25, space="buy")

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

    def populate_indicators(
        self, dataframe: pd.DataFrame, metadata: dict
    ) -> pd.DataFrame:
        if not HAS_TALIB:
            return dataframe

        bollinger = ta.BBANDS(
            dataframe,
            timeperiod=self.bb_period.value,
            nbdevup=self.bb_std.value,
            nbdevdn=self.bb_std.value,
        )
        dataframe["bb_upperband"] = bollinger["upperband"]
        dataframe["bb_middleband"] = bollinger["middleband"]
        dataframe["bb_lowerband"] = bollinger["lowerband"]
        dataframe["bb_width"] = (
            dataframe["bb_upperband"] - dataframe["bb_lowerband"]
        ) / dataframe["bb_middleband"]

        dataframe["rsi"] = ta.RSI(dataframe, timeperiod=self.rsi_period.value)

        stoch = ta.STOCH(dataframe)
        dataframe["slowk"] = stoch["slowk"]
        dataframe["slowd"] = stoch["slowd"]

        dataframe["atr"] = ta.ATR(dataframe, timeperiod=14)

        dataframe["returns"] = dataframe["close"].pct_change()
        dataframe["volatility"] = dataframe["returns"].rolling(
            window=20
        ).std() * np.sqrt(365)

        dataframe["sentiment_score"] = self._simulate_sentiment(dataframe)
        dataframe["fear_greed_index"] = self._simulate_fear_greed(dataframe)

        return dataframe

    def _simulate_sentiment(self, df: pd.DataFrame) -> pd.Series:
        score = pd.Series(0.0, index=df.index)

        price_change = df["returns"].rolling(window=24).mean()
        volatility = df["returns"].rolling(window=24).std()

        score = np.where(
            (price_change < -0.02) & (volatility > volatility.quantile(0.8)),
            -0.8,
            np.where(
                (price_change > 0.02)
                & (volatility < volatility.quantile(0.3)),
                0.6,
                0.0,
            ),
        )

        return pd.Series(score, index=df.index)

    def _simulate_fear_greed(self, df: pd.DataFrame) -> pd.Series:
        index = pd.Series(50, index=df.index)

        returns_7d = df["close"].pct_change(periods=7 * 24)
        volatility = df["returns"].rolling(window=24).std()

        index += np.where(returns_7d > 0.1, 20, 0)
        index += np.where(returns_7d < -0.1, -20, 0)
        index += np.where(volatility > volatility.quantile(0.9), -10, 0)

        return index.clip(0, 100)

    def populate_buy_trend(
        self, dataframe: pd.DataFrame, metadata: dict
    ) -> pd.DataFrame:
        conditions = []

        conditions.append(dataframe["close"] < dataframe["bb_lowerband"])
        conditions.append(dataframe["rsi"] < self.rsi_oversold.value)
        conditions.append(
            dataframe["fear_greed_index"] < self.fear_greed_threshold.value
        )
        conditions.append(dataframe["sentiment_score"] < -0.3)

        if HAS_TALIB:
            conditions.append(dataframe["slowk"] < 20)
            conditions.append(dataframe["slowd"] < 20)

        if conditions:
            dataframe.loc[pd.concat(conditions, axis=1).all(axis=1), "buy"] = 1

        return dataframe

    def populate_sell_trend(
        self, dataframe: pd.DataFrame, metadata: dict
    ) -> pd.DataFrame:
        conditions = []

        conditions.append(dataframe["close"] > dataframe["bb_upperband"])
        conditions.append(dataframe["rsi"] > self.rsi_overbought.value)
        conditions.append(dataframe["fear_greed_index"] > 75)

        if HAS_TALIB:
            conditions.append(dataframe["slowk"] > 80)
            conditions.append(dataframe["slowd"] > 80)

        if conditions:
            dataframe.loc[
                pd.concat(conditions, axis=1).all(axis=1), "sell"
            ] = 1

        return dataframe

    def custom_stoploss(
        self,
        pair: str,
        trade: "Trade",
        current_time: datetime,
        current_rate: float,
        current_profit: float,
        **kwargs,
    ) -> float:
        if current_profit > 0.05:
            return -0.02

        return self.stoploss


if __name__ == "__main__":
    print("SentimentMeanReversionStrategy")
    print("Mean reversion based on sentiment extremes")
