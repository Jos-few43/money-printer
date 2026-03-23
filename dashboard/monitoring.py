"""
Streamlit Monitoring Dashboard for Money-Printer Trading Bot System

Displays real-time status, P&L, positions, trade history, system health,
and on-chain signals for all active trading bots.

Usage:
    streamlit run dashboard/monitoring.py

Requirements:
    streamlit>=1.28.0
    streamlit-autorefresh>=1.0.1
    plotly>=5.18.0
    pandas>=2.0.0
    psutil>=5.9.0
"""

from __future__ import annotations

import json
import logging
import os
import psutil
import sqlite3
import subprocess
import sys
import time
from dataclasses import dataclass
from datetime import datetime, UTC
from pathlib import Path
from typing import Optional

import pandas as pd
import plotly.graph_objects as go
import plotly.express as px
import streamlit as st
from streamlit_autorefresh import st_autorefresh

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

BASE_DIR = Path(__file__).parent.parent
USER_DATA_DIR = BASE_DIR / "user_data"
CONFIG_DIR = BASE_DIR / "config"
ONCHAIN_DIR = BASE_DIR / "onchain"
SCRIPTS_DIR = BASE_DIR / "scripts"

# Bot configurations (1 live on Kraken, 5 paper trading)
BOT_CONFIGS = [
    {
        "name": "BollingerBounce-Kraken-Live",
        "strategy": "BollingerBounceStrategy",
        "exchange": "kraken",
        "mode": "live",
    },
    {
        "name": "BollingerBounce-BinanceUS-Paper",
        "strategy": "BollingerBounceStrategy",
        "exchange": "binance-us",
        "mode": "paper",
    },
    {
        "name": "EMATrend-BinanceUS-Paper",
        "strategy": "EMATrendStrategy",
        "exchange": "binance-us",
        "mode": "paper",
    },
    {
        "name": "MACDCross-BinanceUS-Paper",
        "strategy": "MACDCrossStrategy",
        "exchange": "binance-us",
        "mode": "paper",
    },
    {
        "name": "RSIMACD-BinanceUS-Paper",
        "strategy": "RSIMACDStrategy",
        "exchange": "binance-us",
        "mode": "paper",
    },
    {
        "name": "Brr-BinanceUS-Paper",
        "strategy": "BrrStrategy",
        "exchange": "binance-us",
        "mode": "paper",
    },
]

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------

logging.basicConfig(
    level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s"
)
logger = logging.getLogger("monitoring_dashboard")

# ---------------------------------------------------------------------------
# Data Classes
# ---------------------------------------------------------------------------


@dataclass
class BotStatus:
    """Status of a trading bot."""

    name: str
    strategy: str
    exchange: str
    mode: str
    is_running: bool
    pid: Optional[int]
    uptime_seconds: float
    last_trade: Optional[datetime]
    total_trades: int
    open_positions: int


@dataclass
class Position:
    """Open position details."""

    pair: str
    strategy: str
    exchange: str
    entry_price: float
    current_price: float
    amount: float
    stake_amount: float
    open_date: Optional[datetime]
    unrealized_pnl: float
    unrealized_pnl_pct: float


@dataclass
class Trade:
    """Trade record."""

    pair: str
    strategy: str
    exchange: str
    open_date: Optional[datetime]
    close_date: Optional[datetime]
    open_rate: float
    close_rate: Optional[float]
    amount: float
    stake_amount: float
    close_profit_abs: Optional[float]
    close_profit: Optional[float]
    is_open: bool
    exit_reason: Optional[str]


@dataclass
class OnChainSignal:
    """On-chain signal data."""

    symbol: str
    whale_signal: str
    flow_signal: str
    funding_signal: str
    combined_score: float
    confidence: str
    timestamp: int


@dataclass
class SystemHealth:
    """System health metrics."""

    cpu_percent: float
    memory_percent: float
    disk_percent: float
    disk_free_gb: float
    network_sent_mb: float
    network_recv_mb: float


# ---------------------------------------------------------------------------
# Database Functions
# ---------------------------------------------------------------------------


