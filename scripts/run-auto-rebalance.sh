#!/usr/bin/env bash

# Auto-rebalancing wrapper script
# Buys dips, takes profits on rebounds, and stakes flex
# Use --live flag for live trading (default: dry-run mode)

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"

# Activate virtual environment if it exists
if [ -f "$PROJECT_ROOT/opt/finops/venv/bin/activate" ]; then
    source "$PROJECT_ROOT/opt/finops/venv/bin/activate"
fi

# Run the auto-rebalance script
python "$PROJECT_ROOT/monitoring/auto-rebalance.py" "$@"