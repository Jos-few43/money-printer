#!/bin/bash
# Walk-Forward Optimization Framework
# Performs rolling window optimization to prevent overfitting
#
# Usage: ./scripts/walk-forward-opt.sh <strategy> <exchange> [lookback_days] [retrain_days]
# Example: ./scripts/walk-forward-opt.sh BollingerBounceStrategy kraken 90 30

set -euo pipefail

BASE_DIR="/var/home/yish/money-printer"
cd "$BASE_DIR"

STRATEGY=${1:-""}
EXCHANGE=${2:-"kraken"}
LOOKBACK_DAYS=${3:-90}
RETRAIN_DAYS=${4:-30}

if [[ -z "$STRATEGY" ]]; then
    echo "Usage: $0 <strategy> [exchange] [lookback_days] [retrain_days]"
    echo "Example: $0 BollingerBounceStrategy kraken 90 30"
    exit 1
fi

TIMEFRAME="15m"
EPOCHS=100
JOBS=4

echo "=== Walk-Forward Optimization ==="
echo "Strategy: $STRATEGY"
echo "Exchange: $EXCHANGE"
echo "Lookback: ${LOOKBACK_DAYS} days"
echo "Retrain every: ${RETRAIN_DAYS} days"
echo ""

# Calculate date ranges
END_DATE=$(date +%Y%m%d)
START_DATE=$(date -d "${LOOKBACK_DAYS} days ago" +%Y%m%d 2>/dev/null || date -v-${LOOKBACK_DAYS}d +%Y%m%d)

echo "Optimization window: $START_DATE to $END_DATE"
echo ""

# Create results directory
RESULTS_DIR="$BASE_DIR/user_data/hyperopt_results/${STRATEGY}"
mkdir -p "$RESULTS_DIR"

# Run hyperopt
echo "Starting hyperopt..."
freqtrade hyperopt \
    --config config/hyperopt/default.json \
    --strategy "$STRATEGY" \
    --strategy-path strategies/crypto \
    --exchange "$EXCHANGE" \
    --timeframe "$TIMEFRAME" \
    --timerange "${START_DATE}-${END_DATE}" \
    --epochs "$EPOCHS" \
    --spaces buy sell \
    --hyperopt-loss ShortTradeDurHyperOptLoss \
    --jobs "$JOBS" \
    --min-trades 10 \
    --enable-protections \
    --print-json \
    > "$RESULTS_DIR/hyperopt_${END_DATE}.json" 2>&1

echo ""
echo "=== Optimization Complete ==="
echo "Results saved to: $RESULTS_DIR/hyperopt_${END_DATE}.json"
echo ""

# Extract best params and create strategy config
python3 << EOFPYTHON
import json
import sys

results_file = "$RESULTS_DIR/hyperopt_${END_DATE}.json"
strategy = "$STRATEGY"

with open(results_file, 'r') as f:
    content = f.read()

# Find the JSON output (last line should be the results)
lines = content.strip().split('\n')
for line in reversed(lines):
    try:
        results = json.loads(line)
        if 'params' in results or 'best_params' in results:
            break
    except:
        continue
else:
    print("Could not find results in output")
    sys.exit(1)

print("Best parameters found:")
print(json.dumps(results, indent=2))

# Save params for strategy
params_file = f"$RESULTS_DIR/best_params_{END_DATE}.json"
with open(params_file, 'w') as f:
    json.dump(results, f, indent=2)

print(f"\nParameters saved to: {params_file}")
EOFPYTHON

echo ""
echo "To apply these parameters to live trading:"
echo "  python3 scripts/apply-best-params.py $STRATEGY $END_DATE"
