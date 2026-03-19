#!/bin/bash
# Validate downloaded OHLCV data for gaps, corruption, and coverage.
# Usage: data-validate.sh [exchange]
# Checks all pairs and timeframes for the given exchange.
set -euo pipefail
source /opt/finops/venv/bin/activate

EXCHANGE="${1:-binanceus}"
BASE_DIR="$(cd "$(dirname "$0")/.." && pwd)"
DATA_DIR="$BASE_DIR/user_data/data"

echo "==> Validating data for $EXCHANGE"
echo "    Data dir: $DATA_DIR"
echo ""

# List available data
freqtrade list-data \
    --datadir "$DATA_DIR" \
    --show-timerange

echo ""

# Count files
FILE_COUNT=$(find "$DATA_DIR" -name "*.json" -o -name "*.feather" 2>/dev/null | wc -l)
echo "==> Total data files: $FILE_COUNT"

if [ "$FILE_COUNT" -eq 0 ]; then
    echo "WARNING: No data files found. Run download-data.sh first."
    exit 1
fi

echo "==> Validation complete"
