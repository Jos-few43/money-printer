# Arbitrage Tracker Design

## Goal

Add cross-exchange and triangular arbitrage opportunity tracking to money-printer. Monitor price differences across Binance.US, Bybit, and Kraken. Log opportunities, alert via Telegram, and generate Freqtrade entry signals for paper trading. Architecture supports future auto-execution.

## Approach

**Approach A: Freqtrade Strategy with External Price Feed**

A new `ArbitrageStrategy` runs inside Freqtrade on a 1-minute candle interval. Each candle, it fetches tickers from all 3 exchanges via CCXT and calculates profitable spreads after fees. Runs within existing Freqtrade infrastructure (paper trading, SQLite, Telegram, config composition).

> **Fallback:** If 1-minute polling proves too slow to capture real opportunities, migrate to **Approach B** — a standalone daemon polling every 5-10 seconds with its own SQLite DB and Telegram alerts, decoupled from Freqtrade.

## Components

### 1. ArbitrageStrategy (`strategies/crypto/ArbitrageStrategy.py`)

A Freqtrade `IStrategy` subclass on `timeframe = "1m"`.

**Cross-exchange detection:**
- Each candle, fetch tickers from all 3 exchanges using CCXT (`fetchTickers`)
- For each pair present on 2+ exchanges, calculate:
  - `spread = (bid_exchange_A - ask_exchange_B) / ask_exchange_B`
  - Deduct fees from both sides (maker + taker)
  - Deduct estimated slippage (configurable, default 0.05%)
- Log any net-positive spread to CSV

**Triangular detection:**
- On the home exchange, scan predefined triangular paths:
  - `USDT → BTC → ETH → USDT`
  - `USDT → BTC → SOL → USDT`
  - `USDT → ETH → LINK → USDT`
  - (and other combinations from the monitored pairs)
- For each path, multiply ask/bid prices through the cycle
- If `product > 1.0 + total_fees`, log as opportunity

**Entry signals:**
- When a cross-exchange opportunity exceeds `min_spread_pct` (default 0.3%), generate an entry signal on the buy-side exchange
- For triangular, signal entry on the first leg
- Entry tag includes the arb type and route (e.g., `arb_cross_BTC_binanceus_bybit`)

**Hyperopt parameters:**
- `min_spread_pct`: DecimalParameter(0.1, 1.0, default=0.3) — minimum net spread to signal
- `min_volume_usd`: IntParameter(1000, 100000, default=10000) — minimum 24h volume filter
- `slippage_pct`: DecimalParameter(0.01, 0.2, default=0.05) — estimated slippage per trade

### 2. Exchange Price Fetcher (`arbitrage/price_fetcher.py`)

Standalone module that wraps CCXT for multi-exchange price fetching:

```python
class PriceFetcher:
    def __init__(self, exchanges: list[str]):
        # Initialize CCXT instances (no API keys needed for public data)

    def fetch_all_tickers(self, pairs: list[str]) -> dict:
        # Returns {exchange: {pair: {bid, ask, volume, timestamp}}}

    def get_cross_exchange_spreads(self, pairs) -> list[ArbOpportunity]:
        # Calculate all profitable cross-exchange spreads

    def get_triangular_opportunities(self, exchange, base_currency="USDT") -> list[ArbOpportunity]:
        # Scan triangular paths on a single exchange
```

Separated from the strategy so it can be reused by a standalone daemon (Approach B fallback).

### 3. Opportunity Logger (`arbitrage/logger.py`)

Writes opportunities to CSV and SQLite:

```
timestamp, type, route, spread_pct, net_profit_pct, volume_usd, exchange_a, exchange_b
```

Also sends Telegram alerts for opportunities above threshold.

### 4. Config (`config/pairlist/arb-monitor.json`)

```json
{
    "stake_currency": "USDT",
    "exchange": {
        "pair_whitelist": ["BTC/USDT", "ETH/USDT", "SOL/USDT", ...],
        "pair_blacklist": []
    },
    "pairlists": [{"method": "StaticPairList"}]
}
```

Uses the same pairs as spot-top10 — already validated on all exchanges.

### 5. Launch Script (`scripts/run-arb-monitor.sh`)

```bash
bash scripts/run-arb-monitor.sh [exchange] [tier]
# Launches ArbitrageStrategy on the specified exchange in dry-run mode
```

## Data Flow

```
Every 1m candle:
  ArbitrageStrategy.populate_indicators()
    → PriceFetcher.fetch_all_tickers() [CCXT to 3 exchanges]
    → Calculate cross-exchange spreads (fee-adjusted)
    → Calculate triangular opportunities (fee-adjusted)
    → Log to CSV + SQLite
    → Alert via Telegram (if above threshold)
    → Return indicators to Freqtrade

  ArbitrageStrategy.populate_entry_trend()
    → Signal entry if spread > min_spread_pct
    → Tag with arb type and route
```

## Fee Model

| Exchange | Maker | Taker |
|---|---|---|
| Binance.US | 0.10% | 0.10% |
| Bybit | 0.10% | 0.10% |
| Kraken | 0.16% | 0.26% |

Cross-exchange arb requires one buy (taker) + one sell (taker) = ~0.20-0.36% in fees.
Triangular arb requires 3 trades = ~0.30-0.78% in fees.

Minimum profitable spreads:
- Cross-exchange: >0.3% (after fees + slippage)
- Triangular: >0.9% (after fees + slippage)

## Error Handling

- CCXT timeouts: skip that exchange for the current candle, log warning
- Rate limits: use CCXT's built-in rate limiter, back off on 429s
- Stale prices: discard tickers older than 30 seconds
- Missing pairs: skip pairs not available on an exchange (e.g., XMR on Binance.US)

## Testing

- Backtest with historical data won't work (no cross-exchange data in Freqtrade's data store)
- Paper trading is the primary validation method
- Unit tests for spread calculation and fee deduction logic
- Integration test: run for 1 hour, verify CSV output and Telegram alerts

## Future: Auto-Execution (Phase 2)

When ready to auto-execute:
1. Add API keys to exchange configs
2. Add `auto_execute` BooleanParameter to strategy
3. Use Freqtrade's order placement for the home exchange
4. Use CCXT directly for the counter-exchange leg
5. Add balance checks and position limits

## Future: Approach B Fallback

If 1-minute candle polling misses too many opportunities:
1. Extract `PriceFetcher` into a standalone daemon (`arbitrage/daemon.py`)
2. Poll every 5-10 seconds using async CCXT
3. Write to shared SQLite DB
4. Send Telegram alerts independently
5. Optionally trigger Freqtrade via webhook for execution
