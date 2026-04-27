"""Command palette provider for the Money Printer TUI."""

from __future__ import annotations

from functools import partial

from textual.command import Hit, Hits, Provider


class MoneyPrinterCommands(Provider):
    """Custom commands for the command palette (Ctrl+P)."""

    async def search(self, query: str) -> Hits:
        from tui.app import MoneyPrinterTUI

        app = self.app
        assert isinstance(app, MoneyPrinterTUI)

        commands: list[tuple[str, str, str]] = [
            ("Dashboard", "Switch to Dashboard tab", "tab_dashboard"),
            ("Trades", "Switch to Trades tab", "tab_trades"),
            ("Balances", "Switch to Balances tab", "tab_balances"),
            ("Logs", "Switch to Logs tab", "tab_logs"),
            ("Backtest", "Switch to Backtest tab", "tab_backtest"),
            (
                "Strategies",
                "Switch to Strategy Comparison tab",
                "tab_strategies",
            ),
            ("Arb Monitor", "Switch to Arb Monitor tab", "tab_arb"),
            ("Refresh", "Refresh all data now", "refresh_now"),
            ("Pause", "Toggle pause/resume", "toggle_pause"),
            ("Feed", "Toggle live feed visibility", "toggle_feed"),
            ("Start/Stop Bot", "Start or stop the selected bot", "toggle_bot"),
            ("Go Live", "Promote selected bot to live", "go_live"),
            (
                "Fetch Balances",
                "Fetch exchange balances now",
                "fetch_balances_now",
            ),
            (
                "Toggle Notifications",
                "Enable/disable trade notifications",
                "toggle_notifications",
            ),
            ("Help", "Show keybinding help", "show_help"),
            ("Quit", "Exit the TUI", "quit"),
        ]

        for bot in app._bots:
            running = app._is_bot_running(bot)
            verb = "Stop" if running else "Start"
            commands.append(
                (
                    f"{verb} {bot['key']}",
                    f"{verb} bot {bot['key']} ({bot['exchange']})",
                    "toggle_bot",
                )
            )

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
