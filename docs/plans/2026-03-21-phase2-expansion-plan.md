# Money-Printer: Phase 2 Feature Expansion Plan

> **Created:** 2026-03-21  
> **Status:** Draft — for review before implementation  
> **Parent:** `docs/plans/2026-03-18-roadmap-to-profit.md`

## Executive Summary

Phase 1 (infrastructure) is complete. Both paper bots are running but on a **structurally unprofitable strategy**. Before expanding further, the project needs:

1. **Stop the bleeding** — switch to a strategy with positive backtest evidence
2. **Risk guardrails** — protection mechanisms, real-time alerting
3. **Operational quality** — hardened automation, bug fixes, graduation automation
4. **Strategy pipeline** — systematic strategy development to find a profitable candidate

## Immediate Actions (This Week)

### STOP: Switch off BollingerBounceStrategy

Both paper bots are running `BollingerBounceStrategy` which loses money in both IS and OOS backtest periods. Per roadmap: *"Do not run BollingerBounce live on spot."*

**Steps:**
1. Stop both bots: `bash scripts/emergency-stop.sh`
2. Run 6-month backtest on `MACDCrossStrategy` (BTC/USDT, ETH/USDT on Binance.US)
3. Run 6-month backtest on `BrrStrategy` (BTC/USDT only — 5m is too noisy for 10-pair)
4. Pick the best performer, restart paper trading
5. Keep BollingerBounce for backtesting only (never in live/paper mode)

---

## Issue Tracker

| # | Issue | Priority | Labels |
|---|-------|----------|--------|
| #3 | **[CRITICAL] BollingerBounceStrategy is unprofitable — being paper traded anyway** | Critical | `strategy`, `paper-trading` |
| #4 | Add protection mechanisms (drawdown, max daily loss, cooldown) | High | `risk-management`, `protection` |
| #5 | Wire Freqtrade Telegram alerts via webhook hooks | High | `monitoring`, `telegram` |
| #6 | Harden venue_optimizer.py (retry, circuit breaker, timeouts) | High | `automation`, `reliability` |
| #7 | Fix staking_manager.py hardcoded prices | Medium | `staking`, `bug` |
| #8 | Fix reserve_rebalance.sh date bug | Medium | `reserve-rebalance`, `bug` |
| #9 | Stale config + dead code cleanup | Low | `cleanup` |
| #10 | Add strategy graduation criteria automation | Medium | `automation`, `graduation` |

Full issue text: `docs/issues/phase2-issues.md`

---

## Phase 2A: Hardening & Bug Fixes (1-2 weeks)

### Issue #4: Protection Mechanisms

**Effort:** 1-2 days  
**Owner:** anyone

Freqtrade has built-in protection support. Add to tier configs:

```json
// config/tiers/starter.json — add to existing config
{
    "protections": {
        "_strategy_stoploss": {
            "method": "StoplossGuard",
            "enabled": true,
            "lookback_period": 60,
            "trade_limit": 3,
            "stop_duration": 60,
            "lock_timeframe": "minute"
        },
        "_max_drawdown": {
            "method": "MaxDrawdownProtector",
            "enabled": true,
            "lookback_period": 1440,
            "trade_limit": 10,
            "stop_duration": 60,
            "lock_timeframe": "minute"
        },
        "_cooldown": {
            "method": "CooldownPeriodProtector",
            "enabled": true,
            "cooldown_timeframe": 30,
            "cooldown_timeframe_unit": "minute"
        }
    }
}
```

Tier-specific thresholds:
| Tier | Max Daily Loss | Cooldown | Stoploss Limit |
|------|---------------|----------|----------------|
| Starter | -5% | 30min | 3 trades |
| Growth | -7% | 20min | 4 trades |
| Scale | -10% | 15min | 5 trades |
| Full | -10% | 10min | 6 trades |

**Deliverable:** `config/tiers/{starter,growth,scale,full}.json` with protections block

---

### Issue #5: Telegram Webhook Integration

**Effort:** 2-3 days  
**Owner:** anyone

Freqtrade supports native Telegram via `botapi_status_notification`:

```json
{
    "botapi_status_notification": {
        "enabled": true,
        "token": "${TELEGRAM_BOT_TOKEN}",
        "chat_id": "${TELEGRAM_CHAT_ID}",
        "status_notifications": {
            "bot_started": true,
            "bot_stopped": true,
            "trade_notify": true,
            "protection_triggered": true,
            "digest": true
        }
    }
}
```

For custom alerts (weekly P&L, graduation status), extend `monitoring/telegram-alerts.py` to expose a `send_trade_alert()` function callable from Freqtrade hooks.

**Deliverable:** Integrated Telegram alerts on paper trading bot

