# money-printer

Algorithmic crypto trading system. Multi-exchange spot trading with tiered risk management, systematic backtesting, and XMR reserve accumulation. Built on Freqtrade 2026.2.

## Quick Start

```bash
# Enter trading container
distrobox enter finops-dev

# Download 6 months of data
bash scripts/download-data.sh binanceus spot-top10 180

# Backtest a strategy
bash scripts/run-backtest.sh BollingerBounceStrategy binanceus starter 6

# Paper trade
bash scripts/run-paper.sh BollingerBounceStrategy binanceus starter spot-top10
```

## Strategies

| Strategy | Timeframe | Type |
|---|---|---|
| BrrStrategy | 5m | RSI scalping |
| MACDCrossStrategy | 1h | MACD crossover momentum |
| BollingerBounceStrategy | 15m | Bollinger Bands mean reversion |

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

## Going Live

1. Set exchange API keys: `secrets set money_printer.binanceus_api_key`
2. Inject to .env: `secrets inject money-printer`
3. Run: `bash scripts/run-live.sh BollingerBounceStrategy binanceus starter`

## License

MIT
