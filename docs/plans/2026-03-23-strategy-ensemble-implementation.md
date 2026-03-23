# Strategy Ensemble Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Deploy 4 uncorrelated strategies simultaneously across Kraken and Binance.US for portfolio-level risk reduction.

**Architecture:** Each strategy runs as independent freqtrade process with isolated SQLite DB. Supervisor scripts handle auto-restart. Capital allocation enforces €20 max per strategy. Phased rollout: paper validation → live promotion.

**Tech Stack:** freqtrade 2026.2, CCXT 4.5.44, SQLite, bash supervisor scripts

---

## Phase 1: Deploy SupertrendMomentumStrategy (Paper)

### Task 1: Create Kraken Paper Config for Supertrend

**Files:**
- Create: `config/tiers/supertrend-paper.json`

**Step 1: Write the config**

```json
{
    "dry_run": true,
    "dry_run_wallet": 1000,
    "initial_state": "running",
    "trading_mode": "spot",
    "margin_mode": "",
    "max_open_trades": 1,
    "stake_amount": 20,
    "tradable_balance_ratio": 0.95,
    "unfilledtimeout": {
        "entry": 10,
        "exit": 10,
        "exit_timeout_count": 0,
        "unit": "minutes"
    },
    "entry_pricing": {
        "price_side": "same",
        "use_order_book": true,
        "order_book_top": 1
    },
    "exit_pricing": {
        "price_side": "same",
        "use_order_book": true,
        "order_book_top": 1
    }
}
```

**Step 2: Verify config syntax**

Run: `cat config/tiers/supertrend-paper.json | python3 -m json.tool > /dev/null && echo "Valid JSON"`

Expected: `Valid JSON`

**Step 3: Commit**

```bash
git add config/tiers/supertrend-paper.json
git commit -m "config: Add supertrend paper trading tier config"
```

---

### Task 2: Create Supertrend Paper Trading Script

**Files:**
- Create: `scripts/run-supertrend-kraken-paper.sh`

**Step 1: Write the script**

```bash
#!/bin/bash
set -euo pipefail

BASE_DIR="/var/home/yish/money-printer"
cd "$BASE_DIR"

# Source API keys from .env
set -a
source "$BASE_DIR/.env"
set +a

# Create temp config with API keys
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

freqtrade trade \
    --config "$TMP_CONFIG" \
    --config config/tiers/supertrend-paper.json \
    --config config/pairlist/kraken-eur-btc-eth.json \
    --strategy SupertrendMomentumStrategy \
    --strategy-path strategies/crypto \
    --db-url sqlite:///user_data/paper-SupertrendMomentumStrategy-kraken.sqlite \
    --logfile logs/paper-supertrend-kraken.log

rm -f "$TMP_CONFIG"
```

**Step 2: Make executable**

Run: `chmod +x scripts/run-supertrend-kraken-paper.sh`

**Step 3: Commit**

```bash
git add scripts/run-supertrend-kraken-paper.sh
git commit -m "scripts: Add supertrend kraken paper trading launcher"
```

---

### Task 3: Start Supertrend Paper Trading Bot

**Files:**
- Test: Verify bot starts successfully

**Step 1: Start the bot**

Run:
```bash
cd /var/home/yish/money-printer
nohup bash scripts/run-supertrend-kraken-paper.sh > /dev/null 2>&1 &
echo "Started with PID: $!"
```

**Step 2: Verify process started**

Run: `sleep 5 && ps aux | grep "SupertrendMomentumStrategy" | grep -v grep`

Expected: One freqtrade process with SupertrendMomentumStrategy

**Step 3: Check log for successful startup**

Run: `grep -E "(RUNNING|Whitelist|strategy)" logs/paper-supertrend-kraken.log | tail -10`

Expected: 
- `state='RUNNING'`
- `Whitelist with 2 pairs: ['BTC/EUR', 'ETH/EUR']`
- `Using resolved strategy SupertrendMomentumStrategy`

**Step 4: Document PID**

Run: `ps aux | grep "SupertrendMomentumStrategy" | grep -v grep | awk '{print $2}' > /tmp/supertrend-paper.pid`

---

### Task 4: Create Monitoring Script

**Files:**
- Create: `scripts/monitor-ensemble.sh`

**Step 1: Write monitoring script**

```bash
#!/bin/bash

echo "=== Strategy Ensemble Status ==="
echo ""
echo "Running Bots:"
ps aux | grep "freqtrade trade" | grep -v grep | awk '{print $11, $12, $13}'
echo ""
echo "Paper Trading Databases:"
ls -lh user_data/paper-*.sqlite 2>/dev/null | awk '{print $9, $5}'
echo ""
echo "Live Trading Databases:"
ls -lh user_data/live-*.sqlite 2>/dev/null | awk '{print $9, $5}'
echo ""
echo "Recent Trades by Strategy:"
for db in user_data/paper-*.sqlite; do
    strategy=$(basename "$db" | sed 's/paper-\(.*\)-kraken.*/\1/')
    count=$(sqlite3 "$db" "SELECT COUNT(*) FROM trades WHERE is_open=0;" 2>/dev/null || echo "0")
    profit=$(sqlite3 "$db" "SELECT ROUND(SUM(close_profit_abs), 4) FROM trades WHERE is_open=0;" 2>/dev/null || echo "0")
    echo "  $strategy: $count trades, profit: $profit"
done
```