---

### Issue #6: Venue Routing Hardening

**Effort:** 2-3 days  
**Owner:** anyone

Current `venue_optimizer.py` has no failure handling. Rewrite with:

1. **Retry with exponential backoff** — 3 retries, 1s→2s→4s delay
2. **Per-venue circuit breaker** — mark venue unhealthy after 5 consecutive failures, skip for 10min
3. **Timeout enforcement** — `asyncio.wait_for()` with 5s default timeout
4. **Health metrics** — success rate, avg latency, last failure per venue
5. **Graceful degradation** — if all venues fail, allow trade with warning (never block valid trades)

```python
from collections import defaultdict

VENUE_CIRCUIT_BREAKER_THRESHOLD = 5
VENUE_CIRCUIT_BREAKER_COOLDOWN = 600  # 10 minutes

class VenueHealth:
    def __init__(self):
        self.failures: dict[str, int] = defaultdict(int)
        self.unhealthy_until: dict[str, float] = {}
    
    def mark_failure(self, venue: str):
        self.failures[venue] += 1
        if self.failures[venue] >= VENUE_CIRCUIT_BREAKER_THRESHOLD:
            self.unhealthy_until[venue] = asyncio.get_event_loop().time() + VENUE_CIRCUIT_BREAKER_COOLDOWN
    
    def is_healthy(self, venue: str) -> bool:
        if venue in self.unhealthy_until:
            if asyncio.get_event_loop().time() < self.unhealthy_until[venue]:
                return False
            self.failures[venue] = 0
            del self.unhealthy_until[venue]
        return True
```

**Deliverable:** `automation/venue_optimizer.py` with full hardening + unit tests

---

### Issue #7: Staking Manager Live Prices

**Effort:** 1 day  
**Owner:** anyone

Replace hardcoded `_approx_price` with Kraken public API:

```python
import aiohttp

async def get_kraken_public_price(symbol: str) -> float:
    async with aiohttp.ClientSession() as session:
        url = f"https://api.kraken.com/0/public/Ticker?pair={symbol}USD"
        async with session.get(url, timeout=aiohttp.ClientTimeout(total=10)) as resp:
            data = await resp.json()
            if data['error']:
                raise ValueError(f"Kraken API error: {data['error']}")
            result = list(data['result'].values())[0]
            return float(result['c'][0])
```

Add 5-minute TTL cache. Graceful fallback to last-known price on failure.

**Deliverable:** `automation/staking_manager.py` with live prices

---

### Issue #8: Reserve Rebalance Date Bug

**Effort:** 1 day  
**Owner:** anyone

Fix date calculation:

```bash
week_start=$(date -d 'this week monday 00:00:00' +%Y-%m-%d)
week_end=$(date -d 'this week sunday 23:59:59' +%Y-%m-%d)
```

Add `--dry-run` SQL preview showing the date range and query.

**Deliverable:** `scripts/reserve-rebalance.sh` with fixed date logic

---

### Issue #9: Stale Config + Dead Code Cleanup

**Effort:** 1 hour  
**Owner:** anyone (good first issue)

1. Remove `configs/` directory (or mark as deprecated)
2. Remove dead commented code from all 3 strategies
3. Fix `run-backtest.sh` pairlist argument
4. Create `.env.example`

**Deliverable:** Clean codebase, no confusing stale files

---

## Phase 2B: Strategy Pipeline (2-4 weeks)

### Issue #10: Graduation Criteria Automation

**Effort:** 2-3 days  
**Owner:** anyone

Query Freqtrade SQLite DB for graduation metrics:

```python
def evaluate_graduation(db_path: str, weeks: int = 2) -> dict:
    cutoff = datetime.utcnow() - timedelta(weeks=weeks)
    trades = get_trades_since(db_path, cutoff)
    
    if len(trades) < 20:
        return {"ready": False, "reason": f"Only {len(trades)} trades (need ≥20)"}
    
    returns = [t['profit_pct'] for t in trades]
    sharpe = (np.mean(returns) / np.std(returns)) * np.sqrt(252) if np.std(returns) > 0 else 0
    cumulative = np.cumsum(returns)
    peak = np.maximum.accumulate(cumulative)
    mdd = np.min((cumulative - peak) / (np.abs(peak) + 1e-9)).min()
    win_rate = sum(1 for r in returns if r > 0) / len(returns)
    total_return = sum(returns)
    
    checks = {
        "cumulative_return": (total_return > 0, f"{total_return:+.2f}%"),
        "sharpe_ratio": (sharpe > 1.0, f"{sharpe:.2f}"),
        "max_drawdown": (mdd > -0.15, f"{mdd:.2%}"),
        "win_rate": (win_rate > 0.45, f"{win_rate:.1%}"),
        "trade_count": (len(trades) >= 20, f"{len(trades)}"),
    }
    
    passed = sum(1 for ok, _ in checks.values() if ok)
    ready = passed == len(checks)
    
    return {
        "ready": ready,
        "checks": checks,
        "passed": passed,
        "total": len(checks),
        "reason": None if ready else f"Failed: {[k for k,(ok,_) in checks.items() if not ok]}",
    }
```

