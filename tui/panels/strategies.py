"""Strategy comparison tab widgets."""

from __future__ import annotations

from textual.app import ComposeResult
from textual.widgets import DataTable, Static


class StrategyComparisonTable(Static):
    def compose(self) -> ComposeResult:
        yield Static(
            "STRATEGY COMPARISON  [dim]r=refresh[/]", classes="section-title"
        )
        yield DataTable(id="strat-compare-table", cursor_type="row")


class StrategyDetailPanel(Static):
    def compose(self) -> ComposeResult:
        yield Static("STRATEGY DETAIL", classes="section-title")
        yield Static(
            "[dim]Select a strategy to see details[/]", id="strat-detail"
        )
