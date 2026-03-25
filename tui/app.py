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
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from datetime import datetime, timedelta, UTC

import aiosqlite
from textual.app import App, ComposeResult
from textual.containers import Horizontal, Vertical
from textual.widgets import (
    DataTable,
    Footer,
    Header,
    RichLog,
    Sparkline,
    Static,
    TabbedContent,
    TabPane,
)

PROJECT_ROOT = Path(__file__).parent.parent.resolve()
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from tui.bridge import EventBridge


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
        yield Static("Run fund-flow status to populate", id="exchange-bals")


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


# ---------------------------------------------------------------------------
# Main App
# ---------------------------------------------------------------------------

class MoneyPrinterTUI(App):
    TITLE = "Money Printer"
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
        yield Footer()

    def on_mount(self):
        self._setup_bot_table()
        self._setup_trades_table()
        self.set_interval(2.0, self.refresh_data)
        self.set_interval(0.5, self.consume_events)
        self.set_interval(3.0, self.poll_new_trades)
        self.set_interval(10.0, self.refresh_secondary)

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

    def on_data_table_row_highlighted(self, event: DataTable.RowHighlighted) -> None:
        """Update bot detail panel when a row is highlighted in the bot table."""
        if event.data_table.id != "bot-table":
            return
        if event.row_key is None:
            return

        bot_key = str(event.row_key.value)
        self._selected_bot_key = bot_key
        self._update_bot_detail(bot_key)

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

    def _refresh_exchange_balances(self):
        ff_config_path = self._config_dir / "fund-flow.json"
        if not ff_config_path.exists():
            return

        try:
            data = json.loads(ff_config_path.read_text())
            deposit_addrs = data.get("exchange_deposit_addresses", {})

            # Read cached balance data from health status
            health_path = self._user_data / "health_status.json"
            lines = []

            if health_path.exists():
                health = json.loads(health_path.read_text())
                ts = health.get("timestamp", "")[:16]
                lines.append(f"  [dim]Last check: {ts}[/]")

            # Show configured addresses
            for exchange in ["binanceus", "kraken"]:
                addrs = deposit_addrs.get(exchange, {})
                cached = {k: v for k, v in addrs.items() if isinstance(v, dict) and v.get("address")}
                lines.append(f"  [bold]{exchange}[/]")
                if cached:
                    for asset, info in cached.items():
                        addr = info.get("address", "")[:12]
                        lines.append(f"    {asset}: {addr}...")
                else:
                    lines.append("    No cached addresses")

            # Show withdrawal destinations
            wdests = data.get("withdrawal_destinations", {})
            lines.append("")
            lines.append("  [bold]Wallet Destinations[/]")
            for asset, info in wdests.items():
                addr = info.get("address", "")
                if addr:
                    lines.append(f"    {asset}: {addr[:16]}...")
                else:
                    lines.append(f"    {asset}: [dim]not set[/]")

            self.query_one("#exchange-bals", Static).update("\n".join(lines))
        except Exception:
            pass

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
