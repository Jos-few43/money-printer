"""Help modal screen — shows keybindings and commands."""
from __future__ import annotations

from textual.app import ComposeResult
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widgets import Static


HELP_TEXT = """\
[bold]Money Printer TUI — Keybindings[/]

[bold cyan]Tab Navigation[/]
  [bold]1[/]  Dashboard       [bold]5[/]  Backtest
  [bold]2[/]  Trades          [bold]6[/]  Strategies
  [bold]3[/]  Balances        [bold]7[/]  Arb Monitor
  [bold]4[/]  Logs

[bold cyan]Actions[/]
  [bold]r[/]  Refresh all data
  [bold]s[/]  Start/stop selected bot
  [bold]g[/]  Go live (selected bot)
  [bold]f[/]  Toggle live feed
  [bold]p[/]  Pause/resume all updates
  [bold]n[/]  Toggle trade notifications
  [bold]b[/]  Fetch balances now

[bold cyan]Navigation[/]
  [bold]Ctrl+P[/]   Command palette
  [bold]?[/] / [bold]F1[/]  This help screen
  [bold]q[/]        Quit

[bold cyan]Trades Tab[/]
  Type in the filter box to search trades by pair, bot, or exit reason.

[bold cyan]Arb Monitor Tab[/]
  Type in the filter box to search spreads by pair, venue, or type.

[dim]Press Escape or ? to close[/]\
"""


class HelpScreen(ModalScreen[None]):
    BINDINGS = [
        ("escape", "dismiss_help", "Close"),
        ("question_mark", "dismiss_help", "Close"),
        ("f1", "dismiss_help", "Close"),
    ]

    DEFAULT_CSS = """
    HelpScreen {
        align: center middle;
    }
    #help-container {
        width: 60;
        height: auto;
        max-height: 80%;
        border: solid $accent;
        background: $surface;
        padding: 1 2;
    }
    """

    def compose(self) -> ComposeResult:
        with Vertical(id="help-container"):
            yield Static(HELP_TEXT)

    def action_dismiss_help(self) -> None:
        self.dismiss(None)
