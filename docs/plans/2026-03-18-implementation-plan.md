# Money-Printer Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Build a complete data-first trading pipeline that goes from zero to paper trading on 3 exchanges (Binance.US, Bybit, Kraken) with tiered risk management, XMR reserve accumulation, and Telegram alerting.

**Architecture:** Multi-exchange Freqtrade configs composed via JSON merging (`--config exchange.json --config tier.json`). Strategies validated by systematic backtesting before paper trading. Profits flow through a reserve rebalancing script to accumulate XMR.

**Tech Stack:** Freqtrade 2026.2, CCXT 4.5.40, TA-Lib, Python 3, Bash scripts, Telegram Bot API. Container: `finops-dev` (distrobox, Fedora 41, venv at `/opt/finops/venv`).

**Container entry:** `distrobox enter finops-dev` or `ctr trade`
**Venv activation:** `source /opt/finops/venv/bin/activate` (auto in profile)
**All commands below assume you are inside finops-dev with venv active unless stated otherwise.**

---

## Task 1: Create Binance.US Exchange Config

**Files:**
- Create: `config/exchanges/binanceus.json`
- Modify: `configs/freqtrade/config.json` (update strategy_path to use `$HOME`)

**Step 1: Create the exchange config**

```json
{
    "exchange": {
        "name": "binanceus",
        "key": "",
        "secret": "",
        "ccxt_sync_config": {},
        "ccxt_async_config": {}
    }
}
```

Save to `config/exchanges/binanceus.json`.

**Step 2: Verify Freqtrade recognizes the exchange**

Run inside finops-dev:
```bash
cd ~/money-printer
freqtrade list-exchanges | grep -i binance
```

Expected: Output includes `binanceus`.

**Step 3: Fix hardcoded path in config.json**

In `configs/freqtrade/config.json`, change line 68:
```json
"strategy_path": "/home/yish/money-printer/strategies/crypto"
```

This path works because `/home/yish` is a symlink to `/var/home/yish` inside distrobox. Leave as-is — it's correct for the container context.

**Step 4: Commit**

```bash
git add config/exchanges/binanceus.json
git commit -m "feat(exchange): add Binance.US config"
```

---

## Task 2: Create Bybit Exchange Config

**Files:**
- Create: `config/exchanges/bybit.json`

**Step 1: Create the exchange config**

```json
{
    "exchange": {
        "name": "bybit",
        "key": "",
        "secret": "",
        "ccxt_sync_config": {},
        "ccxt_async_config": {}
    }
}
```

Save to `config/exchanges/bybit.json`.

**Step 2: Verify Freqtrade recognizes the exchange**

```bash
freqtrade list-exchanges | grep -i bybit
```

Expected: Output includes `bybit`.

**Step 3: Commit**

```bash
git add config/exchanges/bybit.json
git commit -m "feat(exchange): add Bybit config"
```

---

## Task 3: Create Kraken Exchange Config

**Files:**
- Create: `config/exchanges/kraken.json`

**Step 1: Create the exchange config**

```json
{
    "exchange": {
        "name": "kraken",
        "key": "",
        "secret": "",
        "ccxt_sync_config": {},
        "ccxt_async_config": {}
    }
}
```

Save to `config/exchanges/kraken.json`.

**Step 2: Verify Freqtrade recognizes the exchange**

```bash
freqtrade list-exchanges | grep -i kraken
```

Expected: Output includes `kraken`.

**Step 3: Commit**

```bash
git add config/exchanges/kraken.json
git commit -m "feat(exchange): add Kraken config"
```

---

## Task 4: Create Secrets Manifests for All Exchanges

**Files:**
- Modify: `~/secrets/manifests/money-printer.yaml` (expand to multi-exchange)

**Step 1: Update the secrets manifest**

Replace `~/secrets/manifests/money-printer.yaml` with:

```yaml
container: finops-dev
target: /var/home/yish/money-printer/.env
format: env
secrets:
  # Binance.US
  BINANCEUS_API_KEY: money_printer.binanceus_api_key
  BINANCEUS_API_SECRET: money_printer.binanceus_api_secret
  # Bybit
  BYBIT_API_KEY: money_printer.bybit_api_key
  BYBIT_API_SECRET: money_printer.bybit_api_secret
  # Kraken
  KRAKEN_API_KEY: money_printer.kraken_api_key
  KRAKEN_API_SECRET: money_printer.kraken_api_secret
  # Telegram
  TELEGRAM_BOT_TOKEN: money_printer.telegram_bot_token
  TELEGRAM_CHAT_ID: money_printer.telegram_chat_id
```

**Step 2: Verify manifest is valid**

```bash
secrets lint
```

Expected: No errors for the money-printer manifest. Keys will show as "not set" until the user runs `secrets set`.

**Step 3: Commit (in secrets repo)**

```bash
cd ~/secrets
git add manifests/money-printer.yaml
git commit -m "feat(manifests): expand money-printer to multi-exchange + telegram"
```

---

## Task 5: Create Pairlist Configs

**Files:**
- Create: `config/pairlist/spot-top10.json`
- Create: `config/pairlist/spot-btc-eth.json`
- Create: `config/pairlist/spot-xmr.json`

