# Strategy Expansion Design

**Goal:** Add 3 new trading strategies to diversify by technique against BollingerBounceStrategy (mean-reversion). Each strategy targets a different market regime.

**Approach:** Sequential build-validate-deploy. Separate Freqtrade instances per strategy. Same exchange (binanceus), tier (starter/$316), and pairlist (spot-top10).

## Strategy Lineup

| # | Strategy | Timeframe | Technique | Anti-correlation to BB |
|---|---|---|---|---|
| 1 | EMATrendStrategy | 1h | EMA crossover + ADX filter | HIGH — profits in trends |
| 2 | DonchianBreakoutStrategy | 4h | Channel breakout + volume | HIGH — profits in breakouts |
| 3 | SupertrendMomentumStrategy | 1h | ATR-based Supertrend + RSI | HIGH — adapts to volatility |

## Strategy 1: EMATrendStrategy (1h)

Trend-following via EMA crossover with ADX strength filter.

**Entry:** Fast EMA crosses above Slow EMA, ADX > threshold, volume > 0.
**Exit:** Fast EMA crosses below Slow EMA, or ADX drops below 20.

Hyperopt parameters:
- `buy_fast_ema` (5-15), `buy_slow_ema` (15-50), `buy_adx_threshold` (20-35)
- Standard ROI/stoploss/trailing spaces

## Strategy 2: DonchianBreakoutStrategy (4h)

Channel breakout — buy when price breaks above N-period high.

**Entry:** Close > highest high of N periods, ADX > threshold, volume > 1.5x average.
**Exit:** Close < lowest low of M periods (shorter exit channel), or trailing stop.

Hyperopt parameters:
- `buy_channel_length` (10-30), `sell_channel_length` (5-15)
- `buy_adx_threshold` (15-30), `buy_volume_factor` (1.0-3.0)

## Strategy 3: SupertrendMomentumStrategy (1h)

ATR-based Supertrend indicator with RSI momentum confirmation.

**Entry:** Price crosses above Supertrend line, RSI > threshold, volume > 0.
**Exit:** Price crosses below Supertrend line, or RSI < exit threshold.

Hyperopt parameters:
- `buy_supertrend_period` (7-20), `buy_supertrend_multiplier` (1.5-4.0)
- `buy_rsi_threshold` (45-60), `sell_rsi_threshold` (30-45)

## Infrastructure Changes

### run-paper.sh: Multi-strategy support

Current PID/log files are hardcoded. Need strategy-specific files:
- PID: `user_data/.paper-${STRATEGY}.pid`
- Log: `user_data/paper-${STRATEGY}.log`

### Data download

Need 1h and 4h candle data for spot-top10 pairs. Run `download-data.sh` with appropriate timeframes.

### Deployment model

Each strategy runs as its own Freqtrade process with its own SQLite DB:
```
paper-EMATrendStrategy-binanceus.sqlite
paper-DonchianBreakoutStrategy-binanceus.sqlite
paper-SupertrendMomentumStrategy-binanceus.sqlite
```

## Validation Pipeline (per strategy)

1. Build `.py` strategy file
2. Download required timeframe data
3. Hyperopt — 300 epochs, SharpeHyperOptLoss
4. Walk-forward — 3 windows (3mo train / 1mo test / 1mo slide)
5. Paper trade — start if walk-forward passes (profitable in 2+ windows)

## Future Expansion (not built now)

### Track 2: Small-Cap Expansion
- Research Binance.US mid-cap pairs with sufficient volume (RNDR, INJ, FET, ARB, OP, SUI)
- Create `spot-midcap` pairlist
- Run winning strategies on mid-cap pairs

### Track 3: DEX Sniping
- On-chain new pool detection (Uniswap PoolCreated events, Raydium)
- Anti-rug-pull filters (liquidity lock, contract verification, honeypot detection)
- Fast execution via Jupiter swap API / Uniswap Router
- Standalone Python service, not Freqtrade
