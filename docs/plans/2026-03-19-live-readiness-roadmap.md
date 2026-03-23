# Live Trading Readiness Roadmap

**Goal:** Validate BollingerBounceStrategy through paper trading and build the infrastructure needed to safely go live with real capital.

**Status:** Phase 2 — Paper Trading Validation (started 2026-03-19)

## Backtest Baselines (honest numbers)

These are the benchmarks paper trading must meet. All use fixed $316 stakes, 0.1% fee.

| Test | Period | Profit | Win% | Trades | Sharpe |
|---|---|---|---|---|---|
| Full 4-month | Nov 19 - Mar 19 | +81.67% | 67.0% | 367 | — |
| Pure OOS (2mo) | Jan 19 - Mar 19 | +40.70% | 64.2% | 187 | — |
| Per-month OOS | Jan 19 - Feb 19 | TBD | TBD | TBD | TBD |
| Per-month OOS | Feb 19 - Mar 19 | TBD | TBD | TBD | TBD |

### Walk-Forward Results (fixed $316 stakes, 100 epochs/window)

3-month train / 1-month test / 1-month slide, 3 windows:

| Strategy | Window 1 (Dec-Jan) | Window 2 (Jan-Feb) | Window 3 (Feb-Mar) | Verdict |
|---|---|---|---|---|
| BollingerBounce | 0 trades (data gap) | +26.29%, 69.3% win, 205 trades | +9.55%, 54.8% win, 168 trades | **PASS** — profitable in 2/2 valid windows |
| MACDCross | +13.34%, 56.1% win, 41 trades | -31.05%, 33.3% win, 15 trades | +16.07%, 47.7% win, 44 trades | FAIL — inconsistent, W2 catastrophic |
| BrrStrategy | +3.58%, 61.3% win, 194 trades | -1.49%, 58.1% win, 124 trades | -8.58%, 58.4% win, 113 trades | FAIL — declining returns, net negative |
| TTMSqueeze | -0.95%, 40.0% win, 25 trades | -0.78%, 27.3% win, 11 trades | +0.79%, 39.3% win, 28 trades | FAIL — unprofitable 2/3 windows |
| VATSMStrategy | -2.17%, 36.1% win, 36 trades | -3.68%, 25.0% win, 12 trades | -5.02%, 29.4% win, 17 trades | FAIL — negative all 3 windows |
| CTIScalp | -3.02%, 23.9% win, 67 trades | -5.46%, 28.2% win, 124 trades | -4.43%, 24.2% win, 99 trades | FAIL — negative all 3 windows |

**Round 3 strategies (2026-03-22):**

| Strategy | Window 1 (Dec-Jan) | Window 2 (Jan-Feb) | Window 3 (Feb-Mar) | Verdict |
|---|---|---|---|---|
| RSIBBStrategy | 0 trades (data gap) | +13.73%, 66.9% win, 145 trades | +21.45%, 68.6% win, 137 trades | **PASS** — profitable 2/2 valid windows |
| MTFStrategy | +7.49%, 78.3% win, 23 trades | -0.50%, 50.0% win, 2 trades | +3.76%, 61.7% win, 47 trades | **PASS** — profitable 2/3 windows |
| SqueezeRevStrategy | 0 trades | -3.59%, 11.1% win, 9 trades | -4.56%, 0% win, 10 trades | FAIL — negative all valid windows |

**Conclusion:** 3 strategies pass walk-forward: BollingerBounce, RSIBBStrategy, MTFStrategy. SqueezeRev and all trend/momentum strategies fail.

## Phases

### Phase 1: Validation Infrastructure (COMPLETE 2026-03-19)

Build the tooling needed to run and monitor paper trading.

- [x] Convert `run-paper.sh` to start/stop/status/logs controller (PID file pattern)
- [x] Create `scripts/paper-status.sh` — reads SQLite DB, shows P&L, win rate, comparison to baseline
- [x] Re-run walk-forward with fixed $316 stakes, document results
- [x] Start paper trading BollingerBounceStrategy
- [x] Fix `run-live.sh` API key injection (moved from Phase 3 — done early)
- [x] Fix `reserve_rebalance.py` Kraken secret name mismatch (moved from Phase 3 — done early)

