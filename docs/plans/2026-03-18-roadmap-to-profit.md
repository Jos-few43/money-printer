# Money-Printer: Roadmap to Profitable Trading

> Design doc — 2026-03-18
> Approach: Data-First (Phase 1-4) with ML Enhancement roadmap (Phase 5)

## Context

Money-printer is a Freqtrade-based algorithmic trading system running in the `finops-dev` distrobox container on Bazzite. Current state: 3 strategies exist (BrrStrategy 5m, MACDCross 1h, BollingerBounce 15m), no backtests run, no exchange API keys configured, no historical data downloaded.

## Requirements

- **Capital:** Tiered budgets ($1k–$20k+) with different risk levels per strategy
- **Exchanges:** Binance.US, Bybit, Kraken (+ VPN Binance as fallback)
- **Market:** Crypto spot (BTC/ETH/alts)
- **Reserve currencies:** XMR (primary reserve via Kraken), USDC, USDT (trading base)
- **Time commitment:** 1-2 checks/day — requires robust automation + alerting
- **Paper trading first** until profitable strategy is proven before real capital

## Phase 1: Infrastructure & Data Pipeline (Week 1-2)

### Exchange Configuration

Multi-exchange setup with per-exchange config files:

| Exchange | Role | XMR Support | Notes |
|---|---|---|---|
| Binance.US | Primary USDT trading | No (delisted 2023) | Most pairs, good liquidity |
| Bybit | Secondary trading | Limited | Good API, no US restrictions for spot |
| Kraken | XMR reserve + trading | Yes (full support) | Best XMR liquidity, well-regulated |

Each exchange gets its own JSON config under `config/exchanges/`. Secrets managed via `~/secrets/` — one manifest per exchange added to `~/secrets/manifests/`.

### Data Pipeline

Download 6 months of OHLCV data:

**Primary pairs (USDT):** BTC, ETH, SOL, AVAX, LINK, DOT, MATIC, ADA, ATOM, NEAR
**XMR pairs (Kraken):** XMR/USD, XMR/BTC, XMR/ETH, XMR/USDT, XMR/USDC, plus any alt/XMR pairs
**USDC pairs:** Mirror top 5 USDT pairs where available

Data stored under `user_data/data/<exchange>/` (gitignored). Automated refresh script runs as cron/systemd timer in finops-dev.

### Infrastructure Fixes

- Fix `run-backtest.sh`: read timeframe from strategy class (not hardcoded `1h`)
- Create per-strategy backtest configs
- Add data validation script (detect gaps, corruption, timezone issues)

## Phase 2: Strategy Validation (Week 2-3)

### Systematic Backtesting

Run all 3 strategies against 6 months of data across multiple pairs:

| Strategy | Timeframe | Type | Target Pairs |
|---|---|---|---|
| BrrStrategy | 5m | Scalping | BTC/USDT, ETH/USDT |
| MACDCrossStrategy | 1h | Momentum | Top 10 USDT pairs |
| BollingerBounceStrategy | 15m | Mean reversion | Top 10 USDT pairs |

**Key metrics:** Sharpe ratio, max drawdown, win rate, profit factor, avg trade duration.

### Hyperparameter Optimization

Run Freqtrade `hyperopt` on top 2 performers:
- Optimize entry/exit signals, stoploss, ROI table, trailing stop
- Walk-forward validation: train on 4 months, validate on 2
- Guard against overfitting: out-of-sample performance must be >70% of in-sample

### Risk Management Layer

- Position sizing: % of account per trade based on tier
- Max concurrent trades per tier
- Daily drawdown circuit breaker (auto-stop trading if hit)
- Weekly drawdown circuit breaker
- Correlation check: avoid concentrated exposure to correlated assets

## Phase 3: Paper Trading (Week 3-5)

### Paper Trading Infrastructure

Run top 2-3 strategies in `dry_run` mode simultaneously. Each strategy runs against its own exchange/pair configuration.

### Monitoring & Alerting (Telegram)

| Alert Type | Trigger | Frequency |
|---|---|---|
| Trade executed | Every buy/sell | Real-time |
| Daily P&L summary | End of day | Daily |
| Drawdown warning | >5% daily drawdown | Real-time |
| Strategy stopped | Circuit breaker triggered | Real-time |
| Weekly report | Automated summary | Weekly |

Reuse existing OpenClaw Telegram bot infrastructure (`@LocaLLMclawbot`) or standalone bot.

### Graduation Criteria

A strategy graduates from paper to live when ALL are met for 2+ consecutive weeks:

- Positive cumulative return
- Sharpe ratio > 1.0
- Max drawdown < 15%
- Win rate > 45%
- Minimum 20 completed trades

## Phase 4: Live Trading (Week 5-7)

### Tiered Capital Deployment

| Tier | Capital | Risk | Max Trades | Max Daily Drawdown | Graduation |
|---|---|---|---|---|---|
| Starter | $1,000 | Conservative | 3 | 10% | 2 profitable weeks |
| Growth | $5,000 | Moderate | 5 | 15% | 2 profitable weeks |
| Scale | $10,000 | Mod-Aggressive | 8 | 20% | 2 profitable weeks |
| Full | $20,000+ | Diversified | 12 | 15% | — |

### Capital Flow

```
Trading profits (USDT/USDC)
    │
    ├── 70% → Reinvest in trading capital
    ├── 20% → Convert to XMR reserve (via Kraken)
    └── 10% → Withdraw / project funding
```

