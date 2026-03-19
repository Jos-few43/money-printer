#!/bin/bash
# Download historical OHLCV data for backtesting.
# Usage: download-data.sh [exchange] [pairlist] [days]
# Example: download-data.sh binanceus spot-top10 180
#
# Downloads all standard timeframes for all pairs in the pairlist config.
set -euo pipefail
source /opt/finops/venv/bin/activate

EXCHANGE="${1:-binanceus}"
PAIRLIST="${2:-spot-top10}"
DAYS="${3:-180}"

BASE_DIR="$(cd "$(dirname "$0")/.." && pwd)"
EXCHANGE_CFG="$BASE_DIR/config/exchanges/${EXCHANGE}.json"
PAIRLIST_CFG="$BASE_DIR/config/pairlist/${PAIRLIST}.json"
BACKTEST_CFG="$BASE_DIR/config/backtest/full-6mo.json"
DATA_DIR="$BASE_DIR/user_data/data"

# Validate configs
for cfg in "$EXCHANGE_CFG" "$PAIRLIST_CFG"; do
    if [ ! -f "$cfg" ]; then
        echo "ERROR: Config not found: $cfg" >&2
        exit 1
    fi
done

echo "==> Downloading $DAYS days of data"
echo "    Exchange: $EXCHANGE"
echo "    Pairlist: $PAIRLIST"
echo "    Data dir: $DATA_DIR"
echo ""

freqtrade download-data \
    --config "$EXCHANGE_CFG" \
    --config "$PAIRLIST_CFG" \
    --config "$BACKTEST_CFG" \
    --days "$DAYS" \
    --timeframes 5m 15m 1h 4h 1d

echo ""
echo "==> Download complete. Data stored in $DATA_DIR"
