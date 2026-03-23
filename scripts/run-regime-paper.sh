#!/bin/bash
# Run RegimeAdaptiveStrategy on Kraken in paper mode

cd ~/PROJECTz/money-printer

export strategy="RegimeAdaptiveStrategy"
export exchange="kraken"
export tier="regime-paper"
export pairlist="kraken-eur-btc-eth"

# Create necessary directories
mkdir -p logs user_data

# Create temp config with dry_run enabled
temp_config=$(mktemp)
cat config/exchange/${exchange}.json | sed 's/"dry_run": false/"dry_run": true/' > ${temp_config}

# Run in background with nohup
nohup freqtrade trade \
    --config ${temp_config} \
    --config config/tiers/${tier}.json \
    --config config/pairlist/${pairlist}.json \
    --strategy ${strategy} \
    --strategy-path strategies/crypto \
    --db-url sqlite:///user_data/paper-${strategy}-kraken.sqlite \
    --logfile logs/paper-regime-kraken.log \
    > /dev/null 2>&1 &

echo "Started ${strategy} paper trading on Kraken"
echo "PID: $!"
echo "Log: logs/paper-regime-kraken.log"
echo "DB: user_data/paper-${strategy}-kraken.sqlite"

# Clean up temp config after a delay
(sleep 5 && rm ${temp_config}) &
