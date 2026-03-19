#!/bin/bash
# Emergency stop: kill all running Freqtrade processes.
# Usage: emergency-stop.sh
set -euo pipefail

echo "==> EMERGENCY STOP: Killing all Freqtrade processes"

# Find and kill all freqtrade processes
PIDS=$(pgrep -f "freqtrade trade" || true)

if [ -z "$PIDS" ]; then
    echo "    No running Freqtrade processes found."
    exit 0
fi

echo "    Found PIDs: $PIDS"
kill $PIDS
sleep 2

# Verify they're dead
REMAINING=$(pgrep -f "freqtrade trade" || true)
if [ -n "$REMAINING" ]; then
    echo "    WARNING: Force-killing remaining: $REMAINING"
    kill -9 $REMAINING
fi

echo "==> All Freqtrade processes stopped."
