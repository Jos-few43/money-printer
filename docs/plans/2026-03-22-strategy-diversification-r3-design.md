# Strategy Diversification Round 3 — Mean Reversion Focus

> Design doc — 2026-03-22

## Context

Rounds 1 and 2 tested 8 strategies across trend-following, momentum, breakout, and mean-reversion approaches. Only BollingerBounce (15m Bollinger Band mean reversion) passed walk-forward validation. All trend-following and breakout strategies failed with sub-40% win rates.

**Key finding:** Mean reversion works in crypto spot markets. Trend-following doesn't (on these timeframes, with these fees).

## Approach

Build 3 new strategies, all rooted in mean reversion but differentiated by entry filter, timeframe, or volatility regime. Goal: low correlation to BollingerBounce (<0.5 trade overlap) so the portfolio diversifies risk.

## Strategy A: RSIBBStrategy

**Concept:** RSI + Bollinger Band mean reversion. Adds RSI momentum confirmation to BB's band-touch entry, filtering out "falling knife" scenarios.

- **Timeframe:** 15m
- **Entry:** RSI(14) < oversold + close < lower BB(20, 2.0) + volume > volume_sma(20)
- **Exit:** RSI crosses above neutral or close > upper BB
- **Expected correlation to BB:** ~0.5
- **Hypothesis:** RSI filter reduces false entries → higher win rate, fewer trades

## Strategy B: MTFStrategy

**Concept:** Multi-timeframe regime filter. Uses 4h EMA trend to only take 15m mean-reversion entries aligned with the macro trend.

- **Timeframes:** 4h (trend) + 15m (entry)
- **Entry:** 4h EMA(21) slope > 0 AND price > EMA(50) AND 15m BB bounce + RSI < 35
- **Exit:** RSI > 55 or close > middle BB or 4h trend flips bearish
- **Expected correlation to BB:** ~0.3
- **Hypothesis:** Regime filter reduces drawdown during downtrends at cost of fewer trades

## Strategy C: SqueezeRevStrategy

**Concept:** Mean reversion during volatility compression. Inverts failed TTMSqueeze logic — trades the calm (squeeze active), exits when the storm hits (squeeze releases).

- **Timeframe:** 1h
- **Entry:** BB inside KC (squeeze active) AND close < lower BB AND RSI < 40
- **Exit:** Squeeze releases OR close > upper BB OR RSI > 65
- **Expected correlation to BB:** ~0.2
- **Hypothesis:** Different volatility regime than BB → genuine diversification

## Validation Pipeline

Each strategy follows the same pipeline:
1. Implement as Freqtrade IStrategy v3 with hyperopt parameters
2. 300-epoch hyperopt on 6mo data (SharpeHyperOptLoss)
3. Walk-forward validation: 3-window rolling (3mo train / 1mo test), pass = ≥2/3 profitable
4. Paper trading ≥2 weeks before considering live
5. Correlation analysis vs BollingerBounce (target: <30% trade overlap for portfolio strategies)

## Success Criteria

- At least 1 of 3 strategies passes walk-forward validation
- Passing strategy has <50% trade overlap with BollingerBounce
- Combined portfolio (BB + new strategy) shows lower max drawdown than BB alone

## GitHub Tracking

- **Milestone:** v0.2: Strategy Diversification (target 2026-04-15)
- **Issues:** #3-#18 (design, implement, validate for each strategy + supporting infrastructure)
- **Labels:** type:strategy, type:research, component:hyperopt, component:backtest, status:design/ready/blocked/validating
