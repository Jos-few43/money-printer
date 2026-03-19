#!/bin/bash
# Convert a percentage of trading profits to XMR reserve on Kraken.
# Usage: reserve-rebalance.sh [--dry-run]
#
# This script is meant to be run weekly via cron or manually.
# It checks trading P&L, calculates 20%% of profits, and places a
# spot market buy for XMR/USDT on Kraken via ccxt.
set -euo pipefail

DRY_RUN=false
if [ "${1:-}" = "--dry-run" ]; then
    DRY_RUN=true
fi

BASE_DIR="$(cd "$(dirname "$0")/.." && pwd)"
LOG_FILE="$BASE_DIR/user_data/logs/reserve-rebalance.log"
mkdir -p "$(dirname "$LOG_FILE")"

SCRIPT_DIR="$BASE_DIR/monitoring"
PYTHON_BIN="${PYTHON_BIN:-/opt/finops/venv/bin/python}"
PYTHON_SCRIPT="$SCRIPT_DIR/reserve_rebalance.py"

# Activate venv and source .env if present
if [ -f /opt/finops/venv/bin/activate ]; then
    source /opt/finops/venv/bin/activate
fi

if [ -f "$BASE_DIR/.env" ]; then
    set -a
    source "$BASE_DIR/.env"
    set +a
fi

if [ ! -f "$PYTHON_SCRIPT" ]; then
    echo "ERROR: $PYTHON_SCRIPT not found" >&2
    exit 1
fi

echo "==> XMR Reserve Rebalancing"
echo "    Base dir: $BASE_DIR"
echo ""

if [ ! -x "$PYTHON_BIN" ]; then
    echo "ERROR: Python not found at $PYTHON_BIN (run inside finops-dev container)" >&2
    exit 1
fi

"$PYTHON_BIN" "$PYTHON_SCRIPT" $([ "$DRY_RUN" = true ] && echo "--dry-run")
