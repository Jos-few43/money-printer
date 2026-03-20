# Strategy Diversification Round 2 — Design

**Goal:** Build robust diversification strategies that survive walk-forward validation, covering different signal types, timeframes, and market regimes.

**Context:** Round 1 produced 3 strategies — only BollingerBounce survived walk-forward. DonchianBreakout overfitted (+19% hyperopt, 1/3 walk-forward). SupertrendMomentum failed hyperopt (-29%). EMATrend was marginal (paper trading to gather data).

**Lesson learned:** Strategies need structural robustness (why the signal works), not just parameter tuning. Moderate trade frequency (15-50/month) walk-forwards better than extremes.

---

## Track 1: TTM Squeeze Momentum (BUILD NOW)

**Strategy:** `TTMSqueezeStrategy` | **Timeframe:** 1h | **Type:** Volatility compression breakout

**Core concept:** When Bollinger Bands contract inside Keltner Channels, volatility is compressing. The first candle where BB expands back outside KC (squeeze releases) with positive momentum is a high-probability breakout entry.

**Entry signals:**
1. Squeeze was active (BB inside KC) on previous candle (`SQZ_ON.shift(1) == 1`)
2. Squeeze releases this candle (`SQZ_OFF == 1`)
3. Momentum histogram (`SQZ` column from `pandas_ta.squeeze(lazybear=True)`) is positive
4. Momentum is rising (`SQZ > SQZ.shift(1)`)

**Exit signals:**
- Momentum histogram crosses below zero
- OR ROI table / trailing stop

**Hyperopt parameters:**
- `buy_bb_length`: IntParameter(15, 25, default=20)
- `buy_kc_scalar`: DecimalParameter(1.0, 2.0, default=1.5, decimals=1)
- `buy_mom_length`: IntParameter(8, 16, default=12)
- ROI, stoploss, trailing (standard spaces)

**Implementation:** Uses `pandas_ta.squeeze(lazybear=True)` — returns SQZ (momentum), SQZ_ON, SQZ_OFF columns. All computation in `populate_indicators`, signals in `populate_entry/exit_trend`.

**Expected trades:** 20-35/month on 10 pairs | **BB correlation:** ~0.2

---

## Track 2: Volatility-Adjusted Time-Series Momentum (PLAN NEXT)

**Strategy:** `VATSMStrategy` | **Timeframe:** 4h | **Type:** Trend-following momentum

**Core concept:** Rate-of-change normalized by realized volatility. Enters when normalized momentum exceeds threshold and has been positive for 2+ candles. ATR trailing stop for exits.

**Academic backing:** Huang et al. SSRN 4825389 (2024) — volume-weighted momentum Sharpe 2.17. Volatility normalization prevents momentum crashes.

**Entry:** `norm_mom = ROC(L) / rolling_std(20) > threshold AND norm_mom.shift(1) > 0`
**Exit:** ATR(14) trailing stop OR norm_mom crosses below 0

**Expected trades:** 15-25/month | **BB correlation:** ~0.0

---

## Track 3: CTI-Filtered Stochastic RSI Scalp (PLAN LATER)

**Strategy:** `CTIScalpStrategy` | **Timeframe:** 5m + 15m informative | **Type:** High-frequency mean reversion

**Core concept:** Stochastic RSI oversold cross filtered by Coral Trend Index exhaustion. Core pattern from NostalgiaForInfinity (4+ years live, 2.9k GitHub stars).

**Entry:** `StochRSI_K crosses above 20 AND CTI < -0.45 AND K > D`
**Exit:** ROI (1.5-2% target) OR StochRSI > 80

**Expected trades:** 60-100/month | **BB correlation:** ~0.35

---

## Portfolio After All 3 Tracks

| Strategy | Timeframe | Type | Market Regime | BB Correlation |
|----------|-----------|------|---------------|----------------|
| BollingerBounce | 15m | Mean reversion | Ranging | — |
| TTMSqueeze | 1h | Volatility breakout | Transitional | 0.2 |
| VATSM | 4h | Trend momentum | Trending | 0.0 |
| CTIScalp | 5m | High-freq reversion | Exhaustion | 0.35 |

**Validation pipeline per strategy:** Hyperopt (300 epochs) → Walk-forward (3 windows) → Paper trade (7+ days) → Live
