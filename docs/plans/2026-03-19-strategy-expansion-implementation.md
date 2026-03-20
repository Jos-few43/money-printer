# Strategy Expansion Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Build 3 new trading strategies (EMATrend, DonchianBreakout, SupertrendMomentum), fix run-paper.sh for multi-strategy support, then hyperopt and walk-forward validate each.

**Architecture:** Each strategy is a Freqtrade IStrategy subclass using TA-Lib indicators. Strategies are built sequentially. Each gets 300-epoch hyperopt + 3-window walk-forward validation. Paper trading runs as separate Freqtrade instances with strategy-specific PID/log files.

**Tech Stack:** Freqtrade 2026.2, TA-Lib, technical (qtpylib), Python 3.12, bash scripts

---

### Task 1: Fix run-paper.sh for multi-strategy support

The current script hardcodes PID and log file paths, so only one paper trader can run at a time. Make them strategy-specific.

**Files:**
- Modify: `scripts/run-paper.sh:20-21`

**Step 1: Update PID_FILE and LOG_FILE to include strategy name**

Change lines 20-21 from:
```bash
PID_FILE="$BASE_DIR/user_data/.paper-trader.pid"
LOG_FILE="$BASE_DIR/user_data/paper-trader.log"
```
To:
```bash
PID_FILE="$BASE_DIR/user_data/.paper-${STRATEGY}.pid"
LOG_FILE="$BASE_DIR/user_data/paper-${STRATEGY}.log"
```

**Step 2: Verify the existing BollingerBounce paper trader still works**

The currently running paper trader (PID 373412) uses the old PID file name. We need to migrate it:

```bash
# Check it's still running
kill -0 373412 2>/dev/null && echo "Still running"
# Move the PID file to the new name
mv user_data/.paper-trader.pid user_data/.paper-BollingerBounceStrategy.pid
# Move the log file
mv user_data/paper-trader.log user_data/paper-BollingerBounceStrategy.log
```

**Step 3: Test status works with new naming**

Run inside finops-dev container:
```bash
distrobox enter finops-dev -- bash scripts/run-paper.sh status BollingerBounceStrategy
```
Expected: Shows RUNNING with PID 373412 and any P&L data.

**Step 4: Commit**

```bash
git add scripts/run-paper.sh
git commit -m "fix(paper): use strategy-specific PID and log files

Enables multiple paper traders to run concurrently, each with
their own PID file and log file keyed by strategy name."
```

---

### Task 2: Build EMATrendStrategy

**Files:**
- Create: `strategies/crypto/EMATrendStrategy.py`

**Step 1: Create the strategy file**

```python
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
    informative,
    BooleanParameter,
    CategoricalParameter,
    DecimalParameter,
    IntParameter,
    RealParameter,
    timeframe_to_minutes,
    timeframe_to_next_date,
    timeframe_to_prev_date,
    merge_informative_pair,
    stoploss_from_absolute,
    stoploss_from_open,
    AnnotationType,
)

import talib.abstract as ta
from technical import qtpylib


class EMATrendStrategy(IStrategy):
    """
    EMA Trend-Following Strategy.

    Entry: Fast EMA crosses above Slow EMA AND ADX > threshold.
    Exit: Fast EMA crosses below Slow EMA OR ADX drops below 20.

    Timeframe: 1h
    """
    INTERFACE_VERSION = 3
    timeframe = "1h"
    can_short: bool = False

    minimal_roi = {
        "360": 0.005,
        "120": 0.02,
        "60": 0.03,
        "0": 0.05,
    }

    stoploss = -0.08
    trailing_stop = True
    trailing_stop_positive = 0.02
    trailing_stop_positive_offset = 0.04
    trailing_only_offset_is_reached = True

    process_only_new_candles = True
    use_exit_signal = True
    exit_profit_only = False
    ignore_roi_if_entry_signal = False

    # EMA 21 needs ~30 candles to stabilize; ADX 14 needs ~20.
    startup_candle_count: int = 40

    # Hyperopt parameters
    buy_fast_ema = IntParameter(5, 15, default=8, space="buy")
    buy_slow_ema = IntParameter(15, 50, default=21, space="buy")
    buy_adx_threshold = IntParameter(20, 35, default=25, space="buy")

    def informative_pairs(self):
        return []

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        # EMA range — compute all possible periods for hyperopt
        for period in range(5, 51):
            dataframe[f"ema_{period}"] = ta.EMA(dataframe, timeperiod=period)

        # ADX (period=14)
        dataframe["adx"] = ta.ADX(dataframe, timeperiod=14)

        return dataframe

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        fast_ema = dataframe[f"ema_{self.buy_fast_ema.value}"]
        slow_ema = dataframe[f"ema_{self.buy_slow_ema.value}"]

        dataframe.loc[
            (
                # Fast EMA crosses above Slow EMA (trend entry)
                qtpylib.crossed_above(fast_ema, slow_ema) &
                # ADX confirms trend strength
                (dataframe["adx"] > self.buy_adx_threshold.value) &
                (dataframe["volume"] > 0)
            ),
            "enter_long",
        ] = 1

        return dataframe

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        fast_ema = dataframe[f"ema_{self.buy_fast_ema.value}"]
        slow_ema = dataframe[f"ema_{self.buy_slow_ema.value}"]

        dataframe.loc[
            (
                # Fast EMA crosses below Slow EMA (trend reversal)
                qtpylib.crossed_below(fast_ema, slow_ema) |
                # ADX drops — trend weakening
                (dataframe["adx"] < 20)
            ) &
            (dataframe["volume"] > 0),
            "exit_long",
        ] = 1

        return dataframe
```

