"""Logs tab widgets."""

from __future__ import annotations

from textual.app import ComposeResult
from textual.widgets import DataTable, RichLog, Static


class LogBotSelector(Static):
    def compose(self) -> ComposeResult:
        yield Static(
            "SELECT BOT  [dim]\u2191\u2193 to navigate[/]",
            classes="section-title",
        )
        yield DataTable(id="log-bot-table", cursor_type="row")


class LogViewer(Static):
    def compose(self) -> ComposeResult:
        yield Static("LOG OUTPUT", classes="section-title")
        yield RichLog(id="log-output", highlight=True, markup=True, wrap=True)
