# CLAUDE.md

## What This Is

Algorithmic trading repo. Strategies, configs, and analysis notebooks for crypto (Freqtrade), options (py_vollib), and prediction markets (Polymarket).

## Environment

- **Container:** `finops-dev` (Fedora 41, distrobox)
- **Venv:** `/opt/finops/venv` (auto-activated via profile)
- **Entry:** `distrobox enter finops-dev` or `ctr trade`
- **Freqtrade:** 2026.2 with CCXT 4.5.40

## Key Paths

- Strategies: `strategies/<market>/`
- Configs: `configs/freqtrade/config.json` (dry-run)
- Data: `data/` (gitignored, downloaded via scripts)
- Secrets: `~/secrets/manifests/money-printer.yaml`

## Commands

```bash
# Download data
bash scripts/download-data.sh [config] [days]

# Backtest
bash scripts/run-backtest.sh [strategy] [config]

# Dry-run
freqtrade trade --config configs/freqtrade/config.json --strategy BrrStrategy --strategy-path strategies/crypto

# Jupyter
jupyter lab --ip 0.0.0.0 --port 8888 --no-browser
```

## Rules

- Never commit exchange API keys — use `secrets set` + `secrets inject`
- Always backtest before going live
- Keep strategies in the correct market subdirectory