@st.cache_data(ttl=5)
def get_db_path(strategy: str, exchange: str, mode: str) -> Path:
    """Get the SQLite database path for a strategy/exchange/mode combo."""
    # Handle exchange name variations
    exchange_map = {
        "binance-us": "binance-us",
        "binanceus": "binance-us",
        "kraken": "kraken",
    }
    normalized_exchange = exchange_map.get(exchange, exchange)

    db_name = f"{mode}-{strategy}-{normalized_exchange}.sqlite"
    return USER_DATA_DIR / db_name


@st.cache_data(ttl=5)
def query_trades(db_path: Path, limit: int = 20) -> list[Trade]:
    """Query recent trades from SQLite database."""
    if not db_path.exists():
        return []

    try:
        conn = sqlite3.connect(db_path)
        cursor = conn.cursor()

        cursor.execute(
            """
            SELECT pair, strategy, exchange, open_date, close_date,
                   open_rate, close_rate, amount, stake_amount,
                   close_profit_abs, close_profit, is_open, exit_reason
            FROM trades
            ORDER BY open_date DESC
            LIMIT ?
        """,
            (limit,),
        )

        trades = []
        for row in cursor.fetchall():
            trades.append(
                Trade(
                    pair=row[0] or "",
                    strategy=row[1] or "",
                    exchange=row[2] or "",
                    open_date=datetime.fromisoformat(row[3]) if row[3] else None,
                    close_date=datetime.fromisoformat(row[4]) if row[4] else None,
                    open_rate=row[5] or 0.0,
                    close_rate=row[6],
                    amount=row[7] or 0.0,
                    stake_amount=row[8] or 0.0,
                    close_profit_abs=row[9],
                    close_profit=row[10],
                    is_open=bool(row[11]),
                    exit_reason=row[12],
                )
            )

        conn.close()
        return trades

    except Exception as e:
        logger.error(f"Failed to query trades from {db_path}: {e}")
        return []


@st.cache_data(ttl=5)
def query_open_positions(db_path: Path) -> list[Position]:
    """Query open positions from SQLite database."""
    if not db_path.exists():
        return []

    try:
        conn = sqlite3.connect(db_path)
        cursor = conn.cursor()

        cursor.execute("""
            SELECT pair, strategy, exchange, open_rate, amount,
                   stake_amount, open_date
            FROM trades
            WHERE is_open = 1
            ORDER BY open_date DESC
        """)

        positions = []
        for row in cursor.fetchall():
            # Calculate unrealized P&L (simplified - would need current price)
            entry_price = row[3] or 0.0
            amount = row[4] or 0.0
            stake_amount = row[5] or 0.0

            positions.append(
                Position(
                    pair=row[0] or "",
                    strategy=row[1] or "",
                    exchange=row[2] or "",
                    entry_price=entry_price,
                    current_price=entry_price,  # Would need live price API
                    amount=amount,
                    stake_amount=stake_amount,
                    open_date=datetime.fromisoformat(row[6]) if row[6] else None,
                    unrealized_pnl=0.0,  # Would calculate with current price
                    unrealized_pnl_pct=0.0,
                )
            )

        conn.close()
        return positions

    except Exception as e:
        logger.error(f"Failed to query positions from {db_path}: {e}")
        return []


