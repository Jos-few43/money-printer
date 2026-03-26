#!/usr/bin/env bash
# trading-ctl.sh — Unified trading bot controller
# Manages all Freqtrade bots with start/stop/restart/status/logs commands.
#
# Usage:
#   trading-ctl.sh start [filter]     Start bots (all|paper|live|key|strategy)
#   trading-ctl.sh stop [filter]      Graceful stop (SIGTERM → SIGKILL)
#   trading-ctl.sh restart [filter]   Stop then start
#   trading-ctl.sh status [filter]    Dashboard with PID, uptime, P&L
#   trading-ctl.sh logs <key>         Tail log for a specific bot
#   trading-ctl.sh list               Show bot registry
#
# Filters: "all" (default), "paper", "live", exact key, or strategy substring

set -euo pipefail

BASE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VENV_PATH="/opt/finops/venv"
PID_DIR="$BASE_DIR/user_data"
LOG_DIR="$BASE_DIR/logs"
STRATEGY_PATH="$BASE_DIR/strategies/crypto"
LAUNCH_DELAY=3  # seconds between bot starts

# ---------------------------------------------------------------------------
# Bot Registry
# Format: strategy:exchange:mode:exchange_cfg:tier_cfg:pairlist_cfg:needs_keys
# ---------------------------------------------------------------------------

declare -A BOTS=(
    [bb-kraken-live]="BollingerBounceStrategy:kraken:live:kraken-live:starter-live:kraken-eur-btc-eth:yes"
    [supertrend-kraken]="SupertrendMomentumStrategy:kraken:paper:kraken-paper:supertrend-paper:kraken-eur-btc-eth:yes"
    [macd-kraken]="MACDCrossStrategy:kraken:paper:kraken-paper:macd-paper:kraken-eur-btc-eth:yes"
    [donchian-kraken]="DonchianBreakoutStrategy:kraken:paper:kraken-paper:donchian-paper:kraken-eur-btc-eth:yes"
    [regime-kraken]="RegimeAdaptiveStrategy:kraken:paper:kraken-paper:regime-paper:kraken-eur-btc-eth:yes"
    [ttm-binanceus]="TTMSqueezeStrategy:binance-us:paper:binance-us-paper:ttm-paper:spot-top10-volume:no"
    [arb-binanceus]="ArbitrageStrategy:binance-us:paper:binanceus:arb-paper:arb-expanded:no"
    [onchain-binanceus]="OnChainMomentumStrategy:binance-us:paper:binance-us-paper:onchain-paper:spot-top10-volume:no"
    [sentiment-binanceus]="SentimentMeanReversionStrategy:binance-us:paper:binance-us-paper:sentiment-paper:spot-btc-eth:no"
    [hedge-binanceus]="CrossAssetHedgeStrategy:binance-us:paper:binance-us-paper:hedge-paper:spot-btc-eth:no"
    [rsibb-binanceus]="RSIBBStrategy:binance-us:paper:binance-us-paper:rsibb-paper:spot-top10:no"
    [bb-binanceus]="BollingerBounceStrategy:binance-us:paper:binance-us-paper:bb-paper:spot-top10:no"
    [mtf-binanceus]="MTFStrategy:binance-us:paper:binance-us-paper:mtf-paper:spot-top10:no"
)

# Ordered list for consistent display
BOT_ORDER=(
    bb-kraken-live
    bb-binanceus
    supertrend-kraken macd-kraken donchian-kraken regime-kraken
    ttm-binanceus arb-binanceus onchain-binanceus sentiment-binanceus hedge-binanceus
    rsibb-binanceus mtf-binanceus
)

# ---------------------------------------------------------------------------
# Registry helpers
# ---------------------------------------------------------------------------

_bot_field() { echo "${BOTS[$1]}" | cut -d: -f"$2"; }
_pid_file() { echo "$PID_DIR/.bot-${1}.pid"; }
_log_file() { echo "$LOG_DIR/bot-${1}.log"; }

_db_url() {
    local strategy exchange mode
    strategy=$(_bot_field "$1" 1)
    exchange=$(_bot_field "$1" 2)
    mode=$(_bot_field "$1" 3)
    echo "sqlite:///$BASE_DIR/user_data/${mode}-${strategy}-${exchange}.sqlite"
}

