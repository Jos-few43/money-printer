#!/bin/bash
# XMR Reserve Rebalancing — convert weekly trading profits to XMR
# Reads weekly P&L from Freqtrade SQLite DBs (user_data/*.sqlite),
# calculates 20% reserve, and places a market buy for XMR on Kraken
# via CCXT. All actions are logged to user_data/logs/reserve-rebalance.log.
#
# Prerequisites:
#   1. secrets inject money-printer          # sets KRAKEN_API_KEY / KRAKEN_API_SECRET
#   2. Run paper or live trading first     # populates SQLite DBs
set -euo pipefail

DRY_RUN=false
if [[ "${1:-}" == "--dry-run" ]] || [[ "${1:-}" == "-n" ]]; then
    DRY_RUN=true
fi

if [[ "${1:-}" == "--help" ]] || [[ "${1:-}" == "-h" ]]; then
    echo "XMR Reserve Rebalancer"
    echo ""
    echo "Usage: reserve-rebalance.sh [--dry-run|-n]"
    echo ""
    echo "Queries Freqtrade SQLite DBs for weekly profit, calculates"
    echo "20% reserve allocation, and places a Kraken market buy"
    echo "for XMR/USDT. Results logged to:"
    echo "  user_data/logs/reserve-rebalance.log"
    echo ""
    echo "Prerequisites:"
    echo "  1. secrets inject money-printer"
    echo "  2. Run paper/live trading (populates DBs)"
    exit 0
fi

BASE_DIR="$(cd "$(dirname "$0")/.." && pwd)"
LOG_FILE="$BASE_DIR/user_data/logs/reserve-rebalance.log"

echo "==> XMR Reserve Rebalancing"
echo "    Dry run: $DRY_RUN"
echo "    Log:    $LOG_FILE"
echo ""

# Source .env if present (from secrets inject)
ENV_FILE="$BASE_DIR/.env"
if [[ -f "$ENV_FILE" ]]; then
    set -a
    # shellcheck source=/dev/null
    source "$ENV_FILE"
    set +a
fi

# Activate venv for ccxt + freqtrade dependencies
if [[ -f "/opt/finops/venv/bin/activate" ]]; then
    source /opt/finops/venv/bin/activate
elif [[ -f "$HOME/.local/bin/activate" ]]; then
    source "$HOME/.local/bin/activate"
fi

# Run the Python rebalancer
DRY_FLAG=()
if [[ "$DRY_RUN" == true ]]; then
    DRY_FLAG=(--dry-run)
fi

python -m monitoring.reserve_rebalance "${DRY_FLAG[@]+"${DRY_FLAG[@]}"}" -v
