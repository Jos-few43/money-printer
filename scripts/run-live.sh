#!/bin/bash
set -euo pipefail

STRATEGY="${1:?Usage: run-live.sh <strategy> <exchange> <tier> [pairlist]}"
EXCHANGE="${2:?ERROR: exchange is required for live trading}"
TIER="${3:?ERROR: tier is required for live trading}"
PAIRLIST="${4:-spot-btc-eth}"

BASE_DIR="$(cd "$(dirname "$0")/.." && pwd)"

# Activate venv if available, otherwise rely on global install
if [ -f /opt/finops/venv/bin/activate ]; then
    source /opt/finops/venv/bin/activate
elif [ -f "$BASE_DIR/.venv/bin/activate" ]; then
    source "$BASE_DIR/.venv/bin/activate"
fi

# Verify freqtrade is available
if ! command -v freqtrade &> /dev/null; then
    echo "ERROR: freqtrade not found. Please ensure it's installed." >&2
    exit 1
fi

export PYTHONPATH="$BASE_DIR:${PYTHONPATH:-}"
STRATEGY_PATH="$BASE_DIR/strategies/crypto"
EXCHANGE_CFG="$BASE_DIR/config/exchange/${EXCHANGE}-live.json"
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

# Determine API key variable names based on exchange
API_KEY_VAR="${EXCHANGE^^}_API_KEY"
API_SECRET_VAR="${EXCHANGE^^}_API_SECRET"

# Handle special case for binance-us -> BINANCEUS
if [[ "$EXCHANGE" == "binance-us" ]]; then
    API_KEY_VAR="BINANCEUS_API_KEY"
    API_SECRET_VAR="BINANCEUS_API_SECRET"
fi

# Validate API keys were set
API_KEY="${!API_KEY_VAR:-}"
API_SECRET="${!API_SECRET_VAR:-}"

if [ -z "$API_KEY" ] || [ -z "$API_SECRET" ]; then
    echo "ERROR: ${API_KEY_VAR} or ${API_SECRET_VAR} not set in .env" >&2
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
        "key": "${API_KEY}",
        "secret": "${API_SECRET}"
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
