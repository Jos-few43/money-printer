# arbitrage/AGENTS.md

## Arbitrage Subsystem Guide

**Directory:** `/var/home/yish/PROJECTz/money-printer/arbitrage/`  
**Purpose:** Cross-exchange and DEX arbitrage monitoring

---

## Overview

The arbitrage module provides price fetching and spread detection across CEX and DEX venues.

```
arbitrage/
├── price_fetcher.py       # CEX price fetching via CCXT
├── dex_price_fetcher.py   # DEX orchestration
├── unified_fetcher.py     # Merged CEX+DEX interface
├── pair_mapping.py        # Token/venue normalization
├── scanner.py            # Standalone scan loop
├── dex/
│   ├── uniswap.py        # Uniswap V3 Quoter
│   └── jupiter.py        # Jupiter Price API
```

---

## Core Classes

### PriceFetcher

CEX price fetching with spread detection:

```python
from arbitrage.price_fetcher import PriceFetcher, ArbOpportunity, EXCHANGE_FEES

fetcher = PriceFetcher(
    exchanges=["binanceus", "kraken"],
    slippage_pct=0.05,
)
tickers = fetcher.fetch_all_tickers(["BTC/USDT", "ETH/USDT"])
opps = fetcher.get_cross_exchange_spreads(tickers, min_volume_usd=10000)
```

**Exchange Fees:**
```python
EXCHANGE_FEES = {
    "binanceus": {"maker": 0.001, "taker": 0.001},
    "kraken": {"maker": 0.0016, "taker": 0.0026},
    "coinbase": {"maker": 0.005, "taker": 0.006},
}
```

### DexPriceFetcher

Multi-chain DEX fetcher:

```python
from arbitrage.dex_price_fetcher import DexPriceFetcher

fetcher = DexPriceFetcher(
    chains=["solana", "ethereum", "base"],
    rpc_config={...}
)
tickers = fetcher.fetch_all_tickers(["BTC/USDT", "ETH/USDT"])
```

### UnifiedPriceFetcher

Merged CEX + DEX with gas-aware fee model:

```python
from arbitrage.unified_fetcher import UnifiedPriceFetcher

unified = UnifiedPriceFetcher(
    cex_fetcher=PriceFetcher(["binanceus", "kraken"]),
    dex_fetcher=DexPriceFetcher(["solana"], rpc_config),
    slippage_pct=0.05,
)

tickers = unified.fetch_all_tickers(["BTC/USDT", "ETH/USDT"])
opps = unified.get_all_spreads(tickers, min_volume_usd=10000, trade_size_usd=1000)
```

---

## DEX Integration

### UniswapFetcher

```python
from arbitrage.dex.uniswap import UniswapFetcher

uni = UniswapFetcher(
    chain="ethereum",
    rpc_url="https://eth.mainnet.example.com/...",
    quoter_address="0x61fFE014bA17989E743c5F6cB21bF9697530B21e",
)
tickers = uni.fetch_tickers(["BTC/USDT", "ETH/USDT"])
```

### JupiterFetcher

```python
from arbitrage.dex.jupiter import JupiterFetcher

jup = JupiterFetcher(
    api_url="https://api.jup.ag/price/v3",
    api_key="",
)
tickers = jup.fetch_tickers(["BTC/USDT", "ETH/USDT"])
```

---

## Pair Normalization

```python
from arbitrage.pair_mapping import DEX_PAIR_MAP, TOKEN_ALIASES, normalize_dex_pair

TOKEN_ALIASES = {
    "WBTC": "BTC", "cbBTC": "BTC", "WETH": "ETH",
    "USDC": "USDT", "USDC.e": "USDT",
}

normalize_dex_pair("WBTC/USDC")  # → "BTC/USDT"
```

---

## Config Requirements

**File:** `config/dex/rpc-endpoints.json`

```json
{
    "ethereum": {
        "rpc_url": "",
        "quoter_address": "0x61fFE014bA17989E743c5F6cB21bF9697530B21e",
        "chain_id": 1
    },
    "base": {
        "rpc_url": "",
        "quoter_address": "0x3d4e44Eb1374240CE5F1B871ab261CD16335B76a",
        "chain_id": 8453
    },
    "solana": {
        "jupiter_api_url": "https://api.jup.ag/price/v3",
        "api_key": ""
    }
}
```

---

## ArbitrageStrategy Pattern

The strategy is a **monitor**, not an executor:

```python
class ArbitrageStrategy(IStrategy):
    timeframe = "5m"
    minimal_roi = {"0": 0.01, "60": 0}
    stoploss = -0.02

    min_spread_pct = DecimalParameter(0.1, 1.0, default=0.3)
    min_volume_usd = IntParameter(1000, 100000, default=10000)

    def populate_indicators(self, dataframe, metadata):
        # Fetch all tickers, compute spreads
        # Log opportunities via OpportunityLogger
        # Set dataframe["arb_best_net_pct"] = best_net_pct
        return dataframe

    def populate_entry_trend(self, dataframe, metadata):
        # Signal entry when arb_best_net_pct >= min_spread_pct
        pass

    def populate_exit_trend(self, dataframe, metadata):
        # Always return empty
        return dataframe
```

---

## Import Patterns

### From within arbitrage/

```python
from arbitrage.price_fetcher import PriceFetcher, ArbOpportunity, EXCHANGE_FEES
from arbitrage.pair_mapping import DEX_PAIR_MAP, normalize_dex_pair
```

### From strategies/

```python
from arbitrage.price_fetcher import PriceFetcher
from arbitrage.dex_price_fetcher import DexPriceFetcher
from arbitrage.unified_fetcher import UnifiedPriceFetcher
from arbitrage.logger import OpportunityLogger
```

---

## Quick Reference

**Add a new CEX:** Add to `EXCHANGE_FEES` in `price_fetcher.py`

**Add a new DEX:**
1. Create `arbitrage/dex/{newdex}.py` with `fetch_tickers()` method
2. Add entries to `DEX_PAIR_MAP` in `pair_mapping.py`
3. Register in `DexPriceFetcher.__init__`
4. Add to `config/dex/rpc-endpoints.json`

**Run scanner:**
```bash
python -m arbitrage.scanner
```