@st.cache_data(ttl=5)
def query_pnl_summary(db_path: Path) -> dict:
    """Query P&L summary from SQLite database."""
    if not db_path.exists():
        return {
            "total_profit": 0.0,
            "total_trades": 0,
            "win_rate": 0.0,
            "avg_profit": 0.0,
        }

    try:
        conn = sqlite3.connect(db_path)
        cursor = conn.cursor()

        # Total profit
        cursor.execute("""
            SELECT COALESCE(SUM(close_profit_abs), 0.0)
            FROM trades
            WHERE is_open = 0
        """)
        total_profit = cursor.fetchone()[0] or 0.0

        # Total trades
        cursor.execute("SELECT COUNT(*) FROM trades")
        total_trades = cursor.fetchone()[0] or 0

        # Win rate
        cursor.execute("""
            SELECT COUNT(*) FROM trades
            WHERE is_open = 0 AND close_profit_abs > 0
        """)
        winning_trades = cursor.fetchone()[0] or 0

        closed_trades = (
            total_trades
            - cursor.execute(
                "SELECT COUNT(*) FROM trades WHERE is_open = 1"
            ).fetchone()[0]
        )

        win_rate = (winning_trades / closed_trades * 100) if closed_trades > 0 else 0.0

        # Average profit
        avg_profit = total_profit / closed_trades if closed_trades > 0 else 0.0

        conn.close()

        return {
            "total_profit": total_profit,
            "total_trades": total_trades,
            "win_rate": win_rate,
            "avg_profit": avg_profit,
        }

    except Exception as e:
        logger.error(f"Failed to query P&L from {db_path}: {e}")
        return {
            "total_profit": 0.0,
            "total_trades": 0,
            "win_rate": 0.0,
            "avg_profit": 0.0,
        }


# ---------------------------------------------------------------------------
# Bot Process Management
# ---------------------------------------------------------------------------


@st.cache_data(ttl=5)
def find_bot_processes() -> dict[str, Optional[int]]:
    """Find running bot processes by strategy name."""
    bot_pids = {}

    try:
        # Find freqtrade processes
        result = subprocess.run(
            ["pgrep", "-f", "freqtrade"], capture_output=True, text=True, timeout=5
        )

        if result.returncode == 0:
            pids = result.stdout.strip().split("\n")

            for pid in pids:
                if not pid:
                    continue

                try:
                    # Get command line for each PID
                    cmd_result = subprocess.run(
                        ["ps", "-p", pid, "-o", "args="],
                        capture_output=True,
                        text=True,
                        timeout=2,
                    )

                    if cmd_result.returncode == 0:
                        cmdline = cmd_result.stdout.strip()

                        # Match strategy names
                        for bot in BOT_CONFIGS:
                            if (
                                bot["strategy"] in cmdline
                                and bot["exchange"] in cmdline
                            ):
                                bot_pids[bot["name"]] = int(pid)
                                break

                except Exception as e:
                    logger.debug(f"Failed to get cmdline for PID {pid}: {e}")

    except Exception as e:
        logger.error(f"Failed to find bot processes: {e}")

    # Ensure all bots have entries
    for bot in BOT_CONFIGS:
        if bot["name"] not in bot_pids:
            bot_pids[bot["name"]] = None

    return bot_pids


def get_bot_status(bot_config: dict, pid: Optional[int]) -> BotStatus:
    """Get status for a single bot."""
    db_path = get_db_path(
        bot_config["strategy"], bot_config["exchange"], bot_config["mode"]
    )

    # Get last trade
    trades = query_trades(db_path, limit=1)
    last_trade = trades[0].open_date if trades else None

    # Count total trades
    pnl = query_pnl_summary(db_path)

    # Count open positions
    positions = query_open_positions(db_path)

    # Calculate uptime
    uptime_seconds = 0.0
    if pid:
        try:
            proc = psutil.Process(pid)
            uptime_seconds = time.time() - proc.create_time()
        except Exception:
            pass

    return BotStatus(
        name=bot_config["name"],
        strategy=bot_config["strategy"],
        exchange=bot_config["exchange"],
        mode=bot_config["mode"],
        is_running=pid is not None,
        pid=pid,
        uptime_seconds=uptime_seconds,
        last_trade=last_trade,
        total_trades=pnl["total_trades"],
        open_positions=len(positions),
    )


# ---------------------------------------------------------------------------
# System Health
# ---------------------------------------------------------------------------


@st.cache_data(ttl=5)
def get_system_health() -> SystemHealth:
    """Get system health metrics."""
    cpu_percent = psutil.cpu_percent(interval=0.1)
    memory = psutil.virtual_memory()
    disk = psutil.disk_usage("/")
    network = psutil.net_io_counters()

    return SystemHealth(
        cpu_percent=cpu_percent,
        memory_percent=memory.percent,
        disk_percent=disk.percent,
        disk_free_gb=disk.free / (1024**3),
        network_sent_mb=network.bytes_sent / (1024**2),
        network_recv_mb=network.bytes_recv / (1024**2),
    )


