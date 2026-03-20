# Live Trading Readiness — Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Build paper trading infrastructure, run walk-forward validation, start paper trading, and prepare the live trading pipeline.

**Architecture:** Convert `run-paper.sh` to a PID-file controller (matching `run-arb-monitor.sh` pattern), add a `paper-status.sh` script that reads the Freqtrade SQLite DB for P&L, fix the live trading API key injection gap, fix the Kraken secret mismatch, and re-run walk-forward with fixed stakes.

**Tech Stack:** Bash (controllers), Python/SQLite (status script), Freqtrade 2026.2

---

### Task 1: Convert run-paper.sh to start/stop/status/logs controller

**Files:**
- Modify: `scripts/run-paper.sh`

**Step 1: Rewrite run-paper.sh**

Replace the current foreground-only script with a start/stop/status/logs controller following the same pattern as `scripts/run-arb-monitor.sh`. The key differences from arb monitor:

- Takes `{start|stop|status|logs}` as first arg, strategy as second
- PID file at `user_data/.paper-trader.pid`
- Log file at `user_data/paper-trader.log`
- SQLite DB at `user_data/paper-{strategy}-{exchange}.sqlite`
- Injects `{"initial_state": "running"}` via process substitution (same pattern as arb monitor)
- `status` shows: running/stopped, PID, uptime, and runs `paper-status.sh` if it exists

```bash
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
STRATEGY="${2:-BollingerBounceStrategy}"
EXCHANGE="${3:-binanceus}"
TIER="${4:-starter}"
PAIRLIST="${5:-spot-top10}"

BASE_DIR="$(cd "$(dirname "$0")/.." && pwd)"
PID_FILE="$BASE_DIR/user_data/.paper-trader.pid"
LOG_FILE="$BASE_DIR/user_data/paper-trader.log"
DB_FILE="$BASE_DIR/user_data/paper-${STRATEGY}-${EXCHANGE}.sqlite"
STRATEGY_PATH="$BASE_DIR/strategies/crypto"
EXCHANGE_CFG="$BASE_DIR/config/exchanges/${EXCHANGE}.json"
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

        source /opt/finops/venv/bin/activate

        echo "==> Starting Paper Trader"
        echo "    Strategy: $STRATEGY"
        echo "    Exchange: $EXCHANGE ($TIER tier)"
        echo "    Pairlist: $PAIRLIST"
        echo "    Mode: DRY RUN (no real money)"
        echo "    Log: $LOG_FILE"
        echo "    DB: $DB_FILE"

        nohup freqtrade trade \
            --config "$EXCHANGE_CFG" \
            --config "$TIER_CFG" \
            --config "$PAIRLIST_CFG" \
            --config <(echo '{"initial_state": "running"}') \
            --strategy "$STRATEGY" \
            --strategy-path "$STRATEGY_PATH" \
            --db-url "sqlite:///$DB_FILE" \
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

        # Show P&L if status script exists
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
```

**Step 2: Test the controller**

Run each command to verify:
```bash
distrobox enter finops-dev -- bash -c 'source /opt/finops/venv/bin/activate && bash scripts/run-paper.sh status'
```
Expected: `==> STOPPED` and `No trades yet`

**Step 3: Commit**

```bash
git add scripts/run-paper.sh
git commit -m "refactor(paper): convert run-paper.sh to start/stop/status/logs controller"
```

---

### Task 2: Create paper-status.sh

**Files:**
- Create: `scripts/paper-status.sh`

**Step 1: Write the status script**

This script reads a Freqtrade SQLite DB and prints a P&L summary. It's called by `run-paper.sh status` but can also be used standalone.

