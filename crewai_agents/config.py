from typing import List
from dataclasses import dataclass


@dataclass
class AgentConfig:
    """Configuration for a CrewAI agent"""

    name: str
    role: str
    goal: str
    backstory: str
    tools: List[str]
    allow_delegation: bool = True
    verbose: bool = True


@dataclass
class TaskConfig:
    """Configuration for a CrewAI task"""

    name: str
    description: str
    expected_output: str
    agent: str
    dependencies: List[str] = None
    priority: str = "medium"  # high, medium, low


# Define agents for money-printer trading system
AGENTS = {
    "backend_architect": AgentConfig(
        name="BackendArchitect",
        role="Senior Python Backend Developer",
        goal="Design and implement robust, scalable backend systems with comprehensive error handling",
        backstory="""You are an expert backend developer specializing in Python trading systems. 
        You have deep experience with FastAPI, async programming, database design, and financial systems. 
        You write clean, well-documented code with extensive error handling and logging.""",
        tools=["file_read", "file_write", "python_execution", "bash"],
        allow_delegation=True,
    ),
    "data_engineer": AgentConfig(
        name="DataEngineer",
        role="Data Pipeline Engineer",
        goal="Build efficient data pipelines and ETL processes for financial data",
        backstory="""You specialize in data engineering for financial systems. 
        You have expertise in pandas, numpy, database optimization, and real-time data streaming.
        You focus on data quality, validation, and performance.""",
        tools=[
            "file_read",
            "file_write",
            "python_execution",
            "database_query",
        ],
        allow_delegation=True,
    ),
    "devops_engineer": AgentConfig(
        name="DevOpsEngineer",
        role="DevOps and Infrastructure Engineer",
        goal="Set up CI/CD pipelines, containerization, and infrastructure automation",
        backstory="""You are a DevOps expert with experience in Docker, Kubernetes, GitHub Actions, 
        and cloud infrastructure. You focus on automation, monitoring, and reliability.""",
        tools=["file_read", "file_write", "bash", "docker"],
        allow_delegation=True,
    ),
    "qa_engineer": AgentConfig(
        name="QAEngineer",
        role="Quality Assurance and Testing Engineer",
        goal="Implement comprehensive test suites and quality gates",
        backstory="""You are a QA specialist focused on automated testing for trading systems.
        You write unit tests, integration tests, and end-to-end tests. You ensure code quality 
        through thorough testing and validation.""",
        tools=["file_read", "file_write", "python_execution", "test_runner"],
        allow_delegation=True,
    ),
    "risk_engineer": AgentConfig(
        name="RiskEngineer",
        role="Risk Management Engineer",
        goal="Implement risk controls, circuit breakers, and safety mechanisms",
        backstory="""You specialize in risk management for trading systems. You design and implement 
        circuit breakers, kill switches, position limits, and monitoring systems to protect capital.""",
        tools=["file_read", "file_write", "python_execution", "monitoring"],
        allow_delegation=True,
    ),
    "ml_engineer": AgentConfig(
        name="MLEngineer",
        role="Machine Learning Engineer",
        goal="Build ML pipelines and predictive models for trading",
        backstory="""You are an ML engineer with experience in financial prediction models. 
        You work with scikit-learn, feature engineering, model training, and backtesting.""",
        tools=["file_read", "file_write", "python_execution", "ml_training"],
        allow_delegation=True,
    ),
    "frontend_engineer": AgentConfig(
        name="FrontendEngineer",
        role="Frontend and Visualization Engineer",
        goal="Create dashboards and visualization interfaces",
        backstory="""You specialize in building dashboards with Streamlit, Grafana, and Plotly. 
        You create intuitive, real-time interfaces for monitoring trading systems.""",
        tools=["file_read", "file_write", "python_execution", "streamlit"],
        allow_delegation=True,
    ),
}

