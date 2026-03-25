# AGENTS.md — Money-Printer Trading System

**Generated:** 2026-03-24  
**Project:** Algorithmic crypto trading system built on Freqtrade 2026.2  
**Container:** `finops-dev` (Fedora 41, distrobox)  
**Venv:** `/opt/finops/venv`

---

## OVERVIEW

Multi-exchange spot trading with tiered risk management, systematic backtesting, and XMR reserve accumulation. 20+ expansion modules spanning on-chain intelligence, sentiment analysis, ML pipelines, and cross-exchange arbitrage.

## STRUCTURE

```
money-printer/
├── strategies/crypto/     # 21 Freqtrade strategies
├── config/                # Layered JSON configs (exchange + tier + pairlist)
├── scripts/               # 34 bash automation scripts
├── arbitrage/             # Cross-venue + DEX arbitrage
├── tests/                 # pytest: unit/integration/arbitrage
├── monitoring/            # Health, rebalancing, staking
├── automation/            # GPU loader, regime selector
├── dashboard/             # Streamlit monitoring
├── docs/plans/            # 25+ dated design docs
├── user_data/             # Runtime data (gitignored)
├── .github/workflows/     # CI/CD (black, flake8, mypy, pytest)
├── docker-compose.yml     # 3-service dev stack
├── requirements.txt       # Core deps (freqtrade, ccxt, streamlit)
└── CLAUDE.md              # Claude-specific instructions
```

---

## WHERE TO LOOK

| Task | Location | Notes |
|------|----------|-------|
| New strategy | `strategies/crypto/` | Inherit `IStrategy`, add `.json` hyperopt |
| New exchange config | `config/exchange/` | Chain with tier + pairlist |
| New tier | `config/tiers/` | Risk parameters |
| New pairlist | `config/pairlist/` | Trading pairs whitelist |
| New automation script | `scripts/` | Use `run-paper.sh` pattern |
| New expansion module | Top-level dir + `__init__.py` | Follow existing 20 modules |
| Backtest data | `user_data/data/{exchange}/` | OHLCV, gitignored |
| Trade DBs | `user_data/*.sqlite` | Per strategy+exchange |
| Design docs | `docs/plans/YYYY-MM-DD-*.md` | Dated naming convention |

---

## CODE MAP

### Entry Points
- `scripts/run-paper.sh` — Paper trading controller (start/stop/status/logs)
- `scripts/run-live.sh` — Live trading (requires API keys + confirmation)
- `scripts/run-backtest.sh` — Backtesting wrapper
- `scripts/download-data.sh` — OHLCV data download
- `docker-compose.yml` — 3-service stack (trading-bot, dashboard, health-monitor)

### Key Strategies (by status)
| Strategy | Timeframe | Status |
|----------|-----------|--------|
| `BollingerBounceStrategy` | 15m | **LIVE** on Kraken |
| `SupertrendMomentumStrategy` | 1h | Paper |
| `ArbitrageStrategy` | 1m | Paper |
| `RegimeAdaptiveStrategy` | 1h | New |
| `CrossAssetHedgeStrategy` | 1h | New |

---

## CONVENTIONS

### Config Composition
Configs chain via `--config` (Freqtrade native):
```bash
freqtrade trade \
    --config config/exchange/kraken.json \
    --config config/tiers/starter.json \
    --config config/pairlist/spot-top10.json
```

Order matters: exchange → tier → pairlist → strategy params

### Strategy Pattern
- Inherit `IStrategy` from `freqtrade.strategy`
- Define `timeframe`, `stoploss`, `minimal_roi` as class attrs
- Implement `populate_indicators()` and `populate_entry_trend()` / `populate_exit_trend()`
- Optional: inherit `OnChainSignalMixin` for whale tracking

### Script Pattern
```bash
set -euo pipefail
source /opt/finops/venv/bin/activate
export PYTHONPATH="$BASE_DIR:${PYTHONPATH:-}"
```

### Naming
- Strategies: `{Name}Strategy.py` (PascalCase)
- Configs: `{exchange}.json`, `{tier}.json`, `{pairlist}.json` (kebab-case)
- Scripts: `run-{action}-{exchange}.sh`, `{action}-{target}.sh` (kebab-case)

---

## ANTI-PATTERNS (THIS PROJECT)

- **Never commit API keys** — use SOPS+age in `~/secrets/manifests/`
- **Never hardcode timeframes in scripts** — strategies define their own
- **Never skip backtest → paper → live** — mandatory progression
- **Never share trade DBs** — each strategy+exchange gets isolated SQLite

---

## UNIQUE STYLES

### Self-Healing Supervisor
`run-paper.sh` implements exponential backoff restart (10s→30s→60s→300s), reset after 5min clean runtime.

### Walk-Forward Optimization
`scripts/walk-forward.sh` — 3mo train / 1mo test rolling windows, auto-discovers strategies (excludes ArbitrageStrategy).

### Empty `__init__.py`
All 26 `__init__.py` files are empty — package markers only, no exports.

### Tier System
| Tier | Capital | Max Trades |
|------|---------|------------|
| Starter | $1,000 | 3 |
| Growth | $5,000 | 5 |
| Scale | $10,000 | 8 |
| Full | $20,000+ | 12 |

---

## COMMANDS

```bash
# Enter container
distrobox enter finops-dev

# Download data
bash scripts/download-data.sh binanceus spot-top10 180

# Backtest
bash scripts/run-backtest.sh BollingerBounceStrategy kraken starter 6

# Paper trade
bash scripts/run-paper.sh BollingerBounceStrategy kraken starter spot-top10

# Live trade (requires confirmation)
bash scripts/run-live.sh BollingerBounceStrategy kraken starter kraken-eur-btc-eth

# Emergency stop
bash scripts/emergency-stop.sh

# Docker dev stack
docker compose up -d
docker compose logs -f trading-bot

# Tests
pytest --cov=. --cov-report=term-missing

# Lint
black . && flake8 . && mypy . --ignore-missing-imports
```

---

## NOTES

- **Finops-dev container** has venv at `/opt/finops/venv`, freqtrade 2026.2, CCXT 4.5.44
- **Freqtrade DBs** live in `user_data/*.sqlite` — never commit
- **Backtest results** in `user_data/backtest_results/` — gitignored
- **Walk-forward params** in `user_data/walk-forward/` — rolling optimization results
- **Secrets** use SOPS+age: `secrets set money_printer.kraken_api_key`

---

## SUBDIRECTORY GUIDES

| Path | Guide |
|------|-------|
| `strategies/crypto/` | `strategies/crypto/AGENTS.md` — Strategy implementation patterns |
| `arbitrage/` | `arbitrage/AGENTS.md` — DEX/CEX arbitrage modules |
| `scripts/` | `scripts/AGENTS.md` — Automation script patterns |
| `config/` | `config/AGENTS.md` — Config composition system |
| `tests/` | `tests/AGENTS.md` — Test structure and fixtures |
| `monitoring/` | `monitoring/AGENTS.md` — Health, rebalancing, staking |
| `automation/` | `automation/AGENTS.md` — GPU loader, regime selector |

