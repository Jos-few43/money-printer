#!/usr/bin/env bash
# Evaluate trading bot graduation readiness.
# Usage: ./scripts/evaluate-graduation.sh [--json]
#
# Finds Freqtrade SQLite DB automatically from:
#   - money-printer/user_data/tradesbot.sqlite
#   - ~/.freqtrade/tradesbot.sqlite

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
JSON_MODE=""

for arg in "$@"; do
    case $arg in
        --json)
            JSON_MODE="--json"
            ;;
        -h|--help)
            echo "Usage: $0 [--json]"
            echo "  --json  Output machine-readable JSON"
            exit 0
            ;;
    esac
done

cd "$PROJECT_ROOT"

# Check Python is available
if ! command -v python3 &>/dev/null; then
    echo "Error: python3 not found" >&2
    exit 1
fi

# Run the evaluator
exec python3 "$SCRIPT_DIR/evaluate-graduation.py" $JSON_MODE