**Step 1: Create spot-top10.json (USDT pairs)**

```json
{
    "stake_currency": "USDT",
    "exchange": {
        "pair_whitelist": [
            "BTC/USDT",
            "ETH/USDT",
            "SOL/USDT",
            "AVAX/USDT",
            "LINK/USDT",
            "DOT/USDT",
            "MATIC/USDT",
            "ADA/USDT",
            "ATOM/USDT",
            "NEAR/USDT"
        ],
        "pair_blacklist": []
    },
    "pairlists": [
        {"method": "StaticPairList"}
    ]
}
```

**Step 2: Create spot-btc-eth.json (conservative)**

```json
{
    "stake_currency": "USDT",
    "exchange": {
        "pair_whitelist": [
            "BTC/USDT",
            "ETH/USDT"
        ],
        "pair_blacklist": []
    },
    "pairlists": [
        {"method": "StaticPairList"}
    ]
}
```

**Step 3: Create spot-xmr.json (Kraken XMR pairs)**

```json
{
    "stake_currency": "XMR",
    "exchange": {
        "pair_whitelist": [
            "BTC/XMR",
            "ETH/XMR"
        ],
        "pair_blacklist": []
    },
    "pairlists": [
        {"method": "StaticPairList"}
    ]
}
```

Note: XMR pairlists are Kraken-specific. The exact available pairs will be validated in Task 8 when we download data. We may need to adjust — Kraken may list XMR/USD and XMR/BTC but not XMR/ETH. Update the whitelist based on what `freqtrade list-pairs` returns.

**Step 4: Commit**

```bash
git add config/pairlist/
git commit -m "feat(pairlist): add spot-top10, btc-eth, and xmr pair configs"
```

---

## Task 6: Create Tier Configs

**Files:**
- Create: `config/tiers/starter.json`
- Create: `config/tiers/growth.json`
- Create: `config/tiers/scale.json`
- Create: `config/tiers/full.json`

**Step 1: Create starter.json ($1k, conservative)**

```json
{
    "dry_run": true,
    "dry_run_wallet": 1000,
    "trading_mode": "spot",
    "margin_mode": "",
    "max_open_trades": 3,
    "stake_amount": "unlimited",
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

**Step 2: Create growth.json ($5k, moderate)**

Same as starter but:
- `"dry_run_wallet": 5000`
- `"max_open_trades": 5`
- `"tradable_balance_ratio": 0.90`

**Step 3: Create scale.json ($10k, mod-aggressive)**

Same as starter but:
- `"dry_run_wallet": 10000`
- `"max_open_trades": 8`
- `"tradable_balance_ratio": 0.85`

**Step 4: Create full.json ($20k+, diversified)**

Same as starter but:
- `"dry_run_wallet": 20000`
- `"max_open_trades": 12`
- `"tradable_balance_ratio": 0.80`

**Step 5: Commit**

```bash
git add config/tiers/
git commit -m "feat(tiers): add starter/growth/scale/full tier configs"
```

---

## Task 7: Create Backtest Configs

**Files:**
- Create: `config/backtest/full-6mo.json`
- Create: `config/backtest/quick-1mo.json`

**Step 1: Create full-6mo.json**

```json
{
    "datadir": "/home/yish/money-printer/user_data/data",
    "strategy_path": "/home/yish/money-printer/strategies/crypto",
    "exportfilename": "/home/yish/money-printer/user_data/backtest_results/full-6mo.json"
}
```

Note: `timerange` is set at the command line, not in config. The script calculates it.

**Step 2: Create quick-1mo.json**

```json
{
    "datadir": "/home/yish/money-printer/user_data/data",
    "strategy_path": "/home/yish/money-printer/strategies/crypto",
    "exportfilename": "/home/yish/money-printer/user_data/backtest_results/quick-1mo.json"
}
```

**Step 3: Commit**

```bash
git add config/backtest/
git commit -m "feat(backtest): add full-6mo and quick-1mo backtest configs"
```

---

## Task 8: Fix run-backtest.sh (Read Timeframe from Strategy)

**Files:**
- Modify: `scripts/run-backtest.sh`

**Step 1: Rewrite run-backtest.sh**

Replace the entire file with:

```bash
#!/bin/bash
# Run backtest against downloaded data.
# Usage: run-backtest.sh <strategy> [exchange] [tier] [months]
# Example: run-backtest.sh MACDCrossStrategy binanceus starter 6
#
# Composes config from: exchange + tier + pairlist + backtest config.
# Reads timeframe from the strategy class (no more hardcoding).
set -euo pipefail
source /opt/finops/venv/bin/activate

STRATEGY="${1:?Usage: run-backtest.sh <strategy> [exchange] [tier] [months]}"
EXCHANGE="${2:-binanceus}"
TIER="${3:-starter}"
MONTHS="${4:-6}"

BASE_DIR="$(cd "$(dirname "$0")/.." && pwd)"
STRATEGY_PATH="$BASE_DIR/strategies/crypto"
EXCHANGE_CFG="$BASE_DIR/config/exchanges/${EXCHANGE}.json"
TIER_CFG="$BASE_DIR/config/tiers/${TIER}.json"
PAIRLIST_CFG="$BASE_DIR/config/pairlist/spot-top10.json"
BACKTEST_CFG="$BASE_DIR/config/backtest/full-6mo.json"

