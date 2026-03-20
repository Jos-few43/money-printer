# Kraken Staking Manager Design

**Goal:** Auto-stake idle Kraken balances across all 27 stakeable assets (64 strategies, up to 18.78% APR), with intelligent flex/bonded splitting and optional yield portfolio construction.

**Context:** Kraken's Earn API provides staking for 27 assets. The project already has reserve-rebalance for XMR accumulation but no staking code. User has ATOM and other assets to move to Kraken for higher yields.

---

## Architecture

Single Python module with bash wrapper, following the reserve-rebalance pattern.

```
scripts/run-staking.sh              <- bash wrapper (venv, .env)
  └── monitoring/staking_manager.py
        ├── query_balances()         <- free + staked per asset
        ├── query_strategies()       <- all 64 staking options + APRs
        ├── query_allocations()      <- current staking positions
        ├── stake_idle()             <- Layer 1: flex-stake idle balances
        ├── optimize_locks()         <- Layer 2: flex→bonded for inactive
        └── yield_portfolio()        <- Layer 3: buy + stake high-yield
```

**Config:** `config/staking/staking.json`
**Logs:** `user_data/logs/staking.log` (JSON-line audit trail)

---

## Three Layers

### Layer 1: Stake Idle Balances
- Query Kraken spot balances, current allocations, available strategies
- Any idle balance above minimum → allocate to flex staking
- Keep 5% liquid buffer per asset
- Immediate value, no trade history needed

### Layer 2: Smart Flex/Bonded Split
- Read trade SQLite DBs for per-asset last-trade date
- Assets not traded in 30+ days → deallocate flex, reallocate to bonded (2x APR)
- Assets traded recently → keep flex (instant unstake)
- Configurable threshold: `inactive_days_for_bonded: 30`

### Layer 3: Yield Portfolio
- Rank all strategies by APR
- Allocate configurable % of USDT to buy top-N yield assets
- Buy via market order, immediately stake
- Monthly rebalance

---

## CLI Interface

```bash
bash scripts/run-staking.sh status          # balances + staking positions
bash scripts/run-staking.sh stake           # dry-run: what would be staked
bash scripts/run-staking.sh stake --live    # execute staking
bash scripts/run-staking.sh optimize        # dry-run: flex→bonded recommendations
bash scripts/run-staking.sh optimize --live
bash scripts/run-staking.sh yield           # dry-run: buy + stake recommendations
bash scripts/run-staking.sh yield --live
```

---

## Config

`config/staking/staking.json`:
```json
{
    "exchange": "kraken",
    "liquid_buffer_pct": 5,
    "inactive_days_for_bonded": 30,
    "yield_allocation_pct": 10,
    "yield_top_n": 5,
    "yield_rebalance_days": 30,
    "min_stake_usdt_value": 1.0,
    "excluded_assets": [],
    "prefer_bonded": false
}
```

---

## Safety

- Dry-run by default — `--live` required for any mutation
- Never unstake bonded positions (7-day lock respected)
- 5% liquid buffer per asset
- Minimum stake threshold (skip dust)
- JSON audit log for all operations

---

## Future Expansion

- Layer 4: Futures hedging for bonded positions
- Multi-exchange staking (if other exchanges add Earn APIs)
- XMR multi-quote staking (XMR/USD, XMR/EUR instances)

---

## What We're NOT Doing

- No DeFi/on-chain staking (CEX only)
- No validator node operation
- No leverage on staked assets
- No futures hedging (future layer)
