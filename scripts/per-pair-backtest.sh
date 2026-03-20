#!/bin/bash
# Per-pair backtest — runs a strategy on each pair individually.
# Usage: per-pair-backtest.sh <strategy> [exchange] [pairlist] [months]
# Output: TSV with pair, trades, profit%, win_rate
set -euo pipefail
source /opt/finops/venv/bin/activate

STRATEGY="${1:?Usage: per-pair-backtest.sh <strategy> [exchange] [pairlist] [months]}"
EXCHANGE="${2:-binanceus}"
PAIRLIST="${3:-spot-download-30}"
MONTHS="${4:-6}"

BASE_DIR="$(cd "$(dirname "$0")/.." && pwd)"
STRATEGY_PATH="$BASE_DIR/strategies/crypto"
EXCHANGE_CFG="$BASE_DIR/config/exchanges/${EXCHANGE}.json"
TIER_CFG="$BASE_DIR/config/tiers/starter.json"
PAIRLIST_CFG="$BASE_DIR/config/pairlist/${PAIRLIST}.json"
BACKTEST_CFG="$BASE_DIR/config/backtest/full-6mo.json"

START_DATE=$(date -d "${MONTHS} months ago" +%Y%m%d)
END_DATE=$(date +%Y%m%d)

# Extract pairs from pairlist config
PAIRS=$(python3 -c "
import json
with open('$PAIRLIST_CFG') as f:
    cfg = json.load(f)
for p in cfg['exchange']['pair_whitelist']:
    print(p)
")

echo "==> Per-pair backtest: $STRATEGY on $EXCHANGE"
echo "    Timerange: ${START_DATE}-${END_DATE}"
echo ""
printf "%-16s %6s %10s %8s\n" "PAIR" "TRADES" "PROFIT%" "WIN%"
printf "%-16s %6s %10s %8s\n" "----" "------" "-------" "----"

for PAIR in $PAIRS; do
    # Create temp pairlist config for single pair
    TEMP_CFG=$(mktemp)
    cat > "$TEMP_CFG" << EOJSON
{
    "stake_currency": "USDT",
    "exchange": {"pair_whitelist": ["$PAIR"], "pair_blacklist": []},
    "pairlists": [{"method": "StaticPairList"}]
}
EOJSON

    OUTPUT=$(freqtrade backtesting \
        --config "$EXCHANGE_CFG" \
        --config "$TIER_CFG" \
        --config "$TEMP_CFG" \
        --config "$BACKTEST_CFG" \
        --strategy "$STRATEGY" \
        --strategy-path "$STRATEGY_PATH" \
        --timerange "${START_DATE}-${END_DATE}" \
        --no-color 2>&1) || true

    rm -f "$TEMP_CFG"

    # Parse TOTAL line
    TOTAL_LINE=$(echo "$OUTPUT" | grep -E "^│\s+TOTAL\s+" | head -1 || echo "")
    if [ -n "$TOTAL_LINE" ]; then
        TRADES=$(echo "$TOTAL_LINE" | awk -F'│' '{print $3}' | xargs)
        PROFIT=$(echo "$TOTAL_LINE" | awk -F'│' '{print $4}' | xargs)
        WIN_PCT=$(echo "$TOTAL_LINE" | awk -F'│' '{print $8}' | awk '{print $NF}')
        printf "%-16s %6s %10s %8s\n" "$PAIR" "$TRADES" "$PROFIT" "$WIN_PCT"
    else
        printf "%-16s %6s %10s %8s\n" "$PAIR" "0" "0.00" "N/A"
    fi
done