```bash
#!/bin/bash
# Show paper trading performance from a Freqtrade SQLite DB.
# Usage: paper-status.sh <db-path>
# Called automatically by run-paper.sh status.
set -euo pipefail

DB_FILE="${1:?Usage: paper-status.sh <db-path>}"

if [ ! -f "$DB_FILE" ]; then
    echo "    DB not found: $DB_FILE"
    exit 0
fi

# Use Python to query SQLite — more reliable than sqlite3 CLI formatting
python3 << 'PYEOF'
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

db_path = sys.argv[1]
conn = sqlite3.connect(db_path)
conn.row_factory = sqlite3.Row

# Check if trades table exists
tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
if "trades" not in tables:
    print("    No trades table yet")
    sys.exit(0)

# Closed trades
closed = conn.execute(
    "SELECT COUNT(*) as cnt, "
    "COALESCE(SUM(close_profit_abs), 0) as total_profit, "
    "COALESCE(AVG(close_profit), 0) as avg_pct, "
    "SUM(CASE WHEN close_profit > 0 THEN 1 ELSE 0 END) as wins, "
    "SUM(CASE WHEN close_profit = 0 THEN 1 ELSE 0 END) as draws, "
    "SUM(CASE WHEN close_profit < 0 THEN 1 ELSE 0 END) as losses "
    "FROM trades WHERE close_date IS NOT NULL"
).fetchone()

# Open trades
open_trades = conn.execute(
    "SELECT pair, stake_amount, open_rate, open_date FROM trades WHERE close_date IS NULL"
).fetchall()

# First and last trade dates
dates = conn.execute(
    "SELECT MIN(open_date), MAX(COALESCE(close_date, open_date)) FROM trades"
).fetchone()

conn.close()

cnt = closed["cnt"]
if cnt == 0 and len(open_trades) == 0:
    print("    No trades yet")
    sys.exit(0)

print(f"    === Paper Trading Performance ===")

if cnt > 0:
    total = closed["total_profit"]
    avg = closed["avg_pct"] * 100
    wins = closed["wins"] or 0
    draws = closed["draws"] or 0
    losses = closed["losses"] or 0
    win_pct = (wins / cnt * 100) if cnt > 0 else 0

    print(f"    Closed trades: {cnt}")
    print(f"    Total P&L:     {total:+.2f} USDT")
    print(f"    Avg profit:    {avg:+.2f}%")
    print(f"    Win/Draw/Loss: {wins}/{draws}/{losses} ({win_pct:.1f}% win)")

    if dates[0] and dates[1]:
        start = dates[0][:10]
        end = dates[1][:10]
        print(f"    Period:        {start} to {end}")

if open_trades:
    print(f"    Open trades:   {len(open_trades)}")
    for t in open_trades:
        print(f"      {t['pair']:12s} stake={t['stake_amount']:.2f} entry={t['open_rate']:.6f}")

# Backtest baseline comparison
print()
print("    === vs Backtest Baseline ===")
print("    OOS baseline:  +40.70% / 2mo, 64.2% win, 187 trades")
if cnt > 0:
    print(f"    Paper so far:  {total:+.2f} USDT, {win_pct:.1f}% win, {cnt} trades")
    if cnt >= 20:
        if win_pct >= 55 and total > 0:
            print("    Assessment:    ON TRACK")
        elif total > 0:
            print("    Assessment:    MARGINAL (win rate below 55%)")
        else:
            print("    Assessment:    BELOW EXPECTATIONS")
    else:
        print("    Assessment:    TOO EARLY (need 20+ trades)")
PYEOF "$DB_FILE"
```

**Step 2: Test standalone**

```bash
distrobox enter finops-dev -- bash -c 'source /opt/finops/venv/bin/activate && bash scripts/paper-status.sh user_data/paper-BollingerBounceStrategy-binanceus.sqlite'
```
Expected: Either "No trades table yet" or trade summary if DB exists from previous runs.

**Step 3: Commit**

```bash
git add scripts/paper-status.sh
git commit -m "feat(paper): add paper-status.sh for P&L monitoring"
```

---

### Task 3: Fix Kraken secret name mismatch

**Files:**
- Modify: `monitoring/reserve_rebalance.py:124`

**Step 1: Fix the env var name**

The secrets manifest exports `KRAKEN_API_SECRET` but the code reads `KRAKEN_SECRET`. Fix the code to match the manifest.

In `monitoring/reserve_rebalance.py`, line 124, change:
```python
    secret = os.environ.get("KRAKEN_SECRET", "")
```
to:
```python
    secret = os.environ.get("KRAKEN_API_SECRET", "")
```

Also fix the help text in the argparse epilog (line 232):
```python
            "  KRAKEN_SECRET     Kraken API secret\n\n"
```
to:
```python
            "  KRAKEN_API_SECRET Kraken API secret\n\n"
```

**Step 2: Verify no other references**

```bash
grep -r "KRAKEN_SECRET" --include="*.py" --include="*.sh" --include="*.yaml"
```
Expected: Only the two lines you just changed.

**Step 3: Commit**

```bash
git add monitoring/reserve_rebalance.py
git commit -m "fix(rebalance): match KRAKEN_API_SECRET env var to secrets manifest"
```

---

### Task 4: Fix run-live.sh API key injection

**Files:**
- Modify: `scripts/run-live.sh`

**Step 1: Add API key injection to run-live.sh**

