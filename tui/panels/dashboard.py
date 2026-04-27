"""Dashboard tab widgets."""

from __future__ import annotations

from textual.app import ComposeResult
from textual.widgets import DataTable, RichLog, Sparkline, Static


class BotStatusPanel(Static):
    def compose(self) -> ComposeResult:
        yield Static(
            "BOT STATUS  [dim]s=start/stop  g=go live[/]",
            classes="section-title",
        )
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
