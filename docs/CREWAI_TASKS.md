# CrewAI Delegation Tasks

This document contains specifications for tasks to be delegated to CrewAI agents.

## High Priority Tasks

### 1. Real-Time Monitoring Dashboard
**Goal:** Create a web-based dashboard for monitoring all trading bots in real-time.

**Requirements:**
- Streamlit-based dashboard (lightweight, Python-native)
- Display all 6 running bots with status, P&L, open trades
- Real-time price charts with entry/exit markers
- Alert panel for critical events
- Performance metrics (Sharpe, drawdown, win rate)
- Mobile-responsive design

**Files:**
- Create: `monitoring/dashboard.py`
- Create: `monitoring/static/style.css`
- Modify: `scripts/monitor-ensemble.sh` to launch dashboard

**Acceptance Criteria:**
- [ ] Dashboard shows all bots with live updates every 5 seconds
- [ ] P&L calculated from trade databases
- [ ] Charts show price action with trade markers
- [ ] Alert system displays warnings/errors
- [ ] Accessible at http://localhost:8501

---

### 2. Automated Backtesting Pipeline
**Goal:** Build a CI-style pipeline that runs backtests on all strategies automatically.

**Requirements:**
- Script to run backtests for all strategies in `strategies/crypto/`
- Generate HTML reports with performance metrics
- Compare results against baseline (BollingerBounceStrategy)
- Save results to `backtest_results/YYYY-MM-DD/`
- Email/Slack notification on completion

**Files:**
- Create: `scripts/run_all_backtests.py`
- Create: `scripts/generate_backtest_report.py`
- Create: `templates/backtest_report.html`
- Create: `config/backtest_config.json`

**Acceptance Criteria:**
- [ ] Runs backtests for all strategies automatically
- [ ] Generates HTML report with tables and charts
- [ ] Compares against baseline performance
- [ ] Saves historical results
- [ ] Runs via cron daily at 2 AM

---

### 3. Comprehensive Test Suite
**Goal:** Implement unit and integration tests for all modules.

**Requirements:**
- pytest-based test framework
- Unit tests for all strategies (mock data)
- Integration tests for exchange APIs (use vcr.py for recording)
- Tests for all expansion modules
- Coverage reporting (target: 80%)
- CI-ready configuration

**Files:**
- Create: `tests/unit/test_strategies.py`
- Create: `tests/unit/test_risk_management.py`
- Create: `tests/integration/test_exchanges.py`
- Create: `tests/conftest.py`
- Modify: `.gitignore` to exclude test artifacts

**Acceptance Criteria:**
- [ ] All strategies have unit tests with mock data
- [ ] Exchange API calls are mocked/vcr'd
- [ ] Risk management tests cover edge cases
- [ ] Coverage report generated
- [ ] Tests run via `pytest` command

---

## Medium Priority Tasks

### 4. Strategy Performance Attribution
**Goal:** Analyze which factors contribute to strategy returns.

**Requirements:**
- Attribute P&L to: market beta, momentum, mean reversion, etc.
- Calculate factor exposures for each strategy
- Generate attribution reports
- Identify alpha vs beta components
- Compare against benchmarks (buy & hold)

**Files:**
- Create: `analytics/attribution.py`
- Create: `scripts/calculate_attribution.py`
- Create: `reports/attribution_template.html`

**Acceptance Criteria:**
- [ ] Calculates factor exposures for each strategy
- [ ] Attributes returns to specific factors
- [ ] Generates visual attribution charts
- [ ] Saves reports to `reports/attribution/`

---

### 5. Automated Parameter Optimizer
**Goal:** Create a scheduler that runs hyperopt optimization continuously.

**Requirements:**
- Read strategy configs from `config/tiers/`
- Run hyperopt with specified search space
- Save best parameters to `config/optimized/`
- A/B test new params vs current (paper trading)
- Auto-promote winning params after 7 days

**Files:**
- Create: `optimization/optimizer.py`
- Create: `scripts/scheduled_optimization.py`
- Create: `config/optimization_schedule.json`