**Gate:** Walk-forward profitable in 2/2 valid windows. Paper trading started (PID 373412).

### Phase 2: Paper Trading Validation (current — started 2026-03-19)

Run paper trading, check weekly. Check with: `bash scripts/run-paper.sh status`

- [ ] Week 1 check (2026-03-26): trades executing? Fills reasonable?
- [ ] Week 2 check: P&L tracking, compare to backtest rate
- [ ] Week 3 check: any anomalies or strategy failures?
- [ ] Week 4 check: final assessment against gate criteria

**Gate:** Paper results within 70% of backtest OOS performance (+40.7% / 2mo baseline → expect at least +14% per month paper). Win rate above 55%. No catastrophic drawdowns (>15%).

### Phase 3: Live Preparation

Build before going live. Only start after Phase 2 gate passes.

- [x] Fix `run-live.sh` API key injection (done in Phase 1)
- [x] Fix `reserve_rebalance.py` Kraken secret name mismatch (done in Phase 1)
- [ ] Create live trading controller (start/stop/status/logs pattern)
- [ ] Verify actual Binance.US fee tier on account
- [ ] Test emergency-stop.sh works with live controller

**Gate:** All fixes tested. Fee tier confirmed. Emergency stop verified.

### Phase 4: Go Live

- [ ] Start with $200-300, single trade slot (`max_open_trades: 1`)
- [ ] Monitor daily for first week
- [ ] After 2 weeks profitable: scale to full starter ($1000, 3 slots)
- [ ] After 1 month: evaluate Growth tier

**Gate:** 2 weeks profitable at reduced size before scaling.

### Future: Telegram Alerts

- [ ] Wire up `telegram-alerts.py` to Freqtrade webhook system
- [ ] Add Freqtrade webhook config to exchange JSON
- [ ] Real-time trade open/close notifications

## Decision Log

| Date | Decision | Rationale |
|---|---|---|
| 2026-03-19 | Fixed stake_amount across all tiers | "unlimited" inflated backtest returns via compounding |
| 2026-03-19 | BollingerBounce only strategy for live | BrrStrategy and MACDCross unprofitable after 300-epoch hyperopt |
| 2026-03-19 | 30-day paper trading minimum | Single OOS window insufficient; need live market validation |
| 2026-03-19 | Start live at $200-300 | Reduced risk while validating live execution quality |
| 2026-03-19 | CSV/log monitoring first | Telegram alerts deferred; manual checking sufficient for validation |
| 2026-03-19 | Walk-forward confirms BollingerBounce | 2/2 valid windows profitable (+26.29%, +9.55%); MACD/Brr inconsistent |
| 2026-03-19 | Paper trading started | PID 373412, $316 stakes, binanceus, spot-top10, 15m timeframe |
| 2026-03-22 | Added crash resilience to paper traders | Retry loop with exponential backoff (10s→300s cap) in run-paper.sh |
| 2026-03-22 | Stopped 5 failed paper traders | SupertrendMomentum, DonchianBreakout, EMATrend, TTMSqueeze, CTIScalp all failed walk-forward |
| 2026-03-22 | Walk-forward validates only BollingerBounce | TTMSqueeze (2/3 fail), VATSM (3/3 fail), CTIScalp (3/3 fail) all confirmed unprofitable |
| 2026-03-22 | Removed param files for failed strategies | Prevent accidental paper trading with overfitted params |
| 2026-03-22 | Paper trading lineup: BB only (binanceus + kraken) | All other strategies shelved until fundamental redesign |
| 2026-03-22 | Round 3: RSIBBStrategy PASS | +13.73%/+21.45% in 2 valid windows, 67-69% win rate |
| 2026-03-22 | Round 3: MTFStrategy PASS | +7.49%/+3.76% in 2/3 windows, 4h regime filter works |
| 2026-03-22 | Round 3: SqueezeRevStrategy FAIL | 0-11% win rate OOS, squeeze hypothesis doesn't generalize |
| 2026-03-22 | Portfolio: BB + RSIBB + MTF | 3 validated strategies, mean-reversion portfolio |