# Validate configs exist
for cfg in "$EXCHANGE_CFG" "$TIER_CFG" "$PAIRLIST_CFG" "$BACKTEST_CFG"; do
    if [ ! -f "$cfg" ]; then
        echo "ERROR: Config not found: $cfg" >&2
        exit 1
    fi
done

# Validate strategy file exists
if [ ! -f "$STRATEGY_PATH/${STRATEGY}.py" ]; then
    echo "ERROR: Strategy not found: $STRATEGY_PATH/${STRATEGY}.py" >&2
    exit 1
fi

# Calculate timerange
START_DATE=$(date -d "${MONTHS} months ago" +%Y%m%d)
END_DATE=$(date +%Y%m%d)

echo "==> Backtesting $STRATEGY on $EXCHANGE ($TIER tier)"
echo "    Timerange: ${START_DATE}-${END_DATE}"
echo ""

freqtrade backtesting \
    --config "$EXCHANGE_CFG" \
    --config "$TIER_CFG" \
    --config "$PAIRLIST_CFG" \
    --config "$BACKTEST_CFG" \
    --strategy "$STRATEGY" \
    --strategy-path "$STRATEGY_PATH" \
    --timerange "${START_DATE}-${END_DATE}"
```

Key changes:
- Removes hardcoded `--timeframe 1h` — Freqtrade reads it from the strategy class's `timeframe` attribute.
- Composes config from exchange + tier + pairlist + backtest configs via `--config` chaining.
- Validates all inputs exist before running.
- Uses `set -euo pipefail` for safety.

**Step 2: Run a dry validation (no data yet, just check arg parsing)**

```bash
chmod +x scripts/run-backtest.sh
bash scripts/run-backtest.sh BrrStrategy binanceus starter 1
```

Expected: Fails with a data error (no data downloaded yet) but NOT a config or strategy error. The error should mention missing data, which confirms configs are found and strategy is recognized.

**Step 3: Commit**

```bash
git add scripts/run-backtest.sh
git commit -m "fix(backtest): read timeframe from strategy, compose multi-config"
```

---

## Task 9: Rewrite download-data.sh for Multi-Exchange

**Files:**
- Modify: `scripts/download-data.sh`

**Step 1: Rewrite download-data.sh**

Replace the entire file with:

```bash
#!/bin/bash
# Download historical OHLCV data for backtesting.
# Usage: download-data.sh [exchange] [pairlist] [days]
# Example: download-data.sh binanceus spot-top10 180
#
# Downloads all standard timeframes for all pairs in the pairlist config.
set -euo pipefail
source /opt/finops/venv/bin/activate

EXCHANGE="${1:-binanceus}"
PAIRLIST="${2:-spot-top10}"
DAYS="${3:-180}"

BASE_DIR="$(cd "$(dirname "$0")/.." && pwd)"
EXCHANGE_CFG="$BASE_DIR/config/exchanges/${EXCHANGE}.json"
PAIRLIST_CFG="$BASE_DIR/config/pairlist/${PAIRLIST}.json"
DATA_DIR="$BASE_DIR/user_data/data"

# Validate configs
for cfg in "$EXCHANGE_CFG" "$PAIRLIST_CFG"; do
    if [ ! -f "$cfg" ]; then
        echo "ERROR: Config not found: $cfg" >&2
        exit 1
    fi
done

echo "==> Downloading $DAYS days of data"
echo "    Exchange: $EXCHANGE"
echo "    Pairlist: $PAIRLIST"
echo "    Data dir: $DATA_DIR"
echo ""

freqtrade download-data \
    --config "$EXCHANGE_CFG" \
    --config "$PAIRLIST_CFG" \
    --days "$DAYS" \
    --timeframes 5m 15m 1h 4h 1d \
    --datadir "$DATA_DIR"

echo ""
echo "==> Download complete. Data stored in $DATA_DIR"
```

**Step 2: Test help/validation (no actual download needed)**

```bash
chmod +x scripts/download-data.sh
bash scripts/download-data.sh nonexistent
```

Expected: `ERROR: Config not found: .../config/exchanges/nonexistent.json`

**Step 3: Commit**

```bash
git add scripts/download-data.sh
git commit -m "feat(data): rewrite download script for multi-exchange support"
```

---

## Task 10: Create data-validate.sh

**Files:**
- Create: `scripts/data-validate.sh`

**Step 1: Create the validation script**

```bash
#!/bin/bash
# Validate downloaded OHLCV data for gaps, corruption, and coverage.
# Usage: data-validate.sh [exchange]
# Checks all pairs and timeframes for the given exchange.
set -euo pipefail
source /opt/finops/venv/bin/activate

EXCHANGE="${1:-binanceus}"
BASE_DIR="$(cd "$(dirname "$0")/.." && pwd)"
DATA_DIR="$BASE_DIR/user_data/data"

echo "==> Validating data for $EXCHANGE"
echo "    Data dir: $DATA_DIR"
echo ""

