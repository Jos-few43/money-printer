# TTM Squeeze Strategy Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Build a TTM Squeeze Momentum strategy that trades volatility compression breakouts on 1h timeframe.

**Architecture:** Single Freqtrade IStrategy class using `pandas_ta.squeeze(lazybear=True)` for squeeze detection and momentum histogram. Entry on squeeze release with positive momentum; exit on momentum zero-cross or trailing stop. Follows the exact same pattern as `BollingerBounceStrategy.py`.

**Tech Stack:** Freqtrade 2026.2, pandas-ta (`squeeze`), ta-lib, Python 3.x

---

### Task 1: Build TTMSqueezeStrategy

**Files:**
- Create: `strategies/crypto/TTMSqueezeStrategy.py`

**Step 1: Verify pandas_ta squeeze works in the venv**

Run:
```bash
distrobox enter finops-dev -- bash -c 'source /opt/finops/venv/bin/activate && python3 -c "
import pandas as pd, numpy as np
import pandas_ta
# Create sample OHLCV data
np.random.seed(42)
n = 200
close = pd.Series(np.cumsum(np.random.randn(n) * 0.5) + 100)
high = close + abs(np.random.randn(n) * 0.3)
low = close - abs(np.random.randn(n) * 0.3)
df = pandas_ta.squeeze(high, low, close, bb_length=20, bb_std=2.0, kc_length=20, kc_scalar=1.5, mom_length=12, lazybear=True)
print(df.columns.tolist())
print(df.dropna().tail(3))
"'
```
Expected: DataFrame with columns like `SQZ_20_2.0_20_1.5`, `SQZ_ON`, `SQZ_OFF`, `NO_SQZ`. Confirm column naming convention.

**Step 2: Create the strategy file**

Create `strategies/crypto/TTMSqueezeStrategy.py` with the following complete code:

```python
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
import pandas_ta


class TTMSqueezeStrategy(IStrategy):
    """
    TTM Squeeze Momentum Strategy.

    Detects volatility compression (Bollinger Bands inside Keltner Channels)
    and enters on the first candle where the squeeze releases with positive,
    rising momentum.

    Entry: Squeeze was ON previous candle, now OFF, momentum > 0 and rising.
    Exit: Momentum histogram crosses below zero.

    Timeframe: 1h
    """
    INTERFACE_VERSION = 3

    timeframe = "1h"
    can_short: bool = False

    minimal_roi = {
        "120": 0.01,
        "60": 0.02,
        "0": 0.05,
    }

    stoploss = -0.05
    trailing_stop = True
    trailing_stop_positive = 0.02
    trailing_stop_positive_offset = 0.04
    trailing_only_offset_is_reached = True

    process_only_new_candles = True
    use_exit_signal = True
    exit_profit_only = False
    ignore_roi_if_entry_signal = False

    # BB(20) + KC(20) + momentum(12) — need ~30 candles to stabilize
    startup_candle_count: int = 40

    # Hyperopt parameters
    buy_bb_length = IntParameter(15, 25, default=20, space="buy")
    buy_kc_scalar = DecimalParameter(1.0, 2.0, default=1.5, decimals=1, space="buy")
    buy_mom_length = IntParameter(8, 16, default=12, space="buy")

    def informative_pairs(self):
        return []

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        # Compute squeeze for all hyperopt parameter combinations
        for bb_len in range(15, 26):
            for kc_sc in [x / 10 for x in range(10, 21)]:
                for mom_len in range(8, 17):
                    # Only compute the specific combination needed
                    # (hyperopt will iterate; compute all up front)
                    pass

        # Compute squeeze for a range of parameter combos
        # pandas_ta names columns based on params, so we compute all needed combos
        for bb_len in [15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25]:
            for mom_len in [8, 9, 10, 11, 12, 13, 14, 15, 16]:
                for kc_sc_int in [10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20]:
                    kc_sc = kc_sc_int / 10
                    col_prefix = f"sqz_{bb_len}_{kc_sc}_{mom_len}"
                    if col_prefix in dataframe.columns:
                        continue
                    sqz = pandas_ta.squeeze(
                        dataframe["high"], dataframe["low"], dataframe["close"],
                        bb_length=bb_len, bb_std=2.0,
                        kc_length=bb_len,  # KC length matches BB length
                        kc_scalar=kc_sc,
                        mom_length=mom_len,
                        lazybear=True,
                    )
                    # pandas_ta returns columns with long names; rename to our prefix
                    sqz_cols = sqz.columns.tolist()
                    # Column order: SQZ (momentum), SQZ_ON, SQZ_OFF, NO_SQZ
                    dataframe[f"{col_prefix}_mom"] = sqz.iloc[:, 0]
                    dataframe[f"{col_prefix}_on"] = sqz.iloc[:, 1]
                    dataframe[f"{col_prefix}_off"] = sqz.iloc[:, 2]

        return dataframe

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        bb_len = self.buy_bb_length.value
        kc_sc = self.buy_kc_scalar.value
        mom_len = self.buy_mom_length.value
        prefix = f"sqz_{bb_len}_{kc_sc}_{mom_len}"

        dataframe.loc[
            (
                # Squeeze was active on previous candle
                (dataframe[f"{prefix}_on"].shift(1) == 1) &
                # Squeeze releases this candle
                (dataframe[f"{prefix}_off"] == 1) &
                # Momentum is positive
                (dataframe[f"{prefix}_mom"] > 0) &
                # Momentum is rising
                (dataframe[f"{prefix}_mom"] > dataframe[f"{prefix}_mom"].shift(1)) &
                # Volume present
                (dataframe["volume"] > 0)
            ),
            "enter_long",
        ] = 1

        return dataframe

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        bb_len = self.buy_bb_length.value
        kc_sc = self.buy_kc_scalar.value
        mom_len = self.buy_mom_length.value
        prefix = f"sqz_{bb_len}_{kc_sc}_{mom_len}"

        dataframe.loc[
            (
                # Momentum crosses below zero
                (dataframe[f"{prefix}_mom"] < 0) &
                (dataframe[f"{prefix}_mom"].shift(1) >= 0) &
                # Volume present
                (dataframe["volume"] > 0)
            ),
            "exit_long",
        ] = 1

        return dataframe
```

