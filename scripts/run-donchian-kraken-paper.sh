#!/bin/bash
# DonchianBreakoutStrategy Paper Trading - Kraken EUR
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

echo "Starting DonchianBreakoutStrategy paper trading on Kraken..."

freqtrade trade \
    --config "$TMP_CONFIG" \
    --config config/tiers/donchian-paper.json \
    --config config/pairlist/kraken-eur-btc-eth.json \
    --strategy DonchianBreakoutStrategy \
    --strategy-path strategies/crypto \
    --db-url sqlite:///user_data/paper-DonchianBreakoutStrategy-kraken.sqlite \
    --logfile logs/paper-donchian-kraken.log

rm -f "$TMP_CONFIG"