**Acceptance Criteria:**
- [ ] Runs hyperopt automatically per schedule
- [ ] Saves optimized parameters with timestamps
- [ ] A/B tests new vs old parameters
- [ ] Auto-promotes winners after validation period
- [ ] Runs via cron weekly

---

### 6. Circuit Breakers & Risk Kill Switches
**Goal:** Implement automated risk controls that stop trading under adverse conditions.

**Requirements:**
- Max drawdown circuit breaker (e.g., -10%)
- Daily loss limit (e.g., -5%)
- Volatility spike detection (VIX-like for crypto)
- Correlation breakdown detection
- Manual kill switch via API
- Auto-restart after cooldown period

**Files:**
- Create: `risk_management/circuit_breakers.py`
- Create: `scripts/kill_all_bots.py`
- Create: `scripts/resume_trading.py`
- Modify: All strategy configs to include circuit breaker settings

**Acceptance Criteria:**
- [ ] Monitors drawdown and stops at threshold
- [ ] Detects volatility spikes
- [ ] Kill switch works via API call
- [ ] Sends alerts when triggered
- [ ] Logs all circuit breaker events

---

### 7. Trade Journaling System
**Goal:** Comprehensive trade logging and analysis system.

**Requirements:**
- Log every trade with: entry/exit rationale, market conditions, emotions
- Screenshot charts at entry/exit (via headless browser)
- Tag trades with strategy, market regime, setup type
- Review and annotate past trades
- Calculate behavioral metrics (FOMO, revenge trading)

**Files:**
- Create: `journal/trade_journal.py`
- Create: `journal/models.py` (SQLAlchemy models)
- Create: `scripts/capture_chart_screenshots.py`
- Create: `cli/journal_cli.py`

**Acceptance Criteria:**
- [ ] Every trade logged with full context
- [ ] Screenshots captured automatically
- [ ] CLI tool for reviewing trades
- [ ] Behavioral analytics calculated
- [ ] Export to CSV/Excel

---

### 8. Automated Health Checks & Restart
**Goal:** Monitor bot health and automatically restart crashed bots.

**Requirements:**
- Health check endpoint for each bot (HTTP or file-based)
- Detect hung processes (no updates for X minutes)
- Auto-restart with exponential backoff
- Alert on repeated failures
- Maintain uptime statistics

**Files:**
- Create: `monitoring/health_check.py`
- Create: `systemd/freqtrade-health.service`
- Create: `scripts/restart_crashed_bots.py`
- Modify: All run scripts to include health endpoint

**Acceptance Criteria:**
- [ ] Detects crashed/hung bots within 5 minutes
- [ ] Auto-restarts with backoff
- [ ] Sends alert on failure
- [ ] Tracks uptime metrics
- [ ] Runs as systemd service

---

### 9. Market Regime Detection Automation
**Goal:** Automate the macro regime detection with real data feeds.

**Requirements:**
- Fetch Fed funds rate from FRED API
- Fetch Treasury yields from FRED
- Calculate yield curve spreads automatically
- Update regime classification hourly
- Store regime history in SQLite
- API endpoint for current regime

**Files:**
- Create: `data_feeds/fred_api.py`
- Create: `scripts/update_regime_data.py`
- Modify: `macro_indicators/regime.py` to use real data
- Create: `api/regime_api.py` (FastAPI)

**Acceptance Criteria:**
- [ ] Fetches real Fed rate and yields
- [ ] Calculates regime automatically
- [ ] Updates hourly via cron
- [ ] API serves current regime
- [ ] Historical data stored

---

## Low Priority Tasks

### 10. Docker Containerization
**Goal:** Containerize all components for easy deployment.

**Requirements:**
- Dockerfile for freqtrade bots
- Dockerfile for monitoring dashboard
- Docker Compose for full stack
- Environment variable configuration
- Volume mounts for data persistence

**Files:**
- Create: `Dockerfile`
- Create: `docker-compose.yml`
- Create: `.dockerignore`
- Create: `docker/entrypoint.sh`

**Acceptance Criteria:**
- [ ] All services run in containers
- [ ] Data persisted via volumes
- [ ] Single `docker-compose up` starts everything
- [ ] Environment variables for config