**IMPORTANT NOTE:** The above code computes all 11×11×9 = 1089 parameter combinations in `populate_indicators`. This is the Freqtrade hyperopt pattern — indicators must be precomputed for all param values. However, 1089 squeeze computations per candle batch is too expensive. **Simplify to a fixed set**: compute squeeze only for the default params, and let hyperopt adjust only `buy_kc_scalar` and `buy_mom_length` (keeping `bb_length=20` fixed). This reduces to 11×9 = 99 combos. Or better: fix bb_length=20, compute squeeze for all kc_scalar × mom_length combos.

**REVISED approach:** Actually, the most practical Freqtrade pattern for expensive indicators is to compute only the default params and NOT hyperopt the indicator params — instead, hyperopt only cheap params (entry thresholds, ROI, stoploss, trailing). Use this simplified version instead:

```python
    # Hyperopt parameters — only threshold-based, not indicator computation params
    buy_mom_threshold = DecimalParameter(0.0, 2.0, default=0.0, decimals=1, space="buy")

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        sqz = pandas_ta.squeeze(
            dataframe["high"], dataframe["low"], dataframe["close"],
            bb_length=20, bb_std=2.0, kc_length=20, kc_scalar=1.5,
            mom_length=12, lazybear=True,
        )
        # Rename columns from pandas_ta's verbose naming
        cols = sqz.columns.tolist()
        dataframe["sqz_mom"] = sqz.iloc[:, 0]     # Momentum histogram
        dataframe["sqz_on"] = sqz.iloc[:, 1]      # Squeeze is active
        dataframe["sqz_off"] = sqz.iloc[:, 2]     # Squeeze just released

        return dataframe

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe.loc[
            (
                (dataframe["sqz_on"].shift(1) == 1) &
                (dataframe["sqz_off"] == 1) &
                (dataframe["sqz_mom"] > self.buy_mom_threshold.value) &
                (dataframe["sqz_mom"] > dataframe["sqz_mom"].shift(1)) &
                (dataframe["volume"] > 0)
            ),
            "enter_long",
        ] = 1
        return dataframe
```

