"""Money Printer TUI — Textual dashboard for trading bot monitoring.

Layout matches war-games TUI aesthetic: bordered panels with design tokens,
fractional layout, RichLog live feed, async DB polling.

Tabs:
  1 - Dashboard: bots, portfolio, feed, regime, system
  2 - Trades: recent trades table, open positions, arb opportunities
  3 - Balances: exchange balances, staking, fund flow

Launch:  python -m tui.app
         bash scripts/tui.sh
         mp
"""
from __future__ import annotations

import asyncio
from functools import partial
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from datetime import datetime, timedelta, UTC

import logging

import aiosqlite
from textual.app import App, ComposeResult
from textual.command import Hit, Hits, Provider
from textual.containers import Horizontal, Vertical
from textual.widgets import (
    Button,
    DataTable,
    Footer,
    Header,
    Label,
    RichLog,
    Select,
    Sparkline,
    Static,
    TabbedContent,
    TabPane,
)

PROJECT_ROOT = Path(__file__).parent.parent.resolve()
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from tui.bridge import EventBridge

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Strategy descriptions — shown when a bot is highlighted
# ---------------------------------------------------------------------------

STRATEGY_INFO: dict[str, dict[str, str]] = {
    "BollingerBounceStrategy": {
        "desc": "Bollinger Bands mean reversion. Buys lower band touches, sells upper band.",
        "timeframe": "15m",
        "type": "Mean Reversion",
    },
    "RSIBBStrategy": {
        "desc": "RSI + Bollinger Bands combo. RSI confirms oversold/overbought at BB extremes.",
        "timeframe": "15m",
        "type": "Mean Reversion",
    },
    "MTFStrategy": {
        "desc": "Multi-timeframe regime detection. 4h trend + 15m entries.",
        "timeframe": "15m+4h",
        "type": "Multi-TF",
    },
    "SupertrendMomentumStrategy": {
        "desc": "Supertrend indicator momentum following. Rides strong directional moves.",
        "timeframe": "1h",
        "type": "Momentum",
    },
    "MACDCrossStrategy": {
        "desc": "MACD crossover momentum. Signal line crosses trigger entries.",
        "timeframe": "1h",
        "type": "Momentum",
    },
    "DonchianBreakoutStrategy": {
        "desc": "Donchian channel breakout. Enters on new highs/lows of N-period range.",
        "timeframe": "4h",
        "type": "Breakout",
    },
    "TTMSqueezeStrategy": {
        "desc": "TTM Squeeze volatility expansion. Enters when BB squeezes inside KC.",
        "timeframe": "1h",
        "type": "Volatility",
    },
    "SqueezeRevStrategy": {
        "desc": "Volatility squeeze mean reversion. Fades squeeze breakout failures.",
        "timeframe": "1h",
        "type": "Mean Reversion",
    },
    "RegimeAdaptiveStrategy": {
        "desc": "Adapts entry logic based on detected market regime (trend/range/spike).",
        "timeframe": "1h",
        "type": "Adaptive",
    },
    "ArbitrageStrategy": {
        "desc": "Cross-exchange arb monitor. Detects CEX+DEX price spreads (monitor only).",
        "timeframe": "1m",
        "type": "Arbitrage",
    },
    "OnChainMomentumStrategy": {
        "desc": "On-chain signals (volume, whale activity) combined with momentum.",
        "timeframe": "15m",
        "type": "On-Chain",
    },
    "SentimentMeanReversionStrategy": {
        "desc": "Sentiment-driven mean reversion. Fades extreme fear/greed readings.",
        "timeframe": "1h",
        "type": "Sentiment",
    },
    "CrossAssetHedgeStrategy": {
        "desc": "Cross-asset correlation hedging. Pairs correlated assets for delta-neutral.",
        "timeframe": "1h",
        "type": "Hedge",
    },
    "BrrStrategy": {
        "desc": "RSI scalping. Quick in-and-out on RSI extremes with tight stops.",
        "timeframe": "5m",
        "type": "Scalping",
    },
    "CTIScalpStrategy": {
        "desc": "CTI-based scalping. Uses Correlation Trend Indicator for short-term entries.",
        "timeframe": "5m",
        "type": "Scalping",
    },
    "VATSMStrategy": {
        "desc": "Volume-Adjusted Trend Strength Model. Volume-weighted trend following.",
        "timeframe": "4h",
        "type": "Trend",
    },
}


# ---------------------------------------------------------------------------
# Bot registry — parsed from trading-ctl.sh (same as health_checker.py)
# ---------------------------------------------------------------------------

def _parse_bot_registry() -> list[dict[str, str]]:
    ctl_path = PROJECT_ROOT / "scripts" / "trading-ctl.sh"
    if not ctl_path.exists():
        return []
    text = ctl_path.read_text()
    bots = []
    pattern = re.compile(r'\[([^\]]+)\]="([^"]+)"')
    for match in pattern.finditer(text):
        key = match.group(1)
        fields = match.group(2).split(":")
        if len(fields) < 7:
            continue
        bots.append({
            "key": key,
            "strategy": fields[0],
            "exchange": fields[1],
            "mode": fields[2],
            "exchange_cfg": fields[3],
            "tier_cfg": fields[4],
            "pairlist_cfg": fields[5],
            "needs_keys": fields[6],
        })
    return bots


# ---------------------------------------------------------------------------
# Widgets — Dashboard Tab
# ---------------------------------------------------------------------------

class BotStatusPanel(Static):
    def compose(self) -> ComposeResult:
        yield Static("BOT STATUS  [dim]s=start/stop  g=go live[/]", classes="section-title")
        yield DataTable(id="bot-table", cursor_type="row")


class BotDetailPanel(Static):
    def compose(self) -> ComposeResult:
        yield Static("BOT DETAIL", classes="section-title")
        yield Static("[dim]Select a bot to see details[/]", id="bot-detail")


class LiveFeed(RichLog):
    pass


class PortfolioPanel(Static):
    def compose(self) -> ComposeResult:
        yield Static("PORTFOLIO", classes="section-title")
        yield Static("Total P&L: --", id="total-pnl")
        yield Static("Today: --", id="today-pnl")
        yield Static("Live: -- | Paper: --", id="live-paper-pnl")
        yield Static("Win rate: --", id="overall-wr")
        yield Static("", id="pnl-sparkline-label")
        yield Sparkline([], id="pnl-spark")


class MarketRegimePanel(Static):
    def compose(self) -> ComposeResult:
        yield Static("MARKET REGIME", classes="section-title")
        yield Static("Regime: --", id="regime-type")
        yield Static("Volatility: --", id="regime-vol")
        yield Static("Bucket: --", id="regime-bucket")
        yield Static("Confidence: --", id="regime-conf")
        yield Static("Size mult: --", id="regime-mult")


class ExchangePanel(Static):
    def compose(self) -> ComposeResult:
        yield Static("EXCHANGES", classes="section-title")
        yield Static("Kraken: --", id="ex-kraken")
        yield Static("BinanceUS: --", id="ex-binanceus")


class ResourcePanel(Static):
    def compose(self) -> ComposeResult:
        yield Static("SYSTEM", classes="section-title")
        yield Static("CPU: --", id="sys-cpu")
        yield Static("Mem: --", id="sys-mem")
        yield Static("Disk: --", id="sys-disk")
        yield Static("Bots: --/--", id="sys-bots")


class TimerStatusPanel(Static):
    def compose(self) -> ComposeResult:
        yield Static("TIMERS", classes="section-title")
        yield Static("[dim]Loading...[/]", id="timer-status")


class TopStrategiesPanel(Static):
    def compose(self) -> ComposeResult:
        yield Static("TOP STRATEGIES", classes="section-title")
        yield Static("Loading...", id="top-strats")


# ---------------------------------------------------------------------------
# Widgets — Trades Tab
# ---------------------------------------------------------------------------

class RecentTradesTable(Static):
    def compose(self) -> ComposeResult:
        yield Static("RECENT TRADES", classes="section-title")
        yield DataTable(id="trades-table")


class OpenTradesPanel(Static):
    def compose(self) -> ComposeResult:
        yield Static("OPEN POSITIONS", classes="section-title")
        yield Static("No open trades", id="open-trades-list")


class ArbOpportunities(Static):
    def compose(self) -> ComposeResult:
        yield Static("ARB OPPORTUNITIES", classes="section-title")
        yield Static("Loading...", id="arb-list")


# ---------------------------------------------------------------------------
# Widgets — Balances Tab
# ---------------------------------------------------------------------------

class ExchangeBalancesPanel(Static):
    def compose(self) -> ComposeResult:
        yield Static("EXCHANGE BALANCES", classes="section-title")
        yield Static("  [dim]Fetching balances...[/]", id="exchange-bals")


class StakingPanel(Static):
    def compose(self) -> ComposeResult:
        yield Static("STAKING POSITIONS", classes="section-title")
        yield Static("Loading...", id="staking-list")


class FundFlowPanel(Static):
    def compose(self) -> ComposeResult:
        yield Static("FUND FLOW CONFIG", classes="section-title")
        yield Static("Loading...", id="ff-config")


class TransferHistoryPanel(Static):
    def compose(self) -> ComposeResult:
        yield Static("TRANSFER HISTORY", classes="section-title")
        yield Static("No transfers yet", id="transfer-history")


