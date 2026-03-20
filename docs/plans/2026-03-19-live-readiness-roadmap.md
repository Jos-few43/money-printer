# Live Trading Readiness Roadmap

**Goal:** Validate BollingerBounceStrategy through paper trading and build the infrastructure needed to safely go live with real capital.

**Status:** Phase 1 — Validation Infrastructure

## Backtest Baselines (honest numbers)

These are the benchmarks paper trading must meet. All use fixed $316 stakes, 0.1% fee.

| Test | Period | Profit | Win% | Trades | Sharpe |
|---|---|---|---|---|---|
| Full 4-month | Nov 19 - Mar 19 | +81.67% | 67.0% | 367 | — |
| Pure OOS (2mo) | Jan 19 - Mar 19 | +40.70% | 64.2% | 187 | — |
| Per-month OOS | Jan 19 - Feb 19 | TBD | TBD | TBD | TBD |
| Per-month OOS | Feb 19 - Mar 19 | TBD | TBD | TBD | TBD |

Walk-forward results (to be filled after re-run with fixed stakes): TBD

## Phases

### Phase 1: Validation Infrastructure (current)

Build the tooling needed to run and monitor paper trading.

- [ ] Convert `run-paper.sh` to start/stop/status/logs controller (PID file pattern)
- [ ] Create `scripts/paper-status.sh` — reads SQLite DB, shows P&L, win rate, comparison to baseline
- [ ] Re-run walk-forward with fixed $316 stakes, document results
- [ ] Start paper trading BollingerBounceStrategy

**Gate:** Walk-forward profitable in 3+ of 5 windows. Paper trading started.

### Phase 2: Paper Trading Validation (30 days minimum)

Run paper trading, check weekly.

- [ ] Week 1 check: trades executing? Fills reasonable?
- [ ] Week 2 check: P&L tracking, compare to backtest rate
- [ ] Week 3 check: any anomalies or strategy failures?
- [ ] Week 4 check: final assessment against gate criteria

**Gate:** Paper results within 70% of backtest OOS performance (+40.7% / 2mo baseline → expect at least +14% per month paper). Win rate above 55%. No catastrophic drawdowns (>15%).

### Phase 3: Live Preparation

Build before going live. Only start after Phase 2 gate passes.

- [ ] Fix `run-live.sh` API key injection (keys in .env but Freqtrade needs JSON config)
- [ ] Fix `reserve_rebalance.py` Kraken secret name mismatch (`KRAKEN_SECRET` vs `KRAKEN_API_SECRET`)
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
