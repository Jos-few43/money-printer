#!/usr/bin/env bash
# analyze-fees.sh — Fee impact analysis across exchanges and strategies
# Runs backtests at multiple fee levels to find profitability thresholds.
#
# Usage:
#   analyze-fees.sh [strategy] [exchange] [months]
#   analyze-fees.sh --all                  # Run for all active strategies
#
# Output: fee sensitivity table + CSV at user_data/fee-analysis/

set -euo pipefail

STRATEGY="${1:-BollingerBounceStrategy}"
EXCHANGE="${2:-binanceus}"
MONTHS="${3:-6}"

BASE_DIR="$(cd "$(dirname "$0")/.." && pwd)"
OUTPUT_DIR="$BASE_DIR/user_data/fee-analysis"
TIMESTAMP=$(date +%Y%m%d-%H%M%S)

# Fee levels to test (percentage, applied per side)
FEE_LEVELS=(0.0005 0.001 0.0015 0.002 0.0025 0.003)
# Labels for display
FEE_LABELS=("0.05%" "0.10%" "0.15%" "0.20%" "0.25%" "0.30%")

# Known exchange fee tiers
declare -A EXCHANGE_FEES=(
    [binanceus]="0.001"     # 0.10% maker/taker
    [kraken]="0.0016"       # 0.16% maker / 0.26% taker
    [bitget]="0.001"        # 0.10% maker / 0.10% taker
    [exmo]="0.002"          # 0.20% maker / 0.20% taker
)

# Activate venv
if [[ -f /opt/finops/venv/bin/activate ]]; then
    source /opt/finops/venv/bin/activate
elif [[ -f "$BASE_DIR/.venv/bin/activate" ]]; then
    source "$BASE_DIR/.venv/bin/activate"
fi

if ! command -v freqtrade &>/dev/null; then
    echo "ERROR: freqtrade not found" >&2
    exit 1
fi

export PYTHONPATH="$BASE_DIR:${PYTHONPATH:-}"

STRATEGY_PATH="$BASE_DIR/strategies/crypto"
EXCHANGE_CFG="$BASE_DIR/config/exchange/${EXCHANGE}.json"
BACKTEST_CFG="$BASE_DIR/config/backtest/full-6mo.json"

# Use USDT pairlist for backtesting (data is always in USDT pairs)
PAIRLIST_CFG="$BASE_DIR/config/pairlist/spot-top10.json"

# Validate
for cfg in "$EXCHANGE_CFG" "$BACKTEST_CFG" "$PAIRLIST_CFG"; do
    [[ -f "$cfg" ]] || { echo "ERROR: Config not found: $cfg" >&2; exit 1; }
done
[[ -f "$STRATEGY_PATH/${STRATEGY}.py" ]] || { echo "ERROR: Strategy not found: ${STRATEGY}" >&2; exit 1; }

# Calculate timerange
START_DATE=$(date -d "${MONTHS} months ago" +%Y%m%d)
END_DATE=$(date +%Y%m%d)

mkdir -p "$OUTPUT_DIR"

CSV_FILE="$OUTPUT_DIR/fee-sensitivity-${STRATEGY}-${EXCHANGE}-${TIMESTAMP}.csv"
REPORT_FILE="$OUTPUT_DIR/fee-report-${STRATEGY}-${EXCHANGE}-${TIMESTAMP}.txt"

echo "fee_pct,total_profit_pct,total_profit_abs,trade_count,win_rate,sharpe,max_drawdown,profit_factor" > "$CSV_FILE"

echo "═══════════════════════════════════════════════════════════════"
echo "  Fee Impact Analysis: $STRATEGY on $EXCHANGE"
echo "  Timerange: ${START_DATE}-${END_DATE} (${MONTHS} months)"
echo "  Exchange base fee: ${EXCHANGE_FEES[$EXCHANGE]:-unknown}"
echo "═══════════════════════════════════════════════════════════════"
echo ""