class AlertsPanel(Static):
    def compose(self) -> ComposeResult:
        yield Static("ALERTS", classes="section-title")
        yield Static("[dim]No alerts[/]", id="alerts-list")


# ---------------------------------------------------------------------------
# Widgets — Logs Tab
# ---------------------------------------------------------------------------

class LogBotSelector(Static):
    def compose(self) -> ComposeResult:
        yield Static("SELECT BOT  [dim]↑↓ to navigate[/]", classes="section-title")
        yield DataTable(id="log-bot-table", cursor_type="row")


class LogViewer(Static):
    def compose(self) -> ComposeResult:
        yield Static("LOG OUTPUT", classes="section-title")
        yield RichLog(id="log-output", highlight=True, markup=True, wrap=True)


# ---------------------------------------------------------------------------
# Widgets — Backtest Tab
# ---------------------------------------------------------------------------

def _discover_strategies() -> list[tuple[str, str]]:
    """Find strategy classes in strategies/crypto/."""
    strat_dir = PROJECT_ROOT / "strategies" / "crypto"
    strategies = []
    if strat_dir.exists():
        for f in sorted(strat_dir.glob("*.py")):
            if f.name.startswith("_"):
                continue
            text = f.read_text()
            for match in re.finditer(r"class (\w+Strategy)\(", text):
                name = match.group(1)
                strategies.append((name, name))
    return strategies or [("BollingerBounceStrategy", "BollingerBounceStrategy")]


def _discover_options(subdir: str, exclude_patterns: list[str] | None = None) -> list[tuple[str, str]]:
    """Discover config options from a config subdirectory."""
    config_dir = PROJECT_ROOT / "config" / subdir
    options = []
    if config_dir.exists():
        for f in sorted(config_dir.glob("*.json")):
            name = f.stem
            if exclude_patterns and any(p in name for p in exclude_patterns):
                continue
            options.append((name, name))
    return options or [("default", "default")]


class BacktestControls(Static):
    def compose(self) -> ComposeResult:
        yield Static("BACKTEST / HYPEROPT", classes="section-title")
        yield Label("Strategy:")
        yield Select(_discover_strategies(), id="bt-strategy", value=Select.BLANK)
        yield Label("Exchange:")
        yield Select(
            _discover_options("exchange", exclude_patterns=["live", "paper"]),
            id="bt-exchange",
            value="binanceus",
        )
        yield Label("Tier:")
        yield Select(
            _discover_options("tiers", exclude_patterns=["paper", "live"]),
            id="bt-tier",
            value="starter",
        )
        yield Label("Months:")
        yield Select(
            [(str(m), str(m)) for m in [1, 3, 6, 9, 12]],
            id="bt-months",
            value="6",
        )
        yield Button("Run Backtest", id="btn-backtest", variant="primary")
        yield Button("Run Hyperopt", id="btn-hyperopt", variant="warning")
        yield Button("Stop", id="btn-bt-stop", variant="error")


class BacktestOutput(Static):
    def compose(self) -> ComposeResult:
        yield Static("OUTPUT", classes="section-title")
        yield RichLog(id="bt-output", highlight=True, markup=True, wrap=True)


# ---------------------------------------------------------------------------
# Widgets — Strategy Comparison Tab
# ---------------------------------------------------------------------------

class StrategyComparisonTable(Static):
    def compose(self) -> ComposeResult:
        yield Static("STRATEGY COMPARISON  [dim]r=refresh[/]", classes="section-title")
        yield DataTable(id="strat-compare-table", cursor_type="row")


class StrategyDetailPanel(Static):
    def compose(self) -> ComposeResult:
        yield Static("STRATEGY DETAIL", classes="section-title")
        yield Static("[dim]Select a strategy to see details[/]", id="strat-detail")


# ---------------------------------------------------------------------------
# Command Palette
# ---------------------------------------------------------------------------

class MoneyPrinterCommands(Provider):
    """Custom commands for the command palette (Ctrl+P)."""

    async def search(self, query: str) -> Hits:
        app = self.app
        assert isinstance(app, MoneyPrinterTUI)

        commands: list[tuple[str, str, str]] = [
            # (name, help text, action)
            ("Dashboard", "Switch to Dashboard tab", "tab_dashboard"),
            ("Trades", "Switch to Trades tab", "tab_trades"),
            ("Balances", "Switch to Balances tab", "tab_balances"),
            ("Logs", "Switch to Logs tab", "tab_logs"),
            ("Backtest", "Switch to Backtest tab", "tab_backtest"),
            ("Refresh", "Refresh all data now", "refresh_now"),
            ("Pause", "Toggle pause/resume", "toggle_pause"),
            ("Feed", "Toggle live feed visibility", "toggle_feed"),
            ("Start/Stop Bot", "Start or stop the selected bot", "toggle_bot"),
            ("Go Live", "Promote selected bot to live", "go_live"),
            ("Strategies", "Switch to Strategy Comparison tab", "tab_strategies"),
            ("Fetch Balances", "Fetch exchange balances now", "fetch_balances_now"),
            ("Quit", "Exit the TUI", "quit"),
        ]

        # Add per-bot start/stop commands
        for bot in app._bots:
            running = app._is_bot_running(bot)
            verb = "Stop" if running else "Start"
            commands.append((
                f"{verb} {bot['key']}",
                f"{verb} bot {bot['key']} ({bot['exchange']})",
                f"toggle_bot",
            ))

        matcher = self.matcher(query)
        for name, help_text, action in commands:
            score = matcher.match(name)
            if score > 0:
                yield Hit(
                    score,
                    matcher.highlight(name),
                    partial(app.action, action),
                    help=help_text,
                )


# ---------------------------------------------------------------------------
# Main App
# ---------------------------------------------------------------------------

