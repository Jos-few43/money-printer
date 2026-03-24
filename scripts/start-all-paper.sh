#!/bin/bash
# Start all 9 paper trading bots after consolidation

cd ~/PROJECTz/money-printer

echo "Starting 9 paper trading bots..."

# Original 5 bots
bash scripts/run-supertrend-kraken-paper.sh >/dev/null 2>&1 &
sleep 2
bash scripts/run-ttm-binanceus-paper.sh >/dev/null 2>&1 &
sleep 2
bash scripts/run-arbitrage-paper.sh >/dev/null 2>&1 &
sleep 2
bash scripts/run-arbitrage-paper.sh >/dev/null 2>&1 &
sleep 2
bash scripts/run-donchian-kraken-paper.sh >/dev/null 2>&1 &
sleep 2

# New 4 bots
bash scripts/run-onchain-paper.sh >/dev/null 2>&1 &
sleep 2
bash scripts/run-sentiment-paper.sh >/dev/null 2>&1 &
sleep 2
bash scripts/run-regime-paper.sh >/dev/null 2>&1 &
sleep 2
bash scripts/run-hedge-paper.sh >/dev/null 2>&1 &

echo "All bots started!"
echo ""
echo "Wait 10 seconds and check: ps aux | grep freqtrade | grep -v grep"