# ---------------------------------------------------------------------------
# On-Chain Signals
# ---------------------------------------------------------------------------


@st.cache_data(ttl=30)
def get_onchain_signals() -> list[OnChainSignal]:
    """Get on-chain signals from signal provider."""
    signals = []

    try:
        # Import signal provider
        sys.path.insert(0, str(BASE_DIR))
        from onchain.signal_provider import OnChainSignalProvider

        provider = OnChainSignalProvider()

        # Get signals for major pairs
        pairs = ["BTC/USDT", "ETH/USDT", "XMR/USDT"]

        for pair in pairs:
            try:
                signal = provider.get_signal(pair)
                signals.append(
                    OnChainSignal(
                        symbol=signal.symbol,
                        whale_signal=signal.whale_signal,
                        flow_signal=signal.flow_signal,
                        funding_signal=signal.funding_signal,
                        combined_score=signal.combined_score,
                        confidence=signal.confidence,
                        timestamp=signal.timestamp,
                    )
                )
            except Exception as e:
                logger.warning(f"Failed to get signal for {pair}: {e}")

    except ImportError as e:
        logger.warning(f"Could not import signal provider: {e}")
        # Return mock data for demo
        signals = [
            OnChainSignal(
                "BTC", "buy", "accumulation", "neutral", 0.6, "medium", int(time.time())
            ),
            OnChainSignal(
                "ETH", "neutral", "neutral", "positive", 0.1, "low", int(time.time())
            ),
            OnChainSignal(
                "XMR", "buy", "accumulation", "negative", 0.8, "high", int(time.time())
            ),
        ]

    return signals


# ---------------------------------------------------------------------------
# Manual Controls
# ---------------------------------------------------------------------------


def emergency_stop_all():
    """Emergency stop all bots."""
    try:
        # Run emergency stop script
        script_path = SCRIPTS_DIR / "emergency-stop.sh"
        if script_path.exists():
            subprocess.run(["bash", str(script_path)], check=True, timeout=30)
            return True, "Emergency stop executed successfully"
        else:
            # Fallback: kill all freqtrade processes
            subprocess.run(["pkill", "-f", "freqtrade"], check=True, timeout=10)
            return True, "All freqtrade processes terminated"
    except Exception as e:
        logger.error(f"Emergency stop failed: {e}")
        return False, f"Emergency stop failed: {e}"


def toggle_bot(bot_name: str, action: str) -> tuple[bool, str]:
    """Toggle bot on/off."""
    try:
        # Find bot config
        bot_config = next((b for b in BOT_CONFIGS if b["name"] == bot_name), None)
        if not bot_config:
            return False, f"Bot {bot_name} not found"

        if action == "stop":
            # Kill the process
            subprocess.run(
                ["pkill", "-f", f"{bot_config['strategy']}.*{bot_config['exchange']}"],
                check=True,
                timeout=10,
            )
            return True, f"Bot {bot_name} stopped"

        elif action == "start":
            # Start the bot (paper or live)
            script_name = (
                "run-paper.sh" if bot_config["mode"] == "paper" else "run-live.sh"
            )
            script_path = SCRIPTS_DIR / script_name

            if script_path.exists():
                subprocess.Popen(
                    [
                        "bash",
                        str(script_path),
                        bot_config["strategy"],
                        bot_config["exchange"],
                        "starter",  # Default tier
                    ]
                )
                return True, f"Bot {bot_name} starting..."
            else:
                return False, f"Script {script_name} not found"
        else:
            return False, f"Invalid action: {action}"

    except Exception as e:
        logger.error(f"Failed to toggle bot {bot_name}: {e}")
        return False, f"Failed to toggle bot: {e}"


# ---------------------------------------------------------------------------
# Streamlit UI
# ---------------------------------------------------------------------------


