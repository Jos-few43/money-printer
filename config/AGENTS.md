# config/AGENTS.md

## Config System Guide

**Generated:** 2026-03-24  
**Purpose:** Layered JSON config composition for Freqtrade

---

## Overview

Configs chain via `--config` (Freqtrade native). Order matters: **exchange → tier → pairlist**.

```bash
freqtrade trade \
    --config config/exchange/kraken-paper.json \
    --config config/tiers/starter.json \
    --config config/pairlist/spot-top10.json \
    --strategy BollingerBounceStrategy \
    --strategy-path strategies/crypto
```

Each layer adds/overrides:
- **Exchange**: Exchange name, pricing strategy, notifications
- **Tier**: Dry run mode, wallet balance, max trades, stake amount, protections
- **Pairlist**: Stake currency, pair whitelist/blacklist

---

## Exchange Configs (`config/exchange/`)

| File | Exchange | Type |
|------|----------|------|
| `kraken-paper.json` | Kraken | Paper |
| `kraken-live.json` | Kraken | Live |
| `binance-us-paper.json` | Binance.US | Paper |
| `binance-us-live.json` | Binance.US | Live |
| `coinbase.json` | Coinbase | Unified |

**Symlinks:**
- `kraken.json` → `kraken-paper.json`
- `binanceus.json` → `binance-us-paper.json`

---

## Tier System

| Tier | Capital | Max Trades | Balance Ratio | Protections |
|------|---------|------------|---------------|-------------|
| `starter` | $1,000 | 3 | 95% | None |
| `growth` | $5,000 | 5 | 90% | Full |
| `scale` | $10,000 | 8 | 85% | Full |
| `full` | $20,000+ | 12 | 80% | Full |

### Protection Settings (Growth/Scale/Full)
```json
"protections": {
    "MaxDrawdownProtector": {
        "enabled": true,
        "lookback_period": 60,
        "max_allowed_drawdown": 0.04-0.06
    },
    "CooldownPeriodProtector": {
        "enabled": true,
        "cooldown_timeframe_seconds": 900
    }
}
```

---

## Pairlist Configs (`config/pairlist/`)

| File | Stake | Pairs |
|------|-------|-------|
| `spot-top10.json` | USDT | BTC, ETH, SOL, AVAX, LINK, DOT, MATIC, ADA, ATOM, NEAR |
| `spot-btc-eth.json` | USDT | BTC, ETH |
| `spot-xmr.json` | USDT | XMR/USDT, XMR/BTC |
| `kraken-eur-btc-eth.json` | EUR | BTC/EUR, ETH/EUR |

---

## Naming Conventions

- Exchange configs: `{exchange}{-{mode}}.json` (e.g., `binance-us-paper.json`)
- Tier configs: `{tier}.json` (kebab-case)
- Pairlist configs: `{venue}-{pairs}{-{variant}}.json`

---

## File Structure

```
config/
├── exchange/
│   ├── kraken.json → kraken-paper.json
│   ├── kraken-paper.json
│   ├── kraken-live.json
│   ├── binanceus.json → binance-us-paper.json
│   ├── binance-us-paper.json
│   ├── binance-us-live.json
│   └── coinbase.json
├── tiers/
│   ├── starter.json ($1k, 3 trades)
│   ├── growth.json ($5k, 5 trades)
│   ├── scale.json ($10k, 8 trades)
│   ├── full.json ($20k+, 12 trades)
│   └── *-paper.json (strategy-specific)
└── pairlist/
    ├── spot-top10.json
    ├── spot-btc-eth.json
    ├── spot-xmr.json
    └── kraken-eur-btc-eth.json
```
