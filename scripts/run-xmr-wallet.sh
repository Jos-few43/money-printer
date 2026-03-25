#!/usr/bin/env bash
# run-xmr-wallet.sh — Monero wallet RPC controller
# Manages monero-wallet-rpc connecting to a remote node for the agentic XMR wallet.
#
# Usage:
#   run-xmr-wallet.sh start           Start wallet RPC daemon
#   run-xmr-wallet.sh stop            Graceful stop (SIGTERM → SIGKILL)
#   run-xmr-wallet.sh restart         Stop then start
#   run-xmr-wallet.sh status          Show RPC status and wallet balance
#   run-xmr-wallet.sh logs            Tail the log file

set -euo pipefail

BASE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
MONERO_BIN="$HOME/opt-monero/bin"
WALLET_DIR="$HOME/opt-monero/wallets"
WALLET_FILE="$WALLET_DIR/agentic"
PID_FILE="$BASE_DIR/user_data/.xmr-wallet-rpc.pid"
LOG_FILE="$BASE_DIR/logs/xmr-wallet-rpc.log"
MONERO_LOG="$BASE_DIR/logs/xmr-wallet-rpc-monero.log"
RPC_PORT=18083
RPC_HOST="127.0.0.1"
DEFAULT_NODE="nodes.hashvault.pro:18081"

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_load_env() {
    [[ -f "$BASE_DIR/.env" ]] || { echo "ERROR: .env missing. Run: secrets inject money-printer" >&2; return 1; }
    # Parse .env safely (handles values with spaces)
    while IFS='=' read -r key value; do
        [[ "$key" =~ ^#.*$ || -z "$key" ]] && continue
        export "$key"="$value"
    done < "$BASE_DIR/.env"
}

_is_running() {
    [[ -f "$PID_FILE" ]] && kill -0 "$(cat "$PID_FILE")" 2>/dev/null
}

_check_binary() {
    if [[ ! -x "$MONERO_BIN/monero-wallet-rpc" ]]; then
        echo "ERROR: monero-wallet-rpc not found at $MONERO_BIN/"
        echo "Download from: https://downloads.getmonero.org/cli/linux64"
        return 1
    fi
}

_check_wallet() {
    if [[ ! -f "$WALLET_FILE.keys" ]]; then
        echo "ERROR: Wallet file not found at $WALLET_FILE"
        echo "Run the wallet restore step first (see docs)"
        return 1
    fi
}

_rpc_call() {
    local method="$1"
    local params="${2:-{}}"
    curl -s --digest -u "$XMR_RPC_USER:$XMR_RPC_PASS" \
        -X POST "http://$RPC_HOST:$RPC_PORT/json_rpc" \
        -H "Content-Type: application/json" \
        -d "{\"jsonrpc\":\"2.0\",\"id\":\"0\",\"method\":\"$method\",\"params\":$params}" 2>/dev/null
}

# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------

cmd_start() {
    _check_binary
    _check_wallet
    _load_env

    if _is_running; then
        echo "Already running (PID $(cat "$PID_FILE"))"
        return 0
    fi

    # Validate required env vars
    for var in XMR_RPC_USER XMR_RPC_PASS XMR_WALLET_PASSWORD; do
        if [[ -z "${!var:-}" ]]; then
            echo "ERROR: $var not set. Run: secrets inject money-printer" >&2
            return 1
        fi
    done

    local remote_node="${XMR_REMOTE_NODE:-$DEFAULT_NODE}"

    # Test remote node connectivity
    echo "Testing remote node $remote_node..."
    if ! curl -s --max-time 5 "http://$remote_node/get_info" >/dev/null 2>&1; then
        echo "WARNING: Could not reach $remote_node — wallet will start but may not sync"
    fi

    mkdir -p "$(dirname "$LOG_FILE")"

    echo "Starting monero-wallet-rpc on $RPC_HOST:$RPC_PORT..."
    nohup "$MONERO_BIN/monero-wallet-rpc" \
        --wallet-file "$WALLET_FILE" \
        --password "$XMR_WALLET_PASSWORD" \
        --rpc-bind-ip "$RPC_HOST" \
        --rpc-bind-port "$RPC_PORT" \
        --rpc-login "$XMR_RPC_USER:$XMR_RPC_PASS" \
        --daemon-address "$remote_node" \
        --trusted-daemon \
        --log-file "$MONERO_LOG" \
        --log-level 1 \
        >> "$LOG_FILE" 2>&1 &

    local pid=$!
    echo "$pid" > "$PID_FILE"

    # Wait a moment and verify it started
    sleep 2
    if kill -0 "$pid" 2>/dev/null; then
        echo "Started (PID $pid)"
        echo "RPC: http://$RPC_HOST:$RPC_PORT/json_rpc"
        echo "Remote node: $remote_node"
    else
        echo "ERROR: Process exited immediately. Check logs:"
        tail -10 "$LOG_FILE"
        rm -f "$PID_FILE"
        return 1
    fi
}

cmd_stop() {
    if ! _is_running; then
        echo "Not running"
        rm -f "$PID_FILE"
        return 0
    fi

    local pid
    pid=$(cat "$PID_FILE")
    echo "Stopping (PID $pid)..."
    kill "$pid" 2>/dev/null || true

    # Wait up to 15s for graceful shutdown
    local i=0
    while kill -0 "$pid" 2>/dev/null && (( i < 15 )); do
        sleep 1
        ((i++))
    done

    if kill -0 "$pid" 2>/dev/null; then
        echo "Force killing..."
        kill -9 "$pid" 2>/dev/null || true
    fi

    rm -f "$PID_FILE"
    echo "Stopped"
}

cmd_restart() {
    cmd_stop
    sleep 1
    cmd_start
}

cmd_status() {
    _load_env 2>/dev/null || true

    if ! _is_running; then
        echo "XMR Wallet RPC: NOT RUNNING"
        return 0
    fi

    local pid
    pid=$(cat "$PID_FILE")
    local uptime
    uptime=$(ps -o etime= -p "$pid" 2>/dev/null | xargs)

    echo "XMR Wallet RPC: RUNNING (PID $pid, uptime $uptime)"
    echo "Endpoint: http://$RPC_HOST:$RPC_PORT/json_rpc"

    # Query balance via RPC
    if [[ -n "${XMR_RPC_USER:-}" && -n "${XMR_RPC_PASS:-}" ]]; then
        local resp
        resp=$(_rpc_call "get_balance")
        if [[ -n "$resp" ]]; then
            local balance unlocked
            balance=$(echo "$resp" | python3 -c "import sys,json; d=json.load(sys.stdin); print(d.get('result',{}).get('balance',0))" 2>/dev/null || echo 0)
            unlocked=$(echo "$resp" | python3 -c "import sys,json; d=json.load(sys.stdin); print(d.get('result',{}).get('unlocked_balance',0))" 2>/dev/null || echo 0)
            echo "Balance: $(python3 -c "print(f'{$balance / 1e12:.12f}')") XMR"
            echo "Unlocked: $(python3 -c "print(f'{$unlocked / 1e12:.12f}')") XMR"
        else
            echo "Could not query RPC (may still be syncing)"
        fi

        # Sync height
        resp=$(_rpc_call "get_height")
        if [[ -n "$resp" ]]; then
            local height
            height=$(echo "$resp" | python3 -c "import sys,json; d=json.load(sys.stdin); print(d.get('result',{}).get('height',0))" 2>/dev/null || echo "?")
            echo "Wallet height: $height"
        fi
    fi
}

cmd_logs() {
    if [[ -f "$LOG_FILE" ]]; then
        tail -f "$LOG_FILE"
    else
        echo "No log file at $LOG_FILE"
    fi
}

# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

case "${1:-status}" in
    start)   cmd_start ;;
    stop)    cmd_stop ;;
    restart) cmd_restart ;;
    status)  cmd_status ;;
    logs)    cmd_logs ;;
    *)
        echo "Usage: $0 {start|stop|restart|status|logs}"
        exit 1
        ;;
esac
