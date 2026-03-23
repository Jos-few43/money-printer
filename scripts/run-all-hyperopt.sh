#!/bin/bash
# Run hyperopt on ALL unoptimized strategies in parallel, then backtest all strategies.
# Pipeline: hyperopt (batch 1) → hyperopt (batch 2) → hyperopt (batch 3) → backtest all (parallel)
set -euo pipefail

source /opt/finops/venv/bin/activate
BASE_DIR="/var/home/yish/money-printer"
EXCHANGE="binanceus"
TIER="starter"
EPOCHS="${EPOCHS:-200}"
export PYTHONPATH="$BASE_DIR:${PYTHONPATH:-}"
export CUDA_VISIBLE_DEVICES="0"
export OMP_NUM_THREADS=4

STRATEGY_PATH="$BASE_DIR/strategies/crypto"
EXCHANGE_CFG="$BASE_DIR/config/exchange/${EXCHANGE}.json"
TIER_CFG="$BASE_DIR/config/tiers/${TIER}.json"
BACKTEST_CFG="$BASE_DIR/config/backtest/full-6mo.json"
PAIRLIST="$BASE_DIR/config/pairlist/spot-top10-volume.json"

TRAIN_START=$(date -d "6 months ago" +%Y%m%d)
TRAIN_END=$(date -d "2 months ago" +%Y%m%d)
OOS_START=$(date -d "2 months ago" +%Y%m%d)
OOS_END=$(date +%Y%m%d)

# Hyperopt batch 1
run_hyperopt() {
    local name="$1"
    local tf="$2"
    echo "[$(date +%H:%M:%S)] HYPEROPT START: $name (tf=$tf)"
    freqtrade hyperopt \
        --config "$EXCHANGE_CFG" \
        --config "$TIER_CFG" \
        --config "$PAIRLIST" \
        --config "$BACKTEST_CFG" \
        --strategy "$name" \
        --strategy-path "$STRATEGY_PATH" \
        --hyperopt-loss SharpeHyperOptLoss \
        --spaces buy sell roi stoploss trailing \
        --ignore-missing-spaces \
        --epochs "$EPOCHS" \
        --timerange "${TRAIN_START}-${TRAIN_END}" \
        --random-state 42 \
        --jobs 4 2>&1 | tee "/var/home/yish/money-printer/logs/hyperopt_${name}.log"
    echo "[$(date +%H:%M:%S)] HYPEROPT DONE: $name"
}

# Backtest single strategy (OOS)
run_backtest() {
    local name="$1"
    echo "[$(date +%H:%M:%S)] BACKTEST START: $name"
    freqtrade backtesting \
        --config "$EXCHANGE_CFG" \
        --config "$PAIRLIST" \
        --config "$BACKTEST_CFG" \
        --strategy "$name" \
        --strategy-path "$STRATEGY_PATH" \
        --timerange "${OOS_START}-${OOS_END}" \
        2>&1 | tee "/var/home/yish/money-printer/logs/backtest_${name}.log"
    echo "[$(date +%H:%M:%S)] BACKTEST DONE: $name"
}

mkdir -p "$BASE_DIR/logs"

# ===== HYPEROPT ALL 10 STRATEGIES SEQUENTIALLY =====
# Note: Freqtrade does NOT support parallel hyperopt runs (file lock conflict)
echo "=== HYPEROPT ALL 10 STRATEGIES (sequential) ==="
for s in BrrStrategy CTIScalpStrategy EMATrendStrategy SupertrendMomentumStrategy \
         DonchianBreakoutStrategy MACDCrossStrategy RSIMACDStrategy \
         SqueezeRevStrategy TTMSqueezeStrategy VATSMStrategy; do
    run_hyperopt "$s" "5m"
done

# ===== BACKTEST ALL 13 STRATEGIES IN PARALLEL =====
echo "=== BACKTEST ALL 13 STRATEGIES (parallel) ==="
for s in BollingerBounceStrategy BrrStrategy CTIScalpStrategy DonchianBreakoutStrategy \
         EMATrendStrategy MACDCrossStrategy MTFStrategy RSIBBStrategy RSIMACDStrategy \
         SqueezeRevStrategy SupertrendMomentumStrategy TTMSqueezeStrategy VATSMStrategy; do
    run_backtest "$s" &
done
wait

echo ""
echo "=== ALL PIPELINES COMPLETE ==="
echo "Results in /var/home/yish/money-printer/logs/"
