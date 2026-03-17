#!/bin/bash
# Download historical data for backtesting
# Run inside finops-dev container
set -e
source /opt/finops/venv/bin/activate

CONFIG="${1:-/home/yish/money-printer/configs/freqtrade/config.json}"
DAYS="${2:-90}"

freqtrade download-data \
  --config "$CONFIG" \
  --days "$DAYS" \
  --timeframes 5m 15m 1h 4h 1d \
  --datadir /home/yish/money-printer/data
