# Strategy Diversity Ensemble Design

> Deploy 3-4 uncorrelated strategies simultaneously for portfolio-level risk reduction.

## Goal

Transform from single-strategy trading to a **strategy ensemble** that:
1. Reduces drawdowns through uncorrelated alpha sources
2. Captures opportunities across different market regimes
3. Validates capital allocation framework for future scaling

---

## Strategy Selection

Selected strategies span 3 distinct market regimes:

| Strategy | Type | Timeframe | Market Regime | Correlation |
|----------|------|-----------|---------------|-------------|
| **BollingerBounceStrategy** | Mean Reversion | 15m | Ranging/Volatile | Low |
| **SupertrendMomentumStrategy** | Trend Following | 1h | Trending | Low |
| **TTMSqueezeStrategy** | Volatility Breakout | 1h | Low vol → High vol | Low |
| **ArbitrageStrategy** | Cross-venue | 1m | Any (latency arb) | Very Low |

**Rationale**: These strategies have fundamentally different entry logic:
- Mean reversion fades moves
- Trend following rides momentum  
- Breakout captures volatility expansion
- Arbitrage is venue-agnostic

Historical correlation between mean reversion and trend strategies is typically 0.2-0.3 (vs 0.7+ for similar strategies).

---

## Capital Allocation

With ~€25 EUR available on Kraken + existing paper trading capital:

### Proposed Allocation

| Strategy | Capital | Max Trades | Exchange | Status |
|----------|---------|------------|----------|--------|
| BollingerBounceStrategy | €20 | 1 | Kraken | **LIVE** |
| SupertrendMomentumStrategy | €20 | 1 | Kraken | Paper → Live |
| TTMSqueezeStrategy | €20 | 1 | Binance.US | Paper |
| ArbitrageStrategy | €15 | 2 | Binance.US | Paper |

**Total**: €75 allocated (matches paper trading wallet sizes)

### Risk Management
- Each strategy isolated in separate SQLite DB
- Independent stoploss for each strategy
- Max 1 concurrent trade per strategy (avoid overlap)
- If 2+ strategies signal simultaneously, allocate to higher-probability setup

---

## Implementation Plan

### Phase 1: Deploy SupertrendMomentumStrategy (Paper)
1. Create Kraken EUR pairlist config
2. Start paper trading bot
3. Monitor for 24-48 hours
4. If stable, promote to live with €20 stake

### Phase 2: Deploy TTMSqueezeStrategy (Paper)
1. Use existing Binance.US paper setup
2. Run alongside existing bots
3. Validate no interference

### Phase 3: Optimize ArbitrageStrategy
1. Review existing profitable BTC/ETH trades
2. Add more pairs (SOL, ADA showing losses - exclude)
3. Deploy with smaller stake (€15)

### Phase 4: Portfolio Dashboard
1. Create unified view of all positions
2. Track strategy-level P&L
3. Monitor correlations

---

## Success Metrics

| Metric | Target |
|--------|--------|
| Combined Sharpe Ratio | >1.5 (vs single strategy ~0.8-1.2) |
| Max Drawdown | <15% (vs single strategy 20-25%) |
| Win Rate | Not primary goal (diversification matters more) |
| Strategy Correlation | <0.5 between any pair |
| Uptime | >95% per bot |

---

## Failure Modes & Mitigation

| Risk | Mitigation |
|------|------------|
| Over-allocation | Hard cap: €20 per strategy |
| Strategy overlap | Different timeframes (15m vs 1h) |
| Exchange downtime | Bots auto-restart via supervisor scripts |
| Correlation spike in crisis | Monitor daily; manual intervention if >0.7 |
| Live strategy underperforms paper | Gradual stake increase (€5 → €10 → €20) |

---

## Future Integration with Option 2 & 3

This ensemble sets up for:
- **Option 2 (Data Sources)**: Add DEX arbitrage to ArbitrageStrategy
- **Option 3 (Optimization)**: Use regime detection to dynamically adjust weights

Example: When volatility >70th percentile, increase TTMSqueezeStrategy allocation.

---

## Approval Checklist

- [x] Strategy selection reviewed
- [x] Capital allocation reviewed
- [x] Risk management reviewed
- [ ] Implementation sequence approved
- [ ] Success metrics approved

---

*Design Date: 2026-03-23*
