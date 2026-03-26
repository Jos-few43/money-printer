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
- Pairlists: `config/pairlist/` (spot-top10, spot-btc-eth, spot-xmr, arb-monitor)
- Arbitrage module: `arbitrage/` (PriceFetcher, DexPriceFetcher, UnifiedPriceFetcher)
- DEX config: `config/dex/rpc-endpoints.json` (RPC URLs for Uniswap/Jupiter)
- Backtest configs: `config/backtest/`
- Scripts: `scripts/`
- Monitoring: `monitoring/` (reserve_rebalance, staking_manager)
- Staking config: `config/staking/staking.json`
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

# Arb monitor (cross-exchange + triangular)
bash scripts/run-arb-monitor.sh [exchange] [tier]

# Staking manager (Kraken Earn)
bash scripts/run-staking.sh status              # show staking positions
bash scripts/run-staking.sh stake [--live]       # stake idle balances (flex)
bash scripts/run-staking.sh optimize [--live]    # flex→bonded for inactive assets
bash scripts/run-staking.sh yield [--live]       # buy + stake high-yield assets

# Health checker (crash alerting, daily digest, stale bot detection)
python monitoring/health_checker.py --once       # single check, print JSON
python monitoring/health_checker.py              # continuous loop (60s interval)
python monitoring/health_checker.py --digest     # send daily P&L digest now

# Fund flow (balance dashboard, thresholds, XMR wallet, swaps)
bash scripts/fund-flow.sh status                # all balances across venues
bash scripts/fund-flow.sh rebalance [--dry-run] # evaluate thresholds
bash scripts/fund-flow.sh swap-rates XMR USDT   # compare swap service rates

# Strategy graduation (paper→live evaluation)
python scripts/evaluate-graduation.py           # evaluate all paper bots
python scripts/evaluate-graduation.py --bot KEY # evaluate one bot
python scripts/evaluate-graduation.py --json    # JSON output
python scripts/evaluate-graduation.py --notify  # Telegram alert for READY bots
bash scripts/trading-ctl.sh promote <bot-key>   # graduate paper→live (with safety checks)

# Systemd timers (all disabled by default)
bash scripts/install-timers.sh                  # install units (disabled)
bash scripts/install-timers.sh status           # show timer status
bash scripts/install-timers.sh remove           # remove all units
```

## Strategies

| Strategy | Timeframe | Type | Status |
|---|---|---|---|
| BollingerBounceStrategy | 15m | Bollinger Bands mean reversion | **LIVE** (paper) |
| RSIBBStrategy | 15m | RSI + BB mean reversion | Validating |
| MTFStrategy | 15m+4h | Multi-timeframe regime + MR | Validating |
| SqueezeRevStrategy | 1h | Volatility squeeze MR | Validating |
| ArbitrageStrategy | 1m | Cross-venue arb monitor (CEX + DEX) | Active |
| BrrStrategy | 5m | RSI scalping | Shelved |
| MACDCrossStrategy | 1h | MACD crossover momentum | Shelved |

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

## Monitoring

- **Health checker** (`monitoring/health_checker.py`): Reads bot registry dynamically from `trading-ctl.sh`, detects crashes via PID files, sends Telegram alerts for live bot crashes (CRITICAL) and general failures, daily P&L digest at 20:00 UTC, stale bot detection (no trades for 6h+)
- **Bot registry**: Single source of truth is `scripts/trading-ctl.sh` BOTS array — health checker parses it automatically, no manual sync needed
- **Systemd timers** in `monitoring/`: health (continuous), digest (daily 20:00 UTC), reserve-rebalance (Sunday 18:00 UTC), staking (Wednesday 12:00 UTC), graduation (daily 06:00 UTC). All installed disabled.
- **Graduation pipeline** (`scripts/evaluate-graduation.py`): Evaluates paper bots against tier-specific thresholds (trades, win rate, Sharpe, drawdown, consistency, time-in-paper). Verdicts: READY/BORDERLINE/NOT READY. Use `trading-ctl.sh promote <key>` to graduate with safety confirmation.
- **Protections**: All strategies have class-level `protections` (CooldownPeriod, MaxDrawdown, StoplossGuard) — NOT in tier configs (deprecated in Freqtrade 2026.2)

## Rules

- Never commit exchange API keys — use `secrets set` + `secrets inject`
- Always backtest before paper trading; always paper trade before going live
- Strategies read their own timeframe — never hardcode in scripts
- Each strategy+exchange gets its own SQLite DB for trade isolation
- Bot registry lives in `trading-ctl.sh` — add/remove bots there, health checker picks them up automatically
- Protections go in strategy class (`protections = [...]`), NOT in config JSON
