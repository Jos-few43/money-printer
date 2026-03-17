#!/bin/bash
# Run backtest against downloaded data
# Run inside finops-dev container
set -e
source /opt/finops/venv/bin/activate

STRATEGY="${1:-BrrStrategy}"
CONFIG="${2:-/home/yish/money-printer/configs/freqtrade/config.json}"

freqtrade backtesting \
  --config "$CONFIG" \
  --strategy "$STRATEGY" \
  --strategy-path /home/yish/money-printer/strategies/crypto \
  --datadir /home/yish/money-printer/data \
  --timeframe 1h \
  --timerange "$(date -d '30 days ago' +%Y%m%d)-"
