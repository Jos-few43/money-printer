#!/bin/bash
# Run SentimentMeanReversionStrategy on Binance.US in paper mode

cd ~/PROJECTz/money-printer

export strategy="SentimentMeanReversionStrategy"
export exchange="binance-us-paper"
export tier="sentiment-paper"
export pairlist="spot-btc-eth"

# Create necessary directories
mkdir -p logs user_data

# Run in background with nohup
nohup freqtrade trade \
    --config config/exchange/${exchange}.json \
    --config config/tiers/${tier}.json \
    --config config/pairlist/${pairlist}.json \
    --strategy ${strategy} \
    --strategy-path strategies/crypto \
    --db-url sqlite:///user_data/paper-${strategy}-binance-us.sqlite \
    --logfile logs/paper-sentiment-binance-us.log \
    > /dev/null 2>&1 &

echo "Started ${strategy} paper trading on Binance.US"
echo "PID: $!"
echo "Log: logs/paper-sentiment-binance-us.log"
echo "DB: user_data/paper-${strategy}-binance-us.sqlite"
