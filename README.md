# money-printer

brr brr — automated trading strategies, backtesting, and analysis.

## Markets

- **Crypto** — Freqtrade strategies (spot + futures)
- **Options** — Black-Scholes pricing with py_vollib
- **Prediction** — Polymarket via py-clob-client

## Quick Start

```bash
# Enter the trading container
distrobox enter finops-dev -- bash

# Activate venv
source /opt/finops/venv/bin/activate

# Download historical data (90 days)
bash ~/money-printer/scripts/download-data.sh

# Run backtest
bash ~/money-printer/scripts/run-backtest.sh BrrStrategy

# Start dry-run bot
freqtrade trade --config ~/money-printer/configs/freqtrade/config.json \
  --strategy BrrStrategy \
  --strategy-path ~/money-printer/strategies/crypto
```

## Structure

```
strategies/     # Trading strategies by market
configs/        # Configuration files
notebooks/      # Jupyter analysis notebooks
scripts/        # Helper scripts
data/           # Historical price data (gitignored)
```

## Going Live

1. Add exchange API keys: `secrets set money_printer.binance_api_key`
2. Inject: `secrets inject money-printer`
3. Copy and fill: `cp configs/freqtrade/config-live.json.example configs/freqtrade/config-live.json`
4. Run: `freqtrade trade --config configs/freqtrade/config-live.json ...`

## License

MIT