**Step 2: Verify the strategy loads**

Run inside finops-dev container:
```bash
distrobox enter finops-dev -- bash -c 'source /opt/finops/venv/bin/activate && freqtrade test-pairlist --config config/exchanges/binanceus.json --config config/tiers/starter.json --config config/pairlist/spot-top10.json --strategy EMATrendStrategy --strategy-path strategies/crypto 2>&1 | head -5'
```
Expected: No import errors. Shows pairlist output.

**Step 3: Commit**

```bash
git add strategies/crypto/EMATrendStrategy.py
git commit -m "feat(strategy): add EMATrendStrategy (1h EMA crossover + ADX)"
```

---

### Task 3: Build DonchianBreakoutStrategy

**Files:**
- Create: `strategies/crypto/DonchianBreakoutStrategy.py`

**Step 1: Create the strategy file**

```python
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
    informative,
    BooleanParameter,
    CategoricalParameter,
    DecimalParameter,
    IntParameter,
    RealParameter,
    timeframe_to_minutes,
    timeframe_to_next_date,
    timeframe_to_prev_date,
    merge_informative_pair,
    stoploss_from_absolute,
    stoploss_from_open,
    AnnotationType,
)

import talib.abstract as ta
from technical import qtpylib


class DonchianBreakoutStrategy(IStrategy):
    """
    Donchian Channel Breakout Strategy.

    Entry: Close > highest high of N periods AND ADX > threshold AND volume spike.
    Exit: Close < lowest low of M periods (shorter exit channel).

    Timeframe: 4h
    """
    INTERFACE_VERSION = 3
    timeframe = "4h"
    can_short: bool = False

    minimal_roi = {
        "720": 0.005,
        "360": 0.02,
        "120": 0.04,
        "0": 0.08,
    }

    stoploss = -0.10
    trailing_stop = True
    trailing_stop_positive = 0.03
    trailing_stop_positive_offset = 0.05
    trailing_only_offset_is_reached = True

    process_only_new_candles = True
    use_exit_signal = True
    exit_profit_only = False
    ignore_roi_if_entry_signal = False

    # Donchian channel 30 periods at 4h = 5 days. Need buffer.
    startup_candle_count: int = 40

    # Hyperopt parameters
    buy_channel_length = IntParameter(10, 30, default=20, space="buy")
    sell_channel_length = IntParameter(5, 15, default=10, space="sell")
    buy_adx_threshold = IntParameter(15, 30, default=20, space="buy")
    buy_volume_factor = DecimalParameter(1.0, 3.0, default=1.5, decimals=1, space="buy")

    def informative_pairs(self):
        return []

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        # Donchian channels — compute for all possible lengths
        for length in range(5, 31):
            dataframe[f"dc_upper_{length}"] = dataframe["high"].rolling(window=length).max()
            dataframe[f"dc_lower_{length}"] = dataframe["low"].rolling(window=length).min()

        # ADX
        dataframe["adx"] = ta.ADX(dataframe, timeperiod=14)

        # Volume SMA for spike detection
        dataframe["volume_sma"] = dataframe["volume"].rolling(window=20).mean()

        return dataframe

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        upper = dataframe[f"dc_upper_{self.buy_channel_length.value}"]

        dataframe.loc[
            (
                # Price breaks above Donchian upper channel
                (dataframe["close"] > upper.shift(1)) &
                # ADX confirms trending conditions
                (dataframe["adx"] > self.buy_adx_threshold.value) &
                # Volume spike confirmation
                (dataframe["volume"] > dataframe["volume_sma"] * self.buy_volume_factor.value) &
                (dataframe["volume"] > 0)
            ),
            "enter_long",
        ] = 1

        return dataframe

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        lower = dataframe[f"dc_lower_{self.sell_channel_length.value}"]

        dataframe.loc[
            (
                # Price breaks below shorter exit channel
                (dataframe["close"] < lower.shift(1))
            ) &
            (dataframe["volume"] > 0),
            "exit_long",
        ] = 1

        return dataframe
```