_is_running() {
    local pf
    pf=$(_pid_file "$1")
    [[ -f "$pf" ]] && kill -0 "$(cat "$pf")" 2>/dev/null
}

# ---------------------------------------------------------------------------
# Config builder
# ---------------------------------------------------------------------------

_make_key_overlay() {
    # Create temp JSON with API keys for Kraken bots
    local exchange="$1" mode="$2"
    local tmp
    tmp=$(mktemp "/tmp/trading-ctl-overlay-XXXXXX.json")

    [[ -f "$BASE_DIR/.env" ]] || { echo "ERROR: .env missing. Run: secrets inject money-printer" >&2; return 1; }

    # Source .env to get keys
    local api_key api_secret
    api_key=$(bash -c "set -a; source '$BASE_DIR/.env'; echo \"\$KRAKEN_API_KEY\"")
    api_secret=$(bash -c "set -a; source '$BASE_DIR/.env'; echo \"\$KRAKEN_API_SECRET\"")

    if [[ -z "$api_key" || -z "$api_secret" ]]; then
        echo "ERROR: KRAKEN_API_KEY or KRAKEN_API_SECRET not set in .env" >&2
        rm -f "$tmp"
        return 1
    fi

    local dry_run="true"
    [[ "$mode" == "live" ]] && dry_run="false"

    cat > "$tmp" <<EOFCFG
{
    "dry_run": ${dry_run},
    "exchange": {
        "name": "kraken",
        "key": "${api_key}",
        "secret": "${api_secret}",
        "ccxt_sync_config": {},
        "ccxt_async_config": {}
    },
    "entry_pricing": {"price_side": "same", "use_order_book": true, "order_book_top": 1},
    "exit_pricing": {"price_side": "same", "use_order_book": true, "order_book_top": 1},
    "stake_amount": "unlimited",
    "tradable_balance_ratio": 0.99
}
EOFCFG

    echo "$tmp"
}

# ---------------------------------------------------------------------------
# Start bot with supervisor
# ---------------------------------------------------------------------------

