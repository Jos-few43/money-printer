#!/bin/bash
set -euo pipefail

BASE_DIR="/var/home/yish/money-printer"
cd "$BASE_DIR"

source /opt/finops/venv/bin/activate 2>/dev/null || true

freqtrade trade \
    --config config/exchange/binance-us-paper.json \
    --config config/tiers/ttm-paper.json \
    --config config/pairlist/spot-top10-volume.json \
    --strategy TTMSqueezeStrategy \
    --strategy-path strategies/crypto \
    --db-url sqlite:///user_data/paper-TTMSqueezeStrategy-v2.sqlite \
    --logfile logs/paper-ttm-v2.log
