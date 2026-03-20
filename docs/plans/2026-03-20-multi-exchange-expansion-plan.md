# Multi-Exchange Pair Expansion Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Expand BollingerBounce from 9 pairs on Binance.US to 25+ pairs across Binance.US and Kraken.

**Architecture:** Create a VolumePairList config for dynamic pair selection, make scripts pairlist-aware, download expanded data, per-pair backtest to find winners, then deploy. Kraken runs as a separate Freqtrade instance with its own DB/PID/log.

**Tech Stack:** Freqtrade 2026.2, CCXT, Bash scripts, Binance.US + Kraken exchanges

---

### Task 1: Make scripts pairlist-configurable

**Files:**
- Modify: `scripts/run-backtest.sh:20`
- Modify: `scripts/run-hyperopt.sh:1-17`
- Modify: `scripts/walk-forward.sh:22`

**Step 1: Update run-backtest.sh**

Change line 3-4 (usage) and line 11-20 to accept pairlist as 5th arg:

```bash
# Line 3-4: Update usage comment
# Usage: run-backtest.sh <strategy> [exchange] [tier] [months] [pairlist]
# Example: run-backtest.sh BollingerBounceStrategy binanceus starter 6 spot-top25-volume

# Line 14: Add PAIRLIST parameter
PAIRLIST="${5:-spot-top10}"

# Line 20: Use variable instead of hardcoded path
PAIRLIST_CFG="$BASE_DIR/config/pairlist/${PAIRLIST}.json"
```

**Step 2: Update run-hyperopt.sh**

Change line 3 (usage) and lines 8-17 to accept pairlist as 5th arg:

```bash
# Line 3: Update usage
# Usage: run-hyperopt.sh <strategy> [exchange] [tier] [epochs] [pairlist]

# Line 12: Add after EPOCHS
PAIRLIST="${5:-spot-top10}"

# Line 17: Use variable
PAIRLIST_CFG="$BASE_DIR/config/pairlist/${PAIRLIST}.json"
```

**Step 3: Update walk-forward.sh**

Change line 3 (usage) and add pairlist as 4th arg:

```bash
# Line 3: Update usage
# Usage: walk-forward.sh [exchange] [tier] [hyperopt_epochs] [pairlist]

# After line 16 (EPOCHS):
PAIRLIST="${4:-spot-top10}"

# Line 22: Use variable
PAIRLIST_CFG="$BASE_DIR/config/pairlist/${PAIRLIST}.json"
```

**Step 4: Verify scripts still work with defaults**

Run:
```bash
distrobox enter finops-dev -- bash -c 'source /opt/finops/venv/bin/activate && cd /var/home/yish/money-printer && bash scripts/run-backtest.sh BollingerBounceStrategy binanceus starter 1 2>&1 | tail -5'
```
Expected: Backtest completes normally (defaults to spot-top10).

**Step 5: Commit**

```bash
git add scripts/run-backtest.sh scripts/run-hyperopt.sh scripts/walk-forward.sh
git commit -m "refactor(scripts): make pairlist configurable in backtest/hyperopt/walk-forward"
```

---

### Task 2: Create expanded pairlist and download data

**Files:**
- Create: `config/pairlist/spot-top25-volume.json`
- Create: `config/pairlist/spot-expanded-static.json` (after backtest results)

**Step 1: Create the VolumePairList config**

The file `config/pairlist/spot-top25-volume.json` may already exist from earlier work. If so, verify it. If not, create:

```json
{
    "stake_currency": "USDT",
    "exchange": {
        "pair_whitelist": [],
        "pair_blacklist": [
            "USDC/USDT",
            "DAI/USDT",
            "USD1/USDT",
            "PAXG/USDT",
            ".*UP/USDT",
            ".*DOWN/USDT"
        ]
    },
    "pairlists": [
        {
            "method": "VolumePairList",
            "number_assets": 25,
            "sort_key": "quoteVolume",
            "min_value": 3000,
            "refresh_period": 86400
        }
    ]
}
```

**Step 2: Test the pairlist resolves correctly**

Run:
```bash
distrobox enter finops-dev -- bash -c 'source /opt/finops/venv/bin/activate && cd /var/home/yish/money-printer && freqtrade test-pairlist --config config/exchanges/binanceus.json --config config/tiers/starter.json --config config/pairlist/spot-top25-volume.json 2>&1 | grep -E "Pair|Result"'
```
Expected: 20-25 pairs listed (depends on current volumes). Note the pairs.

**Step 3: Create a static snapshot for data download**

