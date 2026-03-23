#!/bin/bash
# MACDCrossStrategy Paper Trading - Kraken EUR
set -euo pipefail

BASE_DIR="/var/home/yish/money-printer"
cd "$BASE_DIR"

set -a
source "$BASE_DIR/.env"
set +a

TMP_CONFIG=$(mktemp)
cat > "$TMP_CONFIG" << EOFCFG
{
    "exchange": {
        "name": "kraken",
        "key": "${KRAKEN_API_KEY}",
        "secret": "${KRAKEN_API_SECRET}",
        "ccxt_sync_config": {},
        "ccxt_async_config": {}
    }
}
EOFCFG

echo "Starting MACDCrossStrategy paper trading on Kraken..."

freqtrade trade \
    --config "$TMP_CONFIG" \
    --config config/tiers/macd-paper.json \
    --config config/pairlist/kraken-eur-btc-eth.json \
    --strategy MACDCrossStrategy \
    --strategy-path strategies/crypto \
    --db-url sqlite:///user_data/paper-MACDCrossStrategy-kraken.sqlite \
    --logfile logs/paper-macd-kraken.log

rm -f "$TMP_CONFIG"