### Reserve Rebalancing

Script to periodically convert trading profits to XMR:
- Runs weekly (configurable)
- Only converts when trading account is above tier minimum
- Buys XMR on Kraken at market or limit order
- Logs all conversions for tax/accounting

### Safety Mechanisms

- Emergency kill switch: `scripts/emergency-stop.sh` — halts all trading across all exchanges
- Auto-stop on >10% daily drawdown per strategy
- Auto-stop on >20% weekly drawdown across all strategies
- No leverage (spot only in Phase 1-4)
- Configurable per-strategy pause/resume

## Phase 5: FreqAI / ML Enhancement (Week 8+)

### Prerequisites

- Install in finops-dev: `pip install catboost lightgbm`
- Minimum 3 months of live/paper trading data
- Proven data pipeline from Phase 1

### ML Strategy Development

**Feature engineering:**
- Technical indicators (RSI, MACD, BB, ATR, OBV, VWAP)
- Volume profiles and order book imbalance
- Volatility regime detection
- Cross-pair correlation features

**Model architecture:**
- CatBoost classifier for entry signal confidence
- LightGBM regression for exit timing / price targets
- Walk-forward training with expanding window (retrain weekly)

**Ensemble approach:**
- ML signals combined with rule-based strategy signals
- ML acts as a filter: only take rule-based signals that ML also confirms
- Gradually increase ML weight as confidence in model grows

### ML Deployment

- FreqAI strategy starts at Starter tier regardless of other tier levels
- A/B comparison against rule-based strategies on same pairs
- ML strategy must meet same graduation criteria as any other strategy

## Repository Structure

```
money-printer/
├── config/
│   ├── exchanges/
│   │   ├── binanceus.json
│   │   ├── bybit.json
│   │   └── kraken.json
│   ├── pairlist/
│   │   ├── spot-top10.json         # BTC/ETH + top 8 alts (USDT)
│   │   ├── spot-btc-eth.json       # Conservative BTC/ETH only
│   │   ├── spot-xmr.json           # All XMR pairs (Kraken)
│   │   └── spot-usdc.json          # USDC mirror pairs
│   ├── tiers/
│   │   ├── starter.json            # $1k, 3 trades, 10% drawdown
│   │   ├── growth.json             # $5k, 5 trades, 15% drawdown
│   │   ├── scale.json              # $10k, 8 trades, 20% drawdown
│   │   └── full.json               # $20k+, 12 trades, 15% drawdown
│   └── backtest/
│       ├── full-6mo.json
│       └── quick-1mo.json
├── strategies/
│   └── crypto/
│       ├── BrrStrategy.py
│       ├── MACDCrossStrategy.py
│       ├── BollingerBounceStrategy.py
│       └── (new strategies from hyperopt/Phase 5)
├── scripts/
│   ├── download-data.sh            # Fetch OHLCV for all pairs/exchanges
│   ├── run-backtest.sh             # Fixed: reads timeframe from strategy
│   ├── run-hyperopt.sh             # Hyperparameter optimization
│   ├── run-paper.sh                # Launch paper trading
│   ├── run-live.sh                 # Launch live (with safety checks)
│   ├── compare-strategies.sh       # Generate comparison report
│   ├── data-validate.sh            # Check for gaps/corruption
│   ├── reserve-rebalance.sh        # Convert profits → XMR
│   └── emergency-stop.sh           # Kill switch for all trading
├── monitoring/
│   ├── telegram-alerts.py          # Trade/P&L/drawdown notifications
│   └── daily-report.py             # Automated daily summary
├── notebooks/
│   ├── backtest-analysis.ipynb
│   └── strategy-comparison.ipynb
├── user_data/                      # (gitignored)
├── docs/
│   └── plans/
│       └── 2026-03-18-roadmap-to-profit.md
├── .env                            # (gitignored) via secrets inject
├── .gitignore
├── CLAUDE.md
└── README.md
```

## Success Criteria

**End of Month (March 2026):**
- [ ] Multi-exchange configs working (Binance.US, Bybit, Kraken)
- [ ] 6 months historical data downloaded and validated
- [ ] All 3 strategies backtested with comparison report
- [ ] At least 1 strategy meets graduation criteria in paper trading

**End of April 2026:**
- [ ] Paper trading running for 2+ weeks
- [ ] Telegram alerting operational
- [ ] First live trade on Starter tier (if paper results warrant)
- [ ] XMR reserve accumulation started

**End of May 2026:**
- [ ] At least 1 strategy profitable on Starter tier
- [ ] CatBoost/LightGBM installed, FreqAI exploration started
- [ ] Growth tier unlocked (if Starter profitable 2 weeks)

## Risks & Mitigations

| Risk | Impact | Mitigation |
|---|---|---|
| Binance.US limited pairs | Fewer trading opportunities | Use Bybit as secondary |
| XMR regulatory pressure | Exchange delistings | Kraken most resilient; self-custody fallback |
| Strategy overfitting | Losses in live trading | Walk-forward validation, out-of-sample checks |
| Exchange API downtime | Missed trades | Multi-exchange redundancy |
| Geo-blocking | Cannot access exchange | VPN fallback, multiple exchanges |
| Flash crash | Large drawdown | Circuit breakers, position sizing, no leverage |