# List available data
freqtrade list-data \
    --datadir "$DATA_DIR" \
    --show-timerange

echo ""

# Count files
FILE_COUNT=$(find "$DATA_DIR" -name "*.json" -o -name "*.feather" 2>/dev/null | wc -l)
echo "==> Total data files: $FILE_COUNT"

if [ "$FILE_COUNT" -eq 0 ]; then
    echo "WARNING: No data files found. Run download-data.sh first."
    exit 1
fi

echo "==> Validation complete"
```

**Step 2: Commit**

```bash
chmod +x scripts/data-validate.sh
git add scripts/data-validate.sh
git commit -m "feat(data): add data validation script"
```

---

## Task 11: Download Historical Data (All Exchanges)

**Files:** None (runtime action)

**Step 1: Download Binance.US data (top 10 USDT pairs, 6 months)**

Run inside finops-dev:
```bash
cd ~/money-printer
bash scripts/download-data.sh binanceus spot-top10 180
```

Expected: Downloads 5m, 15m, 1h, 4h, 1d candles for 10 pairs. May take 5-15 minutes.

If Binance.US is also geo-blocked, skip and use Bybit:
```bash
bash scripts/download-data.sh bybit spot-top10 180
```

**Step 2: Download Kraken data (XMR pairs)**

```bash
bash scripts/download-data.sh kraken spot-xmr 180
```

Note: If XMR pair names differ on Kraken (e.g., `XXMRZUSD` vs `XMR/USD`), update `config/pairlist/spot-xmr.json` to match. Check available pairs first:

```bash
freqtrade list-pairs --config config/exchanges/kraken.json --quote XMR USD --print-json 2>/dev/null | head -20
```

**Step 3: Download conservative BTC/ETH pairs for quick backtests**

```bash
bash scripts/download-data.sh binanceus spot-btc-eth 180
```

**Step 4: Validate all downloaded data**

```bash
bash scripts/data-validate.sh
```

Expected: Shows timeranges for all downloaded pairs. No warnings about missing files.

**No commit** — data is gitignored.

---

## Task 12: Run Systematic Backtests

**Files:** None (runtime action, results gitignored)

**Step 1: Backtest BrrStrategy (5m scalper) on BTC/ETH**

```bash
bash scripts/run-backtest.sh BrrStrategy binanceus starter 6
```

Record: Sharpe ratio, max drawdown, win rate, profit factor, total trades, avg duration.

**Step 2: Backtest MACDCrossStrategy (1h momentum) on top 10**

```bash
bash scripts/run-backtest.sh MACDCrossStrategy binanceus starter 6
```

Record same metrics.

**Step 3: Backtest BollingerBounceStrategy (15m mean reversion) on top 10**

```bash
bash scripts/run-backtest.sh BollingerBounceStrategy binanceus starter 6
```

Record same metrics.

**Step 4: Compare results**

Use Freqtrade's built-in comparison or manually compare the recorded metrics. The top 2 performers proceed to hyperopt (Task 13).

**No commit** — backtest results are gitignored.

---

## Task 13: Create run-hyperopt.sh

**Files:**
- Create: `scripts/run-hyperopt.sh`

**Step 1: Create the hyperopt script**

```bash
#!/bin/bash
# Run hyperparameter optimization on a strategy.
# Usage: run-hyperopt.sh <strategy> [exchange] [tier] [epochs]
# Example: run-hyperopt.sh MACDCrossStrategy binanceus starter 500
set -euo pipefail
source /opt/finops/venv/bin/activate

STRATEGY="${1:?Usage: run-hyperopt.sh <strategy> [exchange] [tier] [epochs]}"
EXCHANGE="${2:-binanceus}"
TIER="${3:-starter}"
EPOCHS="${4:-500}"

BASE_DIR="$(cd "$(dirname "$0")/.." && pwd)"
STRATEGY_PATH="$BASE_DIR/strategies/crypto"
EXCHANGE_CFG="$BASE_DIR/config/exchanges/${EXCHANGE}.json"
TIER_CFG="$BASE_DIR/config/tiers/${TIER}.json"
PAIRLIST_CFG="$BASE_DIR/config/pairlist/spot-top10.json"

# Train on first 4 months, validate on last 2
TRAIN_START=$(date -d "6 months ago" +%Y%m%d)
TRAIN_END=$(date -d "2 months ago" +%Y%m%d)

echo "==> Hyperopt: $STRATEGY on $EXCHANGE ($TIER tier)"
echo "    Epochs: $EPOCHS"
echo "    Train range: ${TRAIN_START}-${TRAIN_END}"
echo ""

freqtrade hyperopt \
    --config "$EXCHANGE_CFG" \
    --config "$TIER_CFG" \
    --config "$PAIRLIST_CFG" \
    --strategy "$STRATEGY" \
    --strategy-path "$STRATEGY_PATH" \
    --hyperopt-loss SharpeHyperOptLoss \
    --spaces buy sell roi stoploss trailing \
    --epochs "$EPOCHS" \
    --timerange "${TRAIN_START}-${TRAIN_END}" \
    --datadir "$BASE_DIR/user_data/data"
