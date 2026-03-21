# GitHub Issues — money-printer Phase 2

> These issues were identified during the 2026-03-21 analysis session.
> Due to private repo permissions, issues could not be created via `gh` CLI.
> Copy/paste into GitHub Issues UI manually.

---

## Issue #3 (CRITICAL)

**Title:** `[CRITICAL] BollingerBounceStrategy is unprofitable — being paper traded anyway`

**Labels:** `priority:critical`, `strategy`, `paper-trading`

**Body:**

## Severity: Critical

**What's happening:** Both paper trading bots (Binance.US and Kraken) are running `BollingerBounceStrategy` with hyperopted params, despite backtest results proving the strategy is structurally unprofitable.

## Evidence

From `docs/plans/2026-03-18-roadmap-to-profit.md` (Backtest Findings section):

| Metric | In-Sample (5mo) | Out-of-Sample (28d) |
|--------|-----------------|---------------------|
| Trades | 407 | 87 |
| Win Rate | 52.1% | 55.2% |
| Gross P&L | -$348 | -$13.40 |
| Fees Paid | $203 | $43.50 |
| **Net P&L** | **-$552** | **-$56.90** |
| Profit Factor | 0.62 | 0.88 |
| Max Drawdown | -36.6% | -4.7% |

**The strategy loses money in BOTH in-sample and out-of-sample periods.** The roadmap explicitly states: *"Do not run BollingerBounce live on spot. Losses are guaranteed."* Yet it's what's running in paper trading right now.

## Root Cause

Mean-reversion edge on 15m crypto spot is smaller than transaction costs. Expected gross per trade (0.3-0.8%) doesn't cover round-trip fees (0.15% Binance.US + slippage). The RSI signal bug (fixed in previous session) was a contributing factor but not the root cause — even with correct signals, fees exceed edge.

## Required Action

1. **Stop both paper bots immediately** and switch to a strategy with positive backtest evidence
2. **Backtest BrrStrategy and MACDCrossStrategy** to find at least one profitable candidate
3. **Only run BollingerBounce in dry-mode analysis** (backtest/hyperopt), never in live/paper trading until structural changes are made (e.g., longer timeframe, lower-fee exchange, or futures)
4. **Update roadmap success criteria** to explicitly state paper trading graduation requires a strategy that shows net positive P&L in OOS backtest

## Suggested Next Strategy

BTC/USDT-only on MACDCrossStrategy (1h) has the best theoretical profile:
- Trend-following captures BTC's long-term upside
- 1h timeframe = fewer trades = lower fee drag
- Trailing stop already enabled
- EMA200 filter reduces false signals

---

## Issue #4

**Title:** `feat: add protection mechanisms (drawdown breakers, max daily loss, cooldown)`

**Labels:** `priority:high`, `risk-management`, `protection`, `good-first-issue`

**Body:**

## Overview

Add Freqtrade protection mechanisms to prevent catastrophic losses. Currently **none exist** — the roadmap specifies them but they're not implemented.

## Required Protections

### 1. Max Daily Loss (Circuit Breaker)
- Halt all trading if daily loss exceeds threshold (e.g., -5% for starter tier)
- Without this, a bad trading day can wipe out weeks of gains

### 2. Drawdown Protection
- Pause trading after X consecutive trades with losses
- Prevents revenge trading and compounding losses
- Freqtrade built-in: `MaxDrawdownProtector`

### 3. Cooldown Period
- Minimum time between trade entries (prevents overtrading)
- Both paper bots have been executing frequent trades on an unprofitable strategy
- Freqtrade built-in: `CooldownPeriodProtector`

### 4. Stoploss Guard
- Max number of stops hit per timeframe before pause
- Excessive stops indicate bad market conditions or broken strategy

## Implementation

Freqtrade supports protections natively via `protections` config:

