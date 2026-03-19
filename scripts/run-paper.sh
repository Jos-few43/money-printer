#!/bin/bash
# Launch paper trading (dry-run mode).
# Usage: run-paper.sh <strategy> [exchange] [tier] [pairlist]
# Example: run-paper.sh MACDCrossStrategy binanceus starter spot-top10
set -euo pipefail
source /opt/finops/venv/bin/activate

STRATEGY="${1:?Usage: run-paper.sh <strategy> [exchange] [tier] [pairlist]}"
EXCHANGE="${2:-binanceus}"
TIER="${3:-starter}"
PAIRLIST="${4:-spot-top10}"

BASE_DIR="$(cd "$(dirname "$0")/.." && pwd)"
STRATEGY_PATH="$BASE_DIR/strategies/crypto"
EXCHANGE_CFG="$BASE_DIR/config/exchanges/${EXCHANGE}.json"
TIER_CFG="$BASE_DIR/config/tiers/${TIER}.json"
PAIRLIST_CFG="$BASE_DIR/config/pairlist/${PAIRLIST}.json"

# Validate configs
for cfg in "$EXCHANGE_CFG" "$TIER_CFG" "$PAIRLIST_CFG"; do
    if [ ! -f "$cfg" ]; then
        echo "ERROR: Config not found: $cfg" >&2
        exit 1
    fi
done

echo "==> Paper Trading: $STRATEGY on $EXCHANGE ($TIER tier)"
echo "    Pairlist: $PAIRLIST"
echo "    Mode: DRY RUN (no real money)"
echo ""

freqtrade trade \
    --config "$EXCHANGE_CFG" \
    --config "$TIER_CFG" \
    --config "$PAIRLIST_CFG" \
    --strategy "$STRATEGY" \
    --strategy-path "$STRATEGY_PATH" \
    --db-url "sqlite:///$BASE_DIR/user_data/paper-${STRATEGY}-${EXCHANGE}.sqlite"