**Step 2: Verify the strategy loads**

Run inside finops-dev container:
```bash
distrobox enter finops-dev -- bash -c 'source /opt/finops/venv/bin/activate && freqtrade test-pairlist --config config/exchanges/binanceus.json --config config/tiers/starter.json --config config/pairlist/spot-top10.json --strategy DonchianBreakoutStrategy --strategy-path strategies/crypto 2>&1 | head -5'
```
Expected: No import errors.

**Step 3: Commit**

```bash
git add strategies/crypto/DonchianBreakoutStrategy.py
git commit -m "feat(strategy): add DonchianBreakoutStrategy (4h channel breakout + ADX + volume)"
```

---

### Task 4: Build SupertrendMomentumStrategy

**Files:**
- Create: `strategies/crypto/SupertrendMomentumStrategy.py`

**Step 1: Create the strategy file**

```python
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
    informative,
    BooleanParameter,
    CategoricalParameter,
    DecimalParameter,
    IntParameter,
    RealParameter,
    timeframe_to_minutes,
    timeframe_to_next_date,
    timeframe_to_prev_date,
    merge_informative_pair,
    stoploss_from_absolute,
    stoploss_from_open,
    AnnotationType,
)

import talib.abstract as ta
from technical import qtpylib


def supertrend(dataframe: DataFrame, period: int, multiplier: float) -> DataFrame:
    """Calculate Supertrend indicator."""
    atr = ta.ATR(dataframe, timeperiod=period)

    hl2 = (dataframe["high"] + dataframe["low"]) / 2
    upper_band = hl2 + (multiplier * atr)
    lower_band = hl2 - (multiplier * atr)

    st = pd.Series(index=dataframe.index, dtype=float)
    direction = pd.Series(index=dataframe.index, dtype=int)

    st.iloc[0] = upper_band.iloc[0]
    direction.iloc[0] = 1

    for i in range(1, len(dataframe)):
        if dataframe["close"].iloc[i] > st.iloc[i - 1]:
            # Bullish
            st.iloc[i] = max(lower_band.iloc[i], st.iloc[i - 1]) if direction.iloc[i - 1] == -1 else lower_band.iloc[i]
            direction.iloc[i] = -1
        else:
            # Bearish
            st.iloc[i] = min(upper_band.iloc[i], st.iloc[i - 1]) if direction.iloc[i - 1] == 1 else upper_band.iloc[i]
            direction.iloc[i] = 1

    return pd.DataFrame({"supertrend": st, "direction": direction}, index=dataframe.index)


class SupertrendMomentumStrategy(IStrategy):
    """
    Supertrend Momentum Strategy.

    Entry: Price crosses above Supertrend line AND RSI > threshold.
    Exit: Price crosses below Supertrend line OR RSI < exit threshold.

    Timeframe: 1h
    """
    INTERFACE_VERSION = 3
    timeframe = "1h"
    can_short: bool = False

    minimal_roi = {
        "360": 0.005,
        "120": 0.02,
        "60": 0.03,
        "0": 0.05,
    }

    stoploss = -0.08
    trailing_stop = True
    trailing_stop_positive = 0.02
    trailing_stop_positive_offset = 0.04
    trailing_only_offset_is_reached = True

    process_only_new_candles = True
    use_exit_signal = True
    exit_profit_only = False
    ignore_roi_if_entry_signal = False

    # Supertrend period 20 + ATR needs buffer.
    startup_candle_count: int = 40

    # Hyperopt parameters
    buy_supertrend_period = IntParameter(7, 20, default=10, space="buy")
    buy_supertrend_multiplier = DecimalParameter(1.5, 4.0, default=3.0, decimals=1, space="buy")
    buy_rsi_threshold = IntParameter(45, 60, default=50, space="buy")
    sell_rsi_threshold = IntParameter(30, 45, default=40, space="sell")

    def informative_pairs(self):
        return []

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        # Precompute supertrend for all period/multiplier combos would be expensive.
        # Instead, compute a single default; hyperopt will re-run populate_indicators
        # each evaluation with updated parameter values.
        st = supertrend(dataframe, self.buy_supertrend_period.value, self.buy_supertrend_multiplier.value)
        dataframe["supertrend"] = st["supertrend"]
        dataframe["st_direction"] = st["direction"]

        # RSI
        dataframe["rsi"] = ta.RSI(dataframe, timeperiod=14)

        return dataframe

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe.loc[
            (
                # Supertrend flips bullish (direction goes from 1 to -1)
                (dataframe["st_direction"] == -1) &
                (dataframe["st_direction"].shift(1) == 1) &
                # RSI momentum confirmation
                (dataframe["rsi"] > self.buy_rsi_threshold.value) &
                (dataframe["volume"] > 0)
            ),
            "enter_long",
        ] = 1

        return dataframe

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe.loc[
            (
                # Supertrend flips bearish (direction goes from -1 to 1)
                (
                    (dataframe["st_direction"] == 1) &
                    (dataframe["st_direction"].shift(1) == -1)
                ) |
                # RSI momentum fading
                (dataframe["rsi"] < self.sell_rsi_threshold.value)
            ) &
            (dataframe["volume"] > 0),
            "exit_long",
        ] = 1

        return dataframe
```

