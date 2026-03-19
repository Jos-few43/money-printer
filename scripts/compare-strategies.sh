#!/bin/bash
# Compare backtest results across strategies.
# Usage: compare-strategies.sh [exchange] [tier]
# Runs all strategies and prints a comparison table.
set -euo pipefail
source /opt/finops/venv/bin/activate

EXCHANGE="${1:-binanceus}"
TIER="${2:-starter}"
MONTHS="${3:-6}"

BASE_DIR="$(cd "$(dirname "$0")/.." && pwd)"
STRATEGY_PATH="$BASE_DIR/strategies/crypto"
STRATEGIES=()

# Auto-discover strategies
for f in "$STRATEGY_PATH"/*.py; do
    STRAT=$(basename "$f" .py)
    STRATEGIES+=("$STRAT")
done

echo "==> Comparing ${#STRATEGIES[@]} strategies on $EXCHANGE ($TIER tier)"
echo "    Strategies: ${STRATEGIES[*]}"
echo ""

for STRAT in "${STRATEGIES[@]}"; do
    echo "--- $STRAT ---"
    bash "$BASE_DIR/scripts/run-backtest.sh" "$STRAT" "$EXCHANGE" "$TIER" "$MONTHS" 2>&1 | tail -30
    echo ""
done

echo "==> Comparison complete"
