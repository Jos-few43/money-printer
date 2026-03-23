#!/bin/bash
# Walk-Forward Validation for all tradeable strategies.
# Usage: walk-forward.sh [exchange] [tier] [hyperopt_epochs] [pairlist]
#
# Splits 6 months of data into rolling windows:
#   - 3-month training (hyperopt)
#   - 1-month testing (backtest with optimized params)
#   - Slides forward by 1 month
#
# Produces out-of-sample performance for each window per strategy.
set -euo pipefail
source /opt/finops/venv/bin/activate

EXCHANGE="${1:-binanceus}"
TIER="${2:-starter}"
EPOCHS="${3:-100}"
PAIRLIST="${4:-spot-top10}"
STRATEGY_FILTER="${5:-}"  # optional: run only this strategy

BASE_DIR="$(cd "$(dirname "$0")/.." && pwd)"
STRATEGY_PATH="$BASE_DIR/strategies/crypto"
EXCHANGE_CFG="$BASE_DIR/config/exchanges/${EXCHANGE}.json"
TIER_CFG="$BASE_DIR/config/tiers/${TIER}.json"
PAIRLIST_CFG="$BASE_DIR/config/pairlist/${PAIRLIST}.json"
BACKTEST_CFG="$BASE_DIR/config/backtest/full-6mo.json"
WF_DIR="$BASE_DIR/user_data/walk-forward"

mkdir -p "$WF_DIR"

# Auto-discover strategies (exclude ArbitrageStrategy — no backtest data)
STRATEGIES=()
if [ -n "$STRATEGY_FILTER" ]; then
    STRATEGIES=("$STRATEGY_FILTER")