**Step 2: Verify the strategy loads**

Run inside finops-dev container:
```bash
distrobox enter finops-dev -- bash -c 'source /opt/finops/venv/bin/activate && freqtrade test-pairlist --config config/exchanges/binanceus.json --config config/tiers/starter.json --config config/pairlist/spot-top10.json --strategy SupertrendMomentumStrategy --strategy-path strategies/crypto 2>&1 | head -5'
```
Expected: No import errors.

**Step 3: Commit**

```bash
git add strategies/crypto/SupertrendMomentumStrategy.py
git commit -m "feat(strategy): add SupertrendMomentumStrategy (1h ATR Supertrend + RSI)"
```

---

### Task 5: Download data and run hyperopt for all 3 strategies

Data download covers all timeframes already. Then run hyperopt sequentially (Freqtrade doesn't allow concurrent hyperopts).

**Step 1: Download fresh data (if not recent)**

```bash
distrobox enter finops-dev -- bash scripts/download-data.sh binanceus spot-top10 180
```

**Step 2: Hyperopt EMATrendStrategy (300 epochs)**

```bash
distrobox enter finops-dev -- bash scripts/run-hyperopt.sh EMATrendStrategy binanceus starter 300
```

After hyperopt completes, export best params:
```bash
distrobox enter finops-dev -- bash -c 'source /opt/finops/venv/bin/activate && freqtrade hyperopt-show --best --no-header --config config/exchanges/binanceus.json --config config/tiers/starter.json --config config/pairlist/spot-top10.json --config config/backtest/full-6mo.json --strategy EMATrendStrategy --strategy-path strategies/crypto --export-filename strategies/crypto/EMATrendStrategy.json'
```

**Step 3: Hyperopt DonchianBreakoutStrategy (300 epochs)**

```bash
distrobox enter finops-dev -- bash scripts/run-hyperopt.sh DonchianBreakoutStrategy binanceus starter 300
```

Export best params:
```bash
distrobox enter finops-dev -- bash -c 'source /opt/finops/venv/bin/activate && freqtrade hyperopt-show --best --no-header --config config/exchanges/binanceus.json --config config/tiers/starter.json --config config/pairlist/spot-top10.json --config config/backtest/full-6mo.json --strategy DonchianBreakoutStrategy --strategy-path strategies/crypto --export-filename strategies/crypto/DonchianBreakoutStrategy.json'
```

**Step 4: Hyperopt SupertrendMomentumStrategy (300 epochs)**

```bash
distrobox enter finops-dev -- bash scripts/run-hyperopt.sh SupertrendMomentumStrategy binanceus starter 300
```

Export best params:
```bash
distrobox enter finops-dev -- bash -c 'source /opt/finops/venv/bin/activate && freqtrade hyperopt-show --best --no-header --config config/exchanges/binanceus.json --config config/tiers/starter.json --config config/pairlist/spot-top10.json --config config/backtest/full-6mo.json --strategy SupertrendMomentumStrategy --strategy-path strategies/crypto --export-filename strategies/crypto/SupertrendMomentumStrategy.json'
```

**Step 5: Commit optimized params**

```bash
git add strategies/crypto/EMATrendStrategy.json strategies/crypto/DonchianBreakoutStrategy.json strategies/crypto/SupertrendMomentumStrategy.json
git commit -m "perf(strategy): add hyperopt-optimized params for 3 new strategies"
```

---

### Task 6: Walk-forward validate all 3 strategies

Run walk-forward validation. Only strategies that pass (profitable in 2+ of 3 windows) proceed to paper trading.

**Step 1: Run walk-forward**

```bash
distrobox enter finops-dev -- bash -c 'source /opt/finops/venv/bin/activate && bash scripts/walk-forward.sh binanceus starter 100'
```

Note: This runs ALL strategies in `strategies/crypto/` including the existing ones. Only look at results for the 3 new strategies.

**Step 2: Record results**

Read the summary file:
```bash
cat user_data/walk-forward/summary-*.txt | tail -1
```

Then update `docs/plans/2026-03-19-strategy-expansion-design.md` with results table.

**Step 3: Delete param files for any strategies that FAIL walk-forward**

If a strategy is unprofitable in 2+ windows, remove its `.json` param file:
```bash
rm strategies/crypto/<FailedStrategy>.json
```

**Step 4: Commit**

```bash
git add docs/plans/2026-03-19-strategy-expansion-design.md
git add -u strategies/crypto/  # catches any deleted .json files
git commit -m "docs: record walk-forward results for new strategies"
```

---

### Task 7: Start paper trading for passing strategies

Start a separate paper trader for each strategy that passed walk-forward.

**Step 1: Start paper traders**

For each passing strategy (example assumes all 3 pass — skip any that failed):
```bash
distrobox enter finops-dev -- bash scripts/run-paper.sh start EMATrendStrategy binanceus starter spot-top10
distrobox enter finops-dev -- bash scripts/run-paper.sh start DonchianBreakoutStrategy binanceus starter spot-top10
distrobox enter finops-dev -- bash scripts/run-paper.sh start SupertrendMomentumStrategy binanceus starter spot-top10
```

**Step 2: Verify all are running**

```bash
distrobox enter finops-dev -- bash scripts/run-paper.sh status EMATrendStrategy
distrobox enter finops-dev -- bash scripts/run-paper.sh status DonchianBreakoutStrategy
distrobox enter finops-dev -- bash scripts/run-paper.sh status SupertrendMomentumStrategy
distrobox enter finops-dev -- bash scripts/run-paper.sh status BollingerBounceStrategy
```

Expected: All show RUNNING with different PIDs.

**Step 3: Update roadmap**

Update `docs/plans/2026-03-19-live-readiness-roadmap.md`:
- Add new strategies to Phase 2 tracking
- Note paper trading start dates
- Add to decision log

**Step 4: Commit and push**

```bash
git add docs/plans/
git commit -m "docs: update roadmap with new strategy paper trading"
git push origin main
```