Use this simplified version. The squeeze indicator params (BB length, KC scalar, momentum length) are already well-established defaults from John Carter's original work. Hyperopt should optimize the **trading** params (momentum threshold, ROI, stoploss, trailing).

**Step 3: Verify strategy loads**

Run:
```bash
distrobox enter finops-dev -- bash -c 'source /opt/finops/venv/bin/activate && cd /var/home/yish/money-printer && freqtrade test-pairlist --config config/exchanges/binanceus.json --config config/tiers/starter.json --config config/pairlist/spot-top10.json --strategy TTMSqueezeStrategy --strategy-path strategies/crypto 2>&1 | tail -5'
```
Expected: Pairlist output without import/strategy errors.

**Step 4: Commit**

```bash
git add strategies/crypto/TTMSqueezeStrategy.py
git commit -m "feat(strategy): add TTMSqueezeStrategy (volatility compression breakout)"
```

---

### Task 2: Hyperopt TTMSqueezeStrategy

**Files:**
- Uses: `scripts/run-hyperopt.sh`
- Creates: `strategies/crypto/TTMSqueezeStrategy.json` (hyperopt output)

**Step 1: Run hyperopt (300 epochs)**

Run:
```bash
distrobox enter finops-dev -- bash /var/home/yish/money-printer/scripts/run-hyperopt.sh TTMSqueezeStrategy binanceus starter 300
```

This uses `SharpeHyperOptLoss`, trains on 4 months, optimizes buy/sell/roi/stoploss/trailing spaces.

Expected: Completes with best epoch summary showing profit %, trade count, and Sharpe ratio.

**Step 2: Evaluate results**

Check the output for:
- **Minimum 10 trades** — fewer means overfitting risk
- **Positive profit** — at least +5% to be worth continuing
- **Win rate > 40%** — below this, the strategy is guessing

If results are negative or <10 trades, STOP. Do not proceed to walk-forward. Report back.

**Step 3: Verify params exported**

```bash
cat strategies/crypto/TTMSqueezeStrategy.json
```

Expected: JSON file with optimized params.

**Step 4: Commit**

```bash
git add strategies/crypto/TTMSqueezeStrategy.json
git commit -m "perf(strategy): add hyperopt params for TTMSqueeze"
```

---

### Task 3: Walk-forward validate TTMSqueezeStrategy

**Files:**
- Uses: `scripts/walk-forward.sh` (auto-discovers strategies)
- Output: `user_data/walk-forward/TTMSqueezeStrategy/`

**Step 1: Back up optimized params**

```bash
cp strategies/crypto/TTMSqueezeStrategy.json strategies/crypto/TTMSqueezeStrategy.json.bak
```

**Step 2: Run walk-forward (3 windows, 100 epochs each)**

Run walk-forward for just this strategy (inline script to avoid re-running all strategies):

