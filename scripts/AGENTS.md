# scripts/AGENTS.md

## Automation Scripts Guide

**Generated:** 2026-03-24  
**Purpose:** Trading bot automation scripts and patterns

---

## Overview

The `scripts/` directory contains 42 automation scripts for the Freqtrade-based trading system.

---

## 1. Naming Conventions

### Shell Scripts (kebab-case.sh)
```bash
run-paper.sh          # Generic paper trading controller
run-live.sh          # Generic live trading controller
run-backtest.sh      # Backtesting wrapper
emergency-stop.sh    # Emergency procedures
download-data.sh     # Data operations
```

### Python Scripts (snake_case.py)
```bash
run_backtest.py          # Multi-year backtest runner
apply_best_params.py     # Hyperopt param applier
evaluate_graduation.py   # Graduation checker
```

---

## 2. Required Header (Bash)

Every shell script MUST include these lines:

```bash
#!/bin/bash
# Script description and usage.
set -euo pipefail

BASE_DIR="$(cd "$(dirname "$0")/.." && pwd)"
source /opt/finops/venv/bin/activate
export PYTHONPATH="$BASE_DIR:${PYTHONPATH:-}"
```

**Components:**
- `set -euo pipefail` — Exit on error, undefined vars, pipe failures
- `BASE_DIR` — Resolves project root
- `venv activation` — Activates `/opt/finops/venv`
- `PYTHONPATH` — Ensures project modules are importable

---

## 3. Self-Healing Supervisor Pattern

The `run-paper.sh` script implements exponential backoff restart:

### Backoff Schedule
```
10s → 30s → 60s → 300s (resets after 5min clean runtime)
```

### Key Implementation
```bash
BACKOFF_SCHEDULE=(10 30 60 300)
ATTEMPT=0

while true; do
    START_TIME=$(date +%s)
    
    freqtrade trade ... &
    FT_PID=$!
    wait "$FT_PID"
    EXIT_CODE=$?
    
    # Clean exit — don't retry
    if [ "$EXIT_CODE" -eq 0 ]; then
        break
    fi
    
    # Reset backoff after 5min clean runtime
    ELAPSED=$(( $(date +%s) - START_TIME ))
    if [ "$ELAPSED" -ge 300 ]; then
        ATTEMPT=0
    fi
    
    # Calculate delay
    DELAY=${BACKOFF_SCHEDULE[$ATTEMPT]}
    ATTEMPT=$((ATTEMPT + 1))
    sleep "$DELAY"
done
```

---

## 4. Config Composition Pattern

Configs chain via `--config`:
```
exchange → tier → pairlist → (optional overlay)
```

### Standard Pattern
```bash
BASE_DIR="$(cd "$(dirname "$0")/.." && pwd)"
STRATEGY_PATH="$BASE_DIR/strategies/crypto"
EXCHANGE_CFG="$BASE_DIR/config/exchange/${EXCHANGE}.json"
TIER_CFG="$BASE_DIR/config/tiers/${TIER}.json"
PAIRLIST_CFG="$BASE_DIR/config/pairlist/${PAIRLIST}.json"

freqtrade trade \
    --config "$EXCHANGE_CFG" \
    --config "$TIER_CFG" \
    --config "$PAIRLIST_CFG" \
    --strategy "$STRATEGY" \
    --strategy-path "$STRATEGY_PATH"
```

### Config Validation
```bash
for cfg in "$EXCHANGE_CFG" "$TIER_CFG" "$PAIRLIST_CFG"; do
    if [ ! -f "$cfg" ]; then
        echo "ERROR: Config not found: $cfg" >&2
        exit 1
    fi
done
```

---

## 5. Safety Gates

### Live Trading Confirmation
```bash
echo "╔══════════════════════════════════════════╗"
echo "║  ⚠️  LIVE TRADING — REAL MONEY AT RISK  ║"
echo "╠══════════════════════════════════════════╣"
echo "║  Strategy: $STRATEGY"
echo "║  Exchange: $EXCHANGE"
echo "║  Tier:     $TIER"
echo "╚══════════════════════════════════════════╝"
echo ""
read -p "Type 'LIVE' to confirm: " CONFIRM
if [ "$CONFIRM" != "LIVE" ]; then
    echo "Aborted."
    exit 0
fi
```

### API Key Validation
```bash
if [ ! -f "$BASE_DIR/.env" ]; then
    echo "ERROR: .env file not found." >&2
    exit 1
fi

set -a
source "$BASE_DIR/.env"
set +a

if [ -z "${KRAKEN_API_KEY:-}" ] || [ -z "${KRAKEN_API_SECRET:-}" ]; then
    echo "ERROR: API keys not set in .env" >&2
    exit 1
fi
```

---

## 6. Emergency Stop Pattern

```bash
#!/bin/bash
set -euo pipefail

echo "==> EMERGENCY STOP: Killing all Freqtrade processes"

PIDS=$(pgrep -f "freqtrade trade" || true)

if [ -z "$PIDS" ]; then
    echo "    No running Freqtrade processes found."
    exit 0
fi

kill $PIDs
sleep 2

# Force-kill any remaining
REMAINING=$(pgrep -f "freqtrade trade" || true)
if [ -n "$REMAINING" ]; then
    echo "    WARNING: Force-killing remaining: $REMAINING"
    kill -9 $REMAINING
fi
```

---

## 7. PID File Management

### Naming Pattern
```
user_data/.paper-{Strategy}-{Exchange}.pid
```

### Operations
```bash
PID_FILE="$BASE_DIR/user_data/.paper-${STRATEGY}-${EXCHANGE}.pid"
LOG_FILE="$BASE_DIR/user_data/paper-${STRATEGY}-${EXCHANGE}.log"

# Check if running
_is_running() {
    [ -f "$PID_FILE" ] && kill -0 "$(cat "$PID_FILE")" 2>/dev/null
}

# Start and save PID
nohup bash -c '...' > "$LOG_FILE" 2>&1 &
echo $! > "$PID_FILE"

# Stop by PID
kill "$(cat "$PID_FILE")"
rm -f "$PID_FILE"

# Status check
if _is_running; then
    echo "RUNNING (PID $(cat "$PID_FILE"))"
else
    rm -f "$PID_FILE"
    echo "STOPPED"
fi
```

---

## Script Actions Reference

| Action | Script | Purpose |
|--------|--------|---------|
| `start` | run-paper.sh | Launch paper trader with supervisor |
| `stop` | run-paper.sh | Stop paper trader gracefully |
| `status` | run-paper.sh | Show running state + P&L |
| `logs` | run-paper.sh | Tail log file |
| `backtest` | run-backtest.sh | Run backtest with config composition |
| `download` | download-data.sh | Download OHLCV data |
| `emergency` | emergency-stop.sh | Kill all Freqtrade processes |

---

## Common Patterns Summary

```bash
#!/bin/bash
set -euo pipefail
BASE_DIR="$(cd "$(dirname "$0")/.." && pwd)"
source /opt/finops/venv/bin/activate
export PYTHONPATH="$BASE_DIR:${PYTHONPATH:-}"

EXCHANGE_CFG="$BASE_DIR/config/exchange/${EXCHANGE}.json"
TIER_CFG="$BASE_DIR/config/tiers/${TIER}.json"

for cfg in "$EXCHANGE_CFG" "$TIER_CFG"; do
    [ -f "$cfg" ] || { echo "ERROR: $cfg not found"; exit 1; }
done

freqtrade trade --config "$EXCHANGE_CFG" --config "$TIER_CFG" ...
```
