#!/bin/bash
# Run hyperparameter optimization on a strategy.
# Usage: run-hyperopt.sh <strategy> [exchange] [tier] [epochs] [pairlist]
# Example: run-hyperopt.sh MACDCrossStrategy binanceus starter 500 spot-top25-volume
set -euo pipefail
source /opt/finops/venv/bin/activate

STRATEGY="${1:?Usage: run-hyperopt.sh <strategy> [exchange] [tier] [epochs] [pairlist]}"
EXCHANGE="${2:-binanceus}"
TIER="${3:-starter}"
EPOCHS="${4:-500}"
PAIRLIST="${5:-spot-top10}"

BASE_DIR="$(cd "$(dirname "$0")/.." && pwd)"
STRATEGY_PATH="$BASE_DIR/strategies/crypto"
EXCHANGE_CFG="$BASE_DIR/config/exchanges/${EXCHANGE}.json"
TIER_CFG="$BASE_DIR/config/tiers/${TIER}.json"
PAIRLIST_CFG="$BASE_DIR/config/pairlist/${PAIRLIST}.json"
BACKTEST_CFG="$BASE_DIR/config/backtest/full-6mo.json"

# Train on first 4 months, validate on last 2
TRAIN_START=$(date -d "6 months ago" +%Y%m%d)
TRAIN_END=$(date -d "2 months ago" +%Y%m%d)

echo "==> Hyperopt: $STRATEGY on $EXCHANGE ($TIER tier)"
echo "    Epochs: $EPOCHS"
echo "    Train range: ${TRAIN_START}-${TRAIN_END}"
echo ""

freqtrade hyperopt \
    --config "$EXCHANGE_CFG" \
    --config "$TIER_CFG" \
    --config "$PAIRLIST_CFG" \
    --config "$BACKTEST_CFG" \
    --strategy "$STRATEGY" \
    --strategy-path "$STRATEGY_PATH" \
    --hyperopt-loss SharpeHyperOptLoss \
    --spaces buy sell roi stoploss trailing \
    --ignore-missing-spaces \
    --epochs "$EPOCHS" \
    --timerange "${TRAIN_START}-${TRAIN_END}"
