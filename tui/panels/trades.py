"""Trades tab widgets."""

from __future__ import annotations

from textual.app import ComposeResult
from textual.widgets import DataTable, Input, Static


class RecentTradesTable(Static):
    def compose(self) -> ComposeResult:
        yield Static("RECENT TRADES", classes="section-title")
        yield Input(
            placeholder="Filter (pair, bot, reason...)",
            id="trade-filter-input",
        )
        yield DataTable(id="trades-table")


class OpenTradesPanel(Static):
    def compose(self) -> ComposeResult:
        yield Static("OPEN POSITIONS", classes="section-title")
        yield Static("No open trades", id="open-trades-list")


class ArbOpportunities(Static):
    def compose(self) -> ComposeResult:
        yield Static("ARB OPPORTUNITIES", classes="section-title")
        yield Static("Loading...", id="arb-list")
