# strategies/crypto/AGENTS.md

## Strategy Implementation Guide

**Generated:** 2026-03-24  
**Project:** Money-Printer Freqtrade Strategies (Freqtrade 2026.2)

---

## 1. Strategy Implementation Pattern (IStrategy Inheritance)

All strategies inherit from `IStrategy` and define core Freqtrade interface attributes:

```python
from freqtrade.strategy import IStrategy

class MyStrategy(IStrategy):
    INTERFACE_VERSION = 3

    # Timeframe for the strategy
    timeframe = "15m"

    # Spot only (no shorting)
    can_short: bool = False

    # Minimal ROI table (minutes -> profit ratio)
    minimal_roi = {
        "120": 0.005,  # After 2h: 0.5% profit target
        "30": 0.015,   # After 30m: 1.5% profit target
        "0": 0.03,     # Immediate: 3% profit target
    }

    # Stoploss as negative decimal
    stoploss = -0.05

    # Trailing stop configuration
    trailing_stop = False

    # Process only new candles (performance optimization)
    process_only_new_candles = True

    # Candles needed before valid signals
    startup_candle_count: int = 30
```

---

## 2. Strategy Naming Convention

Strategies follow PascalCase `{Name}Strategy.py`:

```
strategies/crypto/
├── BollingerBounceStrategy.py    # ✅ Correct
├── SupertrendMomentumStrategy.py # ✅ Correct
├── MTFStrategy.py               # ✅ Correct
├── RSI_MACD_Strategy.py         # ❌ Wrong (use CamelCase)
├── rsi_macd.py                  # ❌ Wrong (must be PascalCase)
```

---

## 3. Mandatory Header Template with Imports

Every strategy file must include this exact header structure:

```python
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
```

---

## 4. Hyperopt Parameter Convention

**CRITICAL RULE: Only optimize thresholds, not expensive indicator parameters.**

### Recommended: Threshold Parameters Only

```python
# ✅ GOOD: Optimize thresholds, not indicator periods
buy_rsi_threshold = IntParameter(20, 45, default=35, space="buy")
buy_bb_width_min = DecimalParameter(0.01, 0.10, default=0.05, decimals=2, space="buy")
sell_rsi = IntParameter(60, 90, default=70, space="sell")
```

---

## 5. Entry/Exit Patterns with Volume Filters

### Standard Entry Pattern

```python
def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
    conditions = [
        # Indicator condition 1
        qtpylib.crossed_below(dataframe["close"], dataframe["bb_lowerband"]),
        # Indicator condition 2
        (dataframe["rsi"] < self.buy_rsi_threshold.value),
        # Volume filter (ALWAYS required)
        (dataframe["volume"] > 0),
    ]

    dataframe.loc[
        reduce(lambda x, y: x & y, conditions),
        "enter_long",
    ] = 1

    return dataframe
```

---

## 6. Multi-Timeframe Strategy Pattern with @informative Decorator

```python
from freqtrade.strategy import informative

class MTFStrategy(IStrategy):
    timeframe = "15m"  # Trading timeframe
    
    # 4h regime filter
    @informative("4h")
    def populate_indicators_4h(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe["ema_21"] = ta.EMA(dataframe, timeperiod=21)
        dataframe["ema_50"] = ta.EMA(dataframe, timeperiod=50)
        return dataframe
```

---

## 7. Mixin Pattern (TelegramAlertsMixin, OnChainSignalMixin)

### Mixin Directory Structure

```
strategies/
├── mixins/
│   ├── __init__.py           # Empty
│   ├── telegram_alerts.py    # TelegramAlertsMixin
│   └── onchain_signals.py    # OnChainSignalMixin
```

### TelegramAlertsMixin

Provides formatted trade notifications:

```python
from strategies.mixins.telegram_alerts import TelegramAlertsMixin

class MyStrategy(TelegramAlertsMixin, IStrategy):
    def notify(self, pair, price, rsi, direction):
        message = f"📊 Entry Signal | {pair}\nRSI: {rsi:.1f}"
        self.dp.send_msg(message)
```

---

## 8. Graceful Import Degradation Pattern

**CRITICAL: Never let a missing import crash the strategy.**

```python
try:
    from strategies.mixins.onchain_signals import OnChainSignalMixin
    ONCHAIN_AVAILABLE = True
except ImportError:
    ONCHAIN_AVAILABLE = False
    # Dummy mixin if not available
    class OnChainSignalMixin:
        use_onchain_signals = False
```

---

## Quick Reference: Strategy Template

```python
# pragma pylint: disable=missing-docstring, invalid-name, pointless-string-statement
# flake8: noqa: F401
# isort: skip_file
from functools import reduce
import numpy as np
import pandas as pd
from pandas import DataFrame

from freqtrade.strategy import (
    IStrategy,
    informative,
    IntParameter,
    DecimalParameter,
)

import talib.abstract as ta
from technical import qtpylib


class NewStrategy(IStrategy):
    INTERFACE_VERSION = 3
    timeframe = "15m"
    can_short: bool = False

    minimal_roi = {
        "120": 0.005,
        "30": 0.015,
        "0": 0.03,
    }

    stoploss = -0.05
    trailing_stop = False
    process_only_new_candles = True
    startup_candle_count: int = 30

    # Hyperopt parameters (thresholds only)
    buy_threshold = IntParameter(20, 45, default=35, space="buy")
    sell_threshold = IntParameter(60, 90, default=70, space="sell")

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe["rsi"] = ta.RSI(dataframe, timeperiod=14)
        return dataframe

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe.loc[
            (
                (dataframe["rsi"] < self.buy_threshold.value)
                & (dataframe["volume"] > 0)
            ),
            "enter_long",
        ] = 1
        return dataframe

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe.loc[
            (
                (dataframe["rsi"] > self.sell_threshold.value)
                & (dataframe["volume"] > 0)
            ),
            "exit_long",
        ] = 1
        return dataframe
```

---

## Related Documentation

| Document | Location |
|----------|----------|
| Root AGENTS.md | `../AGENTS.md` |
| Script patterns | `../scripts/AGENTS.md` |
| Config system | `../config/AGENTS.md` |