VolumePairList requires a live exchange connection (can't download data for dynamic lists). Create a static pairlist with all candidate pairs for data download:

```bash
distrobox enter finops-dev -- bash -c 'source /opt/finops/venv/bin/activate && cd /var/home/yish/money-printer && python3 -c "
import ccxt, json
exchange = ccxt.binanceus()
exchange.load_markets()
tickers = exchange.fetch_tickers()
exclude = {\"USDC/USDT\", \"DAI/USDT\", \"USD1/USDT\", \"PAXG/USDT\"}
pairs = []
for sym, t in sorted(tickers.items(), key=lambda x: x[1].get(\"quoteVolume\", 0) or 0, reverse=True):
    if sym.endswith(\"/USDT\") and sym not in exclude and exchange.markets.get(sym, {}).get(\"active\") and exchange.markets.get(sym, {}).get(\"spot\"):
        pairs.append(sym)
    if len(pairs) >= 30:
        break
config = {
    \"stake_currency\": \"USDT\",
    \"exchange\": {\"pair_whitelist\": pairs, \"pair_blacklist\": []},
    \"pairlists\": [{\"method\": \"StaticPairList\"}]
}
with open(\"config/pairlist/spot-download-30.json\", \"w\") as f:
    json.dump(config, f, indent=4)
print(f\"Created spot-download-30.json with {len(pairs)} pairs\")
for p in pairs: print(f\"  {p}\")
"'
```

**Step 4: Download 15m data for expanded pair set (180 days)**

Run:
```bash
distrobox enter finops-dev -- bash /var/home/yish/money-printer/scripts/download-data.sh binanceus spot-download-30 180
```
Expected: Downloads 5m/15m/1h/4h/1d data for 30 pairs. May take 5-10 minutes.

**Step 5: Commit**

```bash
git add config/pairlist/spot-top25-volume.json config/pairlist/spot-download-30.json
git commit -m "feat(pairlist): add top-25 volume and download-30 pair configs"
```

---

### Task 3: Per-pair backtest BollingerBounce on expanded pairs

**Files:**
- Create: `scripts/per-pair-backtest.sh`

**Step 1: Create per-pair backtest script**

Create `scripts/per-pair-backtest.sh`:

```bash
#!/bin/bash
# Per-pair backtest — runs a strategy on each pair individually.
# Usage: per-pair-backtest.sh <strategy> [exchange] [pairlist] [months]
# Output: TSV with pair, trades, profit%, win_rate
set -euo pipefail
source /opt/finops/venv/bin/activate

STRATEGY="${1:?Usage: per-pair-backtest.sh <strategy> [exchange] [pairlist] [months]}"
EXCHANGE="${2:-binanceus}"
PAIRLIST="${3:-spot-download-30}"
MONTHS="${4:-6}"

BASE_DIR="$(cd "$(dirname "$0")/.." && pwd)"
STRATEGY_PATH="$BASE_DIR/strategies/crypto"
EXCHANGE_CFG="$BASE_DIR/config/exchanges/${EXCHANGE}.json"
TIER_CFG="$BASE_DIR/config/tiers/starter.json"
PAIRLIST_CFG="$BASE_DIR/config/pairlist/${PAIRLIST}.json"
BACKTEST_CFG="$BASE_DIR/config/backtest/full-6mo.json"

START_DATE=$(date -d "${MONTHS} months ago" +%Y%m%d)
END_DATE=$(date +%Y%m%d)

# Extract pairs from pairlist config
PAIRS=$(python3 -c "
import json
with open('$PAIRLIST_CFG') as f:
    cfg = json.load(f)
for p in cfg['exchange']['pair_whitelist']:
    print(p)
")

echo "==> Per-pair backtest: $STRATEGY on $EXCHANGE"
echo "    Timerange: ${START_DATE}-${END_DATE}"
echo ""
printf "%-16s %6s %10s %8s\n" "PAIR" "TRADES" "PROFIT%" "WIN%"
printf "%-16s %6s %10s %8s\n" "----" "------" "-------" "----"

for PAIR in $PAIRS; do
    # Create temp pairlist config for single pair
    TEMP_CFG=$(mktemp)
    cat > "$TEMP_CFG" << EOJSON
{
    "stake_currency": "USDT",
    "exchange": {"pair_whitelist": ["$PAIR"], "pair_blacklist": []},
    "pairlists": [{"method": "StaticPairList"}]
}
EOJSON

    OUTPUT=$(freqtrade backtesting \
        --config "$EXCHANGE_CFG" \
        --config "$TIER_CFG" \
        --config "$TEMP_CFG" \
        --config "$BACKTEST_CFG" \
        --strategy "$STRATEGY" \
        --strategy-path "$STRATEGY_PATH" \
        --timerange "${START_DATE}-${END_DATE}" \
        --no-color 2>&1) || true

    rm -f "$TEMP_CFG"

    # Parse TOTAL line
    TOTAL_LINE=$(echo "$OUTPUT" | grep -E "^│\s+TOTAL\s+" | head -1 || echo "")
    if [ -n "$TOTAL_LINE" ]; then
        TRADES=$(echo "$TOTAL_LINE" | awk -F'│' '{print $3}' | xargs)
        PROFIT=$(echo "$TOTAL_LINE" | awk -F'│' '{print $4}' | xargs)
        WIN_PCT=$(echo "$TOTAL_LINE" | awk -F'│' '{print $8}' | awk '{print $NF}')
        printf "%-16s %6s %10s %8s\n" "$PAIR" "$TRADES" "$PROFIT" "$WIN_PCT"
    else
        printf "%-16s %6s %10s %8s\n" "$PAIR" "0" "0.00" "N/A"
    fi
done
```

**Step 2: Make executable and run**

```bash
chmod +x scripts/per-pair-backtest.sh
distrobox enter finops-dev -- bash /var/home/yish/money-printer/scripts/per-pair-backtest.sh BollingerBounceStrategy binanceus spot-download-30 6
```

Expected: TSV output showing per-pair results. Look for pairs with positive profit and 10+ trades.

**Step 3: Create curated expanded pairlist from results**

Based on backtest output, create `config/pairlist/spot-expanded-static.json` with only the winning pairs (positive profit, 10+ trades).

**Step 4: Commit**

```bash
git add scripts/per-pair-backtest.sh config/pairlist/spot-expanded-static.json
git commit -m "feat(pairlist): per-pair backtest script and expanded winner list"
```

---

### Task 4: Update paper trading to expanded pairlist

**Step 1: Stop current BB paper trader**

```bash
distrobox enter finops-dev -- bash /var/home/yish/money-printer/scripts/run-paper.sh stop BollingerBounceStrategy
```

**Step 2: Restart with expanded pairlist**

```bash
distrobox enter finops-dev -- bash /var/home/yish/money-printer/scripts/run-paper.sh start BollingerBounceStrategy binanceus starter spot-expanded-static
```

**Step 3: Verify**

```bash
distrobox enter finops-dev -- bash /var/home/yish/money-printer/scripts/run-paper.sh status BollingerBounceStrategy
```

Expected: RUNNING with new PID.

**Step 4: Commit any config changes**

```bash
git add -A && git commit -m "chore: switch BB paper trading to expanded pairlist"
```

---

### Task 5: Set up Kraken integration

**Prerequisites:** User must generate Kraken API keys and run:
```bash
secrets set KRAKEN_API_KEY <key>
secrets set KRAKEN_SECRET <secret>
secrets inject money-printer
```

**Step 1: Verify Kraken exchange config exists**

```bash
cat /var/home/yish/money-printer/config/exchanges/kraken.json
```

Expected: JSON with `"name": "kraken"`, empty key/secret (injected via env).

**Step 2: Test Kraken connectivity**

```bash
distrobox enter finops-dev -- bash -c 'source /opt/finops/venv/bin/activate && cd /var/home/yish/money-printer && freqtrade test-pairlist --config config/exchanges/kraken.json --config config/tiers/starter.json --config config/pairlist/spot-top10.json 2>&1 | tail -10'
```

Expected: Pair resolution from Kraken. Some pairs may not exist on Kraken (NEAR, ATOM etc may have different symbols).

**Step 3: Create Kraken-specific pairlist**

```bash
distrobox enter finops-dev -- bash -c 'source /opt/finops/venv/bin/activate && cd /var/home/yish/money-printer && python3 -c "
import ccxt, json
exchange = ccxt.kraken()
exchange.load_markets()
tickers = exchange.fetch_tickers()
exclude = {\"USDC/USDT\", \"DAI/USDT\", \"USD1/USDT\", \"PAXG/USDT\"}
pairs = []
for sym, t in sorted(tickers.items(), key=lambda x: x[1].get(\"quoteVolume\", 0) or 0, reverse=True):
    if sym.endswith(\"/USDT\") and sym not in exclude and exchange.markets.get(sym, {}).get(\"active\") and exchange.markets.get(sym, {}).get(\"spot\"):
        pairs.append(sym)
    if len(pairs) >= 20:
        break
config = {
    \"stake_currency\": \"USDT\",
    \"exchange\": {\"pair_whitelist\": pairs, \"pair_blacklist\": []},
    \"pairlists\": [{\"method\": \"StaticPairList\"}]
}
with open(\"config/pairlist/kraken-top20.json\", \"w\") as f:
    json.dump(config, f, indent=4)
print(f\"Created kraken-top20.json with {len(pairs)} pairs\")
for p in pairs: print(f\"  {p}\")
"'
```

**Step 4: Download Kraken data**

```bash
distrobox enter finops-dev -- bash /var/home/yish/money-printer/scripts/download-data.sh kraken kraken-top20 180
```

**Step 5: Per-pair backtest on Kraken**

```bash
distrobox enter finops-dev -- bash /var/home/yish/money-printer/scripts/per-pair-backtest.sh BollingerBounceStrategy kraken kraken-top20 6
```

**Step 6: Create Kraken winner pairlist and start paper trading**

Based on results, create `config/pairlist/kraken-expanded-static.json` with winning pairs.

```bash
distrobox enter finops-dev -- bash /var/home/yish/money-printer/scripts/run-paper.sh start BollingerBounceStrategy kraken starter kraken-expanded-static
```

**Step 7: Commit**

```bash
git add config/pairlist/kraken-top20.json config/pairlist/kraken-expanded-static.json
git commit -m "feat(kraken): add Kraken pairlists and start paper trading"
```