---

### 11. CI/CD Pipeline
**Goal:** GitHub Actions for testing and deployment.

**Requirements:**
- Run tests on PR
- Lint code with flake8/black
- Build Docker images
- Deploy to staging on merge
- Tag releases

**Files:**
- Create: `.github/workflows/test.yml`
- Create: `.github/workflows/deploy.yml`
- Create: `.github/workflows/release.yml`

**Acceptance Criteria:**
- [ ] Tests run on every PR
- [ ] Code is linted
- [ ] Docker images built and pushed
- [ ] Staging deployment automated

---

### 12. Multi-Exchange Arbitrage Scanner
**Goal:** Real-time arbitrage opportunity detection across exchanges.

**Requirements:**
- Monitor prices on Kraken, Binance.US, Coinbase
- Calculate arbitrage with fees
- Latency estimation
- Alert on opportunities > 0.5%
- Paper trade execution logging

**Files:**
- Create: `arbitrage/scanner.py`
- Create: `scripts/run_arb_scanner.py`
- Create: `config/arbitrage_pairs.json`

**Acceptance Criteria:**
- [ ] Scans 3+ exchanges in real-time
- [ ] Calculates profit after fees
- [ ] Alerts on opportunities
- [ ] Logs paper trades

---

### 13. ML Price Prediction Pipeline
**Goal:** Train ML models to predict price movements.

**Requirements:**
- Feature engineering from price/volume/on-chain
- Train XGBoost/LightGBM models
- Backtest predictions
- Integrate as strategy signal
- Retrain pipeline weekly

**Files:**
- Create: `ml_pipeline/training.py`
- Create: `ml_pipeline/features.py`
- Create: `strategies/crypto/MLPredictionStrategy.py`
- Create: `scripts/retrain_models.py`

**Acceptance Criteria:**
- [ ] Generates features from multiple sources
- [ ] Trains model with validation
- [ ] Backtests prediction accuracy
- [ ] Integrates into strategy
- [ ] Retrains automatically

---

### 14. Options Strategies Module
**Goal:** Implement options trading strategies (for Deribit).

**Requirements:**
- Options pricing (Black-Scholes)
- Greeks calculation
- Protective put strategy
- Straddle/strangle strategies
- Covered call strategy
- Risk graphs

**Files:**
- Create: `options/pricing.py`
- Create: `options/greeks.py`
- Create: `strategies/options/ProtectivePutStrategy.py`
- Create: `strategies/options/StraddleStrategy.py`

**Acceptance Criteria:**
- [ ] Prices options correctly
- [ ] Calculates all Greeks
- [ ] Implements 3+ strategies
- [ ] Shows risk/reward graphs

---

### 15. Social Sentiment Aggregation
**Goal:** Aggregate sentiment from Twitter/Reddit for crypto.

**Requirements:**
- Twitter API v2 integration
- Reddit API integration
- Sentiment scoring with Vader/TextBlob
- Keyword tracking (BTC, ETH, etc.)
- Trending topics detection
- Store in SQLite for analysis

**Files:**
- Create: `sentiment/twitter_client.py`
- Create: `sentiment/reddit_client.py`
- Create: `sentiment/aggregator.py`
- Create: `scripts/collect_social_data.py`

**Acceptance Criteria:**
- [ ] Collects tweets with crypto keywords
- [ ] Collects Reddit posts from r/cryptocurrency
- [ ] Scores sentiment accurately
- [ ] Stores historical data
- [ ] API for current sentiment

---

## Task Delegation Format

When delegating to CrewAI, use this format:

```
TASK: [Task Name]
GOAL: [One sentence description]
REQUIREMENTS:
- [Requirement 1]
- [Requirement 2]
FILES:
- Create: [file path]
- Modify: [file path]
ACCEPTANCE: [List of criteria]
PRIORITY: [high/medium/low]
```

## Current Status

**Completed:** 20 expansion modules, 10 strategies
**In Progress:** Walk-forward optimization (waiting for data download)
**Next:** Delegate above tasks to CrewAI agents

**Repository:** https://github.com/Jos-few43/money-printer