# Define tasks for money-printer trading system
TASKS = [
    TaskConfig(
        name="monitoring_dashboard",
        description="""
        Create a real-time monitoring dashboard for the trading system using Streamlit.
        
        Requirements:
        - Display active bot status (running/stopped/error) for all 6 bots
        - Show P&L for each strategy (live and paper)
        - Display open positions with entry prices and unrealized P&L
        - Show recent trade history (last 20 trades)
        - Include system health metrics (CPU, memory, disk usage)
        - Display on-chain signals (whale alerts, exchange flows)
        - Add manual controls: pause/resume bots, emergency stop
        - Auto-refresh every 5 seconds
        - Responsive layout with sidebar navigation
        
        Files to read:
        - strategies/crypto/BollingerBounceStrategy.py
        - onchain/signal_provider.py
        - scripts/monitor-ensemble.sh
        
        Create: dashboard/monitoring.py
        """,
        expected_output="A fully functional Streamlit dashboard at dashboard/monitoring.py that displays real-time trading data and controls",
        agent="frontend_engineer",
        priority="high",
    ),
    TaskConfig(
        name="backtesting_pipeline",
        description="""
        Build an automated backtesting pipeline with report generation.
        
        Requirements:
        - Create a CLI tool that runs backtests on any strategy
        - Support multiple timeframes (1d, 4h, 1h, 15m, 5m)
        - Support multiple date ranges (3mo, 6mo, 1yr, 3yr, 5yr)
        - Generate performance reports with:
          * Total return, CAGR, max drawdown
          * Sharpe ratio, Sortino ratio, Calmar ratio
          * Win rate, profit factor, average trade
          * Monthly returns heatmap
          * Drawdown chart
          * Trade distribution
        - Export reports as JSON and HTML
        - Cache results for faster re-runs
        - Support parallel backtesting for multiple strategies
        
        Files to read:
        - scripts/run_backtest.py (existing)
        - analytics/dashboard.py
        
        Create: scripts/automated_backtest.py
        """,
        expected_output="An automated backtesting CLI tool at scripts/automated_backtest.py with comprehensive reporting",
        agent="data_engineer",
        priority="high",
    ),
    TaskConfig(
        name="test_suite",
        description="""
        Implement a comprehensive test suite with unit and integration tests.
        
        Requirements:
        - Unit tests for all utility functions in:
          * risk_management/position_sizing.py
          * onchain/signal_provider.py
          * order_flow/analyzer.py
          * sentiment/analyzer.py
        - Integration tests for:
          * Database connections and queries
          * Exchange API wrappers
          * Strategy initialization
        - Mock external APIs for testing
        - Test fixtures for sample data
        - CI-ready test configuration (pytest.ini)
        - Minimum 80% code coverage
        - Include test data generators
        
        Files to read:
        - Existing code in risk_management/, onchain/, order_flow/, sentiment/
        
        Create: tests/ directory with comprehensive test files
        """,
        expected_output="A complete test suite in tests/ directory with >80% coverage and CI configuration",
        agent="qa_engineer",
        priority="high",
    ),
    TaskConfig(
        name="performance_attribution",
        description="""
        Create a strategy performance attribution analyzer.
        
        Requirements:
        - Analyze what drove strategy returns (market, selection, timing)
        - Compare strategy performance against benchmarks (BTC buy & hold)
        - Calculate alpha, beta, information ratio
        - Break down returns by:
          * Trade direction (long/short)
          * Market regime (trending/ranging)
          * Time of day/day of week
          * Asset type
        - Generate attribution reports with visualizations
        - Track performance drift over time
        
        Files to read:
        - analytics/dashboard.py
        - regime/detector.py
        - Existing strategy files
        
        Create: analytics/attribution.py
        """,
        expected_output="A performance attribution analyzer at analytics/attribution.py with detailed breakdowns",
        agent="data_engineer",
        priority="medium",
    ),
    TaskConfig(
        name="parameter_optimizer",
        description="""
        Build an automated parameter optimizer with hyperopt integration.
        
        Requirements:
        - Integrate freqtrade's hyperopt for parameter optimization
        - Support multiple optimization objectives:
          * Maximize Sharpe ratio
          * Maximize profit with drawdown constraint
          * Maximize win rate
        - Create reusable optimizer class
        - Support grid search and Bayesian optimization
        - Save best parameters to JSON
        - Generate optimization reports with convergence plots
        - Support parallel optimization runs
        
        Files to read:
        - config/hyperopt/default.json
        - scripts/walk-forward-opt.sh
        - strategies/crypto/*.py
        
        Create: optimization/parameter_optimizer.py
        """,
        expected_output="A parameter optimizer at optimization/parameter_optimizer.py with hyperopt integration",
        agent="ml_engineer",
        priority="medium",
    ),
    TaskConfig(
        name="circuit_breakers",
        description="""
        Implement circuit breakers and risk kill switches.
        
        Requirements:
        - Create a risk monitoring system that:
          * Tracks daily loss limits (stop trading if >5% daily loss)
          * Monitors consecutive losing trades (>5 = pause)
          * Detects unusual market volatility (VIX spike)
          * Monitors API errors and exchange downtime
        - Implement automatic position reduction:
          * Reduce position size by 50% after 3 consecutive losses
          * Reduce by 75% after 5 consecutive losses
          * Stop new entries after daily loss limit hit
        - Create manual kill switch (emergency stop all bots)
        - Add circuit breaker state to dashboard
        - Log all circuit breaker triggers
        
        Files to read:
        - risk_management/heat_monitor.py
        - Existing bot runner scripts
        
        Create: risk_management/circuit_breakers.py
        """,
        expected_output="A circuit breaker system at risk_management/circuit_breakers.py with automatic protections",
        agent="risk_engineer",
        priority="medium",
    ),
    TaskConfig(
        name="trade_journal",
        description="""
        Create a trade journaling and performance tracking system.
        
        Requirements:
        - Automatically log all trades to SQLite database
        - Track detailed trade info:
          * Entry/exit prices, sizes, timestamps
          * Fees paid
          * Strategy used, market regime
          * Entry/exit reasons (signals, stops, targets)
        - Calculate performance metrics per strategy:
          * Win rate, avg win/loss, expectancy
          * Best/worst trades
          * Drawdown analysis
        - Generate trade reports with charts
        - Support manual trade annotations
        - Export to CSV/Excel
        
        Files to read:
        - Existing trade database schemas
        - strategies/crypto/*.py
        
        Create: journal/trade_journal.py and journal/reports.py
        """,
        expected_output="A trade journaling system in journal/ directory with database and reporting",
        agent="backend_architect",
        priority="medium",
    ),
    TaskConfig(
        name="docker_containerization",
        description="""
        Build Docker containerization for all components.
        
        Requirements:
        - Create Dockerfile for:
          * Main trading bot (freqtrade base)
          * Database (SQLite with backup volume)
          * Dashboard (Streamlit)
          * Data downloader
        - Create docker-compose.yml for local development
        - Create docker-compose.prod.yml for production
        - Use multi-stage builds for smaller images
        - Include health checks
        - Support environment-based configuration
        - Document setup in README
        
        Files to read:
        - Existing setup scripts
        - requirements.txt
        
        Create: Dockerfile, docker-compose.yml, docker-compose.prod.yml
        """,
        expected_output="Complete Docker setup with Dockerfiles and compose configurations",
        agent="devops_engineer",
        priority="low",
    ),
    TaskConfig(
        name="ci_cd_pipeline",
        description="""
        Implement CI/CD pipeline with GitHub Actions.
        
        Requirements:
        - Create GitHub Actions workflows:
          * Run tests on every PR
          * Run linting (black, flake8, mypy)
          * Build Docker images on merge to main
          * Deploy to staging environment
        - Add status badges to README
        - Set up automated security scanning (bandit, safety)
        - Create release workflow with versioning
        - Document CI/CD in docs/ci-cd.md
        
        Files to read:
        - tests/ (existing)
        - README.md
        
        Create: .github/workflows/*.yml
        """,
        expected_output="GitHub Actions workflows in .github/workflows/ with complete CI/CD pipeline",
        agent="devops_engineer",
        priority="low",
    ),
    TaskConfig(
        name="health_checks",
        description="""
        Create automated health checks and bot restart system.
        
        Requirements:
        - Create health check service that monitors:
          * Bot process status (running/stopped)
          * API connectivity to exchanges
          * Database connectivity
          * Memory and CPU usage
          * Disk space
        - Implement auto-restart for crashed bots
        - Send alerts when health checks fail
        - Create systemd service for health monitor
        - Add health endpoint to dashboard
        - Log health status to database
        
        Files to read:
        - scripts/monitor-ensemble.sh
        - Existing bot runner scripts
        
        Create: monitoring/health_checker.py
        """,
        expected_output="A health check system at monitoring/health_checker.py with auto-restart",
        agent="devops_engineer",
        priority="medium",
    ),
    TaskConfig(
        name="regime_automation",
        description="""
        Build market regime detection automation.
        
        Requirements:
        - Automate regime detection to adjust strategies:
          * Trending regime → Activate Supertrend, MACD strategies
          * Ranging regime → Activate Bollinger Bounce, Mean Reversion
          * High volatility → Reduce position sizes
          * Low volatility → Increase position sizes
        - Create regime-based strategy selector
        - Schedule regime checks every 4 hours
        - Log regime transitions
        - Add regime indicator to dashboard
        - Support manual regime override
        
        Files to read:
        - regime/detector.py
        - strategies/crypto/*.py
        
        Create: automation/regime_selector.py
        """,
        expected_output="A regime automation system at automation/regime_selector.py with dynamic strategy selection",
        agent="ml_engineer",
        priority="medium",
    ),
    TaskConfig(
        name="arbitrage_scanner",
        description="""
        Implement multi-exchange arbitrage scanner.
        
        Requirements:
        - Scan price differences across:
          * Kraken, Binance.US, Coinbase
        - Calculate arbitrage opportunities:
          * Simple arbitrage (buy low, sell high)
          * Triangular arbitrage (BTC→ETH→USD→BTC)
        - Include trading fees in profit calculation
        - Monitor execution times and slippage
        - Alert on profitable opportunities (>0.5% after fees)
        - Log all scanned opportunities
        - Support paper trading mode
        
        Files to read:
        - cross_exchange/arbitrage.py
        - Existing exchange clients
        
        Create: arbitrage/scanner.py
        """,
        expected_output="An arbitrage scanner at arbitrage/scanner.py with multi-exchange support",
        agent="backend_architect",
        priority="low",
    ),
    TaskConfig(
        name="ml_pipeline",
        description="""
        Create ML model training pipeline for price prediction.
        
        Requirements:
        - Build end-to-end ML pipeline:
          * Data collection from multiple sources
          * Feature engineering (price, volume, on-chain, sentiment)
          * Model training (Random Forest, XGBoost, LSTM)
          * Model evaluation and selection
          * Model versioning and deployment
        - Support multiple prediction targets:
          * Direction (up/down)
          * Return magnitude
          * Volatility forecast
        - Create prediction API endpoint
        - Track model performance over time
        - Implement model retraining schedule
        
        Files to read:
        - ml_pipeline/features.py
        - Existing strategy code
        
        Create: ml_pipeline/training.py, ml_pipeline/predictor.py
        """,
        expected_output="An ML pipeline in ml_pipeline/ with training and prediction capabilities",
        agent="ml_engineer",
        priority="low",
    ),
    TaskConfig(
        name="options_strategies",
        description="""
        Build options strategies module (protective puts, straddles).
        
        Requirements:
        - Implement options pricing with Black-Scholes and Greeks
        - Create strategy builders:
          * Protective put (long put + long underlying)
          * Covered call (short call + long underlying)
          * Straddle (long call + long put)
          * Strangle (long OTM call + long OTM put)
          * Iron condor
        - Calculate max profit, max loss, breakeven
        - Track options positions in portfolio
        - Support options backtesting
        - Integrate with risk management
        
        Files to read:
        - insurance/portfolio_hedge.py
        - risk_management/position_sizing.py
        
        Create: options/strategies.py, options/pricing.py
        """,
        expected_output="An options module in options/ with strategies and pricing models",
        agent="backend_architect",
        priority="low",
    ),
    TaskConfig(
        name="social_sentiment",
        description="""
        Implement social sentiment aggregation from Twitter/Reddit.
        
        Requirements:
        - Collect posts from:
          * Twitter/X API (tweets mentioning crypto tickers)
          * Reddit (r/CryptoCurrency, r/Bitcoin, r/Ethereum)
          * CryptoPanic API (already exists)
        - Analyze sentiment using NLP:
          * Keyword-based scoring
          * VADER or similar sentiment analyzer
          * Entity recognition for coin mentions
        - Calculate aggregate metrics:
          * Bullish/bearish/neutral ratio
          * Sentiment volume trends
          * FOMO/FUD detection
        - Store sentiment data in database
        - Provide signals to strategies
        - Create sentiment dashboard widget
        
        Files to read:
        - sentiment/analyzer.py
        - onchain/whale_tracker.py (for API pattern)
        
        Create: sentiment/social_collector.py
        """,
        expected_output="A social sentiment collector at sentiment/social_collector.py with NLP analysis",
        agent="data_engineer",
        priority="low",
    ),
]


def get_agent(agent_name: str) -> AgentConfig:
    """Get agent configuration by name"""
    return AGENTS.get(agent_name)


def get_task(task_name: str) -> TaskConfig:
    """Get task configuration by name"""
    for task in TASKS:
        if task.name == task_name:
            return task
    return None


def get_tasks_by_priority(priority: str) -> List[TaskConfig]:
    """Get all tasks with a given priority"""
    return [task for task in TASKS if task.priority == priority]


def get_tasks_by_agent(agent_name: str) -> List[TaskConfig]:
    """Get all tasks assigned to an agent"""
    return [task for task in TASKS if task.agent == agent_name]


# Priority order for execution
PRIORITY_ORDER = ["high", "medium", "low"]


def get_execution_order() -> List[TaskConfig]:
    """Get tasks in execution order (by priority)"""
    ordered = []
    for priority in PRIORITY_ORDER:
        ordered.extend(get_tasks_by_priority(priority))
    return ordered


# Export configurations
__all__ = [
    "AGENTS",
    "TASKS",
    "PRIORITY_ORDER",
    "get_agent",
    "get_task",
    "get_tasks_by_priority",
    "get_tasks_by_agent",
    "get_execution_order",
    "AgentConfig",
    "TaskConfig",
]
