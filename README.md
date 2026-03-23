# money-printer

[![CI](https://github.com/Jos-few43/money-printer/actions/workflows/ci.yml/badge.svg)](https://github.com/Jos-few43/money-printer/actions/workflows/ci.yml)
[![Docker](https://github.com/Jos-few43/money-printer/actions/workflows/docker.yml/badge.svg)](https://github.com/Jos-few43/money-printer/actions/workflows/docker.yml)
[![Release](https://github.com/Jos-few43/money-printer/actions/workflows/release.yml/badge.svg)](https://github.com/Jos-few43/money-printer/actions/workflows/release.yml)

Algorithmic crypto trading system with 20+ expansion modules. Multi-exchange spot trading with tiered risk management, systematic backtesting, on-chain intelligence, and macro regime adaptation. Built on Freqtrade 2026.2.

## Quick Start

```bash
# Enter trading container
distrobox enter finops-dev

# Download 6 months of data
bash scripts/download-data.sh binanceus spot-top10 180

# Backtest a strategy
bash scripts/run_backtest.py --strategy BollingerBounceStrategy --timeframe 15m --days 90

# Paper trade
bash scripts/run-paper.sh BollingerBounceStrategy binanceus starter spot-top10

# Live trade (requires API keys)
bash scripts/run-live.sh BollingerBounceStrategy kraken starter kraken-eur-btc-eth
```

## Docker Setup

### Build the container image

```bash
docker compose build
```

### Local development stack

Starts three services with a shared `user_data/` bind mount:
- `trading-bot` (Freqtrade)
- `dashboard` (Streamlit at `http://localhost:8501`)
- `health-monitor` (HTTP health endpoint for dashboard)

```bash
docker compose up -d
docker compose logs -f trading-bot
```

Stop local stack:

```bash
docker compose down
```

### Production stack

Uses `docker-compose.prod.yml` with restart policies, health checks, resource limits, and log rotation settings.

```bash
docker compose -f docker-compose.prod.yml up -d --build
docker compose -f docker-compose.prod.yml ps
```

Stop production stack:

```bash
docker compose -f docker-compose.prod.yml down
```

### Runtime overrides

Use environment variables (for example in `.env`) to change startup strategy/configs without editing compose files:

```bash
FREQTRADE_STRATEGY=BollingerBounceStrategy
FREQTRADE_EXCHANGE_CONFIG=config/exchange/binance-us-paper.json
FREQTRADE_TIER_CONFIG=config/tiers/starter.json
FREQTRADE_PAIRLIST_CONFIG=config/pairlist/spot-btc-eth.json
FREQTRADE_DB_NAME=paper-BollingerBounceStrategy-binance-us.sqlite
```

## Strategies (8 Total)

| Strategy | Timeframe | Type | Status |
|---|---|---|---|
| **BollingerBounceStrategy** | 15m | Mean reversion (Bollinger Bands + RSI) | **Live on Kraken** ✅ |
| SupertrendMomentumStrategy | 1h | Trend following (Supertrend + ADX) | Paper |
| MACDCrossStrategy | 1h | Momentum (MACD crossover) | Paper |
| RSIBBStrategy | 15m | RSI + Bollinger Bands | Paper |
| TTMSqueezeStrategy | 1h | Volatility breakout (TTM Squeeze) | Paper |
| DonchianBreakoutStrategy | 4h | Breakout (Donchian Channels) | Paper |
| OnChainMomentumStrategy | 1h | On-chain signals + momentum | Backtest |
| SentimentMeanReversionStrategy | 1h | Fear/greed mean reversion | Backtest |
| **RegimeAdaptiveStrategy** | 1h | Macro regime adaptation | New |
| **CrossAssetHedgeStrategy** | 1h | Correlation-based hedging | New |

## Performance (Backtests Dec 2025 - Mar 2026)

| Strategy | Trades | Win Rate | Profit | Sharpe | Max DD |
|---|---|---|---|---|---|
| **BollingerBounceStrategy** | 74 | 66.2% | **+26.56%** | **7.00** | 3.98% |
| SupertrendMomentumStrategy | 284 | - | -41.63% | -14.96 | 43.72% |
| OnChainMomentumStrategy | 76 | 72.4% | -6.75% | - | 10.45% |
| SentimentMeanReversionStrategy | 0 | 0% | 0% | - | - |

**Winner: BollingerBounceStrategy** - Currently running LIVE on Kraken with ~€30 capital.

## Expansion Modules (20 Implemented)

### Option 2: On-Chain Intelligence
- `onchain/whale_tracker.py` - Whale Alert API (>1000 BTC movements)
- `onchain/exchange_flows.py` - Glassnode exchange inflow/outflow
- `onchain/funding_arbitrage.py` - Funding rate arbitrage across venues
- `onchain/signal_provider.py` - Unified on-chain signal provider

### Option 3: Strategy Optimization
- `scripts/walk-forward-opt.sh` - 90-day rolling window optimization
- `scripts/apply-best-params.py` - Apply hyperopt results
- Enhanced BollingerBounceStrategy with 6 hyperopt params
- Enhanced SupertrendMomentumStrategy with 8 hyperopt params

### Option 4: Risk Management
- `risk_management/position_sizing.py` - Fixed fractional, Kelly, volatility-based, heat-based
- `risk_management/heat_monitor.py` - Portfolio heat tracking
- `risk_management/correlation_matrix.py` - 30-day rolling correlations

### Option 5: Notifications
- `notifications/telegram_alerts.py` - Trade entry/exit, stop loss alerts
- `notifications/webhook.py` - Discord, Slack webhooks

### Option 6: Multi-Year Backtesting
- `scripts/run_backtest.py` - 1-5+ year backtests with performance metrics
- Sharpe, Sortino, drawdown analysis

### Option 7: ML Feature Pipeline
- `ml_pipeline/features.py` - Price, volume, technical, candlestick features

### Option 9: Order Flow Analysis
- `order_flow/analyzer.py` - Order book depth, delta volume, footprint charts

### Option 10: Sentiment Analysis
- `sentiment/analyzer.py` - NLP scoring, Fear & Greed index, news aggregation

### Option 11: Portfolio Insurance
- `insurance/portfolio_hedge.py` - Black-Scholes, protective puts, collars

### Option 12: Cross-Exchange Arbitrage
- `cross_exchange/arbitrage.py` - Simple + triangular arbitrage

### Option 13: Regime Detection
- `regime/detector.py` - ADX trends, Hurst exponent, volatility regimes

### Option 14/16: Monte Carlo & GARCH
- `monte_carlo/simulator.py` - VaR/CVaR, GARCH(1,1), stress testing

### Option 15: Smart Order Routing
- `order_routing/router.py` - Liquidity analysis, TWAP/VWAP scheduling

### Option 17: Factor Analysis
- `factor_analysis/analyzer.py` - PCA/ICA factor extraction, market-neutral portfolios

### Option 18: Economic Regime Indicators
- `macro_indicators/regime.py` - Fed policy, yield curve, recession probability

### Option 19: Cross-Asset Correlation
- `correlation_trading/cross_asset.py` - Multi-asset correlation trading

## Exchanges

| Exchange | Role | XMR | Status |
|---|---|---|---|
| Kraken | Primary (XMR reserve + EUR trading) | Yes | **LIVE** |
| Binance.US | Paper trading, backtests | No | Paper |

## Tier System

| Tier | Capital | Max Trades | Description |
|---|---|---|---|
| Starter | $1,000 | 3 | Conservative, tight stops |
| Growth | $5,000 | 5 | Balanced risk/reward |
| Scale | $10,000 | 8 | Aggressive scaling |
| Full | $20,000+ | 12 | Maximum exposure |

## Config Composition

Configs compose via `--config` chaining: exchange + tier + pairlist.

```bash
freqtrade trade \
    --config config/exchanges/binanceus.json \
    --config config/tiers/starter.json \
    --config config/pairlist/spot-top10.json \
    --strategy BollingerBounceStrategy \
    --strategy-path strategies/crypto
```

## Monitoring

```bash
# Check all bot status
bash scripts/monitor-ensemble.sh

# View paper trading profits
bash scripts/paper-status.sh

# Check live bot trades
freqtrade show-trades --db-url sqlite:///user_data/live-BollingerBounceStrategy-kraken.sqlite
```

## Current Ensemble (6 Bots)

| Bot | Exchange | Mode | Strategy | Status |
|---|---|---|---|---|
| BollingerBounce | Kraken | **LIVE** | Mean reversion | ✅ Running |
| Supertrend | Kraken | Paper | Trend following | Running |
| MACDCross | Kraken | Paper | Momentum | Running |
| Donchian | Kraken | Paper | Breakout | Running |
| TTM | Binance.US | Paper | Volatility | Running |
| Arbitrage | Binance.US | Paper | Cross-exchange | Running |

## Secrets Management

Uses SOPS+age encrypted secrets:

```bash
# Set API key
secrets set money_printer.kraken_api_key

# Inject to environment
secrets inject money-printer

# View manifest
secrets show money-printer
```

## Going Live

1. **Verify backtest performance:**
   ```bash
   python scripts/run_backtest.py --strategy BollingerBounceStrategy --days 90
   ```

2. **Set API keys:**
   ```bash
   secrets set money_printer.kraken_api_key
   secrets set money_printer.kraken_api_secret
   ```

3. **Start live trading:**
   ```bash
   bash scripts/run-live.sh BollingerBounceStrategy kraken starter kraken-eur-btc-eth
   ```

## Walk-Forward Optimization

Running continuously (data download in progress):

```bash
# 90-day training, 30-day testing windows
./scripts/walk-forward-opt.sh BollingerBounceStrategy kraken 90 30
```

**Status:** Kraken data download (PID 126628) ~1h 30m elapsed, ETA 3-5 hours for complete trade history.

## Project Structure

```
money-printer/
├── strategies/crypto/          # Trading strategies (10)
├── config/
│   ├── exchanges/             # Exchange configs (kraken, binanceus)
│   ├── tiers/                 # Risk tiers (starter, growth, scale, full)
│   ├── pairlist/              # Pair configurations
│   └── hyperopt/              # Optimization configs
├── onchain/                   # On-chain intelligence
├── risk_management/           # Position sizing, heat monitoring
├── notifications/             # Telegram, webhook alerts
├── ml_pipeline/               # Feature engineering
├── order_flow/                # Market microstructure
├── sentiment/                 # NLP sentiment analysis
├── insurance/                 # Portfolio hedging
├── cross_exchange/            # Arbitrage detection
├── regime/                    # Market regime detection
├── monte_carlo/               # Risk simulation
├── order_routing/             # Smart routing
├── factor_analysis/           # Statistical factors
├── macro_indicators/          # Economic regime
├── correlation_trading/       # Cross-asset correlation
├── analytics/                 # Portfolio analytics
├── scripts/                   # Automation scripts
└── user_data/                 # Data, logs, trade DBs
```

## License

MIT

---

**Note:** This is an experimental trading system. Only trade with capital you can afford to lose. Past performance does not guarantee future results.
