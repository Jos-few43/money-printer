#!/bin/bash
# Promote SupertrendMomentumStrategy from paper to live trading
# Usage: ./scripts/promote-supertrend-live.sh
# NOTE: Only run after 24-48h paper trading validation period!

set -euo pipefail

BASE_DIR="/var/home/yish/money-printer"
cd "$BASE_DIR"

# Check if paper bot has been running for sufficient time
echo "=== Supertrend Live Promotion Checklist ==="
echo ""
echo "1. Paper trading validation period: 24-48 hours minimum"
echo "2. Required: At least 3-5 paper trades with positive win rate"
echo "3. Required: No major errors in paper logs"
echo ""

read -p "Have you completed 24-48h paper validation? (yes/no): " CONFIRM1
if [[ "$CONFIRM1" != "yes" ]]; then
    echo "Aborted: Complete paper validation first."
    exit 1
fi

read -p "Has the strategy shown positive results in paper mode? (yes/no): " CONFIRM2
if [[ "$CONFIRM2" != "yes" ]]; then
    echo "Aborted: Wait for positive paper trading results."
    exit 1
fi

read -p "Are you ready to trade LIVE with €20 stake? (yes/no): " CONFIRM3
if [[ "$CONFIRM3" != "yes" ]]; then
    echo "Aborted by user."
    exit 1
fi

echo ""
echo "=== Stopping paper trading bot ==="
pkill -f "supertrend-paper" || true
sleep 2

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
    "exit_pricing": {"price_side": "same", "use_order_book": true, "order_book_top": 1}
}
EOFCFG

echo "=== Starting SupertrendMomentumStrategy LIVE trading ==="
echo "Stake: €20"
echo "Exchange: Kraken"
echo "Pairs: BTC/EUR, ETH/EUR"
echo ""

freqtrade trade \
    --config "$TMP_CONFIG" \
    --config config/tiers/starter-live.json \
    --config config/pairlist/kraken-eur-btc-eth.json \
    --strategy SupertrendMomentumStrategy \
    --strategy-path strategies/crypto \
    --db-url sqlite:///user_data/live-SupertrendMomentumStrategy-kraken.sqlite \
    --logfile logs/live-supertrend-kraken.log

rm -f "$TMP_CONFIG"
