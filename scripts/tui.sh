#!/bin/bash
# Launch the Money Printer TUI dashboard.
# Usage: bash scripts/tui.sh
set -euo pipefail

BASE_DIR="$(cd "$(dirname "$0")/.." && pwd)"

if [ -f /opt/finops/venv/bin/activate ]; then
    source /opt/finops/venv/bin/activate
fi

export PYTHONPATH="$BASE_DIR:${PYTHONPATH:-}"

exec python -m tui.app