**Step 2: Make executable and test**

Run:
```bash
chmod +x scripts/monitor-ensemble.sh
bash scripts/monitor-ensemble.sh
```

Expected: Lists running bots and DBs

**Step 3: Commit**

```bash
git add scripts/monitor-ensemble.sh
git commit -m "scripts: Add ensemble monitoring script"
```

---

## Phase 2: Promote Supertrend to Live (After 24-48h Validation)

### Task 5: Create Supertrend Live Config

**Files:**
- Create: `config/tiers/supertrend-live.json`

**Step 1: Write the config**

```json
{
    "dry_run": false,
    "initial_state": "running",
    "trading_mode": "spot",
    "margin_mode": "",
    "max_open_trades": 1,
    "stake_amount": 20,
    "tradable_balance_ratio": 0.95,
    "unfilledtimeout": {
        "entry": 10,
        "exit": 10,
        "exit_timeout_count": 0,
        "unit": "minutes"
    },
    "entry_pricing": {
        "price_side": "same",
        "use_order_book": true,
        "order_book_top": 1
    },
    "exit_pricing": {
        "price_side": "same",
        "use_order_book": true,
        "order_book_top": 1
    }
}
```

**Step 2: Commit**

```bash
git add config/tiers/supertrend-live.json
git commit -m "config: Add supertrend live trading tier"
```

---

### Task 6: Create Supertrend Live Script

**Files:**
- Create: `scripts/run-supertrend-kraken-live.sh`

**Step 1: Write the script** (copy from paper script, change tier config)

```bash
#!/bin/bash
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

echo "Starting Supertrend LIVE trading on Kraken..."
echo "Strategy: SupertrendMomentumStrategy"
echo "Pairs: BTC/EUR, ETH/EUR"
echo "Stake: €20 EUR"

freqtrade trade \
    --config "$TMP_CONFIG" \
    --config config/tiers/supertrend-live.json \
    --config config/pairlist/kraken-eur-btc-eth.json \
    --strategy SupertrendMomentumStrategy \
    --strategy-path strategies/crypto \
    --db-url sqlite:///user_data/live-SupertrendMomentumStrategy-kraken.sqlite \
    --logfile logs/live-supertrend-kraken.log

rm -f "$TMP_CONFIG"
```

**Step 2: Make executable and commit**

```bash
chmod +x scripts/run-supertrend-kraken-live.sh
git add scripts/run-supertrend-kraken-live.sh
git commit -m "scripts: Add supertrend kraken live trading launcher"
```

---

### Task 7: Stop Paper Bot and Start Live Bot

**Files:**
- Modify: Running processes

**Step 1: Stop paper bot**

Run: `kill $(cat /tmp/supertrend-paper.pid) 2>/dev/null || pkill -f "SupertrendMomentumStrategy.*paper"`

**Step 2: Start live bot**

Run:
```bash
nohup bash scripts/run-supertrend-kraken-live.sh > /dev/null 2>&1 &
sleep 5
```

**Step 3: Verify live bot running**

Run: `tail -20 logs/live-supertrend-kraken.log | grep -E "(RUNNING|state|Wallets)"`

Expected:
- `state='RUNNING'`
- `Wallets synced`
- `dry_run is disabled`

---

## Phase 3: Deploy TTMSqueezeStrategy (Binance.US Paper)

### Task 8: Create TTMSqueeze Paper Config

**Files:**
- Create: `config/tiers/ttm-paper.json`

**Step 1: Write the config**

```json
{
    "dry_run": true,
    "dry_run_wallet": 1000,
    "initial_state": "running",
    "trading_mode": "spot",
    "margin_mode": "",
    "max_open_trades": 1,
    "stake_amount": 20,
    "tradable_balance_ratio": 0.95,
    "unfilledtimeout": {
        "entry": 10,
        "exit": 10,
        "exit_timeout_count": 0,
        "unit": "minutes"
    },
    "entry_pricing": {
        "price_side": "same",
        "use_order_book": true,
        "order_book_top": 1
    },
    "exit_pricing": {
        "price_side": "same",
        "use_order_book": true,
        "order_book_top": 1
    }
}
```

**Step 2: Commit**

```bash
git add config/tiers/ttm-paper.json
git commit -m "config: Add TTM squeeze paper trading tier"
```

---

### Task 9: Create TTMSqueeze Paper Script

**Files:**
- Create: `scripts/run-ttm-binanceus-paper.sh`

**Step 1: Write the script**

```bash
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
    --db-url sqlite:///user_data/paper-TTMSqueezeStrategy-binance-us.sqlite \
    --logfile logs/paper-ttm-binanceus.log
```

**Step 2: Make executable and commit**

```bash
chmod +x scripts/run-ttm-binanceus-paper.sh
git add scripts/run-ttm-binanceus-paper.sh
git commit -m "scripts: Add TTM squeeze binance.us paper trading launcher"
```

