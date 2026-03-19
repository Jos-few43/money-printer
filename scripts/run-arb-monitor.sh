#!/bin/bash
# Launch the arbitrage monitor in paper trading mode.
# Usage: run-arb-monitor.sh [exchange] [tier]
# Example: run-arb-monitor.sh binanceus starter
#
# The ArbitrageStrategy fetches prices from ALL configured venues regardless
# of which exchange Freqtrade runs on. The exchange parameter determines
# which exchange is used for paper trade entries.
#
# CEX venues: binanceus, bybit, kraken (always enabled)
# DEX venues: jupiter_sol, uniswap_eth, uniswap_base
#   (enabled when config/dex/rpc-endpoints.json has non-empty RPC URLs)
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
echo "    CEX venues: binanceus, bybit, kraken"

DEX_CFG="$BASE_DIR/config/dex/rpc-endpoints.json"
if [ -f "$DEX_CFG" ]; then
    echo "    DEX config: $DEX_CFG"
    echo "    DEX venues: jupiter_sol + uniswap_eth/base (if RPC configured)"
else
    echo "    DEX venues: none (config/dex/rpc-endpoints.json not found)"
fi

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