_start_bot() {
    local key="$1"
    [[ -n "${BOTS[$key]+x}" ]] || { echo "ERROR: Unknown bot key '$key'" >&2; return 1; }

    if _is_running "$key"; then
        echo "[$key] Already running (PID $(cat "$(_pid_file "$key")"))"
        return 0
    fi

    local strategy exchange mode exchange_cfg tier_cfg pairlist_cfg needs_keys
    strategy=$(_bot_field "$key" 1)
    exchange=$(_bot_field "$key" 2)
    mode=$(_bot_field "$key" 3)
    exchange_cfg="$BASE_DIR/config/exchange/$(_bot_field "$key" 4).json"
    tier_cfg="$BASE_DIR/config/tiers/$(_bot_field "$key" 5).json"
    pairlist_cfg="$BASE_DIR/config/pairlist/$(_bot_field "$key" 6).json"
    needs_keys=$(_bot_field "$key" 7)

    # Validate configs
    for cfg in "$exchange_cfg" "$tier_cfg" "$pairlist_cfg"; do
        if [[ ! -f "$cfg" ]]; then
            echo "ERROR: Config not found: $cfg" >&2
            return 1
        fi
    done

    # Live mode confirmation
    if [[ "$mode" == "live" ]]; then
        echo "╔══════════════════════════════════════════╗"
        echo "║  ⚠️  LIVE TRADING — REAL MONEY AT RISK  ║"
        echo "╠══════════════════════════════════════════╣"
        echo "║  Strategy: $strategy"
        echo "║  Exchange: $exchange"
        echo "╚══════════════════════════════════════════╝"
        read -r -p "Type 'LIVE' to confirm: " confirm
        if [[ "$confirm" != "LIVE" ]]; then
            echo "[$key] Aborted"
            return 0
        fi
    fi

    # Build config args
    local config_args="--config $exchange_cfg --config $tier_cfg --config $pairlist_cfg"
    local overlay_file=""

    if [[ "$needs_keys" == "yes" ]]; then
        overlay_file=$(_make_key_overlay "$exchange" "$mode") || return 1
        config_args="--config $overlay_file $config_args"
    fi

    local db_url log_file pid_file
    db_url=$(_db_url "$key")
    log_file=$(_log_file "$key")
    pid_file=$(_pid_file "$key")

    mkdir -p "$LOG_DIR" "$PID_DIR"

    # Launch supervisor subshell
    nohup bash -c '
        [[ -f "'"$VENV_PATH"'/bin/activate" ]] && source "'"$VENV_PATH"'/bin/activate"
        export PYTHONPATH="'"$BASE_DIR"':${PYTHONPATH:-}"
        [[ -f "'"$BASE_DIR"'/.env" ]] && { set -a; source "'"$BASE_DIR"'/.env"; set +a; }

        BACKOFF=(10 30 60 300)
        ATTEMPT=0
        FT_PID=""

        _cleanup() {
            echo "[SUPERVISOR:'"$key"'] Received stop signal"
            [[ -n "$FT_PID" ]] && kill "$FT_PID" 2>/dev/null
            wait "$FT_PID" 2>/dev/null
            '"$(if [[ -n "$overlay_file" ]]; then echo "rm -f '$overlay_file'"; fi)"'
            exit 0
        }
        trap _cleanup SIGTERM SIGINT

        echo "[SUPERVISOR:'"$key"'] Starting ($(date))"

        while true; do
            START_TIME=$(date +%s)

            freqtrade trade \
                '"$config_args"' \
                --strategy '"$strategy"' \
                --strategy-path '"$STRATEGY_PATH"' \
                --db-url "'"$db_url"'" &
            FT_PID=$!
            wait "$FT_PID"
            EXIT_CODE=$?
            FT_PID=""

            if [[ "$EXIT_CODE" -eq 0 ]]; then
                echo "[SUPERVISOR:'"$key"'] Clean exit, not restarting"
                break
            fi

            ELAPSED=$(( $(date +%s) - START_TIME ))
            if [[ "$ELAPSED" -ge 300 ]]; then
                ATTEMPT=0
                echo "[SUPERVISOR:'"$key"'] Ran ${ELAPSED}s, reset backoff"
            fi

            DELAY=${BACKOFF[$ATTEMPT]:-300}
            (( ATTEMPT++ )) || true
            echo "[SUPERVISOR:'"$key"'] Exit $EXIT_CODE, restart in ${DELAY}s (attempt $ATTEMPT)"
            sleep "$DELAY"
        done

        '"$(if [[ -n "$overlay_file" ]]; then echo "rm -f '$overlay_file'"; fi)"'
    ' >> "$log_file" 2>&1 &

    echo $! > "$pid_file"
    echo "[$key] Started (PID $!, mode: $mode, log: $log_file)"
}

# ---------------------------------------------------------------------------
# Stop bot
# ---------------------------------------------------------------------------

_stop_bot() {
    local key="$1"
    [[ -n "${BOTS[$key]+x}" ]] || { echo "ERROR: Unknown bot key '$key'" >&2; return 1; }

    local pid_file
    pid_file=$(_pid_file "$key")

    if ! _is_running "$key"; then
        echo "[$key] Not running"
        rm -f "$pid_file"
        return 0
    fi

    local pid
    pid=$(cat "$pid_file")
    echo "[$key] Stopping PID $pid..."
    kill "$pid" 2>/dev/null || true

    local waited=0
    while kill -0 "$pid" 2>/dev/null && [[ $waited -lt 15 ]]; do
        sleep 1
        (( waited++ )) || true
    done

    if kill -0 "$pid" 2>/dev/null; then
        echo "[$key] Force-killing after ${waited}s"
        kill -9 "$pid" 2>/dev/null || true
        sleep 1
    fi

    rm -f "$pid_file"
    echo "[$key] Stopped"
}

# ---------------------------------------------------------------------------
# Filter resolution
# ---------------------------------------------------------------------------

