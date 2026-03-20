#!/bin/bash
# Launch LIVE trading. Requires API keys and explicit confirmation.
# Usage: run-live.sh <strategy> <exchange> <tier> [pairlist]
# Example: run-live.sh MACDCrossStrategy binanceus starter spot-btc-eth
set -euo pipefail
source /opt/finops/venv/bin/activate

STRATEGY="${1:?Usage: run-live.sh <strategy> <exchange> <tier> [pairlist]}"
EXCHANGE="${2:?ERROR: exchange is required for live trading}"
TIER="${3:?ERROR: tier is required for live trading}"
PAIRLIST="${4:-spot-btc-eth}"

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

# Validate .env exists (API keys)
if [ ! -f "$BASE_DIR/.env" ]; then
    echo "ERROR: .env file not found. Run: secrets inject money-printer" >&2
    exit 1
fi

# Source API keys
set -a
source "$BASE_DIR/.env"
set +a

# Safety confirmation
echo "╔══════════════════════════════════════════╗"
echo "║  ⚠️  LIVE TRADING — REAL MONEY AT RISK  ║"
echo "╠══════════════════════════════════════════╣"
echo "║  Strategy: $STRATEGY"
echo "║  Exchange: $EXCHANGE"
echo "║  Tier:     $TIER"
echo "║  Pairlist: $PAIRLIST"
echo "╚══════════════════════════════════════════╝"
echo ""
read -p "Type 'LIVE' to confirm: " CONFIRM
if [ "$CONFIRM" != "LIVE" ]; then
    echo "Aborted."
    exit 0
fi

# Validate API keys were set
if [ -z "${BINANCEUS_API_KEY:-}" ] || [ -z "${BINANCEUS_API_SECRET:-}" ]; then
    echo "ERROR: BINANCEUS_API_KEY or BINANCEUS_API_SECRET not set in .env" >&2
    echo "Run: secrets inject money-printer" >&2
    exit 1
fi

# Create a live config overlay that disables dry_run and injects API keys
LIVE_OVERLAY=$(mktemp)
cat > "$LIVE_OVERLAY" <<EOF
{
    "dry_run": false,
    "initial_state": "running",
    "exchange": {
        "key": "${BINANCEUS_API_KEY}",
        "secret": "${BINANCEUS_API_SECRET}"
    }
}
EOF
trap "rm -f $LIVE_OVERLAY" EXIT

freqtrade trade \
    --config "$EXCHANGE_CFG" \
    --config "$TIER_CFG" \
    --config "$PAIRLIST_CFG" \
    --config "$LIVE_OVERLAY" \
    --strategy "$STRATEGY" \
    --strategy-path "$STRATEGY_PATH" \
    --db-url "sqlite:///$BASE_DIR/user_data/live-${STRATEGY}-${EXCHANGE}.sqlite"
