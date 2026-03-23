# Trading System Expansion Ideas

> Documenting future enhancement opportunities for collaborators.

## Current Status
- **Live**: 1 bot (BollingerBounceStrategy on Kraken EUR)
- **Paper**: 2 bots (RSIBBStrategy, BollingerBounceStrategy on Binance.US)
- **Strategies**: 14 implemented, varying performance
- **Exchanges**: Binance.US, Kraken, Coinbase

---

## Option 2: Data Sources + On-Chain Intelligence (BACKLOG)

**Goal**: Expand beyond CEX data for alpha generation

### Potential Data Sources
- [ ] **DEX Price Feeds**: Uniswap V3 (Ethereum), Jupiter (Solana)
  - Use existing arbitrage module infrastructure
  - DEX often leads CEX in price discovery by 1-3 blocks
  
- [ ] **On-Chain Metrics**:
  - Exchange inflow/outflow (Glassnode/IntoTheBlock API)
  - Whale wallet tracking (>1000 BTC movements)
  - Network velocity / active addresses
  
- [ ] **Funding Rate Arbitrage**:
  - Perpetual funding rates vs spot
  - Cross-exchange funding rate differences
  
- [ ] **Order Book Imbalance**:
  - Bid/ask ratio as leading indicator
  - Depth analysis for large order detection

### Implementation Notes
- Existing `arbitrage/` module has PriceFetcher, DexPriceFetcher stubs
- Coinbase integration recently added (March 2025) - can leverage for more venues
- Secrets management already supports Alchemy/Jupiter API keys

### Priority: MEDIUM
**Rationale**: High complexity, requires external data subscriptions. Best attempted after strategy diversity is stable.

---

## Option 3: Strategy Optimization Pipeline (BACKLOG)

**Goal**: Systematic, automated strategy improvement

### Components
- [ ] **Walk-Forward Optimization**:
  - Monthly re-optimization on rolling 90-day window
  - Prevent overfitting by testing on unseen data
  
- [ ] **Regime Detection**:
  - Classify market state: trending/mean-reverting/high-vol/low-vol
  - Switch strategy allocation based on detected regime
  
- [ ] **Position Sizing Optimization**:
  - Kelly criterion sizing based on recent win rate
  - Volatility-adjusted position sizing
  
- [ ] **Feature Engineering**:
  - Add market structure features (market breadth, correlations)
  - Cross-asset momentum signals

### Implementation Notes
- Freqtrade has built-in hyperopt (`freqtrade hyperopt`)
- Can extend with custom loss functions
- Consider integration with GPU (CuPy in finops-dev) for faster optimization

### Priority: MEDIUM-HIGH
**Rationale**: Important for long-term edge retention, but requires baseline portfolio first. Should implement after Option 1 is stable for 2-4 weeks.

---

## Current Focus: Option 1 (ACTIVE)

See `docs/plans/2026-03-23-strategy-diversity-design.md` for implementation details.

### Strategy Ensemble Plan
Run 3-4 uncorrelated strategies:
1. **Mean Reversion**: BollingerBounceStrategy (LIVE)
2. **Trend Following**: SupertrendMomentumStrategy or EMATrendStrategy
3. **Volatility Breakout**: SqueezeRevStrategy or TTMSqueezeStrategy
4. **Arbitrage**: ArbitrageStrategy (existing profitable trades on BTC/ETH)

### Why This First?
- Strategies already written
- Immediate diversification benefit
- Lower complexity than on-chain data
- Validates capital allocation framework

---

*Last Updated: 2026-03-23*