```json
{
    "protections": {
        "stop_loss": {
            "enabled": true,
            "max_loss": 0.15,
            "lookback_period": 60,
            "trade_allowed_timeframe_seconds": 3600
        },
        "cooldown": {
            "enabled": true,
            "cooldown_timeframe_seconds": 1800
        }
    }
}
```

## Tasks
- [ ] Add `protections` block to `config/tiers/starter.json` and propagate to all tiers
- [ ] Add `MaxDrawdownProtector` with tier-appropriate thresholds
- [ ] Add `CooldownPeriodProtector` with 15-30min cooldown
- [ ] Test each protector independently with mock trade sequences
- [ ] Document protection thresholds in roadmap
- [ ] Verify Telegram alert fires when protection triggers (`protection_triggered` hook)

---

## Issue #5

**Title:** `feat: wire Freqtrade Telegram alerts via webhook hooks`

**Labels:** `priority:high`, `monitoring`, `telegram`, `good-first-issue`

**Body:**

## Overview

`monitoring/telegram-alerts.py` exists but is **not integrated** into Freqtrade's event system. It requires manual invocation and can't respond to Freqtrade events in real-time.

## Current State

```bash
# Manual invocation only
python monitoring/telegram-alerts.py summary <db-path>
python monitoring/telegram-alerts.py test
```

There is no way to receive:
- Real-time trade notifications (buy/sell executed)
- Drawdown warnings
- Protection trigger alerts
- Strategy stopped/started events

## Required Integration

Freqtrade supports **custom hooks** that can call external scripts on events. Wire `telegram-alerts.py` via `hooks.py` or Freqtrade's native webhook config.

### Required hooks:

| Hook | Trigger | Alert |
|------|---------|-------|
| `wallet_update` | Balance changes | — |
| `buy_enter` | Entry order filled | Trade alert |
| `sell_exit` | Exit order filled | Trade + P&L alert |
| `protection_triggered` | Protection activates | **Urgent alert** |
| `trade_update` | Any trade modification | — |
| `bot_start` | Bot starts | Status alert |
| `bot_stop` | Bot stops | Status alert |

### Example hook config:

```json
{
    "botapi_status_notification": {
        "enabled": true,
        "token": "TELEGRAM_BOT_TOKEN",
        "chat_id": "TELEGRAM_CHAT_ID"
    }
}
```

Or via custom hook script in `user_data/hooks/`.

## Tasks
- [ ] Read Freqtrade hook documentation for Telegram integration
- [ ] Update `telegram-alerts.py` to expose a `send()` function callable from hooks
- [ ] Create `user_data/hooks/telegram_hook.py` for Freqtrade hooks integration
- [ ] Add `hooks` config to paper/live tier configs
- [ ] Test real-time alerts on paper trading bot (after switching off BollingerBounce)
- [ ] Document alert triggers and escalation in monitoring docs

---

## Issue #6

**Title:** `feat: harden venue_optimizer.py — retry, circuit breaker, timeouts`

**Labels:** `priority:high`, `automation`, `reliability`, `venue-routing`

**Body:**

## Overview

`automation/venue_optimizer.py` is the venue routing engine for `BollingerBounceStrategy`'s `confirm_trade_entry` hook. It has **no failure handling** — any CCXT error or timeout cascades directly into the strategy, potentially blocking valid trades or allowing trades on failed venues.

## Current Problems

1. **No retry logic** — a transient network error fails the entire trade check
2. **No timeout handling** — slow CCXT calls block strategy execution indefinitely  
3. **No circuit breaker** — repeated failures on one venue don't trigger fallback behavior
4. **No logging** — `print()` used instead of proper logger, and no structured error context
5. **No health tracking** — no record of which venues are healthy vs degraded

## Required Hardening

### 1. Retry Logic with Exponential Backoff

