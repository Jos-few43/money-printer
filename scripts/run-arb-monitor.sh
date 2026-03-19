#!/bin/bash
# Launch the arbitrage monitor in paper trading mode.
# Usage: run-arb-monitor.sh [exchange] [tier]
# Example: run-arb-monitor.sh binanceus starter
#
# The ArbitrageStrategy fetches prices from ALL 3 exchanges regardless
# of which exchange Freqtrade runs on. The exchange parameter determines
# which exchange is used for paper trade entries.
set -euo pipefail
source /opt/finops/venv/bin/activate

EXCHANGE="${1:-binanceus}"
TIER="${2:-starter}"

BASE_DIR="$(cd "$(dirname "$0")/.." && pwd)"
STRATEGY_PATH="$BASE_DIR/strategies/crypto"
EXCHANGE_CFG="$BASE_DIR/config/exchanges/${EXCHANGE}.json"
TIER_CFG="$BASE_DIR/config/tiers/${TIER}.json"
PAIRLIST_CFG="$BASE_DIR/config/pairlist/arb-monitor.json"

for cfg in "$EXCHANGE_CFG" "$TIER_CFG" "$PAIRLIST_CFG"; do
    if [ ! -f "$cfg" ]; then
        echo "ERROR: Config not found: $cfg" >&2
        exit 1
    fi
done

echo "==> Arbitrage Monitor: ${EXCHANGE} (${TIER} tier)"
echo "    Strategy: ArbitrageStrategy"
echo "    Exchanges monitored: binanceus, bybit, kraken"
echo "    Pairlist: arb-monitor (same as spot-top10)"
echo "    Mode: DRY RUN (monitoring only)"
echo ""
echo "    CSV log: $BASE_DIR/user_data/arb-opportunities.csv"
echo ""

freqtrade trade \
    --config "$EXCHANGE_CFG" \
    --config "$TIER_CFG" \
    --config "$PAIRLIST_CFG" \
    --strategy ArbitrageStrategy \
    --strategy-path "$STRATEGY_PATH" \
    --db-url "sqlite:///$BASE_DIR/user_data/paper-ArbitrageStrategy-${EXCHANGE}.sqlite"
