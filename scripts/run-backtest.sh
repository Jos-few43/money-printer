#!/bin/bash
# Run backtest against downloaded data.
# Usage: run-backtest.sh <strategy> [exchange] [tier] [months] [pairlist]
# Example: run-backtest.sh BollingerBounceStrategy binanceus starter 6 spot-top25-volume
#
# Composes config from: exchange + tier + pairlist + backtest config.
# Reads timeframe from the strategy class (no more hardcoding).
set -euo pipefail

STRATEGY="${1:?Usage: run-backtest.sh <strategy> [exchange] [tier] [months] [pairlist]}"
EXCHANGE="${2:-binanceus}"
TIER="${3:-starter}"
MONTHS="${4:-6}"
PAIRLIST="${5:-spot-top10}"

BASE_DIR="$(cd "$(dirname "$0")/.." && pwd)"

# Activate venv if available (container usage), otherwise rely on global install
VENV_ACTIVATED=false
if [ -f /opt/finops/venv/bin/activate ]; then
    source /opt/finops/venv/bin/activate
    VENV_ACTIVATED=true
elif [ -f "$BASE_DIR/.venv/bin/activate" ]; then
    source "$BASE_DIR/.venv/bin/activate"
    VENV_ACTIVATED=true
fi

# Verify freqtrade is available
if ! command -v freqtrade &> /dev/null; then
    echo "ERROR: freqtrade not found. Please ensure it's installed or activate the correct venv." >&2
    exit 1
fi

export PYTHONPATH="$BASE_DIR:${PYTHONPATH:-}"
STRATEGY_PATH="$BASE_DIR/strategies/crypto"
EXCHANGE_CFG="$BASE_DIR/config/exchange/${EXCHANGE}.json"
TIER_CFG="$BASE_DIR/config/tiers/${TIER}.json"
PAIRLIST_CFG="$BASE_DIR/config/pairlist/${PAIRLIST}.json"
BACKTEST_CFG="$BASE_DIR/config/backtest/full-6mo.json"

# Validate configs exist
for cfg in "$EXCHANGE_CFG" "$TIER_CFG" "$PAIRLIST_CFG" "$BACKTEST_CFG"; do
    if [ ! -f "$cfg" ]; then
        echo "ERROR: Config not found: $cfg" >&2
        exit 1
    fi
done

# Validate strategy file exists
if [ ! -f "$STRATEGY_PATH/${STRATEGY}.py" ]; then
    echo "ERROR: Strategy not found: $STRATEGY_PATH/${STRATEGY}.py" >&2
    exit 1
fi

# Calculate timerange
# Default starts from MONTHS ago; use OOS_ONLY=1 to test only out-of-sample
# data (last 2 months) that hyperopt never trained on.
if [ "${OOS_ONLY:-0}" = "1" ]; then
    START_DATE=$(date -d "2 months ago" +%Y%m%d)
    echo "    NOTE: OOS_ONLY=1 — testing only out-of-sample period (last 2 months)"
else
    START_DATE=$(date -d "${MONTHS} months ago" +%Y%m%d)
fi
END_DATE=$(date +%Y%m%d)

echo "==> Backtesting $STRATEGY on $EXCHANGE ($TIER tier)"
echo "    Timerange: ${START_DATE}-${END_DATE}"
echo ""

freqtrade backtesting \
    --config "$EXCHANGE_CFG" \
    --config "$PAIRLIST_CFG" \
    --config "$BACKTEST_CFG" \
    --strategy "$STRATEGY" \
    --strategy-path "$STRATEGY_PATH" \
    --timerange "${START_DATE}-${END_DATE}"
