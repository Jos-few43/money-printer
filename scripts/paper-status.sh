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

DB_FILE_PATH="$DB_FILE" python3 << 'PYEOF'
import os
import sqlite3
import sys

db_path = os.environ["DB_FILE_PATH"]
conn = sqlite3.connect(db_path)
conn.row_factory = sqlite3.Row

tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
if "trades" not in tables:
    print("    No trades table yet")
    sys.exit(0)

closed = conn.execute(
    "SELECT COUNT(*) as cnt, "
    "COALESCE(SUM(close_profit_abs), 0) as total_profit, "
    "COALESCE(AVG(close_profit), 0) as avg_pct, "
    "SUM(CASE WHEN close_profit > 0 THEN 1 ELSE 0 END) as wins, "
    "SUM(CASE WHEN close_profit = 0 THEN 1 ELSE 0 END) as draws, "
    "SUM(CASE WHEN close_profit < 0 THEN 1 ELSE 0 END) as losses "
    "FROM trades WHERE close_date IS NOT NULL"
).fetchone()

open_trades = conn.execute(
    "SELECT pair, stake_amount, open_rate, open_date FROM trades WHERE close_date IS NULL"
).fetchall()

dates = conn.execute(
    "SELECT MIN(open_date), MAX(COALESCE(close_date, open_date)) FROM trades"
).fetchone()

conn.close()

cnt = closed["cnt"]
if cnt == 0 and len(open_trades) == 0:
    print("    No trades yet")
    sys.exit(0)

print("    === Paper Trading Performance ===")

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
PYEOF
