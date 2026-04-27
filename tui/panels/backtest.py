"""Backtest tab widgets."""

from __future__ import annotations

from textual.app import ComposeResult
from textual.widgets import Button, Label, RichLog, Select, Static

from tui.constants import discover_strategies, discover_options


class BacktestControls(Static):
    def compose(self) -> ComposeResult:
        yield Static("BACKTEST / HYPEROPT", classes="section-title")
        yield Label("Strategy:")
        yield Select(
            discover_strategies(), id="bt-strategy", value=Select.BLANK
        )
        yield Label("Exchange:")
        yield Select(
            discover_options("exchange", exclude_patterns=["live", "paper"]),
            id="bt-exchange",
            value="binanceus",
        )
        yield Label("Tier:")
        yield Select(
            discover_options("tiers", exclude_patterns=["paper", "live"]),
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


class BacktestResultsPanel(Static):
    """Shows structured backtest results after a run completes."""

    def compose(self) -> ComposeResult:
        yield Static("RESULTS", classes="section-title")
        yield Static("[dim]Run a backtest to see results[/]", id="bt-results")
