#!/bin/bash
# Launch BollingerBounceStrategy paper trading on Kraken.
# Venue routing: when Binance.US is cheaper, this bot skips entry and Binance.US picks it up.
#
# Usage: run-kraken-paper.sh [tier]
# Example: run-kraken-paper.sh starter
set -euo pipefail

STRATEGY="BollingerBounceStrategy"
EXCHANGE="kraken"
TIER="${1:-starter}"
PAIRLIST="spot-kraken"

BASE_DIR="$(cd "$(dirname "$0")/.." && pwd)"
source /opt/finops/venv/bin/activate
export PYTHONPATH="$BASE_DIR:${PYTHONPATH:-}"
STRATEGY_PATH="$BASE_DIR/strategies/crypto"
EXCHANGE_CFG="$BASE_DIR/config/exchanges/${EXCHANGE}.json"
TIER_CFG="$BASE_DIR/config/tiers/${TIER}.json"
PAIRLIST_CFG="$BASE_DIR/config/pairlist/${PAIRLIST}.json"

for cfg in "$EXCHANGE_CFG" "$TIER_CFG" "$PAIRLIST_CFG"; do
    if [ ! -f "$cfg" ]; then
        echo "ERROR: Config not found: $cfg" >&2
        exit 1
    fi
done

echo "==> Kraken Paper Trading: $STRATEGY ($TIER tier)"
echo "    Pairlist: $PAIRLIST"
echo "    Venue routing: enabled (prefers Binance.US when cheaper)"
echo "    Mode: DRY RUN"
echo ""

PAPER_OVERLAY=$(mktemp)
cat > "$PAPER_OVERLAY" <<EOF
{
    "initial_state": "running"
}
EOF
trap "rm -f $PAPER_OVERLAY" EXIT

freqtrade trade \
    --config "$EXCHANGE_CFG" \
    --config "$TIER_CFG" \
    --config "$PAIRLIST_CFG" \
    --config "$PAPER_OVERLAY" \
    --strategy "$STRATEGY" \
    --strategy-path "$STRATEGY_PATH" \
    --db-url "sqlite:///$BASE_DIR/user_data/paper-${STRATEGY}-${EXCHANGE}.sqlite"