def setup_page():
    """Setup Streamlit page configuration."""
    st.set_page_config(
        page_title="Money-Printer Dashboard",
        page_icon="💰",
        layout="wide",
        initial_sidebar_state="expanded",
    )

    # Auto-refresh every 5 seconds
    st_autorefresh(interval=5000, key="dashboard_refresh")


def render_sidebar():
    """Render sidebar navigation."""
    with st.sidebar:
        st.title("💰 Money-Printer")
        st.markdown("---")

        # Navigation
        page = st.radio(
            "Navigation",
            [
                "📊 Overview",
                "🤖 Bots",
                "📈 Positions",
                "📜 Trades",
                "⛓️ On-Chain",
                "💻 System",
            ],
            key="nav",
        )

        st.markdown("---")

        # Quick actions
        st.subheader("Quick Actions")

        col1, col2 = st.columns(2)
        with col1:
            if st.button("▶️ Start All", use_container_width=True):
                for bot in BOT_CONFIGS:
                    toggle_bot(bot["name"], "start")
                st.rerun()

        with col2:
            if st.button("⏹️ Stop All", use_container_width=True):
                for bot in BOT_CONFIGS:
                    toggle_bot(bot["name"], "stop")
                st.rerun()

        st.markdown("---")

        # Emergency stop
        if st.button("🚨 EMERGENCY STOP", type="primary", use_container_width=True):
            success, message = emergency_stop_all()
            if success:
                st.success(message)
            else:
                st.error(message)
            st.rerun()

        st.markdown("---")

        # Last update
        st.caption(f"Last update: {datetime.now(UTC).strftime('%H:%M:%S')} UTC")

        return page


def render_overview_page():
    """Render overview page."""
    st.title("📊 Dashboard Overview")

    # Get bot statuses
    bot_pids = find_bot_processes()
    bot_statuses = [
        get_bot_status(bot, bot_pids.get(bot["name"])) for bot in BOT_CONFIGS
    ]

    # Summary metrics
    col1, col2, col3, col4 = st.columns(4)

    running_bots = sum(1 for b in bot_statuses if b.is_running)
    total_positions = sum(b.open_positions for b in bot_statuses)
    total_trades = sum(b.total_trades for b in bot_statuses)

    with col1:
        st.metric("Active Bots", f"{running_bots}/{len(BOT_CONFIGS)}")

    with col2:
        st.metric("Open Positions", total_positions)

    with col3:
        st.metric("Total Trades", total_trades)

    with col4:
        # System health
        health = get_system_health()
        st.metric("CPU Usage", f"{health.cpu_percent:.1f}%")

    # Bot status table
    st.subheader("Bot Status")

    status_data = []
    for status in bot_statuses:
        status_data.append(
            {
                "Bot": status.name,
                "Strategy": status.strategy,
                "Exchange": status.exchange,
                "Mode": status.mode.upper(),
                "Status": "🟢 Running" if status.is_running else "🔴 Stopped",
                "PID": status.pid or "-",
                "Uptime": f"{status.uptime_seconds / 3600:.1f}h"
                if status.uptime_seconds
                else "-",
                "Positions": status.open_positions,
            }
        )

    df = pd.DataFrame(status_data)
    st.dataframe(df, use_container_width=True, hide_index=True)

    # P&L summary
    st.subheader("P&L Summary")

    pnl_data = []
    for bot in BOT_CONFIGS:
        db_path = get_db_path(bot["strategy"], bot["exchange"], bot["mode"])
        pnl = query_pnl_summary(db_path)

        pnl_data.append(
            {
                "Bot": bot["name"],
                "Total Profit": f"${pnl['total_profit']:.2f}",
                "Total Trades": pnl["total_trades"],
                "Win Rate": f"{pnl['win_rate']:.1f}%",
                "Avg Profit": f"${pnl['avg_profit']:.2f}",
            }
        )

    df_pnl = pd.DataFrame(pnl_data)
    st.dataframe(df_pnl, use_container_width=True, hide_index=True)