```python
async def fetch_ticker_with_retry(venue: str, pair: str, max_retries: int = 3) -> dict:
    for attempt in range(max_retries):
        try:
            return await ccxt_async[venue].fetch_ticker(pair)
        except (RateLimitError, NetworkError) as e:
            if attempt == max_retries - 1:
                raise
            await asyncio.sleep(2 ** attempt)
```

### 2. Per-Venue Circuit Breaker

Track consecutive failures per venue. After N failures (e.g., 5), mark venue as unhealthy and skip it.

### 3. Timeout Enforcement

```python
async def fetch_ticker_timeout(venue: str, pair: str, timeout: float = 5.0) -> dict:
    return await asyncio.wait_for(
        ccxt_async[venue].fetch_ticker(pair),
        timeout=timeout
    )
```

### 4. Health Metrics

Log venues that are consistently failing vs healthy so routing decisions can be informed by historical data.

## Tasks
- [ ] Replace `print()` with proper logging
- [ ] Add retry wrapper with exponential backoff for all CCXT calls
- [ ] Add per-venue circuit breaker with configurable threshold
- [ ] Add timeout to all async CCXT calls (default: 5s)
- [ ] Add venue health tracking (success rate, avg latency, last failure)
- [ ] Add graceful degradation: if all venues fail, allow trade with warning log
- [ ] Add unit tests for retry logic, circuit breaker, and timeout behavior

---

## Issue #7

**Title:** `fix: staking_manager.py uses hardcoded prices — needs live Kraken price fetch`

**Labels:** `priority:medium`, `automation`, `staking`, `bug`

**Body:**

## Overview

`automation/staking_manager.py` uses hardcoded `_approx_price` values to estimate staking rewards. This produces incorrect calculations when market prices diverge significantly from the hardcoded values.

## The Bug

```python
# Hardcoded prices — these drift from reality
_APPROX_PRICE = {
    "BTC": 62_000,   # Was accurate in March 2026
    "ETH": 3_500,    # Will be wrong in a month
    "XMR": 280,      # Volatile
    "USDT": 1.0,
}
```

The script is called monthly via systemd timer. After 2-3 months, these prices will be stale and reward calculations will be meaningless.

## Required Fix

Fetch live prices from Kraken via CCXT before calculating rewards. Use Kraken's public ticker endpoint (no auth required):

```python
async def get_kraken_public_price(symbol: str) -> float:
    """Public Kraken ticker — no API key required."""
    async with aiohttp.ClientSession() as session:
        url = f"https://api.kraken.com/0/public/Ticker?pair={symbol}USD"
        async with session.get(url) as resp:
            data = await resp.json()
            return float(list(data['result'].values())[0]['c'][0])
```

