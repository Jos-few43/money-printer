#!/bin/bash
# Kraken Earn staking manager — 3-layer automated staking.
# Usage: run-staking.sh {status|stake|optimize|yield} [--live] [-v]
#
# Commands:
#   status    Show current balances, staked positions, and APRs
#   stake     Layer 1 — flex-stake all idle balances above threshold
#   optimize  Layer 2 — move inactive flex positions to bonded
#   yield     Layer 3 — buy and stake top high-yield assets
#
# By default all write commands run in dry-run mode. Pass --live to execute.
set -euo pipefail

COMMAND="${1:-}"
if [ -z "$COMMAND" ]; then
    echo "Usage: run-staking.sh {status|stake|optimize|yield} [--live] [-v]" >&2
    exit 1
fi

shift

BASE_DIR="$(cd "$(dirname "$0")/.." && pwd)"
PYTHON_BIN="${PYTHON_BIN:-/opt/finops/venv/bin/python}"
PYTHON_SCRIPT="$BASE_DIR/monitoring/staking_manager.py"

# Activate venv
if [ -f /opt/finops/venv/bin/activate ]; then
    source /opt/finops/venv/bin/activate
fi

# Source .env for API keys
if [ -f "$BASE_DIR/.env" ]; then
    set -a
    source "$BASE_DIR/.env"
    set +a
fi

if [ ! -f "$PYTHON_SCRIPT" ]; then
    echo "ERROR: $PYTHON_SCRIPT not found" >&2
    exit 1
fi

if [ ! -x "$PYTHON_BIN" ]; then
    echo "ERROR: Python not found at $PYTHON_BIN (run inside finops-dev container)" >&2
    exit 1
fi

echo "==> Kraken Staking Manager: $COMMAND"
echo "    Base dir: $BASE_DIR"
echo ""

exec "$PYTHON_BIN" "$PYTHON_SCRIPT" "$COMMAND" "$@"