```bash
distrobox enter finops-dev -- bash -c '
source /opt/finops/venv/bin/activate
BASE_DIR="/var/home/yish/money-printer"
STRATEGY="TTMSqueezeStrategy"
STRATEGY_PATH="$BASE_DIR/strategies/crypto"
EXCHANGE_CFG="$BASE_DIR/config/exchanges/binanceus.json"
TIER_CFG="$BASE_DIR/config/tiers/starter.json"
PAIRLIST_CFG="$BASE_DIR/config/pairlist/spot-top10.json"
BACKTEST_CFG="$BASE_DIR/config/backtest/full-6mo.json"
WF_DIR="$BASE_DIR/user_data/walk-forward"

declare -A WINDOWS
WINDOWS[1_train]="20250919-20251218"
WINDOWS[1_test]="20251219-20260118"
WINDOWS[2_train]="20251019-20260118"
WINDOWS[2_test]="20260119-20260218"
WINDOWS[3_train]="20251119-20260218"
WINDOWS[3_test]="20260219-20260319"

for WINDOW_NUM in 1 2 3; do
    TRAIN_RANGE="${WINDOWS[${WINDOW_NUM}_train]}"
    TEST_RANGE="${WINDOWS[${WINDOW_NUM}_test]}"
    WINDOW_DIR="$WF_DIR/${STRATEGY}/window${WINDOW_NUM}"
    mkdir -p "$WINDOW_DIR"

    echo "Window $WINDOW_NUM: Train=$TRAIN_RANGE Test=$TEST_RANGE"

    STRATEGY_JSON="$STRATEGY_PATH/${STRATEGY}.json"
    BACKUP_JSON=""
    [ -f "$STRATEGY_JSON" ] && BACKUP_JSON="$WINDOW_DIR/original-params.json" && cp "$STRATEGY_JSON" "$BACKUP_JSON"

    freqtrade hyperopt \
        --config "$EXCHANGE_CFG" --config "$TIER_CFG" \
        --config "$PAIRLIST_CFG" --config "$BACKTEST_CFG" \
        --strategy "$STRATEGY" --strategy-path "$STRATEGY_PATH" \
        --hyperopt-loss SharpeHyperOptLoss \
        --timerange "$TRAIN_RANGE" --epochs 100 \
        --spaces buy sell roi stoploss trailing \
        --ignore-missing-spaces --min-trades 5 --no-color \
        2>&1 > "$WINDOW_DIR/hyperopt.log"

    freqtrade hyperopt-show --best \
        --config "$EXCHANGE_CFG" --config "$TIER_CFG" \
        --config "$PAIRLIST_CFG" --config "$BACKTEST_CFG" \
        --no-color 2>&1 > "$WINDOW_DIR/hyperopt-show.log" || true

    [ -f "$STRATEGY_JSON" ] && cp "$STRATEGY_JSON" "$WINDOW_DIR/params.json"

    BACKTEST_OUTPUT=$(freqtrade backtesting \
        --config "$EXCHANGE_CFG" --config "$TIER_CFG" \
        --config "$PAIRLIST_CFG" --config "$BACKTEST_CFG" \
        --strategy "$STRATEGY" --strategy-path "$STRATEGY_PATH" \
        --timerange "$TEST_RANGE" --no-color 2>&1) || true
    echo "$BACKTEST_OUTPUT" > "$WINDOW_DIR/backtest.log"

    [ -n "$BACKUP_JSON" ] && [ -f "$BACKUP_JSON" ] && cp "$BACKUP_JSON" "$STRATEGY_JSON"
    [ -z "$BACKUP_JSON" ] && [ -f "$STRATEGY_JSON" ] && rm -f "$STRATEGY_JSON"

    echo "$BACKTEST_OUTPUT" | grep -E "^│\s+TOTAL\s+" | head -1 || echo "No trades"
    echo ""
done
'
```

**Step 3: Evaluate walk-forward results**

Pass criteria: **At least 2 of 3 windows must be profitable** with > 5 trades each.

If FAIL (0/3 or 1/3 profitable): STOP. Report results. Strategy is overfitted.
If PASS (2/3 or 3/3): Continue to paper trading.

**Step 4: Restore original hyperopt params**

```bash
cp strategies/crypto/TTMSqueezeStrategy.json.bak strategies/crypto/TTMSqueezeStrategy.json
```

---

### Task 4: Start paper trading TTMSqueezeStrategy

**Prerequisite:** Task 3 must PASS walk-forward validation.

**Step 1: Start paper trader**

```bash
distrobox enter finops-dev -- bash /var/home/yish/money-printer/scripts/run-paper.sh start TTMSqueezeStrategy binanceus starter spot-top10
```

Expected: `Started (PID <number>)`

**Step 2: Verify it's running**

```bash
distrobox enter finops-dev -- bash /var/home/yish/money-printer/scripts/run-paper.sh status TTMSqueezeStrategy
```

Expected: `RUNNING (PID <number>, uptime ...)`

**Step 3: Commit any remaining changes**

```bash
git add -A
git commit -m "chore: TTMSqueeze validated and paper trading"
```
