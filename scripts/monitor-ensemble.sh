#!/bin/bash

echo "=== Strategy Ensemble Status ==="
echo ""
echo "Running Bots:"
ps aux | grep "freqtrade trade" | grep -v grep | awk '{printf "  PID: %s  %s %s %s\n", $2, $11, $12, $13}'
echo ""
echo "Paper Trading Databases:"
ls -lh user_data/paper-*.sqlite 2>/dev/null | awk '{printf "  %s (%s)\n", $9, $5}'
echo ""
echo "Live Trading Databases:"
ls -lh user_data/live-*.sqlite 2>/dev/null | awk '{printf "  %s (%s)\n", $9, $5}'
echo ""
echo "Recent Trades by Strategy:"
for db in user_data/paper-*.sqlite; do
    if [ -f "$db" ]; then
        strategy=$(basename "$db" | sed 's/paper-\(.*\)-.*/\1/')
        count=$(sqlite3 "$db" "SELECT COUNT(*) FROM trades WHERE is_open=0;" 2>/dev/null || echo "0")
        profit=$(sqlite3 "$db" "SELECT ROUND(SUM(close_profit_abs), 4) FROM trades WHERE is_open=0;" 2>/dev/null || echo "0")
        open=$(sqlite3 "$db" "SELECT COUNT(*) FROM trades WHERE is_open=1;" 2>/dev/null || echo "0")
        echo "  $strategy: $count closed trades, $open open, profit: $profit"
    fi
done
echo ""
for db in user_data/live-*.sqlite; do
    if [ -f "$db" ]; then
        strategy=$(basename "$db" | sed 's/live-\(.*\)-.*/\1/')
        count=$(sqlite3 "$db" "SELECT COUNT(*) FROM trades WHERE is_open=0;" 2>/dev/null || echo "0")
        profit=$(sqlite3 "$db" "SELECT ROUND(SUM(close_profit_abs), 4) FROM trades WHERE is_open=0;" 2>/dev/null || echo "0")
        open=$(sqlite3 "$db" "SELECT COUNT(*) FROM trades WHERE is_open=1;" 2>/dev/null || echo "0")
        echo "  $strategy (LIVE): $count closed trades, $open open, profit: $profit"
    fi
done
