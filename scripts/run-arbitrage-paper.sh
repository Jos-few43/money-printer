#!/bin/bash
set -euo pipefail

BASE_DIR="/var/home/yish/money-printer"
cd "$BASE_DIR"

source /opt/finops/venv/bin/activate 2>/dev/null || true

freqtrade trade \
    --config config/exchange/binanceus.json \
    --config config/tiers/arb-paper.json \
    --config config/pairlist/arb-optimized.json \
    --strategy ArbitrageStrategy \
    --strategy-path strategies/crypto \
    --db-url sqlite:///user_data/paper-ArbitrageStrategy-v2.sqlite \
    --logfile logs/paper-arbitrage-v2.log