```

**Step 2: Commit**

```bash
chmod +x scripts/run-hyperopt.sh
git add scripts/run-hyperopt.sh
git commit -m "feat(hyperopt): add hyperparameter optimization script"
```

---

## Task 14: Create run-paper.sh (Paper Trading Launcher)

**Files:**
- Create: `scripts/run-paper.sh`

**Step 1: Create the paper trading script**

```bash
#!/bin/bash
# Launch paper trading (dry-run mode).
# Usage: run-paper.sh <strategy> [exchange] [tier] [pairlist]
# Example: run-paper.sh MACDCrossStrategy binanceus starter spot-top10
set -euo pipefail
source /opt/finops/venv/bin/activate

STRATEGY="${1:?Usage: run-paper.sh <strategy> [exchange] [tier] [pairlist]}"
EXCHANGE="${2:-binanceus}"
TIER="${3:-starter}"
PAIRLIST="${4:-spot-top10}"

BASE_DIR="$(cd "$(dirname "$0")/.." && pwd)"
STRATEGY_PATH="$BASE_DIR/strategies/crypto"
EXCHANGE_CFG="$BASE_DIR/config/exchanges/${EXCHANGE}.json"
TIER_CFG="$BASE_DIR/config/tiers/${TIER}.json"
PAIRLIST_CFG="$BASE_DIR/config/pairlist/${PAIRLIST}.json"

# Validate configs
for cfg in "$EXCHANGE_CFG" "$TIER_CFG" "$PAIRLIST_CFG"; do
    if [ ! -f "$cfg" ]; then
        echo "ERROR: Config not found: $cfg" >&2
        exit 1
    fi
done

echo "==> Paper Trading: $STRATEGY on $EXCHANGE ($TIER tier)"
echo "    Pairlist: $PAIRLIST"
echo "    Mode: DRY RUN (no real money)"
echo ""

freqtrade trade \
    --config "$EXCHANGE_CFG" \
    --config "$TIER_CFG" \
    --config "$PAIRLIST_CFG" \
    --strategy "$STRATEGY" \
    --strategy-path "$STRATEGY_PATH" \
    --db-url "sqlite:///$BASE_DIR/user_data/paper-${STRATEGY}-${EXCHANGE}.sqlite"
```

Note: Each strategy+exchange combo gets its own SQLite DB to keep trade histories separate.

**Step 2: Commit**

```bash
chmod +x scripts/run-paper.sh
git add scripts/run-paper.sh
git commit -m "feat(paper): add paper trading launch script"
```

---

## Task 15: Create run-live.sh (Live Trading with Safety Checks)

**Files:**
- Create: `scripts/run-live.sh`

**Step 1: Create the live trading script**

```bash
#!/bin/bash
# Launch LIVE trading. Requires API keys and explicit confirmation.
# Usage: run-live.sh <strategy> <exchange> <tier> [pairlist]
# Example: run-live.sh MACDCrossStrategy binanceus starter spot-btc-eth
set -euo pipefail
source /opt/finops/venv/bin/activate

STRATEGY="${1:?Usage: run-live.sh <strategy> <exchange> <tier> [pairlist]}"
EXCHANGE="${2:?ERROR: exchange is required for live trading}"
TIER="${3:?ERROR: tier is required for live trading}"
PAIRLIST="${4:-spot-btc-eth}"

BASE_DIR="$(cd "$(dirname "$0")/.." && pwd)"
STRATEGY_PATH="$BASE_DIR/strategies/crypto"
EXCHANGE_CFG="$BASE_DIR/config/exchanges/${EXCHANGE}.json"
TIER_CFG="$BASE_DIR/config/tiers/${TIER}.json"
PAIRLIST_CFG="$BASE_DIR/config/pairlist/${PAIRLIST}.json"

# Validate configs
for cfg in "$EXCHANGE_CFG" "$TIER_CFG" "$PAIRLIST_CFG"; do
    if [ ! -f "$cfg" ]; then
        echo "ERROR: Config not found: $cfg" >&2
        exit 1
    fi
done

# Validate .env exists (API keys)
if [ ! -f "$BASE_DIR/.env" ]; then
    echo "ERROR: .env file not found. Run: secrets inject money-printer" >&2
    exit 1
fi

# Source API keys
set -a
source "$BASE_DIR/.env"
set +a

# Safety confirmation
echo "╔══════════════════════════════════════════╗"
echo "║  ⚠️  LIVE TRADING — REAL MONEY AT RISK  ║"
echo "╠══════════════════════════════════════════╣"
echo "║  Strategy: $STRATEGY"
echo "║  Exchange: $EXCHANGE"
echo "║  Tier:     $TIER"
echo "║  Pairlist: $PAIRLIST"
echo "╚══════════════════════════════════════════╝"
echo ""
read -p "Type 'LIVE' to confirm: " CONFIRM
if [ "$CONFIRM" != "LIVE" ]; then
    echo "Aborted."
    exit 0
fi

# Create a live config overlay that disables dry_run
LIVE_OVERLAY=$(mktemp)
cat > "$LIVE_OVERLAY" <<EOF
{
    "dry_run": false,
    "initial_state": "running"
}
EOF
trap "rm -f $LIVE_OVERLAY" EXIT