# Run backtest at each fee level
for i in "${!FEE_LEVELS[@]}"; do
    fee="${FEE_LEVELS[$i]}"
    label="${FEE_LABELS[$i]}"

    echo -n "  Testing fee=$label ... "

    # Run backtest and capture output
    result=$(freqtrade backtesting \
        --config "$EXCHANGE_CFG" \
        --config "$PAIRLIST_CFG" \
        --config "$BACKTEST_CFG" \
        --strategy "$STRATEGY" \
        --strategy-path "$STRATEGY_PATH" \
        --timerange "${START_DATE}-${END_DATE}" \
        --fee "$fee" \
        --export none \
        2>/dev/null) || true

    # Extract metrics from the STRATEGY SUMMARY table and detail box
    metrics=$(echo "$result" | python3 -c "
import sys, re

text = sys.stdin.read()

def extract_field(pattern, text, group=1, default='0'):
    m = re.search(pattern, text)
    return m.group(group) if m else default

# Parse STRATEGY SUMMARY table (last table with strategy name)
# Format: Strategy | Trades | Avg Profit % | Tot Profit USDT | Tot Profit % | ... | Win Draw Loss Win% | Drawdown
strategy_line = ''
for line in text.split('\n'):
    if '${STRATEGY}' in line and '│' in line:
        strategy_line = line
        break

if not strategy_line:
    print('ERROR')
    sys.exit(0)

try:
    parts = [p.strip() for p in strategy_line.split('│') if p.strip()]
    trades = parts[1].strip()
    tot_profit_abs = parts[3].strip()
    tot_profit_pct = parts[4].strip()
    # Win Draw Loss Win% field
    wdl = parts[6].strip()
    wdl_match = re.search(r'([\d.]+)\s*$', wdl)
    win_rate = wdl_match.group(1) if wdl_match else '0'
    # Drawdown field
    dd_field = parts[7].strip() if len(parts) > 7 else '0'
    dd_match = re.search(r'([\d.]+)%', dd_field)
    max_dd = dd_match.group(1) if dd_match else '0'

    # Extract from detail box
    sharpe = extract_field(r'Sharpe\s*│\s*([-+]?\d+\.?\d*)', text)
    profit_factor = extract_field(r'Profit factor\s*│\s*([-+]?\d+\.?\d*)', text)

    print(f'{tot_profit_pct},{tot_profit_abs},{trades},{win_rate},{sharpe},{max_dd},{profit_factor}')
except (IndexError, ValueError):
    print('ERROR')
" 2>/dev/null) || metrics="ERROR"

    if [[ "$metrics" == "ERROR" || -z "$metrics" ]]; then
        echo "FAILED (check data availability)"
        echo "$label,ERROR,ERROR,0,0,0,0,0" >> "$CSV_FILE"
    else
        IFS=',' read -r tot_pct tot_abs trades win_rate sharpe max_dd pf <<< "$metrics"
        echo "${trades} trades | profit: ${tot_pct}% (${tot_abs}) | win: ${win_rate}% | sharpe: ${sharpe}"
        echo "$label,$tot_pct,$tot_abs,$trades,$win_rate,$sharpe,$max_dd,$pf" >> "$CSV_FILE"
    fi
done

echo ""
echo "───────────────────────────────────────────────────────────────"

# Generate summary report
python3 -c "
import csv, sys

csv_file = '$CSV_FILE'
strategy = '$STRATEGY'
exchange = '$EXCHANGE'
exchange_fee = '${EXCHANGE_FEES[$EXCHANGE]:-unknown}'

rows = []
with open(csv_file) as f:
    reader = csv.DictReader(f)
    for row in reader:
        if row['total_profit_pct'] != 'ERROR':
            rows.append(row)

if not rows:
    print('  No valid results. Check data availability.')
    sys.exit(0)

print(f'  Fee Sensitivity Table: {strategy} on {exchange}')
print(f'  Exchange base fee: {exchange_fee}')
print()
print(f'  {\"Fee\":>6s}  {\"Profit%\":>8s}  {\"Profit\":>10s}  {\"Trades\":>6s}  {\"Win%\":>5s}  {\"Sharpe\":>7s}  {\"MaxDD%\":>7s}')
print(f'  {\"─\"*6}  {\"─\"*8}  {\"─\"*10}  {\"─\"*6}  {\"─\"*5}  {\"─\"*7}  {\"─\"*7}')

breakeven_fee = None
prev_profit = None

for row in rows:
    fee = row['fee_pct']
    profit = float(row['total_profit_pct']) if row['total_profit_pct'] else 0
    marker = ''

    if prev_profit is not None and prev_profit > 0 and profit <= 0 and breakeven_fee is None:
        breakeven_fee = fee
        marker = ' ← BREAKEVEN'
    elif profit <= 0 and breakeven_fee is None and prev_profit is None:
        breakeven_fee = '< ' + fee

    prev_profit = profit

    print(f'  {fee:>6s}  {row[\"total_profit_pct\"]:>8s}  {row[\"total_profit_abs\"]:>10s}  {row[\"trade_count\"]:>6s}  {row[\"win_rate\"]:>5s}  {row[\"sharpe\"]:>7s}  {row[\"max_drawdown\"]:>7s}{marker}')

print()
if breakeven_fee:
    print(f'  ⚠ Breakeven fee threshold: ~{breakeven_fee}')
else:
    print(f'  ✓ Strategy remains profitable at all tested fee levels')

# Kraken fee tier info
if exchange == 'kraken' or True:
    print()
    print('  Kraken Fee Tiers (30-day volume):')
    print('    \$0-50K:      0.25% maker / 0.40% taker')
    print('    \$50K-100K:   0.20% maker / 0.35% taker')
    print('    \$100K-250K:  0.14% maker / 0.24% taker')
    print('    \$250K-500K:  0.12% maker / 0.22% taker')
    print('    \$500K-1M:    0.10% maker / 0.18% taker')
    print('    \$1M-2.5M:    0.08% maker / 0.16% taker')
    print()
    print('  Binance.US Fee Tiers:')
    print('    Default:      0.10% maker / 0.10% taker')
    print('    VIP1 (\$10K):  0.08% maker / 0.10% taker')
    print('    VIP2 (\$50K):  0.06% maker / 0.08% taker')
print()
" | tee "$REPORT_FILE"

echo "  Results: $CSV_FILE"
echo "  Report:  $REPORT_FILE"
echo ""