else
    for pyfile in "$STRATEGY_PATH"/*.py; do
        name="$(basename "$pyfile" .py)"
        [[ "$name" == "ArbitrageStrategy" ]] && continue
        STRATEGIES+=("$name")
    done
fi

# Walk-forward windows (3mo train, 1mo test, 1mo slide)
# Data range: 2025-09-19 to 2026-03-19
declare -A WINDOWS
WINDOWS[1_train]="20250919-20251218"
WINDOWS[1_test]="20251219-20260118"
WINDOWS[2_train]="20251019-20260118"
WINDOWS[2_test]="20260119-20260218"
WINDOWS[3_train]="20251119-20260218"
WINDOWS[3_test]="20260219-20260319"

SUMMARY_FILE="$WF_DIR/summary-$(date +%Y%m%d-%H%M%S).txt"

echo "============================================================" | tee "$SUMMARY_FILE"
echo "  WALK-FORWARD VALIDATION" | tee -a "$SUMMARY_FILE"
echo "  Exchange: $EXCHANGE | Tier: $TIER | Epochs: $EPOCHS" | tee -a "$SUMMARY_FILE"
echo "  Windows: 3 (3mo train / 1mo test / 1mo slide)" | tee -a "$SUMMARY_FILE"
echo "  Strategies: ${STRATEGIES[*]}" | tee -a "$SUMMARY_FILE"
echo "============================================================" | tee -a "$SUMMARY_FILE"
echo "" | tee -a "$SUMMARY_FILE"

for STRATEGY in "${STRATEGIES[@]}"; do
    echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━" | tee -a "$SUMMARY_FILE"
    echo "  Strategy: $STRATEGY" | tee -a "$SUMMARY_FILE"
    echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━" | tee -a "$SUMMARY_FILE"

    for WINDOW_NUM in 1 2 3; do
        TRAIN_RANGE="${WINDOWS[${WINDOW_NUM}_train]}"
        TEST_RANGE="${WINDOWS[${WINDOW_NUM}_test]}"
        WINDOW_DIR="$WF_DIR/${STRATEGY}/window${WINDOW_NUM}"
        mkdir -p "$WINDOW_DIR"

        echo "" | tee -a "$SUMMARY_FILE"
        echo "  Window $WINDOW_NUM: Train=$TRAIN_RANGE  Test=$TEST_RANGE" | tee -a "$SUMMARY_FILE"
        echo "  ─────────────────────────────────────────────────────" | tee -a "$SUMMARY_FILE"

        # === STEP 1: Hyperopt on training period ===
        echo "  [1/3] Hyperopt ($EPOCHS epochs) on training period..." | tee -a "$SUMMARY_FILE"

        HYPEROPT_OUTPUT=$(freqtrade hyperopt \
            --config "$EXCHANGE_CFG" \
            --config "$TIER_CFG" \
            --config "$PAIRLIST_CFG" \
            --config "$BACKTEST_CFG" \
            --strategy "$STRATEGY" \
            --strategy-path "$STRATEGY_PATH" \
            --hyperopt-loss SharpeHyperOptLoss \
            --timerange "$TRAIN_RANGE" \
            --epochs "$EPOCHS" \
            --spaces buy sell roi stoploss trailing \
            --ignore-missing-spaces \
            --min-trades 5 \
            --no-color \
            2>&1) || true

        echo "$HYPEROPT_OUTPUT" > "$WINDOW_DIR/hyperopt.log"

        # === STEP 2: Export best params ===
        echo "  [2/3] Exporting best params..." | tee -a "$SUMMARY_FILE"

        STRATEGY_JSON="$STRATEGY_PATH/${STRATEGY}.json"
        BACKUP_JSON=""

        # Backup existing params if present
        if [ -f "$STRATEGY_JSON" ]; then
            BACKUP_JSON="$WINDOW_DIR/original-params.json"
            cp "$STRATEGY_JSON" "$BACKUP_JSON"
        fi

        # hyperopt-show --best auto-exports to StrategyName.json
        # (does not accept --strategy/--strategy-path flags)
        freqtrade hyperopt-show --best \
            --config "$EXCHANGE_CFG" \
            --config "$TIER_CFG" \
            --config "$PAIRLIST_CFG" \
            --config "$BACKTEST_CFG" \
            --no-color \
            2>&1 > "$WINDOW_DIR/hyperopt-show.log" || true

        # Save a copy of the exported params for this window
        if [ -f "$STRATEGY_JSON" ]; then
            cp "$STRATEGY_JSON" "$WINDOW_DIR/params.json"
        else
            echo "  WARNING: No params exported, using defaults" | tee -a "$SUMMARY_FILE"
        fi

        # === STEP 3: Backtest on test (out-of-sample) period ===
        echo "  [3/3] Backtesting on out-of-sample period..." | tee -a "$SUMMARY_FILE"

        BACKTEST_OUTPUT=$(freqtrade backtesting \
            --config "$EXCHANGE_CFG" \
            --config "$TIER_CFG" \
            --config "$PAIRLIST_CFG" \
            --config "$BACKTEST_CFG" \
            --strategy "$STRATEGY" \
            --strategy-path "$STRATEGY_PATH" \
            --timerange "$TEST_RANGE" \
            --no-color \
            2>&1) || true

        echo "$BACKTEST_OUTPUT" > "$WINDOW_DIR/backtest.log"

        # Restore original params
        if [ -n "$BACKUP_JSON" ] && [ -f "$BACKUP_JSON" ]; then
            cp "$BACKUP_JSON" "$STRATEGY_JSON"
        elif [ -z "$BACKUP_JSON" ] && [ -f "$STRATEGY_JSON" ]; then
            rm -f "$STRATEGY_JSON"
        fi

        # Extract key metrics from backtest output
        PROFIT_LINE=$(echo "$BACKTEST_OUTPUT" | grep -E "^│\s+TOTAL\s+" | head -1 || echo "")
        DRAWDOWN_LINE=$(echo "$BACKTEST_OUTPUT" | grep -i "max.*drawdown" | head -1 || echo "")

        if [ -n "$PROFIT_LINE" ]; then
            echo "  $PROFIT_LINE" | tee -a "$SUMMARY_FILE"
        else
            echo "  No trades or error — check $WINDOW_DIR/backtest.log" | tee -a "$SUMMARY_FILE"
        fi
        if [ -n "$DRAWDOWN_LINE" ]; then
            echo "  $DRAWDOWN_LINE" | tee -a "$SUMMARY_FILE"
        fi

        echo "" | tee -a "$SUMMARY_FILE"
    done
done

echo "============================================================" | tee -a "$SUMMARY_FILE"
echo "  Walk-forward validation complete." | tee -a "$SUMMARY_FILE"
echo "  Full results: $WF_DIR" | tee -a "$SUMMARY_FILE"
echo "  Summary: $SUMMARY_FILE" | tee -a "$SUMMARY_FILE"
echo "============================================================" | tee -a "$SUMMARY_FILE"