_resolve_filter() {
    local filter="${1:-all}"
    local matched=()

    for key in "${BOT_ORDER[@]}"; do
        [[ -n "${BOTS[$key]+x}" ]] || continue
        local mode strategy
        mode=$(_bot_field "$key" 3)
        strategy=$(_bot_field "$key" 1)

        case "$filter" in
            all)
                matched+=("$key") ;;
            paper|live)
                [[ "$mode" == "$filter" ]] && matched+=("$key") ;;
            *)
                # Match exact key, strategy substring (case-insensitive), or exchange substring
                if [[ "$key" == "$filter" ]]; then
                    matched+=("$key")
                elif [[ "${strategy,,}" == *"${filter,,}"* ]]; then
                    matched+=("$key")
                elif [[ "${key,,}" == *"${filter,,}"* ]]; then
                    matched+=("$key")
                fi
                ;;
        esac
    done

    printf '%s\n' "${matched[@]}"
}

# ---------------------------------------------------------------------------
# Status dashboard
# ---------------------------------------------------------------------------

_pnl_quick() {
    local db_file="$1"
    [[ -f "$db_file" ]] || { echo "no-db"; return; }
    python3 -c "
import sqlite3, sys
try:
    conn = sqlite3.connect('$db_file')
    r = conn.execute('SELECT COUNT(*), COALESCE(SUM(close_profit_abs),0) FROM trades WHERE close_date IS NOT NULL').fetchone()
    print(f'trades={r[0]} pnl={r[1]:.2f}')
except Exception:
    print('db-err')
" 2>/dev/null || echo "db-err"
}

