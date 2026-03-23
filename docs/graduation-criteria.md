# Graduation Criteria

Paper trading validates strategy behavior in real market conditions without financial risk. Before graduating to live trading, the bot must demonstrate statistical edge and operational discipline.

## Criteria Summary

| # | Criterion | Threshold | Metric |
|---|-----------|-----------|--------|
| 1 | Minimum trades | ≥ 50 closed | Count of closed trades in DB |
| 2 | Win rate | ≥ 55% | winning trades / total closed |
| 3 | Profitability | > $0 | SUM(close_profit_abs) across closed trades |
| 4 | Sharpe-like | ≥ 1.5 | max(daily_return) / std_dev(daily_return) |
| 5 | Max drawdown | ≤ 20% | Worst peak-to-trough equity drawdown |
| 6 | Consistency | ≥ 50% | profitable weeks / total weeks |
| 7 | No catastrophic losses | ≥ -10% worst day | Minimum daily return |

## Criterion Details

### 1. Minimum Trades (≥ 50 closed trades)

**Why:** A strategy needs sufficient samples to distinguish skill from luck. 50 trades is the statistical floor for estimating win rate with ±10% confidence at 95% significance.

**How to pass:** Run paper bot until 50 trades close. Track progress with:

```bash
./scripts/evaluate-graduation.sh
```

### 2. Win Rate (≥ 55%)

**Why:** Win rate × average win / average loss must be > 1 for positive expectancy. Higher win rate reduces variance and improves psychological resilience.

**How to pass:** Fine-tune entry conditions, add confirmation filters, or adjust position sizing. A 55% win rate with 1:1 R:R is profitable; a 60%+ win rate is exceptional for trend-following.

### 3. Profitability (SUM(close_profit_abs) > 0)

**Why:** Win rate alone is insufficient — a strategy can have 60% win rate but still lose money if wins are small and losses are large. Absolute profit confirms real edge after fees.

**How to pass:** Review fee impact (reduce trade frequency if fees > edge), tighten stoploss, or increase position size on high-conviction signals.

### 4. Sharpe-Like Metric (≥ 1.5)

**Why:** Measures risk-adjusted returns. A Sharpe of 1.5 means returns are 1.5× the volatility — indicating consistent, controlled gains rather than occasional windfalls followed by drawdowns.

**Metric:** `max(daily_return) / std_dev(daily_returns)` where daily_return = SUM(close_profit) for all trades opened on that day.

**Note:** Requires ≥ 5 trading days of data. Skipped if insufficient data.

**How to pass:** Reduce return variance by diversifying across pairs/timeframes, tightening entry filters, and avoiding trades in sideways markets.

### 5. Max Drawdown (≤ 20%)

**Why:** Drawdown measures the worst peak-to-trough loss. A 20% drawdown in paper trading could be 20%+ in live trading due to slippage, partial fills, and network latency.

**How to pass:** Add or tighten protections (max_drawdown, cooldown), reduce position size, and increase stoploss precision.

### 6. Consistency (≥ 50% profitable weeks)

**Why:** A strategy that makes money in bursts followed by losing streaks is difficult to trade psychologically and may indicate overfitting to market regimes.

**How to pass:** Spread trades across different market conditions. If strategy only works in strong trends, add regime filters.

### 7. No Catastrophic Losses (worst daily return ≥ -10%)

**Why:** A single day losing > 10% of equity signals either runaway losses, flash crashes, or insufficient risk controls. Live trading amplifies these events.

**How to pass:** Ensure stoploss is tighter than -10%, add max daily loss protection, and avoid trading during extreme volatility.

## Verdict Logic

| Pass Count | Verdict |
|------------|---------|
| All 7 (or 6 + 1 skipped) | **READY TO GRADUATE** |
| 4–6 | **BORDERLINE** |
| < 4 | **NOT READY** |

## How to Run

```bash
# Human-readable output
./scripts/evaluate-graduation.sh

# Machine-readable JSON
./scripts/evaluate-graduation.sh --json
```

## Current Status

> Last updated: 2026-03-21
>
> Paper bot status: **STOPPED** — all paper bots terminated
> 
> Strategy: EMATrendStrategy (best backtest performer: -7.05% vs -43% market)
> 
> Graduation status: **NOT READY** — no closed trades in DB (paper bot was stopped before generating significant history)
> 
> Next steps:
> 1. Decide on strategy: EMATrendStrategy or NFI X7
> 2. Start paper bot and collect ≥ 50 closed trades
> 3. Re-run graduation evaluator
> 4. Graduate to live if verdict is READY or BORDERLINE

## Automated Checks

The evaluator script also provides:
- Exit reason breakdown (strategy sell, stop loss, trailing stop, ROI, etc.)
- Per-criterion recommendations for failed criteria
- JSON output for CI/CD integration
