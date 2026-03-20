# Multi-Exchange Pair Expansion Design

**Goal:** Expand BollingerBounce trading from 9 pairs on Binance.US to 25+ pairs across Binance.US and Kraken, with cross-exchange fee optimization.

**Context:** BollingerBounce is the only strategy that survived walk-forward validation (2/2 windows profitable). Rather than finding new strategies, maximize this edge by trading more pairs on more exchanges.

---

## Track 1: Binance.US Pair Expansion (immediate)

**Current:** 9 static pairs (spot-top10, MATIC inactive)
**Target:** Top 25 by 24h volume, dynamically ranked

**Pairlist config:** `config/pairlist/spot-top25-volume.json`
- `VolumePairList` provider, top 25 by `quoteVolume`
- Blacklist stablecoins: USDC, DAI, USD1, PAXG, .*UP, .*DOWN
- `min_value: 3000` (minimum 24h USDT volume)
- `refresh_period: 86400` (re-rank daily)

**Validation pipeline:**
1. Download 15m data for ~30 candidate pairs (covers rotation)
2. Backtest BollingerBounce per-pair individually
3. Identify which pairs have positive out-of-sample returns
4. Create curated static pairlist from winners (for paper trading stability)
5. Update paper trader to use expanded pairlist

---

## Track 2: Kraken Integration (requires API key setup)

**Prerequisites:** User generates Kraken API keys (read + trade), stores via `secrets set`

**Steps:**
1. Add API keys: `secrets set KRAKEN_API_KEY`, `secrets set KRAKEN_SECRET`
2. Inject: `secrets inject money-printer`
3. Download Kraken 15m data for top pairs
4. Backtest BollingerBounce on Kraken data (fee adjustment: 0.16%/0.26%)
5. Separate Freqtrade instance: `run-paper.sh start BollingerBounceStrategy kraken starter`
6. Separate SQLite DB, PID file, log file per exchange (existing pattern)

**Fee impact:** Kraken's higher fees (0.16%/0.26% vs 0.1%/0.1%) will reduce per-trade profit. Backtest will reveal if BB's edge survives the fee difference. Kraken may compensate with tighter spreads on certain pairs.

**Kraken-exclusive pairs:** XMR/USDT (not on Binance.US), plus potentially different volume profile.

---

## Track 3: Cross-Exchange Optimization (after Track 1+2)

**Venue-aware execution:** Before entering a BB trade, check the same pair's price on both exchanges. Route to whichever has the better ask price.

**Fee-aware routing:** Factor in fee difference. Binance.US is cheaper by default (0.1% vs 0.16-0.26%), but Kraken may have tighter spreads on specific pairs.

**Implementation:** Custom `confirm_trade_entry` method in BollingerBounceStrategy that:
1. Queries `UnifiedPriceFetcher` for the pair's price on all configured exchanges
2. Calculates effective cost (price + fees) per venue
3. Only confirms if current venue is optimal (or within tolerance)

**Arbitrage detection:** The existing `UnifiedPriceFetcher` already merges CEX tickers. Cross-exchange price differences on the same pair = natural arb opportunities that BB's mean-reversion entries may capture.

---

## What We're NOT Doing

- No VPN / regular Binance (US persons blocked from international platform)
- No DEX trading execution (monitoring only via existing arb infra)
- No new strategies — only BollingerBounce on expanded pairs/exchanges
- No Bybit (similar volume to Binance.US, adds complexity without much benefit)

---

## Success Criteria

- Track 1: BB profitable on 15+ pairs (up from 9) on Binance.US
- Track 2: BB profitable on 5+ pairs on Kraken
- Track 3: Cross-exchange routing reduces average trade cost by 0.05%+