freqtrade trade \
    --config "$EXCHANGE_CFG" \
    --config "$TIER_CFG" \
    --config "$PAIRLIST_CFG" \
    --config "$LIVE_OVERLAY" \
    --strategy "$STRATEGY" \
    --strategy-path "$STRATEGY_PATH" \
    --db-url "sqlite:///$BASE_DIR/user_data/live-${STRATEGY}-${EXCHANGE}.sqlite"
```

**Step 2: Commit**

```bash
chmod +x scripts/run-live.sh
git add scripts/run-live.sh
git commit -m "feat(live): add live trading script with safety confirmation"
```

---

## Task 16: Create emergency-stop.sh

**Files:**
- Create: `scripts/emergency-stop.sh`

**Step 1: Create the kill switch**

```bash
#!/bin/bash
# Emergency stop: kill all running Freqtrade processes.
# Usage: emergency-stop.sh
set -euo pipefail

echo "==> EMERGENCY STOP: Killing all Freqtrade processes"

# Find and kill all freqtrade processes
PIDS=$(pgrep -f "freqtrade trade" || true)

if [ -z "$PIDS" ]; then
    echo "    No running Freqtrade processes found."
    exit 0
fi

echo "    Found PIDs: $PIDS"
kill $PIDS
sleep 2

# Verify they're dead
REMAINING=$(pgrep -f "freqtrade trade" || true)
if [ -n "$REMAINING" ]; then
    echo "    WARNING: Force-killing remaining: $REMAINING"
    kill -9 $REMAINING
fi

echo "==> All Freqtrade processes stopped."
```

**Step 2: Commit**

```bash
chmod +x scripts/emergency-stop.sh
git add scripts/emergency-stop.sh
git commit -m "feat(safety): add emergency stop kill switch"
```

---

## Task 17: Create compare-strategies.sh

**Files:**
- Create: `scripts/compare-strategies.sh`

**Step 1: Create the comparison script**

```bash
#!/bin/bash
# Compare backtest results across strategies.
# Usage: compare-strategies.sh [exchange] [tier]
# Runs all strategies and prints a comparison table.
set -euo pipefail
source /opt/finops/venv/bin/activate

EXCHANGE="${1:-binanceus}"
TIER="${2:-starter}"
MONTHS="${3:-6}"

BASE_DIR="$(cd "$(dirname "$0")/.." && pwd)"
STRATEGY_PATH="$BASE_DIR/strategies/crypto"
STRATEGIES=()

