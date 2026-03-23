#!/bin/bash
# Keep-alive script for live trading bot
# Run this via cron every 5 minutes: */5 * * * * /var/home/yish/PROJECTz/money-printer/scripts/live-bot-keepalive.sh

if ! pgrep -f "freqtrade.*live-BollingerBounceStrategy-kraken" > /dev/null; then
    echo "$(date): Live bot not running, restarting..." >> /var/home/yish/PROJECTz/money-printer/logs/live-keepalive.log
    cd /var/home/yish/PROJECTz/money-printer
    nohup bash scripts/run-kraken-live.sh >> logs/live-keepalive.log 2>&1 &
else
    echo "$(date): Live bot is running (PID: $(pgrep -f 'freqtrade.*live-BollingerBounceStrategy-kraken'))" >> /var/home/yish/PROJECTz/money-printer/logs/live-keepalive.log
fi
