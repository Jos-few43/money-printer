# monitoring/AGENTS.md

## Monitoring Module Guide

**Generated:** 2026-03-24  
**Purpose:** Health checks, auto-recovery, XMR reserve accumulation, Kraken Earn staking

---

## Overview

The monitoring module provides 4 independent daemon/service components:

| Component | File | Role |
|-----------|------|------|
| Health Checker | `health_checker.py` | Bot/process monitoring + HTTP endpoint |
| Auto-Rebalance | `auto-rebalance.py` | Dip-buy / rebound-sell signal execution |
| Reserve Rebalance | `reserve_rebalance.py` | XMR accumulation from weekly profits |
| Staking Manager | `staking_manager.py` | Kraken Earn 3-layer automation |

---

## 1. Health Checker (`health_checker.py`)

### Purpose
Continuously monitor 6 trading bots, exchange APIs, SQLite databases, and system resources.

### Health Check Endpoint
```
GET http://127.0.0.1:8765/health
```

Returns JSON:
```json
{
  "timestamp": "2026-03-24T12:00:00+00:00",
  "overall_healthy": true,
  "bot_status": {
    "running_bots": 6,
    "total_bots": 6
  },
  "exchanges": {"kraken": {"ok": true}},
  "resources": {"cpu_percent": 12.5, "memory_percent": 45.2}
}
```

### CLI Usage
```bash
# Run once
python monitoring/health_checker.py --once --verbose

# Run as daemon
python monitoring/health_checker.py --interval 60 --endpoint-port 8765
```

---

## 2. Auto-Rebalance (`auto-rebalance.py`)

### Purpose
Monitors 10 USDT pairs for dip/rebound conditions. Buys when RSI < 30 AND Bollinger %B < 0.1.

### Configuration (`config/auto-rebalance.json`)
| Key | Default |
|-----|---------|
| `dip_rsi_threshold` | 30 |
| `dip_bb_percent_threshold` | 0.1 |
| `rebound_rsi_threshold` | 70 |
| `rebound_bb_percent_threshold` | 0.8 |
| `cooldown_hours` | 4 |
| `min_trade_usdt` | $10 |
| `max_trade_usdt` | $100 |

### CLI Usage
```bash
# Dry-run signal detection
python monitoring/auto-rebalance.py run --pair BTC/USDT

# Live execution
python monitoring/auto-rebalance.py run --live
```

---

## 3. Reserve Rebalance (`reserve_rebalance.py`)

### Purpose
Accumulate XMR by converting 20% of weekly trading profits into Monero.

### Flow
1. Scan all `user_data/*.sqlite` trade databases
2. Query closed trades from past 7 days
3. Calculate total profit_abs (USD value)
4. If profit >= $10: allocate 20% to XMR, execute Kraken spot market buy

### CLI Usage
```bash
# Dry run
python monitoring/reserve_rebalance.py --dry-run -v

# Live execution (weekly cron)
python monitoring/reserve_rebalance.py
```

### Cron Setup
```bash
# Weekly Sunday at midnight
0 0 * * 0  cd /var/home/yish/PROJECTz/money-printer && /opt/finops/venv/bin/python monitoring/reserve_rebalance.py
```

---

## 4. Staking Manager (`staking_manager.py`)

### Purpose
3-layer automated staking via Kraken Earn API:

**Layer 1:** Flex-stake idle balances immediately  
**Layer 2:** Move inactive flex positions to bonded (higher APR)  
**Layer 3:** Buy and stake top high-yield assets with USDT budget

### Configuration (`config/staking/staking.json`)
```json
{
  "exchange": "kraken",
  "liquid_buffer_pct": 5,
  "inactive_days_for_bonded": 30,
  "yield_allocation_pct": 10,
  "yield_top_n": 5,
  "yield_rebalance_days": 30,
  "min_stake_usdt_value": 1.0
}
```

### CLI Usage
```bash
# View status
python monitoring/staking_manager.py status -v

# Layer 1: Flex-stake
python monitoring/staking_manager.py stake --live

# Layer 2: Optimize flex → bonded
python monitoring/staking_manager.py optimize --live

# Layer 3: Yield strategy
python monitoring/staking_manager.py yield --live
```

---

## Key Patterns

### Environment Variable Loading
All monitoring scripts load `.env` before execution.

### Audit Logging
All actions write JSONL to `user_data/logs/`:
- `staking.log`
- `reserve-rebalance.log`
- `auto-rebalance.log`

### Dry-Run by Default
Every script with `--live` flag defaults to dry-run. Live requires explicit `--live`.