The current script sources `.env` for env vars but Freqtrade reads keys from the JSON config. Add a config overlay that injects the keys at runtime (same temp file pattern already used for `dry_run: false`).

Replace the existing `LIVE_OVERLAY` section (lines 55-61) with one that also includes the exchange keys:

```bash
# Create a live config overlay that disables dry_run and injects API keys
LIVE_OVERLAY=$(mktemp)
cat > "$LIVE_OVERLAY" <<EOF
{
    "dry_run": false,
    "initial_state": "running",
    "exchange": {
        "key": "${BINANCEUS_API_KEY:-}",
        "secret": "${BINANCEUS_API_SECRET:-}"
    }
}
EOF
trap "rm -f $LIVE_OVERLAY" EXIT

# Validate keys were actually set
if [ -z "${BINANCEUS_API_KEY:-}" ] || [ -z "${BINANCEUS_API_SECRET:-}" ]; then
    echo "ERROR: BINANCEUS_API_KEY or BINANCEUS_API_SECRET not set in .env" >&2
    echo "Run: secrets inject money-printer" >&2
    rm -f "$LIVE_OVERLAY"
    exit 1
fi
```

Note: This hardcodes `BINANCEUS_` prefix. For other exchanges, the env var names would differ. This is acceptable for now since Binance.US is the primary exchange.

**Step 2: Verify the .env variable names match the manifest**

```bash
grep BINANCEUS ~/secrets/manifests/money-printer.yaml
```
Expected: `BINANCEUS_API_KEY` and `BINANCEUS_API_SECRET`

**Step 3: Commit**

```bash
git add scripts/run-live.sh
git commit -m "fix(live): inject API keys from .env into Freqtrade config overlay"
```

---

### Task 5: Re-run walk-forward with fixed stakes

**Files:**
- No files modified — this is a validation run

**Step 1: Run walk-forward for BollingerBounceStrategy only**

The full walk-forward runs all 3 strategies sequentially including hyperopt, which takes ~20 min. Run it in the background:

```bash
distrobox enter finops-dev -- bash -c 'source /opt/finops/venv/bin/activate && bash scripts/walk-forward.sh binanceus starter 100'
```

This will:
1. Hyperopt each strategy across 3 windows (3mo train, 1mo test)
2. Backtest each window with optimized params
3. Save results to `user_data/walk-forward/summary-*.txt`

**Step 2: Record results in the roadmap**

Read the summary file and update `docs/plans/2026-03-19-live-readiness-roadmap.md` with the walk-forward results. The gate criterion is: BollingerBounceStrategy must be profitable in 3+ of 3 windows.

**Step 3: Commit the updated roadmap**

```bash
git add docs/plans/2026-03-19-live-readiness-roadmap.md
git commit -m "docs: record walk-forward validation results in roadmap"
```

---

### Task 6: Start paper trading and push all changes

**Files:**
- No new files

**Step 1: Start paper trading**

```bash
distrobox enter finops-dev -- bash -c 'source /opt/finops/venv/bin/activate && bash scripts/run-paper.sh start BollingerBounceStrategy'
```

Expected: `==> Started (PID xxxxxx)`

**Step 2: Verify it's running**

```bash
distrobox enter finops-dev -- bash -c 'source /opt/finops/venv/bin/activate && bash scripts/run-paper.sh status BollingerBounceStrategy'
```

Expected: `==> RUNNING` with PID and uptime.

**Step 3: Check logs for trade activity**

```bash
distrobox enter finops-dev -- bash -c 'tail -20 /var/home/yish/money-printer/user_data/paper-trader.log'
```

Verify Freqtrade started successfully, loaded the strategy, and is processing candles.

**Step 4: Update roadmap status**

In `docs/plans/2026-03-19-live-readiness-roadmap.md`, change:
```
**Status:** Phase 1 — Validation Infrastructure
```
to:
```
**Status:** Phase 2 — Paper Trading (started YYYY-MM-DD)
```

Check off completed Phase 1 items.

**Step 5: Push everything**

```bash
git push origin main
```

---

### Future Tasks (Phase 3, not yet)

These are documented here for reference but should NOT be implemented until Phase 2 paper trading gate passes (30 days, 70% of backtest OOS performance).

- **Live trading controller**: Same start/stop/status/logs pattern as paper, but with API key injection, emergency stop integration, and `dry_run: false` overlay
- **Telegram alerts**: Wire `monitoring/telegram-alerts.py` to Freqtrade's webhook config
- **Growth tier scaling**: After starter tier is validated live