def render_bots_page():
    """Render bots management page."""
    st.title("🤖 Bot Management")

    bot_pids = find_bot_processes()

    for bot in BOT_CONFIGS:
        with st.container(border=True):
            col1, col2, col3 = st.columns([3, 2, 1])

            status = get_bot_status(bot, bot_pids.get(bot["name"]))

            with col1:
                st.subheader(bot["name"])
                st.caption(
                    f"{bot['strategy']} • {bot['exchange']} • {bot['mode'].upper()}"
                )

            with col2:
                if status.is_running:
                    st.success(f"🟢 Running (PID: {status.pid})")
                    st.caption(f"Uptime: {status.uptime_seconds / 3600:.1f}h")
                else:
                    st.error("🔴 Stopped")

            with col3:
                if status.is_running:
                    if st.button("⏹️ Stop", key=f"stop_{bot['name']}"):
                        success, message = toggle_bot(bot["name"], "stop")
                        if success:
                            st.success(message)
                        else:
                            st.error(message)
                        st.rerun()
                else:
                    if st.button("▶️ Start", key=f"start_{bot['name']}"):
                        success, message = toggle_bot(bot["name"], "start")
                        if success:
                            st.success(message)
                        else:
                            st.error(message)
                        st.rerun()

            # Bot details
            db_path = get_db_path(bot["strategy"], bot["exchange"], bot["mode"])
            pnl = query_pnl_summary(db_path)

            col1, col2, col3, col4 = st.columns(4)
            with col1:
                st.metric("Total Trades", pnl["total_trades"])
            with col2:
                st.metric("Win Rate", f"{pnl['win_rate']:.1f}%")
            with col3:
                st.metric("Total P&L", f"${pnl['total_profit']:.2f}")
            with col4:
                st.metric("Open Positions", status.open_positions)


def render_positions_page():
    """Render open positions page."""
    st.title("📈 Open Positions")

    all_positions = []

    for bot in BOT_CONFIGS:
        db_path = get_db_path(bot["strategy"], bot["exchange"], bot["mode"])
        positions = query_open_positions(db_path)

        for pos in positions:
            all_positions.append(
                {
                    "Pair": pos.pair,
                    "Strategy": pos.strategy,
                    "Exchange": pos.exchange,
                    "Entry Price": f"${pos.entry_price:.4f}",
                    "Amount": f"{pos.amount:.6f}",
                    "Stake": f"${pos.stake_amount:.2f}",
                    "Open Date": pos.open_date.strftime("%Y-%m-%d %H:%M")
                    if pos.open_date
                    else "-",
                    "Unrealized P&L": f"${pos.unrealized_pnl:.2f}",
                    "P&L %": f"{pos.unrealized_pnl_pct:.2f}%",
                }
            )

    if all_positions:
        df = pd.DataFrame(all_positions)
        st.dataframe(df, use_container_width=True, hide_index=True)
    else:
        st.info("No open positions found")

    # Position chart
    if all_positions:
        st.subheader("Position Distribution")

        # Group by pair
        pair_counts = {}
        for pos in all_positions:
            pair = pos["Pair"]
            pair_counts[pair] = pair_counts.get(pair, 0) + 1

        fig = px.pie(
            values=list(pair_counts.values()),
            names=list(pair_counts.keys()),
            title="Positions by Pair",
        )
        st.plotly_chart(fig, use_container_width=True)