---

### Task 10: Start TTMSqueeze Paper Bot

**Files:**
- Test: Verify bot starts

**Step 1: Start bot**

Run:
```bash
nohup bash scripts/run-ttm-binanceus-paper.sh > /dev/null 2>&1 &
sleep 5
```

**Step 2: Verify running**

Run: `ps aux | grep "TTMSqueezeStrategy" | grep -v grep`

Expected: One running process

**Step 3: Check log**

Run: `tail -15 logs/paper-ttm-binanceus.log | grep -E "(RUNNING|timeframe)"`

Expected:
- `state='RUNNING'`
- `timeframe: 1h` (TTM uses 1h)

---

## Phase 4: Optimize ArbitrageStrategy

### Task 11: Analyze Existing Arbitrage Performance

**Files:**
- Test: Query existing trades

**Step 1: Check current performance**

Run:
```bash
sqlite3 user_data/paper-ArbitrageStrategy-binanceus.sqlite "SELECT pair, COUNT(*) as trades, ROUND(SUM(close_profit_abs), 4) as profit FROM trades WHERE is_open=0 GROUP BY pair ORDER BY profit DESC;"
```

Expected: Shows pairs ranked by profit

**Step 2: Identify losers**

Run:
```bash
sqlite3 user_data/paper-ArbitrageStrategy-binanceus.sqlite "SELECT pair, COUNT(*) as trades, ROUND(SUM(close_profit_abs), 4) as profit FROM trades WHERE is_open=0 AND close_profit_abs < 0 GROUP BY pair;"
```

Expected: List of losing pairs (exclude these)

---

### Task 12: Create Optimized Arbitrage Pairlist

**Files:**
- Create: `config/pairlist/arb-optimized.json`

**Step 1: Write pairlist** (include only profitable pairs from analysis)

```json
{
    "stake_currency": "USDT",
    "exchange": {
        "pair_whitelist": [
            "BTC/USDT",
            "ETH/USDT"
        ],
        "pair_blacklist": [
            "SOL/USDT",
            "ADA/USDT"
        ]
    },
    "pairlists": [
        {"method": "StaticPairList"}
    ]
}
```

**Step 2: Commit**

```bash
git add config/pairlist/arb-optimized.json
git commit -m "config: Add optimized arbitrage pairlist (profitable pairs only)"
```

---

### Task 13: Create Arbitrage Paper Script

**Files:**
- Create: `scripts/run-arbitrage-paper.sh`

**Step 1: Write script**

```bash
#!/bin/bash
set -euo pipefail

BASE_DIR="/var/home/yish/money-printer"
cd "$BASE_DIR"

source /opt/finops/venv/bin/activate 2>/dev/null || true

freqtrade trade \
    --config config/exchange/binanceus.json \
    --config config/tiers/starter.json \
    --config config/pairlist/arb-optimized.json \
    --strategy ArbitrageStrategy \
    --strategy-path strategies/crypto \
    --db-url sqlite:///user_data/paper-ArbitrageStrategy-v2.sqlite \
    --logfile logs/paper-arbitrage-v2.log
```

**Step 2: Make executable and commit**

```bash
chmod +x scripts/run-arbitrage-paper.sh
git add scripts/run-arbitrage-paper.sh
git commit -m "scripts: Add optimized arbitrage paper trading launcher"
```

---

### Task 14: Start Arbitrage Bot

**Files:**
- Test: Verify bot starts

**Step 1: Start bot**

Run:
```bash
nohup bash scripts/run-arbitrage-paper.sh > /dev/null 2>&1 &
sleep 5
```

**Step 2: Verify**

Run: `ps aux | grep "ArbitrageStrategy" | grep -v grep | grep paper-arbitrage-v2`

Expected: Running process

---

## Final Verification

### Task 15: Verify Complete Ensemble

**Step 1: Run monitoring script**

Run: `bash scripts/monitor-ensemble.sh`

Expected output shows:
- BollingerBounceStrategy (live on Kraken)
- SupertrendMomentumStrategy (live on Kraken)
- TTMSqueezeStrategy (paper on Binance.US)
- ArbitrageStrategy (paper on Binance.US)

**Step 2: Verify all processes running**

Run: `ps aux | grep "freqtrade trade" | grep -v grep | wc -l`

Expected: 4 processes

**Step 3: Final commit**

```bash
git add .
git commit -m "feat: Deploy strategy diversity ensemble (4 strategies)" || echo "Nothing to commit"
```

---

## Success Criteria

| Checkpoint | Criteria |
|------------|----------|
| Phase 1 Complete | Supertrend paper bot running, log shows RUNNING |
| Phase 2 Complete | Supertrend live bot running, wallets synced, dry_run=false |
| Phase 3 Complete | TTMSqueeze paper bot running, timeframe=1h confirmed |
| Phase 4 Complete | Arbitrage bot running with optimized pairlist |
| Final | 4 total bots, `monitor-ensemble.sh` shows all strategies |

---

*Plan created: 2026-03-23*
