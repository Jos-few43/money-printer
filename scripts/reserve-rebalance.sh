#!/bin/bash
# Convert a percentage of trading profits to XMR reserve on Kraken.
# Usage: reserve-rebalance.sh [--dry-run]
#
# This script is meant to be run weekly via cron or manually.
# It checks trading P&L, calculates 20% of profits, and logs the
# conversion target. Actual execution requires Kraken API keys.
set -euo pipefail

DRY_RUN=false
if [ "${1:-}" = "--dry-run" ]; then
    DRY_RUN=true
fi

BASE_DIR="$(cd "$(dirname "$0")/.." && pwd)"
LOG_FILE="$BASE_DIR/user_data/logs/reserve-rebalance.log"
mkdir -p "$(dirname "$LOG_FILE")"

RESERVE_PCT=20  # 20% of profits → XMR

echo "==> XMR Reserve Rebalancing"
echo "    Reserve allocation: ${RESERVE_PCT}%"
echo "    Dry run: $DRY_RUN"
echo ""

# TODO: Query Freqtrade API or SQLite for weekly profit
# TODO: Calculate ${RESERVE_PCT}% of profits
# TODO: Place XMR buy order on Kraken via CCXT

TIMESTAMP=$(date -Iseconds)
echo "[$TIMESTAMP] Reserve rebalance check. Dry run: $DRY_RUN" >> "$LOG_FILE"

if [ "$DRY_RUN" = true ]; then
    echo "    [DRY RUN] Would convert ${RESERVE_PCT}% of weekly profits to XMR"
else
    echo "    [NOT IMPLEMENTED] Kraken API integration pending"
    echo "    Set up API keys first: secrets set money_printer.kraken_api_key"
fi