def render_trades_page():
    """Render trade history page."""
    st.title("📜 Trade History")

    # Filters
    col1, col2, col3 = st.columns(3)

    with col1:
        strategy_filter = st.multiselect(
            "Strategy",
            options=[bot["strategy"] for bot in BOT_CONFIGS],
            default=[bot["strategy"] for bot in BOT_CONFIGS],
        )

    with col2:
        exchange_filter = st.multiselect(
            "Exchange",
            options=list(set(bot["exchange"] for bot in BOT_CONFIGS)),
            default=list(set(bot["exchange"] for bot in BOT_CONFIGS)),
        )

    with col3:
        limit = st.slider("Show trades", 10, 100, 20)

    # Fetch trades
    all_trades = []

    for bot in BOT_CONFIGS:
        if bot["strategy"] not in strategy_filter:
            continue
        if bot["exchange"] not in exchange_filter:
            continue

        db_path = get_db_path(bot["strategy"], bot["exchange"], bot["mode"])
        trades = query_trades(db_path, limit=limit)

        for trade in trades:
            all_trades.append(
                {
                    "Pair": trade.pair,
                    "Strategy": trade.strategy,
                    "Exchange": trade.exchange,
                    "Open Date": trade.open_date.strftime("%Y-%m-%d %H:%M")
                    if trade.open_date
                    else "-",
                    "Close Date": trade.close_date.strftime("%Y-%m-%d %H:%M")
                    if trade.close_date
                    else "Open",
                    "Entry Price": f"${trade.open_rate:.4f}",
                    "Exit Price": f"${trade.close_rate:.4f}"
                    if trade.close_rate
                    else "-",
                    "Amount": f"{trade.amount:.6f}",
                    "P&L": f"${trade.close_profit_abs:.2f}"
                    if trade.close_profit_abs
                    else "-",
                    "P&L %": f"{trade.close_profit:.2f}%"
                    if trade.close_profit
                    else "-",
                    "Status": "Open" if trade.is_open else "Closed",
                    "Exit Reason": trade.exit_reason or "-",
                }
            )

    if all_trades:
        df = pd.DataFrame(all_trades)
        st.dataframe(df, use_container_width=True, hide_index=True)

        # P&L chart
        st.subheader("P&L Over Time")

        # Filter closed trades with P&L
        pnl_data = [
            {
                "Date": t["Close Date"],
                "P&L": float(t["P&L"].replace("$", "").replace("-", ""))
                * (-1 if "-" in t["P&L"] else 1),
            }
            for t in all_trades
            if t["Status"] == "Closed" and t["P&L"] != "-"
        ]

        if pnl_data:
            df_pnl = pd.DataFrame(pnl_data)
            df_pnl["Cumulative P&L"] = df_pnl["P&L"].cumsum()

            fig = go.Figure()
            fig.add_trace(
                go.Scatter(
                    x=df_pnl["Date"],
                    y=df_pnl["Cumulative P&L"],
                    mode="lines+markers",
                    name="Cumulative P&L",
                )
            )
            fig.update_layout(
                title="Cumulative P&L",
                xaxis_title="Date",
                yaxis_title="P&L ($)",
                hovermode="x unified",
            )
            st.plotly_chart(fig, use_container_width=True)
    else:
        st.info("No trades found matching filters")


def render_onchain_page():
    """Render on-chain signals page."""
    st.title("⛓️ On-Chain Signals")

    signals = get_onchain_signals()

    # Signal cards
    col1, col2, col3 = st.columns(3)

    for i, signal in enumerate(signals):
        target_col = [col1, col2, col3][i]

        with target_col:
            # Determine color based on combined score
            if signal.combined_score > 0.3:
                color = "green"
                signal_text = "BULLISH"
            elif signal.combined_score < -0.3:
                color = "red"
                signal_text = "BEARISH"
            else:
                color = "gray"
                signal_text = "NEUTRAL"

            st.markdown(f"### {signal.symbol}")
            st.markdown(f"**{signal_text}**")
            st.markdown(f"Score: `{signal.combined_score:.2f}`")
            st.markdown(f"Confidence: `{signal.confidence}`")

            st.markdown("---")
            st.markdown(f"🐋 Whale: **{signal.whale_signal}**")
            st.markdown(f"📊 Flow: **{signal.flow_signal}**")
            st.markdown(f"💰 Funding: **{signal.funding_signal}**")

            timestamp = datetime.fromtimestamp(signal.timestamp, UTC)
            st.caption(f"Updated: {timestamp.strftime('%H:%M:%S')} UTC")

    # Signal explanation
    st.markdown("---")
    st.subheader("Signal Interpretation")

    col1, col2 = st.columns(2)

    with col1:
        st.markdown("""
        **Whale Signal**
        - 🟢 **Buy**: Large outflows from exchanges (accumulation)
        - 🔴 **Sell**: Large inflows to exchanges (distribution)
        - ⚪ **Neutral**: No significant whale activity
        """)

    with col2:
        st.markdown("""
        **Flow Signal**
        - 🟢 **Accumulation**: Net outflow from exchanges
        - 🔴 **Distribution**: Net inflow to exchanges
        - ⚪ **Neutral**: Balanced flows
        """)

    st.markdown("""
    **Combined Score**
    - Range: -1.0 (strong bearish) to +1.0 (strong bullish)
    - Weights: Whale (40%), Flow (40%), Funding (20%)
    - Confidence: High (|score| ≥ 0.7), Medium (0.4-0.7), Low (<0.4)
    """)