class MoneyPrinterTUI(App):
    TITLE = "Money Printer"
    COMMANDS = {MoneyPrinterCommands}
    CSS = """
    Screen {
        layout: vertical;
    }

    /* ── Dashboard tab ── */
    #dash-top {
        height: 14;
        layout: horizontal;
    }
    BotStatusPanel {
        width: 2fr;
        border: solid $accent;
        padding: 0 1;
    }
    #bot-table {
        height: 1fr;
    }
    #bot-table > .datatable--cursor {
        background: $accent 30%;
    }
    BotDetailPanel {
        width: 1fr;
        border: solid $secondary;
        padding: 0 1;
    }
    PortfolioPanel {
        width: 1fr;
        border: solid $success;
        padding: 0 1;
    }
    #pnl-spark {
        height: 2;
        margin: 0;
    }
    #dash-main {
        layout: horizontal;
        height: 1fr;
    }
    #feed {
        width: 2fr;
        border: solid $primary;
    }
    #dash-sidebar {
        width: 24;
        layout: vertical;
    }
    MarketRegimePanel {
        width: 1fr;
        border: solid $warning;
        padding: 0 1;
    }
    ExchangePanel {
        width: 1fr;
        border: solid $secondary;
        padding: 0 1;
    }
    ResourcePanel {
        width: 1fr;
        border: solid $warning;
        padding: 0 1;
    }
    TimerStatusPanel {
        width: 1fr;
        border: solid $primary;
        padding: 0 1;
    }
    TopStrategiesPanel {
        width: 1fr;
        border: solid $accent;
        padding: 0 1;
    }

    /* ── Trades tab ── */
    #trades-top {
        height: 1fr;
        layout: horizontal;
    }
    RecentTradesTable {
        width: 2fr;
        border: solid $primary;
        padding: 0 1;
    }
    #trades-table {
        height: 1fr;
    }
    #trades-right {
        width: 1fr;
        layout: vertical;
    }
    OpenTradesPanel {
        width: 1fr;
        border: solid $accent;
        padding: 0 1;
    }
    ArbOpportunities {
        width: 1fr;
        border: solid $success;
        padding: 0 1;
    }

    /* ── Balances tab ── */
    #bal-top {
        height: 1fr;
        layout: horizontal;
    }
    ExchangeBalancesPanel {
        width: 1fr;
        border: solid $success;
        padding: 0 1;
    }
    StakingPanel {
        width: 1fr;
        border: solid $accent;
        padding: 0 1;
    }
    #bal-bottom {
        height: 12;
        layout: horizontal;
    }
    FundFlowPanel {
        width: 1fr;
        border: solid $secondary;
        padding: 0 1;
    }
    TransferHistoryPanel {
        width: 1fr;
        border: solid $warning;
        padding: 0 1;
    }
    AlertsPanel {
        width: 1fr;
        border: solid $error;
        padding: 0 1;
    }

    /* ── Backtest tab ── */
    #bt-layout {
        layout: horizontal;
        height: 1fr;
    }
    BacktestControls {
        width: 32;
        border: solid $accent;
        padding: 0 1;
    }
    BacktestControls Select {
        width: 100%;
        margin: 0 0 1 0;
    }
    BacktestControls Button {
        width: 100%;
        margin: 1 0 0 0;
    }
    BacktestOutput {
        width: 1fr;
        border: solid $primary;
        padding: 0 1;
    }
    #bt-output {
        height: 1fr;
    }

    /* ── Strategy tab ── */
    #strat-layout {
        layout: horizontal;
        height: 1fr;
    }
    StrategyComparisonTable {
        width: 2fr;
        border: solid $accent;
        padding: 0 1;
    }
    #strat-compare-table {
        height: 1fr;
    }
    StrategyDetailPanel {
        width: 1fr;
        border: solid $secondary;
        padding: 0 1;
    }

    /* ── Logs tab ── */
    #logs-layout {
        layout: horizontal;
        height: 1fr;
    }
    LogBotSelector {
        width: 28;
        border: solid $secondary;
        padding: 0 1;
    }
    #log-bot-table {
        height: 1fr;
    }
    LogViewer {
        width: 1fr;
        border: solid $primary;
        padding: 0 1;
    }
    #log-output {
        height: 1fr;
    }

    /* ── Shared ── */
    .section-title {
        text-style: bold;
        color: $accent;
    }
    """

    BINDINGS = [
        ("1", "tab_dashboard", "Dashboard"),
        ("2", "tab_trades", "Trades"),
        ("3", "tab_balances", "Balances"),
        ("4", "tab_logs", "Logs"),
        ("5", "tab_backtest", "Backtest"),
        ("6", "tab_strategies", "Strategies"),
        ("r", "refresh_now", "Refresh"),
        ("s", "toggle_bot", "Start/Stop"),
        ("g", "go_live", "Go Live"),
        ("f", "toggle_feed", "Feed on/off"),
        ("p", "toggle_pause", "Pause"),
        ("q", "quit", "Quit"),
    ]

    def __init__(self, bridge: EventBridge | None = None, **kwargs):
        super().__init__(**kwargs)
        self._bridge = bridge
        self._paused = False
        self._feed_visible = True
        self._bots = _parse_bot_registry()
        self._user_data = PROJECT_ROOT / "user_data"
        self._config_dir = PROJECT_ROOT / "config"
        self._last_trade_ids: dict[str, int] = {}
        self._pnl_history: list[float] = [0.0] * 24  # hourly P&L for sparkline
        self._trades_table_ready = False
        self._bot_table_ready = False
        self._selected_bot_key: str | None = None
        self._cached_balances: dict | None = None
        self._balance_fetch_error: str | None = None
        self._balance_last_ts: str = ""
        self._balance_fetching: bool = False
        self._log_bot_key: str | None = None
        self._log_file_pos: int = 0
        self._log_bot_table_ready = False
        self._bt_process: subprocess.Popen | None = None
        self._strat_table_ready = False
        self._graduation_data: dict | None = None
        self.title = "Money Printer"

    def compose(self) -> ComposeResult:
        yield Header()
        with TabbedContent(id="tabs"):
            with TabPane("Dashboard", id="tab-dash"):
                with Horizontal(id="dash-top"):
                    yield BotStatusPanel()
                    yield BotDetailPanel()
                    yield PortfolioPanel()
                with Horizontal(id="dash-main"):
                    yield LiveFeed(id="feed", highlight=True, markup=True)
                    with Vertical(id="dash-sidebar"):
                        yield MarketRegimePanel()
                        yield ExchangePanel()
                        yield ResourcePanel()
                        yield TimerStatusPanel()
                        yield TopStrategiesPanel()
            with TabPane("Trades", id="tab-trades"):
                with Horizontal(id="trades-top"):
                    yield RecentTradesTable()
                    with Vertical(id="trades-right"):
                        yield OpenTradesPanel()
                        yield ArbOpportunities()
            with TabPane("Balances", id="tab-balances"):
                with Horizontal(id="bal-top"):
                    yield ExchangeBalancesPanel()
                    yield StakingPanel()
                with Horizontal(id="bal-bottom"):
                    yield FundFlowPanel()
                    yield TransferHistoryPanel()
                    yield AlertsPanel()
            with TabPane("Logs", id="tab-logs"):
                with Horizontal(id="logs-layout"):
                    yield LogBotSelector()
                    yield LogViewer()
            with TabPane("Backtest", id="tab-backtest"):
                with Horizontal(id="bt-layout"):
                    yield BacktestControls()
                    yield BacktestOutput()
            with TabPane("Strategies", id="tab-strategies"):
                with Horizontal(id="strat-layout"):
                    yield StrategyComparisonTable()
                    yield StrategyDetailPanel()
        yield Footer()

    def on_mount(self):
        self._setup_bot_table()
        self._setup_trades_table()
        self._setup_log_bot_table()
        self._setup_strat_table()
        self.set_interval(2.0, self.refresh_data)
        self.set_interval(0.5, self.consume_events)
        self.set_interval(3.0, self.poll_new_trades)
        self.set_interval(10.0, self.refresh_secondary)
        self.set_interval(60.0, self._fetch_balances_async)
        # Kick off first balance fetch after a short delay
        self.set_timer(2.0, self._fetch_balances_async)
        self.set_interval(1.0, self._poll_log_file)

    def _setup_bot_table(self):
        try:
            table = self.query_one("#bot-table", DataTable)
            table.add_columns("", "Bot", "Mode", "Exchange", "P&L", "Trades")
            table.cursor_type = "row"
            self._bot_table_ready = True
        except Exception:
            pass

    def _setup_trades_table(self):
        try:
            table = self.query_one("#trades-table", DataTable)
            table.add_columns("Time", "Bot", "Pair", "Side", "P&L", "P&L%", "Reason")
            table.cursor_type = "row"
            self._trades_table_ready = True
        except Exception:
            pass

    def _setup_log_bot_table(self):
        try:
            table = self.query_one("#log-bot-table", DataTable)
            table.add_columns("", "Bot")
            table.cursor_type = "row"
            logs_dir = PROJECT_ROOT / "logs"
            for bot in self._bots:
                log_file = logs_dir / f"bot-{bot['key']}.log"
                exists = "●" if log_file.exists() else "○"
                table.add_row(exists, bot["key"], key=bot["key"])
            self._log_bot_table_ready = True
        except Exception:
            pass

    def _setup_strat_table(self):
        try:
            table = self.query_one("#strat-compare-table", DataTable)
            table.add_columns(
                "Strategy", "Type", "TF", "P&L", "Trades", "Win%",
                "Avg P&L", "Max DD", "Avg Dur", "Grad",
            )
            table.cursor_type = "row"
            self._strat_table_ready = True
        except Exception:
            pass

    def on_data_table_row_highlighted(self, event: DataTable.RowHighlighted) -> None:
        """Update bot detail panel when a row is highlighted in the bot table."""
        if event.row_key is None:
            return

        if event.data_table.id == "bot-table":
            bot_key = str(event.row_key.value)
            self._selected_bot_key = bot_key
            self._update_bot_detail(bot_key)
        elif event.data_table.id == "log-bot-table":
            bot_key = str(event.row_key.value)
            if bot_key != self._log_bot_key:
                self._log_bot_key = bot_key
                self._log_file_pos = 0
                try:
                    log_output = self.query_one("#log-output", RichLog)
                    log_output.clear()
                    log_output.write(f"[bold]Tailing logs for {bot_key}...[/]\n")
                except Exception:
                    pass
                self._poll_log_file()
        elif event.data_table.id == "strat-compare-table":
            strat_name = str(event.row_key.value)
            self._update_strategy_detail(strat_name)

    # ------------------------------------------------------------------
    # Event bridge consumption
    # ------------------------------------------------------------------

    def consume_events(self):
        if not self._bridge or self._paused:
            return
        feed = self.query_one("#feed", LiveFeed)
        for event_type, data in self._bridge.drain():
            if event_type == "trade_open":
                pair = data.get("pair", "?")
                strategy = data.get("strategy", "?")
                stake = data.get("stake", 0)
                feed.write(f'[green]OPEN[/] {pair} | {strategy} | stake={stake:.2f}')
            elif event_type == "trade_close":
                pair = data.get("pair", "?")
                pnl = data.get("pnl", 0)
                color = "green" if pnl >= 0 else "red"
                feed.write(f'[{color}]CLOSE[/] {pair} | P&L: {pnl:+.2f}')
            elif event_type == "alert":
                feed.write(f'[bold yellow]ALERT[/] {data.get("message", "")}')
            elif event_type == "error":
                feed.write(f'[bold red]ERROR[/] {data.get("message", "")}')
            elif event_type == "arb":
                spread = data.get("spread", 0)
                route = data.get("route", "?")
                feed.write(f'[bold cyan]ARB[/] {spread:+.2f}% {route}')

    # ------------------------------------------------------------------
    # Poll SQLite DBs for new trades → live feed
    # ------------------------------------------------------------------

    async def poll_new_trades(self):
        if self._paused:
            return
        feed = self.query_one("#feed", LiveFeed)

        for bot in self._bots:
            db_path = self._user_data / f"{bot['mode']}-{bot['strategy']}-{bot['exchange']}.sqlite"
            if not db_path.exists():
                continue

            cache_key = bot["key"]
            last_id = self._last_trade_ids.get(cache_key, 0)

            try:
                async with aiosqlite.connect(str(db_path)) as db:
                    db.row_factory = aiosqlite.Row

                    cursor = await db.execute(
                        "SELECT id, pair, close_profit_abs, close_profit, close_date, exit_reason "
                        "FROM trades WHERE id > ? AND close_date IS NOT NULL ORDER BY id",
                        (last_id,),
                    )
                    for row in await cursor.fetchall():
                        pnl = row["close_profit_abs"] or 0
                        pct = (row["close_profit"] or 0) * 100
                        color = "green" if pnl >= 0 else "red"
                        reason = row["exit_reason"] or "?"
                        mode_tag = "[bold red]LIVE[/]" if bot["mode"] == "live" else "[dim]paper[/]"
                        feed.write(
                            f'{mode_tag} [{color}]EXIT[/] {row["pair"]} '
                            f'| {pnl:+.2f} ({pct:+.1f}%) | {reason} | {bot["key"]}'
                        )
                        self._last_trade_ids[cache_key] = max(
                            self._last_trade_ids.get(cache_key, 0), row["id"]
                        )

                    cursor = await db.execute(
                        "SELECT id, pair, stake_amount, open_rate "
                        "FROM trades WHERE id > ? AND close_date IS NULL ORDER BY id",
                        (last_id,),
                    )
                    for row in await cursor.fetchall():
                        mode_tag = "[bold red]LIVE[/]" if bot["mode"] == "live" else "[dim]paper[/]"
                        feed.write(
                            f'{mode_tag} [green]ENTRY[/] {row["pair"]} '
                            f'| stake={row["stake_amount"]:.2f} | entry={row["open_rate"]:.6f} '
                            f'| {bot["key"]}'
                        )
                        self._last_trade_ids[cache_key] = max(
                            self._last_trade_ids.get(cache_key, 0), row["id"]
                        )
            except Exception:
                continue

    # ------------------------------------------------------------------
    # Primary refresh (2s) — Dashboard tab data
    # ------------------------------------------------------------------

    async def refresh_data(self):
        if self._paused:
            return
        await self._refresh_bot_status()
        await self._refresh_portfolio()
        await self._refresh_open_trades()
        self._refresh_regime()
        self._refresh_exchanges()
        self._refresh_resources()
        self._refresh_timers()
        await self._refresh_top_strategies()

    async def _refresh_bot_status(self):
        if not self._bot_table_ready:
            return

        table = self.query_one("#bot-table", DataTable)
        # Preserve cursor position
        try:
            current_cursor = table.cursor_row
        except Exception:
            current_cursor = 0

        table.clear()

        for bot in self._bots:
            running = self._is_bot_running(bot)
            status_icon = "●" if running else "○"
            mode_str = "LIVE" if bot["mode"] == "live" else "paper"

            pnl_str = "--"
            trade_str = "0"
            db_path = self._user_data / f"{bot['mode']}-{bot['strategy']}-{bot['exchange']}.sqlite"
            if db_path.exists():
                try:
                    async with aiosqlite.connect(str(db_path)) as db:
                        cursor = await db.execute(
                            "SELECT COUNT(*) as cnt, COALESCE(SUM(close_profit_abs),0) as pnl "
                            "FROM trades WHERE close_date IS NOT NULL"
                        )
                        row = await cursor.fetchone()
                        if row:
                            pnl_str = f"{row[1]:+.2f}"
                            trade_str = str(row[0])
                except Exception:
                    pass

            table.add_row(
                status_icon,
                bot["key"],
                mode_str,
                bot["exchange"],
                pnl_str,
                trade_str,
                key=bot["key"],
            )

        # Restore cursor
        if current_cursor < table.row_count:
            table.move_cursor(row=current_cursor)

    def _update_bot_detail(self, bot_key: str):
        """Show detailed info for the selected bot."""
        bot = next((b for b in self._bots if b["key"] == bot_key), None)
        if not bot:
            return

        strategy = bot["strategy"]
        info = STRATEGY_INFO.get(strategy, {})
        desc = info.get("desc", "No description available")
        timeframe = info.get("timeframe", "?")
        stype = info.get("type", "?")
        running = self._is_bot_running(bot)

        status_str = "[green]RUNNING[/]" if running else "[red]STOPPED[/]"
        mode_str = "[bold red]LIVE[/]" if bot["mode"] == "live" else "[dim]paper[/]"

        lines = [
            f"  [bold]{bot_key}[/]",
            f"  Status: {status_str}  Mode: {mode_str}",
            "",
            f"  [bold]{strategy}[/]",
            f"  {desc}",
            "",
            f"  Type: {stype}  TF: {timeframe}",
            f"  Exchange: {bot['exchange']}",
            f"  Tier: {bot.get('tier_cfg', '?')}",
            f"  Pairlist: {bot.get('pairlist_cfg', '?')}",
        ]

        # Add P&L summary
        db_path = self._user_data / f"{bot['mode']}-{bot['strategy']}-{bot['exchange']}.sqlite"
        if db_path.exists():
            try:
                import sqlite3
                conn = sqlite3.connect(str(db_path))
                row = conn.execute(
                    "SELECT COUNT(*) as cnt, "
                    "COALESCE(SUM(close_profit_abs), 0) as pnl, "
                    "SUM(CASE WHEN close_profit > 0 THEN 1 ELSE 0 END) as wins, "
                    "COUNT(CASE WHEN close_date IS NULL THEN 1 END) as open_cnt "
                    "FROM trades"
                ).fetchone()
                conn.close()
                if row:
                    cnt, pnl, wins, open_cnt = row
                    wins = wins or 0
                    wr = (wins / cnt * 100) if cnt > 0 else 0
                    pnl_color = "green" if pnl >= 0 else "red"
                    lines.extend([
                        "",
                        f"  [{pnl_color}]P&L: {pnl:+.2f}[/]  Trades: {cnt}",
                        f"  Win rate: {wr:.0f}% ({wins}W/{cnt - wins}L)",
                        f"  Open: {open_cnt}",
                    ])
            except Exception:
                pass

        # Action hints
        if running:
            lines.append("")
            lines.append("  [dim]Press [bold]s[/bold] to stop[/]")
        else:
            lines.append("")
            lines.append("  [dim]Press [bold]s[/bold] to start[/]")
        if bot["mode"] == "paper":
            lines.append("  [dim]Press [bold]g[/bold] to go live[/]")

        self.query_one("#bot-detail", Static).update("\n".join(lines))

    async def _refresh_portfolio(self):
        total_pnl = 0.0
        live_pnl = 0.0
        paper_pnl = 0.0
        today_pnl = 0.0
        total_trades = 0
        total_wins = 0
        hourly_pnl: dict[int, float] = {}  # hour -> pnl

        today_start = datetime.now(UTC).strftime("%Y-%m-%d 00:00:00")

        for bot in self._bots:
            db_path = self._user_data / f"{bot['mode']}-{bot['strategy']}-{bot['exchange']}.sqlite"
            if not db_path.exists():
                continue
            try:
                async with aiosqlite.connect(str(db_path)) as db:
                    # All-time
                    cursor = await db.execute(
                        "SELECT COUNT(*) as cnt, "
                        "COALESCE(SUM(close_profit_abs), 0) as pnl, "
                        "SUM(CASE WHEN close_profit > 0 THEN 1 ELSE 0 END) as wins "
                        "FROM trades WHERE close_date IS NOT NULL"
                    )
                    row = await cursor.fetchone()
                    if row:
                        total_trades += row[0]
                        total_pnl += row[1]
                        total_wins += row[2] or 0
                        if bot["mode"] == "live":
                            live_pnl += row[1]
                        else:
                            paper_pnl += row[1]

                    # Today
                    cursor = await db.execute(
                        "SELECT COALESCE(SUM(close_profit_abs), 0) as pnl "
                        "FROM trades WHERE close_date IS NOT NULL AND close_date >= ?",
                        (today_start,),
                    )
                    row = await cursor.fetchone()
                    if row:
                        today_pnl += row[0]

                    # Hourly P&L for sparkline (last 24h)
                    cursor = await db.execute(
                        "SELECT strftime('%H', close_date) as hr, "
                        "COALESCE(SUM(close_profit_abs), 0) as pnl "
                        "FROM trades WHERE close_date IS NOT NULL "
                        "AND close_date >= datetime('now', '-24 hours') "
                        "GROUP BY hr"
                    )
                    for row in await cursor.fetchall():
                        hr = int(row[0])
                        hourly_pnl[hr] = hourly_pnl.get(hr, 0) + row[1]
            except Exception:
                continue

        wr = (total_wins / total_trades * 100) if total_trades > 0 else 0
        pnl_color = "green" if total_pnl >= 0 else "red"
        today_color = "green" if today_pnl >= 0 else "red"
        live_color = "green" if live_pnl >= 0 else "red"
        paper_color = "green" if paper_pnl >= 0 else "red"

        self.query_one("#total-pnl", Static).update(
            f"All-time: [{pnl_color}]{total_pnl:+.2f}[/] ({total_trades}t)"
        )
        self.query_one("#today-pnl", Static).update(
            f"Today:    [{today_color}]{today_pnl:+.2f}[/]"
        )
        self.query_one("#live-paper-pnl", Static).update(
            f"Live: [{live_color}]{live_pnl:+.2f}[/] | Paper: [{paper_color}]{paper_pnl:+.2f}[/]"
        )
        self.query_one("#overall-wr", Static).update(
            f"Win rate: {wr:.1f}% ({total_wins}/{total_trades})"
        )

        # Sparkline: build 24-element list by hour
        now_hour = datetime.now(UTC).hour
        spark_data = []
        for i in range(24):
            hr = (now_hour - 23 + i) % 24
            spark_data.append(hourly_pnl.get(hr, 0))
        self._pnl_history = spark_data

        try:
            sparkline = self.query_one("#pnl-spark", Sparkline)
            sparkline.data = spark_data
            label = self.query_one("#pnl-sparkline-label", Static)
            label.update("[dim]24h P&L trend[/]")
        except Exception:
            pass

    def _refresh_regime(self):
        regime_path = self._user_data / "regime_state.json"
        if not regime_path.exists():
            return
        try:
            data = json.loads(regime_path.read_text())
            state = data.get("current_state", {})
            regime = state.get("detected_regime", "unknown")
            vol = state.get("volatility_regime", "unknown")
            bucket = state.get("strategy_bucket", "unknown")
            conf = state.get("confidence", 0)
            mult = state.get("position_size_multiplier", 1.0)

            regime_colors = {
                "trending_up": "green",
                "trending_down": "red",
                "ranging": "yellow",
                "volatility_spike": "bold red",
            }
            color = regime_colors.get(regime, "white")
            vol_colors = {"low": "green", "normal": "yellow", "high": "red"}
            vol_color = vol_colors.get(vol, "white")

            self.query_one("#regime-type", Static).update(f"Regime: [{color}]{regime}[/]")
            self.query_one("#regime-vol", Static).update(f"Vol:    [{vol_color}]{vol}[/]")
            self.query_one("#regime-bucket", Static).update(f"Bucket: {bucket}")
            self.query_one("#regime-conf", Static).update(f"Conf:   {conf:.0%}")
            self.query_one("#regime-mult", Static).update(f"Size:   {mult:.1f}x")
        except Exception:
            pass

    def _refresh_exchanges(self):
        health_path = self._user_data / "health_status.json"
        if not health_path.exists():
            return
        try:
            data = json.loads(health_path.read_text())
            exchanges = data.get("exchanges", {})
            for ex_key, display_id in [("kraken", "ex-kraken"), ("binance-us", "ex-binanceus")]:
                info = exchanges.get(ex_key, {})
                if info.get("ok"):
                    self.query_one(f"#{display_id}", Static).update(
                        f"{ex_key.title()}: [green]● online[/]"
                    )
                else:
                    err = info.get("error", "unreachable")[:20]
                    self.query_one(f"#{display_id}", Static).update(
                        f"{ex_key.title()}: [red]○ {err}[/]"
                    )
        except Exception:
            pass

    def _refresh_resources(self):
        try:
            import psutil
            cpu = psutil.cpu_percent(interval=0)
            mem = psutil.virtual_memory()
            disk = psutil.disk_usage(str(PROJECT_ROOT))

            cpu_color = "red" if cpu > 90 else "yellow" if cpu > 70 else "green"
            mem_color = "red" if mem.percent > 90 else "yellow" if mem.percent > 70 else "green"
            disk_color = "red" if disk.percent > 90 else "yellow" if disk.percent > 80 else "green"

            self.query_one("#sys-cpu", Static).update(f"CPU:  [{cpu_color}]{cpu:.0f}%[/]")
            self.query_one("#sys-mem", Static).update(f"Mem:  [{mem_color}]{mem.percent:.0f}%[/]")
            self.query_one("#sys-disk", Static).update(f"Disk: [{disk_color}]{disk.percent:.0f}%[/]")

            running = sum(1 for b in self._bots if self._is_bot_running(b))
            total = len(self._bots)
            bot_color = "green" if running == total else "yellow" if running > 0 else "red"
            self.query_one("#sys-bots", Static).update(f"Bots: [{bot_color}]{running}/{total}[/]")
        except ImportError:
            pass

    def _refresh_timers(self):
        """Show systemd timer status for money-printer units."""
        timers = [
            "money-printer-health",
            "money-printer-digest",
            "money-printer-reserve-rebalance",
            "money-printer-staking",
            "money-printer-graduation",
        ]
        lines = []
        for timer in timers:
            short = timer.replace("money-printer-", "")
            try:
                result = subprocess.run(
                    ["systemctl", "--user", "is-active", f"{timer}.timer"],
                    capture_output=True, text=True, timeout=2,
                )
                active = result.stdout.strip()
                if active == "active":
                    color = "green"
                    icon = "●"
                elif active == "inactive":
                    color = "dim"
                    icon = "○"
                else:
                    color = "red"
                    icon = "○"
                lines.append(f"  {icon} [{color}]{short}[/]")
            except Exception:
                lines.append(f"  ○ [dim]{short}[/]")

        self.query_one("#timer-status", Static).update(
            "\n".join(lines) if lines else "[dim]No timers[/]"
        )

    async def _refresh_top_strategies(self):
        strat_pnl: dict[str, tuple[float, int, int]] = {}

        for bot in self._bots:
            db_path = self._user_data / f"{bot['mode']}-{bot['strategy']}-{bot['exchange']}.sqlite"
            if not db_path.exists():
                continue
            try:
                async with aiosqlite.connect(str(db_path)) as db:
                    cursor = await db.execute(
                        "SELECT COUNT(*) as cnt, "
                        "COALESCE(SUM(close_profit_abs), 0) as pnl, "
                        "SUM(CASE WHEN close_profit > 0 THEN 1 ELSE 0 END) as wins "
                        "FROM trades WHERE close_date IS NOT NULL"
                    )
                    row = await cursor.fetchone()
                    if row and row[0] > 0:
                        strat = bot["strategy"]
                        prev = strat_pnl.get(strat, (0.0, 0, 0))
                        strat_pnl[strat] = (prev[0] + row[1], prev[1] + row[0], prev[2] + (row[2] or 0))
            except Exception:
                continue

        if strat_pnl:
            sorted_strats = sorted(strat_pnl.items(), key=lambda x: x[1][0], reverse=True)
            lines = []
            for strat, (pnl, trades, wins) in sorted_strats[:5]:
                color = "green" if pnl >= 0 else "red"
                short = strat.replace("Strategy", "")
                wr = (wins / trades * 100) if trades > 0 else 0
                lines.append(f"  [{color}]{pnl:+.1f}[/] {short} ({wr:.0f}%)")
            self.query_one("#top-strats", Static).update("\n".join(lines))
        else:
            self.query_one("#top-strats", Static).update("No trades yet")

    # ------------------------------------------------------------------
    # Secondary refresh (10s) — Trades & Balances tabs
    # ------------------------------------------------------------------

    async def refresh_secondary(self):
        if self._paused:
            return
        await self._refresh_recent_trades()
        await self._refresh_open_trades()
        await self._refresh_arb_opportunities()
        self._refresh_staking()
        self._refresh_exchange_balances()
        self._refresh_fund_flow()
        self._refresh_transfer_history()
        self._refresh_alerts()

    async def _refresh_recent_trades(self):
        if not self._trades_table_ready:
            return

        all_trades = []
        for bot in self._bots:
            db_path = self._user_data / f"{bot['mode']}-{bot['strategy']}-{bot['exchange']}.sqlite"
            if not db_path.exists():
                continue
            try:
                async with aiosqlite.connect(str(db_path)) as db:
                    db.row_factory = aiosqlite.Row
                    cursor = await db.execute(
                        "SELECT pair, close_profit_abs, close_profit, close_date, "
                        "exit_reason, is_short "
                        "FROM trades WHERE close_date IS NOT NULL "
                        "ORDER BY close_date DESC LIMIT 10"
                    )
                    for row in await cursor.fetchall():
                        all_trades.append({
                            "bot": bot["key"],
                            "pair": row["pair"],
                            "pnl": row["close_profit_abs"] or 0,
                            "pct": (row["close_profit"] or 0) * 100,
                            "time": (row["close_date"] or "")[:16],
                            "reason": row["exit_reason"] or "?",
                            "side": "short" if row["is_short"] else "long",
                        })
            except Exception:
                continue

        all_trades.sort(key=lambda t: t["time"], reverse=True)

        try:
            table = self.query_one("#trades-table", DataTable)
            table.clear()
            for trade in all_trades[:30]:
                pnl_str = f"{trade['pnl']:+.2f}"
                pct_str = f"{trade['pct']:+.1f}%"
                table.add_row(
                    trade["time"],
                    trade["bot"][:18],
                    trade["pair"],
                    trade["side"],
                    pnl_str,
                    pct_str,
                    trade["reason"][:12],
                )
        except Exception:
            pass

    async def _refresh_open_trades(self):
        open_lines = []
        for bot in self._bots:
            db_path = self._user_data / f"{bot['mode']}-{bot['strategy']}-{bot['exchange']}.sqlite"
            if not db_path.exists():
                continue
            try:
                async with aiosqlite.connect(str(db_path)) as db:
                    db.row_factory = aiosqlite.Row
                    cursor = await db.execute(
                        "SELECT pair, stake_amount, open_rate, open_date "
                        "FROM trades WHERE close_date IS NULL ORDER BY open_date DESC"
                    )
                    for row in await cursor.fetchall():
                        mode_tag = "[red]L[/]" if bot["mode"] == "live" else "[dim]P[/]"
                        age = ""
                        if row["open_date"]:
                            try:
                                opened = datetime.fromisoformat(
                                    row["open_date"].replace("Z", "+00:00")
                                )
                                hours = (datetime.now(UTC) - opened).total_seconds() / 3600
                                age = f" ({hours:.0f}h)"
                            except Exception:
                                pass
                        open_lines.append(
                            f"  {mode_tag} {row['pair']:12s} "
                            f"stake={row['stake_amount']:.1f} "
                            f"entry={row['open_rate']:.6f}{age}"
                        )
            except Exception:
                continue

        self.query_one("#open-trades-list", Static).update(
            "\n".join(open_lines) if open_lines else "No open trades"
        )

    async def _refresh_arb_opportunities(self):
        arb_db = self._user_data / "arbitrage_scanner.db"
        if not arb_db.exists():
            self.query_one("#arb-list", Static).update("No arb data")
            return

        try:
            async with aiosqlite.connect(str(arb_db)) as db:
                db.row_factory = aiosqlite.Row
                cursor = await db.execute(
                    "SELECT timestamp, strategy, pair_or_path, buy_exchange, sell_exchange, "
                    "net_profit_pct, trade_size_usd "
                    "FROM arbitrage_opportunities "
                    "WHERE net_profit_pct > 0 "
                    "ORDER BY timestamp DESC LIMIT 8"
                )
                rows = await cursor.fetchall()

                if rows:
                    lines = []
                    for row in rows:
                        spread = row["net_profit_pct"]
                        color = "green" if spread > 0.5 else "yellow" if spread > 0.2 else "dim"
                        pair = row["pair_or_path"][:12]
                        route = f"{row['buy_exchange'][:3]}→{row['sell_exchange'][:3]}"
                        time_str = (row["timestamp"] or "")[-8:-3]  # HH:MM
                        lines.append(
                            f"  [{color}]{spread:+.2f}%[/] {pair} {route} {time_str}"
                        )
                    self.query_one("#arb-list", Static).update("\n".join(lines))
                else:
                    self.query_one("#arb-list", Static).update("No recent opportunities")
        except Exception:
            self.query_one("#arb-list", Static).update("Arb DB unavailable")

    def _refresh_staking(self):
        staking_db = self._user_data / "trust_wallet_staking.db"
        if not staking_db.exists():
            self.query_one("#staking-list", Static).update("No staking data")
            return

        try:
            import sqlite3
            conn = sqlite3.connect(str(staking_db))
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                "SELECT asset, chain, amount, rewards_apy, rewards_accrued, usd_value "
                "FROM staking_positions ORDER BY usd_value DESC"
            ).fetchall()
            conn.close()

            if rows:
                lines = []
                total_usd = 0
                for row in rows:
                    asset = row["asset"]
                    amount = float(row["amount"]) if row["amount"] else 0
                    apy = row["rewards_apy"] or 0
                    usd = row["usd_value"] or 0
                    rewards = float(row["rewards_accrued"]) if row["rewards_accrued"] else 0
                    total_usd += usd
                    apy_color = "green" if apy > 5 else "yellow" if apy > 2 else "dim"
                    lines.append(
                        f"  {asset:5s} {amount:>10.2f} [{apy_color}]{apy:.1f}%[/] ${usd:.0f}"
                    )
                    if rewards > 0:
                        lines.append(f"         rewards: {rewards:.4f}")
                lines.append(f"  [bold]Total: ${total_usd:,.0f}[/]")
                self.query_one("#staking-list", Static).update("\n".join(lines))
            else:
                self.query_one("#staking-list", Static).update("No staking positions")
        except Exception:
            self.query_one("#staking-list", Static).update("Staking DB unavailable")

    async def _fetch_balances_async(self):
        """Fetch live balances from exchanges + wallets in a background thread."""
        if self._paused or self._balance_fetching:
            return

        self._balance_fetching = True
        try:
            from fund_flow.manager import FundFlowManager

            balances = await asyncio.to_thread(FundFlowManager().get_all_balances)
            self._cached_balances = balances
            self._balance_fetch_error = None
            self._balance_last_ts = datetime.now(UTC).strftime("%H:%M:%S")
        except Exception as exc:
            logger.warning("Balance fetch failed: %s", exc)
            self._balance_fetch_error = str(exc)[:60]
        finally:
            self._balance_fetching = False

        # Update display from cache
        self._render_exchange_balances()

    def _render_exchange_balances(self):
        """Render balance panel from cached data."""
        if self._cached_balances is None:
            if self._balance_fetching:
                self.query_one("#exchange-bals", Static).update("  [dim]Fetching balances...[/]")
            elif self._balance_fetch_error:
                self.query_one("#exchange-bals", Static).update(
                    f"  [red]Error: {self._balance_fetch_error}[/]\n"
                    f"  [dim]Check API keys in .env[/]"
                )
            return

        data = self._cached_balances
        lines = []

        # Timestamp + status
        status = "[yellow]updating...[/]" if self._balance_fetching else "[green]live[/]"
        lines.append(f"  [dim]{self._balance_last_ts}[/] {status}")
        if self._balance_fetch_error:
            lines.append(f"  [red]Last error: {self._balance_fetch_error}[/]")
        lines.append("")

        # Exchange balances
        exchanges = data.get("exchanges", {})
        for ex_name, ex_data in exchanges.items():
            error = ex_data.get("error")
            usdt_val = ex_data.get("usdt_value", 0)
            val_color = "green" if usdt_val > 0 else "dim"
            lines.append(f"  [bold]{ex_name}[/]  [{val_color}]${usdt_val:,.2f}[/]")

            if error:
                lines.append(f"    [red]{error[:40]}[/]")
                continue

            free = ex_data.get("free", {})
            # Sort by USD value estimate (largest first), show non-zero
            assets = [(asset, amount) for asset, amount in free.items() if amount and amount > 0]
            assets.sort(key=lambda x: x[1], reverse=True)
            for asset, amount in assets[:8]:
                total_amt = ex_data.get("total", {}).get(asset, amount)
                if amount >= 1:
                    lines.append(f"    {asset:6s} {amount:>12.4f}  (total: {total_amt:.4f})")
                else:
                    lines.append(f"    {asset:6s} {amount:>12.8f}  (total: {total_amt:.8f})")
            if len(assets) > 8:
                lines.append(f"    [dim]+{len(assets) - 8} more[/]")
            if not assets:
                lines.append("    [dim]no balances[/]")
            lines.append("")

        # Wallet balances
        wallets = data.get("wallets", {})
        if wallets:
            lines.append("  [bold]Wallets[/]")
            for chain, w_data in wallets.items():
                asset = w_data.get("asset", chain.upper())
                usdt_val = w_data.get("usdt_value", 0)
                val_color = "green" if usdt_val > 0 else "dim"

                # Different display for staking vs simple wallets
                staked = w_data.get("staked", w_data.get("balance", 0))
                apy = w_data.get("apy_pct", 0)
                rewards = w_data.get("rewards", 0)

                line = f"    {asset:5s} {staked:>10.4f}"
                if apy:
                    apy_color = "green" if apy > 5 else "yellow" if apy > 2 else "dim"
                    line += f"  [{apy_color}]{apy:.1f}%[/]"
                if rewards:
                    line += f"  +{rewards:.4f}"
                line += f"  [{val_color}]${usdt_val:,.0f}[/]"
                lines.append(line)
            lines.append("")

        # Total
        total = data.get("total_usdt", 0)
        total_color = "green" if total > 0 else "red"
        lines.append(f"  [bold]Total Portfolio: [{total_color}]${total:,.2f}[/][/]")

        self.query_one("#exchange-bals", Static).update("\n".join(lines))

    def _refresh_exchange_balances(self):
        """Render cached balances (called from refresh_secondary)."""
        self._render_exchange_balances()

    def _refresh_fund_flow(self):
        ff_config_path = self._config_dir / "fund-flow.json"
        if not ff_config_path.exists():
            return

        try:
            data = json.loads(ff_config_path.read_text())
            alloc = data.get("capital_allocation", {})
            thresholds = data.get("thresholds", {})
            safety = data.get("safety", {})

            lines = [
                "  [bold]Capital Allocation[/]",
                f"    Reinvest:  {alloc.get('reinvest_pct', 0)}%",
                f"    XMR rsv:   {alloc.get('xmr_reserve_pct', 0)}%",
                f"    Withdraw:  {alloc.get('withdraw_pct', 0)}%",
                "",
                "  [bold]Thresholds[/]",
                f"    Min profit: ${thresholds.get('min_profit_to_withdraw', 0)}",
                f"    Max bal:    ${thresholds.get('max_exchange_balance_usdt', 0)}",
                f"    Min bal:    ${thresholds.get('min_exchange_balance_usdt', 0)}",
                f"    Rebal:      {thresholds.get('rebalance_trigger_pct', 0)}%",
                "",
                "  [bold]Safety[/]",
                f"    Max wdraw:  ${safety.get('max_single_withdrawal_usdt', 0)}",
                f"    Max XMR:    {safety.get('max_single_xmr_send', 0)} XMR",
                f"    Cooldown:   {safety.get('cooldown_hours', 0)}h",
                f"    Confirm:    {'yes' if safety.get('require_confirmation') else 'no'}",
            ]
            enabled = data.get("enabled", False)
            mode = data.get("mode", "suggest")
            status_color = "green" if enabled else "red"
            lines.insert(0, f"  [{status_color}]{'ENABLED' if enabled else 'DISABLED'}[/] mode={mode}")

            self.query_one("#ff-config", Static).update("\n".join(lines))
        except Exception:
            pass

    def _refresh_transfer_history(self):
        log_path = self._user_data / "fund-flow-log.json"
        if not log_path.exists():
            return

        try:
            entries = json.loads(log_path.read_text())
            if not isinstance(entries, list):
                return

            lines = []
            for entry in entries[-8:]:
                ts = entry.get("timestamp", "")[:10]
                action = entry.get("type", "?")
                asset = entry.get("asset", "?")
                amount = entry.get("amount", 0)
                status = entry.get("status", "?")
                status_color = "green" if status == "completed" else "yellow"
                lines.append(
                    f"  {ts} {action} {amount} {asset} [{status_color}]{status}[/]"
                )

            self.query_one("#transfer-history", Static).update(
                "\n".join(lines) if lines else "No transfers yet"
            )
        except Exception:
            pass

    async def _refresh_strategy_comparison(self):
        """Build strategy comparison table from trade DBs."""
        if not self._strat_table_ready:
            return

        # Load graduation status
        grad_path = self._user_data / "graduation_status.json"
        if grad_path.exists():
            try:
                self._graduation_data = json.loads(grad_path.read_text())
            except Exception:
                pass

        strat_data: dict[str, dict] = {}

        for bot in self._bots:
            db_path = self._user_data / f"{bot['mode']}-{bot['strategy']}-{bot['exchange']}.sqlite"
            if not db_path.exists():
                continue

            strat = bot["strategy"]
            if strat not in strat_data:
                info = STRATEGY_INFO.get(strat, {})
                strat_data[strat] = {
                    "type": info.get("type", "?"),
                    "tf": info.get("timeframe", "?"),
                    "pnl": 0.0, "trades": 0, "wins": 0,
                    "durations": [], "drawdowns": [], "pnls": [],
                }

            try:
                async with aiosqlite.connect(str(db_path)) as db:
                    db.row_factory = aiosqlite.Row
                    cursor = await db.execute(
                        "SELECT close_profit_abs, close_profit, "
                        "open_date, close_date "
                        "FROM trades WHERE close_date IS NOT NULL"
                    )
                    for row in await cursor.fetchall():
                        sd = strat_data[strat]
                        pnl = row["close_profit_abs"] or 0
                        sd["pnl"] += pnl
                        sd["trades"] += 1
                        sd["pnls"].append(pnl)
                        if (row["close_profit"] or 0) > 0:
                            sd["wins"] += 1
                        # Duration
                        if row["open_date"] and row["close_date"]:
                            try:
                                opened = datetime.fromisoformat(
                                    str(row["open_date"]).replace("Z", "+00:00")
                                )
                                closed = datetime.fromisoformat(
                                    str(row["close_date"]).replace("Z", "+00:00")
                                )
                                dur_h = (closed - opened).total_seconds() / 3600
                                sd["durations"].append(dur_h)
                            except Exception:
                                pass
            except Exception:
                continue

        # Populate table
        table = self.query_one("#strat-compare-table", DataTable)
        table.clear()

        for strat, sd in sorted(strat_data.items(), key=lambda x: x[1]["pnl"], reverse=True):
            trades = sd["trades"]
            wr = (sd["wins"] / trades * 100) if trades > 0 else 0
            avg_pnl = (sd["pnl"] / trades) if trades > 0 else 0
            avg_dur = (sum(sd["durations"]) / len(sd["durations"])) if sd["durations"] else 0

            # Max drawdown from cumulative P&L
            max_dd = 0.0
            if sd["pnls"]:
                cumulative = 0.0
                peak = 0.0
                for p in sd["pnls"]:
                    cumulative += p
                    if cumulative > peak:
                        peak = cumulative
                    dd = peak - cumulative
                    if dd > max_dd:
                        max_dd = dd

            short_name = strat.replace("Strategy", "")

            # Find graduation verdict for bots running this strategy
            grad_verdict = "--"
            if self._graduation_data:
                grad_bots = self._graduation_data.get("bots", {})
                for bk, binfo in grad_bots.items():
                    if binfo.get("strategy") == strat:
                        grad_verdict = binfo.get("verdict", "--")
                        break

            table.add_row(
                short_name,
                sd["type"],
                sd["tf"],
                f"{sd['pnl']:+.2f}",
                str(trades),
                f"{wr:.0f}%",
                f"{avg_pnl:+.2f}",
                f"-{max_dd:.2f}",
                f"{avg_dur:.1f}h",
                grad_verdict,
                key=strat,
            )

    def _update_strategy_detail(self, strat_name: str):
        """Show detailed info for a strategy."""
        info = STRATEGY_INFO.get(strat_name, {})
        desc = info.get("desc", "No description available")
        stype = info.get("type", "?")
        tf = info.get("timeframe", "?")

        # Find bots running this strategy
        running_bots = [b for b in self._bots if b["strategy"] == strat_name]

        lines = [
            f"  [bold]{strat_name}[/]",
            f"  {desc}",
            "",
            f"  Type: {stype}  TF: {tf}",
            "",
            f"  [bold]Bots ({len(running_bots)}):[/]",
        ]
        for bot in running_bots:
            running = self._is_bot_running(bot)
            icon = "[green]●[/]" if running else "[red]○[/]"
            lines.append(f"    {icon} {bot['key']} ({bot['exchange']}, {bot['mode']})")

        if not running_bots:
            lines.append("    [dim]No bots configured[/]")

        # Graduation criteria breakdown
        if self._graduation_data:
            grad_bots = self._graduation_data.get("bots", {})
            for bk, binfo in grad_bots.items():
                if binfo.get("strategy") != strat_name:
                    continue
                verdict = binfo.get("verdict", "?")
                v_colors = {"READY": "green", "BORDERLINE": "yellow", "NOT READY": "red"}
                v_color = v_colors.get(verdict, "dim")
                lines.extend([
                    "",
                    f"  [bold]Graduation ({bk}):[/] [{v_color}]{verdict}[/]"
                    f" ({binfo.get('passed', 0)}/{binfo.get('total', 0)})",
                ])
                for crit in binfo.get("criteria", []):
                    if crit.get("skipped"):
                        icon = "[dim]○[/]"
                    elif crit.get("passed"):
                        icon = "[green]✓[/]"
                    else:
                        icon = "[red]✗[/]"
                    lines.append(
                        f"    {icon} {crit['name']}: {crit['value']} ({crit['threshold']})"
                    )
                for rec in binfo.get("recommendations", []):
                    lines.append(f"    [yellow]→ {rec}[/]")
                break

        self.query_one("#strat-detail", Static).update("\n".join(lines))

    def _refresh_alerts(self):
        """Show recent alerts from health_status.json and health DB."""
        health_path = self._user_data / "health_status.json"
        if not health_path.exists():
            return

        try:
            data = json.loads(health_path.read_text())
            failures = data.get("failures", [])
            ts = data.get("timestamp", "")[:16]
            healthy = data.get("overall_healthy", True)

            lines = []
            if healthy:
                lines.append(f"  [green]● Healthy[/] [dim]{ts}[/]")
            else:
                lines.append(f"  [red]● Unhealthy[/] [dim]{ts}[/]")

            if failures:
                lines.append("")
                for failure in failures[-6:]:
                    if failure.startswith("CRITICAL"):
                        lines.append(f"  [bold red]{failure}[/]")
                    elif "stale" in failure.lower() or "warning" in failure.lower():
                        lines.append(f"  [yellow]{failure}[/]")
                    else:
                        lines.append(f"  [red]{failure}[/]")
                if len(failures) > 6:
                    lines.append(f"  [dim]+{len(failures) - 6} more[/]")
            else:
                lines.append("  [dim]No active alerts[/]")

            self.query_one("#alerts-list", Static).update("\n".join(lines))
        except Exception:
            pass

    # ------------------------------------------------------------------
    # Backtest / Hyperopt
    # ------------------------------------------------------------------

    def _get_bt_params(self) -> dict[str, str] | None:
        """Read backtest form values."""
        try:
            strategy = self.query_one("#bt-strategy", Select).value
            exchange = self.query_one("#bt-exchange", Select).value
            tier = self.query_one("#bt-tier", Select).value
            months = self.query_one("#bt-months", Select).value
            if strategy is Select.BLANK:
                self.notify("Select a strategy first", severity="warning")
                return None
            return {
                "strategy": str(strategy),
                "exchange": str(exchange),
                "tier": str(tier),
                "months": str(months),
            }
        except Exception:
            return None

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "btn-backtest":
            self._run_bt_command("backtest")
        elif event.button.id == "btn-hyperopt":
            self._run_bt_command("hyperopt")
        elif event.button.id == "btn-bt-stop":
            self._stop_bt_process()

    def _run_bt_command(self, mode: str):
        """Launch a backtest or hyperopt in a background worker."""
        if self._bt_process and self._bt_process.poll() is None:
            self.notify("A process is already running — stop it first", severity="warning")
            return

        params = self._get_bt_params()
        if not params:
            return

        bt_output = self.query_one("#bt-output", RichLog)
        bt_output.clear()

        if mode == "backtest":
            script = PROJECT_ROOT / "scripts" / "run-backtest.sh"
            cmd = ["bash", str(script), params["strategy"], params["exchange"],
                   params["tier"], params["months"]]
        else:
            script = PROJECT_ROOT / "scripts" / "run-hyperopt.sh"
            cmd = ["bash", str(script), params["strategy"], params["exchange"],
                   params["tier"], "500"]  # default 500 epochs

        bt_output.write(f"[bold cyan]{mode.upper()}[/] {params['strategy']} on {params['exchange']}")
        bt_output.write(f"[dim]$ {' '.join(cmd)}[/]\n")

        self.run_worker(self._stream_bt_output(cmd), exclusive=False)

    async def _stream_bt_output(self, cmd: list[str]):
        """Stream subprocess output to the backtest RichLog."""
        try:
            self._bt_process = await asyncio.to_thread(
                lambda: subprocess.Popen(
                    cmd,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    cwd=PROJECT_ROOT,
                )
            )
            bt_output = self.query_one("#bt-output", RichLog)

            while True:
                line = await asyncio.to_thread(self._bt_process.stdout.readline)
                if not line and self._bt_process.poll() is not None:
                    break
                if line:
                    bt_output.write(line.rstrip())

            rc = self._bt_process.returncode
            color = "green" if rc == 0 else "red"
            bt_output.write(f"\n[{color}]Process exited with code {rc}[/]")
            self._bt_process = None
        except Exception as exc:
            try:
                self.query_one("#bt-output", RichLog).write(f"[red]Error: {exc}[/]")
            except Exception:
                pass

    def _stop_bt_process(self):
        if self._bt_process and self._bt_process.poll() is None:
            self._bt_process.terminate()
            self.notify("Process terminated", severity="information")
            try:
                self.query_one("#bt-output", RichLog).write("[yellow]TERMINATED[/]")
            except Exception:
                pass
        else:
            self.notify("No process running", severity="warning")

    # ------------------------------------------------------------------
    # Log file tailing
    # ------------------------------------------------------------------

    def _poll_log_file(self):
        """Read new lines from the selected bot's log file."""
        if not self._log_bot_key or self._paused:
            return

        log_path = PROJECT_ROOT / "logs" / f"bot-{self._log_bot_key}.log"
        if not log_path.exists():
            return

        try:
            file_size = log_path.stat().st_size

            # On first open, show last 4KB to avoid flooding
            if self._log_file_pos == 0 and file_size > 4096:
                self._log_file_pos = file_size - 4096

            if file_size <= self._log_file_pos:
                return

            log_output = self.query_one("#log-output", RichLog)
            with open(log_path, "r", errors="replace") as f:
                f.seek(self._log_file_pos)
                new_data = f.read()
                self._log_file_pos = f.tell()

            for line in new_data.splitlines():
                # Colorize log levels
                if " ERROR " in line or "ERROR:" in line:
                    log_output.write(f"[red]{line}[/]")
                elif " WARNING " in line or "WARNING:" in line:
                    log_output.write(f"[yellow]{line}[/]")
                elif " INFO " in line:
                    log_output.write(line)
                else:
                    log_output.write(f"[dim]{line}[/]")
        except Exception:
            pass

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _is_bot_running(self, bot: dict[str, str]) -> bool:
        pid_file = self._user_data / f".bot-{bot['key']}.pid"
        if not pid_file.exists():
            return False
        try:
            pid = int(pid_file.read_text().strip())
            os.kill(pid, 0)
            return True
        except (ValueError, OSError):
            return False

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------

    def action_quit(self):
        self.exit()

    def action_refresh_now(self):
        self.run_worker(self.refresh_data())
        self.run_worker(self.refresh_secondary())

    def action_toggle_feed(self):
        feed = self.query_one("#feed", LiveFeed)
        self._feed_visible = not self._feed_visible
        feed.display = self._feed_visible

    def action_toggle_pause(self):
        feed = self.query_one("#feed", LiveFeed)
        if self._paused:
            self._paused = False
            feed.write("[bold green]RESUMED[/]")
            self.sub_title = ""
        else:
            self._paused = True
            feed.write("[bold yellow]PAUSED[/]")
            self.sub_title = "PAUSED"

    def action_tab_dashboard(self):
        self.query_one("#tabs", TabbedContent).active = "tab-dash"

    def action_tab_trades(self):
        self.query_one("#tabs", TabbedContent).active = "tab-trades"

    def action_tab_balances(self):
        self.query_one("#tabs", TabbedContent).active = "tab-balances"

    def action_tab_logs(self):
        self.query_one("#tabs", TabbedContent).active = "tab-logs"

    def action_tab_backtest(self):
        self.query_one("#tabs", TabbedContent).active = "tab-backtest"

    def action_tab_strategies(self):
        self.query_one("#tabs", TabbedContent).active = "tab-strategies"
        self.run_worker(self._refresh_strategy_comparison())

    def action_fetch_balances_now(self):
        self.run_worker(self._fetch_balances_async())

    def action(self, action_name: str):
        """Generic action dispatcher for command palette."""
        method = getattr(self, f"action_{action_name}", None)
        if method:
            result = method()
            if asyncio.iscoroutine(result):
                self.run_worker(result)
        else:
            self.notify(f"Unknown action: {action_name}", severity="error")

    # ------------------------------------------------------------------
    # Bot control actions
    # ------------------------------------------------------------------

    def _get_selected_bot(self) -> dict[str, str] | None:
        if not self._selected_bot_key:
            return None
        return next((b for b in self._bots if b["key"] == self._selected_bot_key), None)

    def _run_trading_ctl(self, *args: str) -> tuple[bool, str]:
        """Run trading-ctl.sh command synchronously."""
        ctl_path = PROJECT_ROOT / "scripts" / "trading-ctl.sh"
        try:
            result = subprocess.run(
                ["bash", str(ctl_path), *args],
                cwd=PROJECT_ROOT,
                capture_output=True,
                text=True,
                timeout=30,
            )
            output = result.stdout.strip() or result.stderr.strip()
            return result.returncode == 0, output
        except Exception as exc:
            return False, str(exc)

    def action_toggle_bot(self):
        """Start or stop the selected bot."""
        bot = self._get_selected_bot()
        if not bot:
            self.notify("No bot selected — highlight a bot first", severity="warning")
            return

        feed = self.query_one("#feed", LiveFeed)
        running = self._is_bot_running(bot)

        if running:
            feed.write(f'[bold yellow]STOPPING[/] {bot["key"]}...')
            success, output = self._run_trading_ctl("stop", bot["key"])
            if success:
                feed.write(f'[bold red]STOPPED[/] {bot["key"]}')
                self.notify(f'{bot["key"]} stopped', severity="information")
            else:
                feed.write(f'[bold red]STOP FAILED[/] {bot["key"]}: {output}')
                self.notify(f'Failed to stop {bot["key"]}', severity="error")
        else:
            if bot["mode"] == "live":
                # Live bots need confirmation
                self.notify(
                    f'Live bot {bot["key"]} — use terminal: trading-ctl.sh start {bot["key"]}',
                    severity="warning",
                    timeout=8,
                )
                feed.write(
                    f'[bold yellow]BLOCKED[/] {bot["key"]} is a live bot. '
                    f'Start from terminal for safety confirmation.'
                )
                return

            feed.write(f'[bold green]STARTING[/] {bot["key"]}...')
            success, output = self._run_trading_ctl("start", bot["key"])
            if success:
                feed.write(f'[bold green]STARTED[/] {bot["key"]}')
                self.notify(f'{bot["key"]} started', severity="information")
            else:
                feed.write(f'[bold red]START FAILED[/] {bot["key"]}: {output}')
                self.notify(f'Failed to start {bot["key"]}', severity="error")

        # Refresh detail panel
        self._update_bot_detail(bot["key"])

    def action_go_live(self):
        """Promote selected paper bot to live (requires terminal confirmation)."""
        bot = self._get_selected_bot()
        if not bot:
            self.notify("No bot selected — highlight a bot first", severity="warning")
            return

        feed = self.query_one("#feed", LiveFeed)

        if bot["mode"] == "live":
            self.notify(f'{bot["key"]} is already live', severity="warning")
            return

        # Going live is dangerous — never auto-execute from TUI
        feed.write(
            f'[bold yellow]GO LIVE[/] {bot["key"]} — '
            f'requires terminal confirmation for safety.'
        )
        feed.write(
            f'[dim]Run: bash scripts/trading-ctl.sh stop {bot["key"]} && '
            f'bash scripts/run-live.sh {bot["strategy"]} {bot["exchange"]} '
            f'{bot.get("tier_cfg", "starter")} {bot.get("pairlist_cfg", "spot-btc-eth")}[/]'
        )
        self.notify(
            f'Go live: see feed for command to run in terminal',
            severity="warning",
            timeout=10,
        )


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def main():
    app = MoneyPrinterTUI()
    app.run()


if __name__ == "__main__":
    main()