cmd_status() {
    local filter="${1:-all}"
    local keys
    mapfile -t keys < <(_resolve_filter "$filter")

    if [[ ${#keys[@]} -eq 0 ]]; then
        echo "No bots match filter '$filter'"
        return 0
    fi

    printf "%-22s %-7s %-8s %-12s %-30s %-12s %s\n" \
        "BOT" "MODE" "STATUS" "PID/UPTIME" "STRATEGY" "EXCHANGE" "P&L"
    printf '%0.s─' {1..105}; echo

    for key in "${keys[@]}"; do
        local strategy exchange mode
        strategy=$(_bot_field "$key" 1)
        exchange=$(_bot_field "$key" 2)
        mode=$(_bot_field "$key" 3)

        local db_file="$BASE_DIR/user_data/${mode}-${strategy}-${exchange}.sqlite"
        local pnl
        pnl=$(_pnl_quick "$db_file")

        local mode_display
        [[ "$mode" == "live" ]] && mode_display="LIVE" || mode_display="paper"

        if _is_running "$key"; then
            local pid uptime
            pid=$(cat "$(_pid_file "$key")")
            uptime=$(ps -o etime= -p "$pid" 2>/dev/null | xargs || echo "?")
            printf "%-22s %-7s \033[32m%-8s\033[0m %-12s %-30s %-12s %s\n" \
                "$key" "$mode_display" "RUNNING" "$pid/$uptime" "$strategy" "$exchange" "$pnl"
        else
            rm -f "$(_pid_file "$key")" 2>/dev/null
            printf "%-22s %-7s \033[31m%-8s\033[0m %-12s %-30s %-12s %s\n" \
                "$key" "$mode_display" "STOPPED" "-" "$strategy" "$exchange" "$pnl"
        fi
    done
}

# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------

cmd_start() {
    local filter="${1:-all}"
    local keys
    mapfile -t keys < <(_resolve_filter "$filter")

    if [[ ${#keys[@]} -eq 0 ]]; then
        echo "No bots match filter '$filter'"
        return 1
    fi

    local count=0
    for key in "${keys[@]}"; do
        [[ $count -gt 0 && ${#keys[@]} -gt 1 ]] && sleep "$LAUNCH_DELAY"
        _start_bot "$key"
        (( count++ )) || true
    done
}

cmd_stop() {
    local filter="${1:-all}"
    local keys
    mapfile -t keys < <(_resolve_filter "$filter")

    if [[ ${#keys[@]} -eq 0 ]]; then
        echo "No bots match filter '$filter'"
        return 0
    fi

    for key in "${keys[@]}"; do
        _stop_bot "$key"
    done
}

cmd_restart() {
    local filter="${1:-all}"
    local keys
    mapfile -t keys < <(_resolve_filter "$filter")

    if [[ ${#keys[@]} -eq 0 ]]; then
        echo "No bots match filter '$filter'"
        return 1
    fi

    for key in "${keys[@]}"; do
        _stop_bot "$key"
    done

    local count=0
    for key in "${keys[@]}"; do
        [[ $count -gt 0 && ${#keys[@]} -gt 1 ]] && sleep "$LAUNCH_DELAY"
        _start_bot "$key"
        (( count++ )) || true
    done
}

cmd_logs() {
    local key="${1:-}"
    if [[ -z "$key" ]]; then
        echo "Usage: trading-ctl.sh logs <bot-key>"
        echo "Run 'trading-ctl.sh list' to see available keys."
        return 1
    fi
    [[ -n "${BOTS[$key]+x}" ]] || { echo "ERROR: Unknown bot key '$key'. Run 'list' to see keys." >&2; return 1; }
    local log_file
    log_file=$(_log_file "$key")
    if [[ ! -f "$log_file" ]]; then
        echo "No log yet for $key ($log_file)"
        return 0
    fi
    tail -f "$log_file"
}

cmd_list() {
    printf "%-22s %-30s %-12s %-7s %s\n" "KEY" "STRATEGY" "EXCHANGE" "MODE" "NEEDS_KEYS"
    printf '%0.s─' {1..85}; echo
    for key in "${BOT_ORDER[@]}"; do
        [[ -n "${BOTS[$key]+x}" ]] || continue
        printf "%-22s %-30s %-12s %-7s %s\n" \
            "$key" \
            "$(_bot_field "$key" 1)" \
            "$(_bot_field "$key" 2)" \
            "$(_bot_field "$key" 3)" \
            "$(_bot_field "$key" 7)"
    done
}

cmd_promote() {
    local key="${1:?Usage: trading-ctl.sh promote <bot-key>}"
    [[ -n "${BOTS[$key]+x}" ]] || { echo "ERROR: Unknown bot key '$key'" >&2; return 1; }

    local mode
    mode=$(_bot_field "$key" 3)
    if [[ "$mode" == "live" ]]; then
        echo "[$key] Already in live mode — nothing to promote."
        return 0
    fi

    # Run graduation evaluator
    echo "[$key] Running graduation evaluation..."
    local eval_output
    if ! eval_output=$(python3 "$BASE_DIR/scripts/evaluate-graduation.py" --bot "$key" --json 2>&1); then
        echo "[$key] Graduation evaluation failed:"
        echo "$eval_output"
        return 1
    fi

    # Check verdict
    local verdict
    verdict=$(echo "$eval_output" | python3 -c "
import json, sys
data = json.load(sys.stdin)
bots = data.get('bots', {})
for bot_key, info in bots.items():
    print(info.get('verdict', 'UNKNOWN'))
    break
" 2>/dev/null || echo "UNKNOWN")

    if [[ "$verdict" != "READY" ]]; then
        echo "╔══════════════════════════════════════════╗"
        echo "║  ✗ NOT READY FOR GRADUATION              ║"
        echo "╚══════════════════════════════════════════╝"
        echo ""
        echo "Verdict: $verdict"
        echo "Run 'python scripts/evaluate-graduation.py --bot $key' for details."
        return 1
    fi

    # Show graduation report
    echo ""
    echo "╔══════════════════════════════════════════╗"
    echo "║  ✓ READY TO GRADUATE                    ║"
    echo "╠══════════════════════════════════════════╣"
    echo "║  Bot:      $key"
    echo "║  Strategy: $(_bot_field "$key" 1)"
    echo "║  Exchange: $(_bot_field "$key" 2)"
    echo "║  Tier:     $(_bot_field "$key" 5)"
    echo "╠══════════════════════════════════════════╣"
    echo "║  ⚠️  This will switch to LIVE trading    ║"
    echo "║  Real money will be at risk.             ║"
    echo "╚══════════════════════════════════════════╝"
    echo ""
    read -r -p "Type 'PROMOTE' to confirm: " confirm
    if [[ "$confirm" != "PROMOTE" ]]; then
        echo "[$key] Promotion aborted."
        return 0
    fi

    # Stop the paper bot
    echo ""
    echo "[$key] Stopping paper bot..."
    _stop_bot "$key"
    sleep 2

    # Derive live config names
    local exchange_cfg tier_cfg
    exchange_cfg=$(_bot_field "$key" 4)
    tier_cfg=$(_bot_field "$key" 5)

    # Swap paper→live in config names
    local live_exchange_cfg="${exchange_cfg/paper/live}"
    local live_tier_cfg="${tier_cfg/paper/live}"

    # If tier doesn't have -paper suffix, append -live
    if [[ "$live_tier_cfg" == "$tier_cfg" ]]; then
        live_tier_cfg="${tier_cfg}-live"
    fi

    # Validate live configs exist
    if [[ ! -f "$BASE_DIR/config/exchange/${live_exchange_cfg}.json" ]]; then
        echo "ERROR: Live exchange config not found: config/exchange/${live_exchange_cfg}.json" >&2
        echo "[$key] Create the live exchange config first."
        return 1
    fi
    if [[ ! -f "$BASE_DIR/config/tiers/${live_tier_cfg}.json" ]]; then
        echo "ERROR: Live tier config not found: config/tiers/${live_tier_cfg}.json" >&2
        echo "[$key] Create the live tier config first."
        return 1
    fi

    # Derive live bot key
    local live_key="${key/paper/live}"
    if [[ "$live_key" == "$key" ]]; then
        live_key="${key}-live"
    fi

    echo "[$key] Promoting to live as: $live_key"
    echo "  Exchange config: $live_exchange_cfg"
    echo "  Tier config:     $live_tier_cfg"

    # Check if live key already exists in registry
    if [[ -n "${BOTS[$live_key]+x}" ]]; then
        echo "[$live_key] Live bot already registered — starting it."
        _start_bot "$live_key"
    else
        echo "[$key] NOTE: Add this live bot to the BOTS array in trading-ctl.sh:"
        echo "  [$live_key]=\"$(_bot_field "$key" 1):$(_bot_field "$key" 2):live:${live_exchange_cfg}:${live_tier_cfg}:$(_bot_field "$key" 6):yes\""
        echo ""
        echo "Then run: trading-ctl.sh start $live_key"
    fi

    # Log the promotion event
    local promotion_log="$BASE_DIR/user_data/promotions.log"
    echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) PROMOTE $key → $live_key (verdict=$verdict)" >> "$promotion_log"
    echo ""
    echo "[$key] Promotion complete. Event logged to $promotion_log"
}

_usage() {
    cat <<EOF
Usage: trading-ctl.sh <command> [filter]

Commands:
  start [filter]    Start bots matching filter (default: all)
  stop [filter]     Graceful stop matching bots
  restart [filter]  Stop then start matching bots
  status [filter]   Show dashboard with PID, uptime, P&L
  logs <key>        Tail log for a specific bot
  list              Show bot registry
  promote <key>     Graduate a paper bot to live (with safety checks)
  tui               Launch interactive TUI dashboard

Filters:
  all               All bots (default)
  paper             Paper trading bots only
  live              Live trading bots only
  <key>             Exact bot key (e.g., supertrend-kraken)
  <strategy>        Strategy name substring (e.g., Bollinger)
  <exchange>        Exchange substring (e.g., kraken)

Examples:
  trading-ctl.sh status
  trading-ctl.sh start paper
  trading-ctl.sh stop kraken
  trading-ctl.sh restart bb-kraken-live
  trading-ctl.sh logs supertrend-kraken
  trading-ctl.sh promote bb-binanceus-paper
EOF
}

# ---------------------------------------------------------------------------
# Main dispatch
# ---------------------------------------------------------------------------

main() {
    local cmd="${1:-status}"
    shift || true

    case "$cmd" in
        start)   cmd_start "$@" ;;
        stop)    cmd_stop "$@" ;;
        restart) cmd_restart "$@" ;;
        status)  cmd_status "$@" ;;
        logs)    cmd_logs "$@" ;;
        list)    cmd_list ;;
        promote) cmd_promote "$@" ;;
        tui)     exec bash "$BASE_DIR/scripts/tui.sh" ;;
        help|--help|-h) _usage ;;
        *)
            echo "ERROR: Unknown command '$cmd'" >&2
            _usage
            exit 1
            ;;
    esac
}

main "$@"