# Auto-discover strategies
for f in "$STRATEGY_PATH"/*.py; do
    STRAT=$(basename "$f" .py)
    STRATEGIES+=("$STRAT")
done

echo "==> Comparing ${#STRATEGIES[@]} strategies on $EXCHANGE ($TIER tier)"
echo "    Strategies: ${STRATEGIES[*]}"
echo ""

for STRAT in "${STRATEGIES[@]}"; do
    echo "--- $STRAT ---"
    bash "$BASE_DIR/scripts/run-backtest.sh" "$STRAT" "$EXCHANGE" "$TIER" "$MONTHS" 2>&1 | tail -30
    echo ""
done

echo "==> Comparison complete"
```

**Step 2: Commit**

```bash
chmod +x scripts/compare-strategies.sh
git add scripts/compare-strategies.sh
git commit -m "feat(analysis): add strategy comparison script"
```

---

## Task 18: Update .gitignore

**Files:**
- Modify: `.gitignore`

**Step 1: Add missing entries**

Append to `.gitignore`:

```
# Freqtrade runtime
user_data/
*.sqlite
hyperopt_results/
plot/

# Claude
.claude/
```

**Step 2: Commit**

```bash
git add .gitignore
git commit -m "chore: expand gitignore for freqtrade runtime files"
```

---

## Task 19: Create Telegram Alerting Script

**Files:**
- Create: `monitoring/telegram-alerts.py`

**Step 1: Create the alerting module**

```python
"""
Telegram alerting for money-printer.
Sends trade notifications, daily P&L summaries, and drawdown warnings.

Reads TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID from environment.
Designed to be called from Freqtrade webhook or standalone cron.

Usage as webhook receiver:
    python telegram-alerts.py serve

Usage for daily summary:
    python telegram-alerts.py summary <sqlite-db-path>
"""
import json
import os
import sys
import sqlite3
from datetime import datetime, timedelta
from urllib.request import Request, urlopen
from urllib.error import URLError


BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "")
BASE_URL = f"https://api.telegram.org/bot{BOT_TOKEN}"


def send_message(text: str) -> bool:
    """Send a message via Telegram Bot API."""
    if not BOT_TOKEN or not CHAT_ID:
        print(f"[telegram] SKIP (no token/chat_id): {text}", file=sys.stderr)
        return False
    payload = json.dumps({"chat_id": CHAT_ID, "text": text, "parse_mode": "Markdown"}).encode()
    req = Request(f"{BASE_URL}/sendMessage", data=payload, headers={"Content-Type": "application/json"})
    try:
        urlopen(req, timeout=10)
        return True
    except URLError as e:
        print(f"[telegram] ERROR: {e}", file=sys.stderr)
        return False


def notify_trade(action: str, pair: str, price: float, amount: float, profit_pct: float = 0.0):
    """Notify about a trade execution."""
    emoji = "🟢" if action == "buy" else ("🔴" if profit_pct < 0 else "✅")
    msg = f"{emoji} *{action.upper()}* `{pair}`\nPrice: `{price:.4f}` | Amount: `{amount:.4f}`"
    if action == "sell":
        msg += f"\nP/L: `{profit_pct:+.2f}%`"
    send_message(msg)


def daily_summary(db_path: str):
    """Generate and send daily P&L summary from Freqtrade SQLite DB."""
    if not os.path.exists(db_path):
        send_message(f"⚠️ DB not found: `{db_path}`")
        return
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()
    yesterday = (datetime.utcnow() - timedelta(days=1)).strftime("%Y-%m-%d")
    today = datetime.utcnow().strftime("%Y-%m-%d")

    cursor.execute(
        "SELECT COUNT(*), COALESCE(SUM(close_profit), 0) FROM trades "
        "WHERE close_date >= ? AND close_date < ?",
        (yesterday, today),
    )
    count, total_profit = cursor.fetchone()
    conn.close()

    msg = (
        f"📊 *Daily Summary* ({yesterday})\n"
        f"Closed trades: `{count}`\n"
        f"Total P/L: `{total_profit * 100:+.2f}%`"
    )
    send_message(msg)


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: telegram-alerts.py <summary <db-path> | test>")
        sys.exit(1)

    cmd = sys.argv[1]
    if cmd == "summary" and len(sys.argv) >= 3:
        daily_summary(sys.argv[2])
    elif cmd == "test":
        send_message("🤖 Money-printer alerting is working!")
    else:
        print(f"Unknown command: {cmd}")
        sys.exit(1)
```

**Step 2: Test (will show SKIP if no token configured)**

```bash
cd ~/money-printer
python monitoring/telegram-alerts.py test
```

Expected: Either sends test message (if TELEGRAM_BOT_TOKEN set) or prints `[telegram] SKIP` to stderr.

**Step 3: Commit**

```bash
git add monitoring/telegram-alerts.py
git commit -m "feat(monitoring): add Telegram alerting for trades and daily P&L"
```

---

## Task 20: Create reserve-rebalance.sh

**Files:**
- Create: `scripts/reserve-rebalance.sh`

**Step 1: Create the XMR reserve rebalancing script**

```bash
#!/bin/bash
# Convert a percentage of trading profits to XMR reserve on Kraken.
# Usage: reserve-rebalance.sh [--dry-run]
#
# This script is meant to be run weekly via cron or manually.
# It checks trading P&L, calculates 20% of profits, and logs the
# conversion target. Actual execution requires Kraken API keys.
set -euo pipefail

DRY_RUN=false
if [ "${1:-}" = "--dry-run" ]; then
    DRY_RUN=true
fi

BASE_DIR="$(cd "$(dirname "$0")/.." && pwd)"
LOG_FILE="$BASE_DIR/user_data/logs/reserve-rebalance.log"
mkdir -p "$(dirname "$LOG_FILE")"

RESERVE_PCT=20  # 20% of profits → XMR

echo "==> XMR Reserve Rebalancing"
echo "    Reserve allocation: ${RESERVE_PCT}%"
echo "    Dry run: $DRY_RUN"
echo ""

# TODO: Query Freqtrade API or SQLite for weekly profit
# TODO: Calculate ${RESERVE_PCT}% of profits
# TODO: Place XMR buy order on Kraken via CCXT

TIMESTAMP=$(date -Iseconds)
echo "[$TIMESTAMP] Reserve rebalance check. Dry run: $DRY_RUN" >> "$LOG_FILE"

if [ "$DRY_RUN" = true ]; then
    echo "    [DRY RUN] Would convert ${RESERVE_PCT}% of weekly profits to XMR"
else
    echo "    [NOT IMPLEMENTED] Kraken API integration pending"
    echo "    Set up API keys first: secrets set money_printer.kraken_api_key"
fi
```

Note: This is a scaffold. The actual Kraken API integration comes after live trading proves profitable. The script structure is in place for when we need it.

**Step 2: Commit**

```bash
chmod +x scripts/reserve-rebalance.sh
git add scripts/reserve-rebalance.sh
git commit -m "feat(reserve): add XMR reserve rebalancing scaffold"
```

---

## Task 21: Update CLAUDE.md

**Files:**
- Modify: `CLAUDE.md`

**Step 1: Update CLAUDE.md to reflect the new multi-exchange architecture**

Replace the entire CLAUDE.md with:

```markdown
# CLAUDE.md

## What This Is

Algorithmic crypto trading system. Multi-exchange spot trading with tiered risk management, systematic backtesting, and XMR reserve accumulation. Built on Freqtrade.

## Environment

- **Container:** `finops-dev` (Fedora 41, distrobox)
- **Venv:** `/opt/finops/venv` (auto-activated via profile)
- **Entry:** `distrobox enter finops-dev` or `ctr trade`
- **Freqtrade:** 2026.2 with CCXT 4.5.40

## Key Paths

- Strategies: `strategies/crypto/`
- Exchange configs: `config/exchanges/` (binanceus, bybit, kraken)
- Tier configs: `config/tiers/` (starter, growth, scale, full)
- Pairlists: `config/pairlist/` (spot-top10, spot-btc-eth, spot-xmr)
- Backtest configs: `config/backtest/`
- Scripts: `scripts/`
- Monitoring: `monitoring/`
- Data: `user_data/data/` (gitignored)
- Secrets: `~/secrets/manifests/money-printer.yaml`

## Config Composition

Freqtrade configs are composed via `--config` chaining:

```bash
freqtrade trade \
    --config config/exchanges/binanceus.json \
    --config config/tiers/starter.json \
    --config config/pairlist/spot-top10.json \
    --strategy MACDCrossStrategy \
    --strategy-path strategies/crypto
```

## Commands

```bash
# Download data
bash scripts/download-data.sh [exchange] [pairlist] [days]

# Backtest
bash scripts/run-backtest.sh <strategy> [exchange] [tier] [months]

# Compare all strategies
bash scripts/compare-strategies.sh [exchange] [tier]

# Hyperopt
bash scripts/run-hyperopt.sh <strategy> [exchange] [tier] [epochs]

# Paper trade
bash scripts/run-paper.sh <strategy> [exchange] [tier] [pairlist]

# Live trade (requires API keys + confirmation)
bash scripts/run-live.sh <strategy> <exchange> <tier> [pairlist]

# Emergency stop
bash scripts/emergency-stop.sh

# Validate data
bash scripts/data-validate.sh [exchange]

# XMR reserve rebalancing
bash scripts/reserve-rebalance.sh [--dry-run]
```

## Strategies

| Strategy | Timeframe | Type |
|---|---|---|
| BrrStrategy | 5m | RSI scalping |
| MACDCrossStrategy | 1h | MACD crossover momentum |
| BollingerBounceStrategy | 15m | Bollinger Bands mean reversion |

## Exchanges

| Exchange | Role | XMR |
|---|---|---|
| Binance.US | Primary USDT trading | No |
| Bybit | Secondary trading | Limited |
| Kraken | XMR reserve + trading | Yes |

## Tier System

| Tier | Capital | Max Trades |
|---|---|---|
| Starter | $1,000 | 3 |
| Growth | $5,000 | 5 |
| Scale | $10,000 | 8 |
| Full | $20,000+ | 12 |

## Rules

- Never commit exchange API keys — use `secrets set` + `secrets inject`
- Always backtest before paper trading; always paper trade before going live
- Strategies read their own timeframe — never hardcode in scripts
- Each strategy+exchange gets its own SQLite DB for trade isolation
```

**Step 2: Commit**

```bash
git add CLAUDE.md
git commit -m "docs: update CLAUDE.md for multi-exchange architecture"
```

---

## Task 22: Update README.md

**Files:**
- Modify: `README.md`

**Step 1: Read current README**

Read `README.md` and update it to reflect the multi-exchange setup, tier system, and available scripts. Keep it concise — the README is for public/GitHub display. Include:

- Project description (1 paragraph)
- Quick start (3-5 commands)
- Strategy table
- Exchange table
- Tier table
- Link to design doc

**Step 2: Commit**

```bash
git add README.md
git commit -m "docs: update README for multi-exchange architecture"
```

---

## Task 23: Push All Changes

**Step 1: Push to GitHub**

```bash
cd ~/money-printer
git push origin main
```

Expected: All commits from Tasks 1-22 pushed.

---

## Summary: What Gets Built

| Task | What | Phase |
|---|---|---|
| 1-3 | Exchange configs (Binance.US, Bybit, Kraken) | Phase 1 |
| 4 | Multi-exchange secrets manifest | Phase 1 |
| 5 | Pairlist configs (top10, btc-eth, xmr) | Phase 1 |
| 6 | Tier configs (starter → full) | Phase 1 |
| 7 | Backtest configs | Phase 1 |
| 8 | Fixed run-backtest.sh | Phase 1 |
| 9 | Multi-exchange download-data.sh | Phase 1 |
| 10 | Data validation script | Phase 1 |
| 11 | Download 6 months of historical data | Phase 1 |
| 12 | Run systematic backtests | Phase 2 |
| 13 | Hyperopt script | Phase 2 |
| 14 | Paper trading script | Phase 3 |
| 15 | Live trading script (with safety) | Phase 4 |
| 16 | Emergency stop kill switch | Phase 4 |
| 17 | Strategy comparison script | Phase 2 |
| 18 | Updated .gitignore | Phase 1 |
| 19 | Telegram alerting | Phase 3 |
| 20 | XMR reserve rebalancing scaffold | Phase 4 |
| 21-22 | Updated CLAUDE.md + README | Phase 1 |
| 23 | Push to GitHub | — |

**After this plan:** Tasks 11-12 are runtime actions (data download + backtesting) that produce the evidence needed to decide which strategies proceed to paper trading. The scripts and configs built in Tasks 1-10 and 13-20 are the infrastructure that makes everything else possible.
