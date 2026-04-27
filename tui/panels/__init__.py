"""TUI panel widgets — extracted from app.py for modularity."""

from tui.panels.dashboard import (
    BotStatusPanel,
    BotDetailPanel,
    LiveFeed,
    PortfolioPanel,
    MarketRegimePanel,
    ExchangePanel,
    ResourcePanel,
    TimerStatusPanel,
    TopStrategiesPanel,
)
from tui.panels.trades import (
    RecentTradesTable,
    OpenTradesPanel,
    ArbOpportunities,
)
from tui.panels.balances import (
    ExchangeBalancesPanel,
    StakingPanel,
    FundFlowPanel,
    TransferHistoryPanel,
    AlertsPanel,
)
from tui.panels.logs import LogBotSelector, LogViewer
from tui.panels.backtest import (
    BacktestControls,
    BacktestOutput,
    BacktestResultsPanel,
)
from tui.panels.strategies import StrategyComparisonTable, StrategyDetailPanel
from tui.panels.arb_monitor import ArbSpreadTable, ArbStatsPanel

__all__ = [
    "BotStatusPanel",
    "BotDetailPanel",
    "LiveFeed",
    "PortfolioPanel",
    "MarketRegimePanel",
    "ExchangePanel",
    "ResourcePanel",
    "TimerStatusPanel",
    "TopStrategiesPanel",
    "RecentTradesTable",
    "OpenTradesPanel",
    "ArbOpportunities",
    "ExchangeBalancesPanel",
    "StakingPanel",
    "FundFlowPanel",
    "TransferHistoryPanel",
    "AlertsPanel",
    "LogBotSelector",
    "LogViewer",
    "BacktestControls",
    "BacktestOutput",
    "BacktestResultsPanel",
    "StrategyComparisonTable",
    "StrategyDetailPanel",
    "ArbSpreadTable",
    "ArbStatsPanel",
]
