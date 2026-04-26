"""Balances tab widgets."""

from __future__ import annotations

from textual.app import ComposeResult
from textual.widgets import Static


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