def render_system_page():
    """Render system health page."""
    st.title("💻 System Health")

    health = get_system_health()

    # Metrics
    col1, col2, col3 = st.columns(3)

    with col1:
        st.metric("CPU Usage", f"{health.cpu_percent:.1f}%")

        # CPU gauge
        fig = go.Figure(
            go.Indicator(
                mode="gauge+number",
                value=health.cpu_percent,
                title={"text": "CPU"},
                gauge={"axis": {"range": [0, 100]}},
            )
        )
        st.plotly_chart(fig, use_container_width=True)

    with col2:
        st.metric("Memory Usage", f"{health.memory_percent:.1f}%")

        # Memory gauge
        fig = go.Figure(
            go.Indicator(
                mode="gauge+number",
                value=health.memory_percent,
                title={"text": "Memory"},
                gauge={"axis": {"range": [0, 100]}},
            )
        )
        st.plotly_chart(fig, use_container_width=True)

    with col3:
        st.metric("Disk Usage", f"{health.disk_percent:.1f}%")
        st.caption(f"Free: {health.disk_free_gb:.1f} GB")

        # Disk gauge
        fig = go.Figure(
            go.Indicator(
                mode="gauge+number",
                value=health.disk_percent,
                title={"text": "Disk"},
                gauge={"axis": {"range": [0, 100]}},
            )
        )
        st.plotly_chart(fig, use_container_width=True)

    # Network
    st.subheader("Network I/O")

    col1, col2 = st.columns(2)

    with col1:
        st.metric("Sent", f"{health.network_sent_mb:.1f} MB")

    with col2:
        st.metric("Received", f"{health.network_recv_mb:.1f} MB")

    # Process info
    st.subheader("Running Processes")

    bot_pids = find_bot_processes()
    process_data = []

    for bot_name, pid in bot_pids.items():
        if pid:
            try:
                proc = psutil.Process(pid)
                process_data.append(
                    {
                        "Bot": bot_name,
                        "PID": pid,
                        "CPU %": f"{proc.cpu_percent():.1f}",
                        "Memory %": f"{proc.memory_percent():.1f}",
                        "Status": proc.status(),
                    }
                )
            except Exception:
                process_data.append(
                    {
                        "Bot": bot_name,
                        "PID": pid,
                        "CPU %": "-",
                        "Memory %": "-",
                        "Status": "Error",
                    }
                )
        else:
            process_data.append(
                {
                    "Bot": bot_name,
                    "PID": "-",
                    "CPU %": "-",
                    "Memory %": "-",
                    "Status": "Stopped",
                }
            )

    df = pd.DataFrame(process_data)
    st.dataframe(df, use_container_width=True, hide_index=True)


def main():
    """Main entry point."""
    setup_page()
    page = render_sidebar()

    # Route to page
    if page == "📊 Overview":
        render_overview_page()
    elif page == "🤖 Bots":
        render_bots_page()
    elif page == "📈 Positions":
        render_positions_page()
    elif page == "📜 Trades":
        render_trades_page()
    elif page == "⛓️ On-Chain":
        render_onchain_page()
    elif page == "💻 System":
        render_system_page()


if __name__ == "__main__":
    main()
