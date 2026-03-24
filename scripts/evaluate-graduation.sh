#!/usr/bin/env bash
# Evaluate trading bot graduation readiness.
# Usage: ./scripts/evaluate-graduation.sh [--json] [--db-path PATH]
#
# Finds Freqtrade SQLite DB automatically from:
#   - money-printer/user_data/tradesbot.sqlite
#   - ~/.freqtrade/tradesbot.sqlite
# Or specify explicitly with --db-path

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
JSON_MODE=""
DB_PATH=""

while [[ $# -gt 0 ]]; do
    case $1 in
        --json)
            JSON_MODE="--json"
            shift
            ;;
        --db-path)
            DB_PATH="$2"
            shift 2
            ;;
        -h|--help)
            echo "Usage: $0 [--json] [--db-path PATH]"
            echo "  --json       Output machine-readable JSON"
            echo "  --db-path    Path to specific SQLite database"
            exit 0
            ;;
        *)
            echo "Unknown option: $1" >&2
            exit 1
            ;;
    esac
done

cd "$PROJECT_ROOT"

# Check Python is available
if ! command -v python3 &>/dev/null; then
    echo "Error: python3 not found" >&2
    exit 1
fi

# Build Python args
PYTHON_ARGS=""
[ -n "$JSON_MODE" ] && PYTHON_ARGS="$PYTHON_ARGS --json"
[ -n "$DB_PATH" ] && PYTHON_ARGS="$PYTHON_ARGS --db-path '$DB_PATH'"

# Run the evaluator
eval exec python3 "$SCRIPT_DIR/evaluate-graduation.py" $PYTHON_ARGS
