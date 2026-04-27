"""Arb Monitor tab widgets — dedicated DEX/CEX spread dashboard."""

from __future__ import annotations

from textual.app import ComposeResult
from textual.widgets import DataTable, Input, Sparkline, Static


class ArbSpreadTable(Static):
    def compose(self) -> ComposeResult:
        yield Static(
            "ARB SPREADS  [dim]filterable[/]", classes="section-title"
        )
        yield Input(
            placeholder="Filter (pair, venue, type...)",
            id="arb-filter-input",
        )
        yield DataTable(id="arb-spread-table", cursor_type="row")


class ArbStatsPanel(Static):
    def compose(self) -> ComposeResult:
        yield Static("ARB STATS", classes="section-title")
        yield Static("[dim]Loading...[/]", id="arb-stats")
        yield Static("SPREAD TREND", classes="section-title")
        yield Sparkline([], id="arb-spread-spark")