## Tasks
- [ ] Replace `_approx_price` with live Kraken price fetch (use public ticker API)
- [ ] Add price cache with TTL (don't refetch within same run)
- [ ] Add graceful fallback: if price fetch fails, use cached/last-known price + warn
- [ ] Log all price assumptions with timestamps for audit trail
- [ ] Add test with mocked Kraken responses

---

## Issue #8

**Title:** `fix: reserve_rebalance.sh date bug causes incorrect weekly profit calculation`

**Labels:** `priority:medium`, `automation`, `bug`, `reserve-rebalance`

**Body:**

## Overview

`scripts/reserve-rebalance.sh` has a logic bug in its weekly profit calculation that causes the wrong date range to be queried.

## The Bug

```bash
day=$(date +%u)  # day of week (1=Monday, 7=Sunday)
if [ "$day" -gt 7 ]; then  # NEVER TRUE — date +%u is always 1-7
    week_start="-7 days"
else
    week_start="-${day} days"
fi
```

Two problems:
1. `day > 7` is **unreachable** — `date +%u` returns 1-7 only
2. Using naive datetime means it doesn't account for timezone, causing off-by-one errors near midnight
3. The SQL query for weekly P&L likely uses a different date range than what's calculated here

## Expected Behavior

```bash
# Get Monday 00:00:00 of current week
week_start=$(date -d 'this week monday 00:00:00' +%Y-%m-%d)
# Get Sunday 23:59:59 of current week  
week_end=$(date -d 'this week sunday 23:59:59' +%Y-%m-%d)
```

## Tasks
- [ ] Fix date calculation to use reliable Monday-Sunday week boundaries
- [ ] Add `--dry-run` validation: query the DB, print the date range, print the SQL, show the result
- [ ] Add unit test: run with mocked DB and verify correct rows returned
- [ ] Document the date convention in the script header

---

## Issue #9

**Title:** `chore: stale config + dead code cleanup`

**Labels:** `priority:low`, `cleanup`, `good-first-issue`

**Body:**

## Overview

Small cleanup tasks that improve code quality and prevent confusion.

## Issues

### 1. Stale `configs/freqtrade/config.json`
`configs/freqtrade/config.json` contains `"name": "binance"` and hardcoded pairs. Not used by any script but could cause confusion.
- **Fix:** Remove stale `configs/` directory entirely, or clearly mark it as deprecated with a `DEPRECATED.md`.

### 2. Dead Commented Code in Strategies

| File | Dead Code |
|------|-----------|
| `BrrStrategy.py` | Orderbook data loading, shorts code |
| `MACDCrossStrategy.py` | Commented EMA200 |
| `BollingerBounceStrategy.py` | Placeholder comments |

- **Fix:** Remove dead code. If it might be needed later, extract to a `strategy_variants/` directory.

### 3. `run-backtest.sh` Ignores Pairlist Argument
Hardcodes `spot-top10.json` regardless of the pairlist argument passed.
- **Fix:** Make pairlist a parameter: `PAIRLIST="${5:-spot-top10}"`.

### 4. No `.env.example`
- **Fix:** Create `.env.example` with all required env vars documented.

## Tasks
- [ ] Remove or deprecate `configs/freqtrade/`
- [ ] Remove dead commented code from all 3 strategies
- [ ] Fix `run-backtest.sh` pairlist argument handling
- [ ] Create `.env.example`

---

## Issue #10

**Title:** `feat: add strategy graduation criteria automation`

**Labels:** `priority:medium`, `automation`, `graduation`, `paper-trading`

**Body:**

## Overview

The roadmap defines clear graduation criteria for paper → live trading, but there is **no automation** to evaluate whether a strategy has met them.

## Graduation Criteria (from roadmap)

A strategy graduates from paper to live when ALL are met for 2+ consecutive weeks:

| Criterion | Threshold |
|-----------|-----------|
| Cumulative return | > 0 |
| Sharpe ratio | > 1.0 |
| Max drawdown | < 15% |
| Win rate | > 45% |
| Completed trades | ≥ 20 |

## Required Automation

Create `scripts/evaluate-graduation.sh` that queries the Freqtrade SQLite DB and outputs:

```
=== MACDCrossStrategy Graduation Evaluation ===
=== Period: 2 consecutive weeks ===

| Criterion       | Threshold | Actual | Status |
|-----------------|-----------|--------|--------|
| Cumulative ret  | > 0%      | +3.2%  | ✅     |
| Sharpe ratio    | > 1.0     | 0.87   | ❌     |
| Max drawdown    | < 15%     | -8.4%  | ✅     |
| Win rate        | > 45%     | 51%    | ✅     |
| Completed trades| ≥ 20      | 34     | ✅     |

=== RESULT: NOT GRADUATED ===
=== Reason: Sharpe ratio below threshold ===
=== Consecutive passing weeks: 0 ===
```

## Tasks
- [ ] Create `scripts/evaluate-graduation.sh` with Freqtrade DB query logic
- [ ] Implement Sharpe ratio, max drawdown, win rate calculations
- [ ] Check consecutive weeks by evaluating rolling weekly windows
- [ ] Add Telegram notification when graduation criteria are first met
- [ ] Document in roadmap and add to CLAUDE.md commands
