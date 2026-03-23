#!/bin/bash
# Paper trading controller.
# Usage: run-paper.sh {start|stop|status|logs} <strategy> [exchange] [tier] [pairlist]
#
# start   — launch paper trader in background, save PID
# stop    — stop running paper trader
# status  — show if running + P&L summary
# logs    — tail the log file
#
# Nothing auto-starts. Run 'start' explicitly when you want paper trading.
set -euo pipefail

ACTION="${1:-status}"
STRATEGY="${2:-EMATrendStrategy}"
EXCHANGE="${3:-binance-us}"
TIER="${4:-starter}"
PAIRLIST="${5:-spot-btc-eth}"

BASE_DIR="$(cd "$(dirname "$0")/.." && pwd)"
PID_FILE="$BASE_DIR/user_data/.paper-${STRATEGY}-${EXCHANGE}.pid"
LOG_FILE="$BASE_DIR/user_data/paper-${STRATEGY}-${EXCHANGE}.log"
DB_FILE="$BASE_DIR/user_data/paper-${STRATEGY}-${EXCHANGE}.sqlite"
STRATEGY_PATH="$BASE_DIR/strategies/crypto"
EXCHANGE_CFG="$BASE_DIR/config/exchange/${EXCHANGE}-paper.json"
TIER_CFG="$BASE_DIR/config/tiers/${TIER}.json"
PAIRLIST_CFG="$BASE_DIR/config/pairlist/${PAIRLIST}.json"

_is_running() {
    [ -f "$PID_FILE" ] && kill -0 "$(cat "$PID_FILE")" 2>/dev/null
}

case "$ACTION" in
    start)
        if _is_running; then
            echo "Already running (PID $(cat "$PID_FILE"))"
            exit 0
        fi

        for cfg in "$EXCHANGE_CFG" "$TIER_CFG" "$PAIRLIST_CFG"; do
            if [ ! -f "$cfg" ]; then
                echo "ERROR: Config not found: $cfg" >&2
                exit 1
            fi
        done

        # Activate venv with self-contained PYTHONPATH
        if [ -f /opt/finops/venv/bin/activate ]; then
            source /opt/finops/venv/bin/activate
            export PYTHONPATH="$BASE_DIR:${PYTHONPATH:-}"
        fi

        echo "==> Starting Paper Trader"
        echo "    Strategy: $STRATEGY"
        echo "    Exchange: $EXCHANGE ($TIER tier)"
        echo "    Pairlist: $PAIRLIST"
        echo "    Mode: DRY RUN (no real money)"
        echo "    Log: $LOG_FILE"
        echo "    DB: $DB_FILE"

        nohup bash -c '
            source /opt/finops/venv/bin/activate
            BACKOFF_INITIAL=10
            BACKOFF_MAX=300
            BACKOFF_SCHEDULE=(10 30 60 300)
            ATTEMPT=0
            FT_PID=""

            _cleanup() {
                echo "[SUPERVISOR] Received stop signal, shutting down..."
                [ -n "$FT_PID" ] && kill "$FT_PID" 2>/dev/null
                wait "$FT_PID" 2>/dev/null
                exit 0
            }
            trap _cleanup SIGTERM SIGINT

            while true; do
                START_TIME=$(date +%s)

                freqtrade trade \
                    --config "'"$EXCHANGE_CFG"'" \
                    --config "'"$TIER_CFG"'" \
                    --config "'"$PAIRLIST_CFG"'" \
                    --config <(echo '"'"'{"initial_state": "running"}'"'"') \
                    --strategy "'"$STRATEGY"'" \
                    --strategy-path "'"$STRATEGY_PATH"'" \
                    --db-url "sqlite:///'"$DB_FILE"'" &
                FT_PID=$!
                wait "$FT_PID"
                EXIT_CODE=$?
                FT_PID=""

                # Clean exit (code 0) — dont retry
                if [ "$EXIT_CODE" -eq 0 ]; then
                    echo "[SUPERVISOR] freqtrade exited cleanly (code 0), not restarting"
                    break
                fi

                # Check if we ran long enough to reset backoff
                ELAPSED=$(( $(date +%s) - START_TIME ))
                if [ "$ELAPSED" -ge 300 ]; then
                    ATTEMPT=0
                    echo "[SUPERVISOR] freqtrade ran for ${ELAPSED}s, resetting backoff"
                fi

                # Calculate delay from schedule
                if [ "$ATTEMPT" -lt ${#BACKOFF_SCHEDULE[@]} ]; then
                    DELAY=${BACKOFF_SCHEDULE[$ATTEMPT]}
                else
                    DELAY=$BACKOFF_MAX
                fi
                ATTEMPT=$((ATTEMPT + 1))

                echo "[SUPERVISOR] freqtrade exited with code $EXIT_CODE, restarting in ${DELAY}s (attempt $ATTEMPT)"
                sleep "$DELAY"
            done
        ' > "$LOG_FILE" 2>&1 &

        echo $! > "$PID_FILE"
        echo "==> Started (PID $(cat "$PID_FILE"))"
        ;;

    stop)
        if ! _is_running; then
            echo "Not running"
            rm -f "$PID_FILE"
            exit 0
        fi
        PID=$(cat "$PID_FILE")
        kill "$PID"
        rm -f "$PID_FILE"
        echo "==> Stopped (PID $PID)"
        ;;

    status)
        if _is_running; then
            PID=$(cat "$PID_FILE")
            UPTIME=$(ps -o etime= -p "$PID" 2>/dev/null | xargs)
            echo "==> RUNNING (PID $PID, uptime $UPTIME)"
        else
            echo "==> STOPPED"
            rm -f "$PID_FILE" 2>/dev/null
        fi

        if [ -f "$BASE_DIR/scripts/paper-status.sh" ] && [ -f "$DB_FILE" ]; then
            echo ""
            bash "$BASE_DIR/scripts/paper-status.sh" "$DB_FILE"
        elif [ ! -f "$DB_FILE" ]; then
            echo "    No trades yet (DB not created)"
        fi
        ;;

    logs)
        if [ -f "$LOG_FILE" ]; then
            tail -f "$LOG_FILE"
        else
            echo "No log file found"
        fi
        ;;

    *)
        echo "Usage: $0 {start|stop|status|logs} <strategy> [exchange] [tier] [pairlist]"
        exit 1
        ;;
    esac
