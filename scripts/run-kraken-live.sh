#!/bin/bash
set -euo pipefail

BASE_DIR="/var/home/yish/PROJECTz/money-printer"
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
    },
    "entry_pricing": {"price_side": "same", "use_order_book": true, "order_book_top": 1},
    "exit_pricing": {"price_side": "same", "use_order_book": true, "order_book_top": 1},
    "stake_amount": "unlimited",
    "tradable_balance_ratio": 0.99,
    "notification_settings": {
        "notification_status": true,
        "notification_config": {"status": {"alert:status": true}}
    }
}
EOFCFG

echo "Starting Kraken live trading..."

freqtrade trade \
    --config "$TMP_CONFIG" \
    --config config/tiers/starter-live.json \
    --config config/pairlist/kraken-eur-btc-eth.json \
    --strategy BollingerBounceStrategy \
    --strategy-path strategies/crypto \
    --db-url sqlite:///user_data/live-BollingerBounceStrategy-kraken.sqlite \
    --logfile logs/live-kraken.log

rm -f "$TMP_CONFIG"
