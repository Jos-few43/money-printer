#!/bin/bash
# Arbitrage monitor controller.
# Usage: run-arb-monitor.sh {start|stop|status|logs} [exchange] [tier]
#
# start   — launch monitor in background, save PID
# stop    — stop running monitor
# status  — show if running + last opportunities
# logs    — tail the log file
#
# Nothing auto-starts. Run 'start' explicitly when you want monitoring.
set -euo pipefail

ACTION="${1:-status}"
EXCHANGE="${2:-binanceus}"
TIER="${3:-starter}"

BASE_DIR="$(cd "$(dirname "$0")/.." && pwd)"
PID_FILE="$BASE_DIR/user_data/.arb-monitor.pid"
LOG_FILE="$BASE_DIR/user_data/arb-monitor.log"
CSV_FILE="$BASE_DIR/user_data/arb-opportunities.csv"
STRATEGY_PATH="$BASE_DIR/strategies/crypto"
EXCHANGE_CFG="$BASE_DIR/config/exchanges/${EXCHANGE}.json"
TIER_CFG="$BASE_DIR/config/tiers/${TIER}.json"
PAIRLIST_CFG="$BASE_DIR/config/pairlist/arb-monitor.json"
DEX_CFG="$BASE_DIR/config/dex/rpc-endpoints.json"

_is_running() {
    [ -f "$PID_FILE" ] && kill -0 "$(cat "$PID_FILE")" 2>/dev/null
}

_inject_secrets() {
    if [ -f "$DEX_CFG" ]; then
        if [ -n "${ALCHEMY_API_KEY:-}" ]; then
            python3 -c "
import json
with open('$DEX_CFG') as f: cfg = json.load(f)
cfg['ethereum']['rpc_url'] = 'https://eth-mainnet.g.alchemy.com/v2/${ALCHEMY_API_KEY}'
cfg['base']['rpc_url'] = 'https://base-mainnet.g.alchemy.com/v2/${ALCHEMY_API_KEY}'
with open('$DEX_CFG', 'w') as f: json.dump(cfg, f, indent=4)
"
            echo "    DEX: injected Alchemy RPC URLs"
        fi
        if [ -n "${JUPITER_API_KEY:-}" ]; then
            python3 -c "
import json
with open('$DEX_CFG') as f: cfg = json.load(f)
cfg['solana']['api_key'] = '${JUPITER_API_KEY}'
with open('$DEX_CFG', 'w') as f: json.dump(cfg, f, indent=4)
"
            echo "    DEX: injected Jupiter API key"
        fi
    fi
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

        source /opt/finops/venv/bin/activate

        echo "==> Starting Arbitrage Monitor"
        echo "    Exchange: ${EXCHANGE} (${TIER} tier)"
        echo "    CEX: binanceus, kraken"
        _inject_secrets
        echo "    DEX: jupiter_sol, uniswap_eth, uniswap_base"
        echo "    Log: $LOG_FILE"
        echo "    CSV: $CSV_FILE"

        nohup freqtrade trade \
            --config "$EXCHANGE_CFG" \
            --config "$TIER_CFG" \
            --config "$PAIRLIST_CFG" \
            --config <(echo '{"initial_state": "running"}') \
            --strategy ArbitrageStrategy \
            --strategy-path "$STRATEGY_PATH" \
            --db-url "sqlite:///$BASE_DIR/user_data/paper-ArbitrageStrategy-${EXCHANGE}.sqlite" \
            > "$LOG_FILE" 2>&1 &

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

        if [ -f "$CSV_FILE" ]; then
            LINES=$(wc -l < "$CSV_FILE")
            echo "    Opportunities logged: $((LINES - 1))"
            echo "    Last 5:"
            tail -5 "$CSV_FILE" | column -t -s,
        else
            echo "    No opportunities logged yet"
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
        echo "Usage: $0 {start|stop|status|logs} [exchange] [tier]"
        exit 1
        ;;
esac