**Deliverable:** `scripts/evaluate-graduation.sh` — run weekly via cron

---

### Strategy Development: Find a Profitable Candidate

The core problem: neither BollingerBounceStrategy (proven unprofitable) nor MACDCrossStrategy/BrrStrategy (unverified) has positive OOS backtest evidence.

#### Task A: Backtest BrrStrategy (6-month, BTC/ETH only)

```bash
cd ~/money-printer
bash scripts/run-backtest.sh BrrStrategy binanceus starter 6
```

Key hypothesis: 5m RSI scalping may work on BTC/ETH high-liquidity pairs if:
- Win rate compensates for small gains
- Stoploss (-10%) is wide enough to avoid whipsaws
- Trailing stop locks in profits on extended moves

#### Task B: Backtest MACDCrossStrategy (6-month, BTC/ETH)

```bash
bash scripts/run-backtest.sh MACDCrossStrategy binanceus starter 6
```

Key hypothesis: 1h MACD crossover captures BTC's trend structure with:
- Fewer trades = lower fee drag
- EMA200 filter avoids choppy markets
- Trailing stop already enabled

#### Task C: Hyperopt top performer

```bash
# If BrrStrategy or MACDCrossStrategy shows positive OOS P&L:
bash scripts/run-hyperopt.sh <winning-strategy> binanceus starter 500
```

#### Task D: Walk-forward validation

Validate hyperopted params on a fresh time period before paper trading.

---

### Risk: No Profitable Strategy Exists

If both BrrStrategy and MACDCrossStrategy fail backtest validation, pivot to:

| Scenario | Response |
|----------|----------|
| Both unprofitable on spot | Switch to DCA/accumulation mode — buy the dip, hold XMR/BTC |
| One profitable | Paper trade it for 2+ weeks, evaluate graduation |
| Both profitable | Run both in paper with separate DBs, compare graduation |

Per the roadmap: *"DCA/accumulation without active trading (XMR reserve approach)"* is a valid alternative if no strategy proves profitable.

---

## Phase 3: Operational Excellence (Ongoing)

### Automated Weekly Report

Combine Telegram alerts + graduation evaluation into a single weekly cron:

```bash
# /etc/cron.d/money-printer-weekly
0 9 * * 1 yish cd /var/home/yish/money-printer && \
  bash scripts/evaluate-graduation.sh MACDCrossStrategy binanceus 2 && \
  python monitoring/telegram-alerts.py summary user_data/paper-MACDCrossStrategy-binanceus.sqlite
```

Sends: every Monday 9am Pacific

---

## Implementation Order

```
Week 1: IMMEDIATE
├── Stop BollingerBounce paper bots
├── Backtest MACDCrossStrategy (6mo, BTC/ETH)
├── Backtest BrrStrategy (6mo, BTC/ETH)
└── Restart paper on winning strategy

Week 1-2: Protection + Telegram
├── Issue #4: Add protection mechanisms to tier configs
├── Issue #5: Wire Telegram alerts via Freqtrade hooks
└── Issue #9: Cleanup (stale config, dead code)

Week 2-3: Automation Hardening
├── Issue #6: Harden venue_optimizer.py
├── Issue #7: Staking manager live prices
├── Issue #8: Reserve rebalance date fix
└── Issue #10: Graduation criteria automation

Week 3+: Strategy Pipeline
├── Run winning strategy in paper (2+ weeks)
├── Evaluate graduation criteria weekly
└── If profitable → plan live trading graduation
```

---

## What NOT to Build in Phase 2

Per YAGNI and current project state, defer:

- **FreqAI/ML** (Phase 5 in roadmap) — requires 3+ months of live/paper data first
- **Futures trading** — spot only per current scope; futures add leverage risk
- **Bybit exchange integration** — Binance.US and Kraken cover current needs
- **Correlation checks** — add when 3+ strategies are running simultaneously
- **Portfolio-level rebalancing** — add when 2+ strategies are profitable

---

## Resources

- Issues: `docs/issues/phase2-issues.md` (all 8 issues with full text)
- Repo: `github.com/Jos-few43/money-printer`
- Secrets: `~/secrets/` (SOPS-encrypted manifests per exchange)
- Container: `finops-dev` distrobox on Bazzite
