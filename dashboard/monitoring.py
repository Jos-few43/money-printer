# pyright: reportMissingImports=false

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
import re
import httpx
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
HEALTH_ENDPOINT_URL = os.environ.get(
    "HEALTH_ENDPOINT_URL", "http://127.0.0.1:8765/health"
)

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
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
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


@dataclass
class HealthEndpointStatus:
    """Status response from health monitor endpoint."""

    available: bool
    healthy: Optional[bool]
    timestamp: Optional[str]
    running_bots: Optional[int]
    total_bots: Optional[int]
    failures: list[str]
    raw: Optional[dict]


@dataclass
class CircuitBreakerDashboardState:
    active: bool
    paused: bool
    manual_kill_switch: bool
    stop_new_entries: bool
    daily_loss_pct: float
    daily_loss_limit_pct: float
    consecutive_losses: int
    position_size_multiplier: float
    vix_value: Optional[float]
    vix_spike_detected: bool
    api_error_count: int
    exchange_down: bool
    last_updated: Optional[str]
    last_trigger_type: Optional[str]
    last_trigger_message: Optional[str]


@dataclass
class RegimeDashboardState:
    available: bool
    effective_regime: str
    strategy_bucket: str
    volatility_regime: str
    position_size_multiplier: float
    active_strategies: list[str]
    manual_override: bool
    next_check_at: Optional[str]
    last_checked_at: Optional[str]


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
                    open_date=(
                        datetime.fromisoformat(row[3]) if row[3] else None
                    ),
                    close_date=(
                        datetime.fromisoformat(row[4]) if row[4] else None
                    ),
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
                    open_date=(
                        datetime.fromisoformat(row[6]) if row[6] else None
                    ),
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

        win_rate = (
            (winning_trades / closed_trades * 100)
            if closed_trades > 0
            else 0.0
        )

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
            ["pgrep", "-f", "freqtrade"],
            capture_output=True,
            text=True,
            timeout=5,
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


@st.cache_data(ttl=5)
def get_health_endpoint_status() -> HealthEndpointStatus:
    """Fetch health status from monitoring health endpoint."""
    try:
        response = httpx.get(HEALTH_ENDPOINT_URL, timeout=3)
        response.raise_for_status()
        payload = response.json()

        bot_status = payload.get("bot_status", {})
        return HealthEndpointStatus(
            available=True,
            healthy=payload.get("overall_healthy"),
            timestamp=payload.get("timestamp"),
            running_bots=bot_status.get("running_bots"),
            total_bots=bot_status.get("total_bots"),
            failures=payload.get("failures", []),
            raw=payload,
        )
    except Exception as e:
        logger.warning(f"Health endpoint unavailable: {e}")
        return HealthEndpointStatus(
            available=False,
            healthy=None,
            timestamp=None,
            running_bots=None,
            total_bots=None,
            failures=[str(e)],
            raw=None,
        )


@st.cache_data(ttl=5)
def get_circuit_breaker_state() -> CircuitBreakerDashboardState:
    state_path = USER_DATA_DIR / "circuit_breaker_state.json"

    if not state_path.exists():
        return CircuitBreakerDashboardState(
            active=False,
            paused=False,
            manual_kill_switch=False,
            stop_new_entries=False,
            daily_loss_pct=0.0,
            daily_loss_limit_pct=0.05,
            consecutive_losses=0,
            position_size_multiplier=1.0,
            vix_value=None,
            vix_spike_detected=False,
            api_error_count=0,
            exchange_down=False,
            last_updated=None,
            last_trigger_type=None,
            last_trigger_message=None,
        )

    try:
        payload = json.loads(state_path.read_text(encoding="utf-8"))
        last_trigger = payload.get("last_trigger") or {}

        return CircuitBreakerDashboardState(
            active=bool(payload.get("active", False)),
            paused=bool(payload.get("paused", False)),
            manual_kill_switch=bool(payload.get("manual_kill_switch", False)),
            stop_new_entries=bool(payload.get("stop_new_entries", False)),
            daily_loss_pct=float(payload.get("daily_loss_pct", 0.0)),
            daily_loss_limit_pct=0.05,
            consecutive_losses=int(payload.get("consecutive_losses", 0)),
            position_size_multiplier=float(
                payload.get("position_size_multiplier", 1.0)
            ),
            vix_value=payload.get("vix_value"),
            vix_spike_detected=bool(payload.get("vix_spike_detected", False)),
            api_error_count=int(payload.get("api_error_count", 0)),
            exchange_down=bool(payload.get("exchange_down", False)),
            last_updated=payload.get("last_updated"),
            last_trigger_type=last_trigger.get("trigger_type"),
            last_trigger_message=last_trigger.get("message"),
        )
    except Exception as e:
        logger.error(f"Failed to read circuit breaker state: {e}")
        return CircuitBreakerDashboardState(
            active=True,
            paused=False,
            manual_kill_switch=False,
            stop_new_entries=False,
            daily_loss_pct=0.0,
            daily_loss_limit_pct=0.05,
            consecutive_losses=0,
            position_size_multiplier=1.0,
            vix_value=None,
            vix_spike_detected=False,
            api_error_count=0,
            exchange_down=False,
            last_updated=None,
            last_trigger_type="read_error",
            last_trigger_message="Unable to parse circuit_breaker_state.json",
        )


@st.cache_data(ttl=5)
def get_regime_state() -> RegimeDashboardState:
    state_path = USER_DATA_DIR / "regime_state.json"

    if not state_path.exists():
        return RegimeDashboardState(
            available=False,
            effective_regime="unknown",
            strategy_bucket="unknown",
            volatility_regime="normal",
            position_size_multiplier=1.0,
            active_strategies=[],
            manual_override=False,
            next_check_at=None,
            last_checked_at=None,
        )

    try:
        payload = json.loads(state_path.read_text(encoding="utf-8"))
        current = payload.get("current_state") or {}
        return RegimeDashboardState(
            available=bool(current),
            effective_regime=str(current.get("effective_regime", "unknown")),
            strategy_bucket=str(current.get("strategy_bucket", "unknown")),
            volatility_regime=str(current.get("volatility_regime", "normal")),
            position_size_multiplier=float(
                current.get("position_size_multiplier", 1.0)
            ),
            active_strategies=list(current.get("active_strategies", [])),
            manual_override=bool(current.get("manual_override", False)),
            next_check_at=current.get("next_check_at"),
            last_checked_at=payload.get("last_checked_at"),
        )
    except Exception as e:
        logger.error(f"Failed to read regime state: {e}")
        return RegimeDashboardState(
            available=False,
            effective_regime="error",
            strategy_bucket="unknown",
            volatility_regime="normal",
            position_size_multiplier=1.0,
            active_strategies=[],
            manual_override=False,
            next_check_at=None,
            last_checked_at=None,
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
                "BTC",
                "buy",
                "accumulation",
                "neutral",
                0.6,
                "medium",
                int(time.time()),
            ),
            OnChainSignal(
                "ETH",
                "neutral",
                "neutral",
                "positive",
                0.1,
                "low",
                int(time.time()),
            ),
            OnChainSignal(
                "XMR",
                "buy",
                "accumulation",
                "negative",
                0.8,
                "high",
                int(time.time()),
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
            subprocess.run(
                ["pkill", "-f", "--", "freqtrade"], check=True, timeout=10
            )
            return True, "All freqtrade processes terminated"
    except Exception as e:
        logger.error(f"Emergency stop failed: {e}")
        return False, f"Emergency stop failed: {e}"


def set_manual_kill_switch(active: bool) -> tuple[bool, str]:
    try:
        sys.path.insert(0, str(BASE_DIR))
        from risk_management.circuit_breakers import CircuitBreaker

        breaker = CircuitBreaker()
        if active:
            stopped = breaker.activate_manual_kill_switch(
                reason="Manual kill switch activated from dashboard",
                stop_all_bots=True,
            )
            if stopped:
                return True, "Kill switch activated and bots stopped"
            return (
                False,
                "Kill switch activated, but emergency-stop script failed",
            )

        breaker.deactivate_manual_kill_switch()
        return True, "Kill switch deactivated"
    except Exception as e:
        logger.error(f"Failed to toggle kill switch: {e}")
        return False, f"Failed to toggle kill switch: {e}"


def toggle_bot(bot_name: str, action: str) -> tuple[bool, str]:
    """Toggle bot on/off."""
    try:
        # Find bot config
        bot_config = next(
            (b for b in BOT_CONFIGS if b["name"] == bot_name), None
        )
        if not bot_config:
            return False, f"Bot {bot_name} not found"

        if action == "stop":
            # Kill the process
            # Use re.escape to prevent command injection via strategy or exchange name
            # and -- to prevent argument injection
            strategy_pattern = re.escape(bot_config["strategy"])
            exchange_pattern = re.escape(bot_config["exchange"])
            pattern = f"{strategy_pattern}.*{exchange_pattern}"

            subprocess.run(
                ["pkill", "-f", "--", pattern],
                check=True,
                timeout=10,
            )
            return True, f"Bot {bot_name} stopped"

        elif action == "start":
            # Start the bot (paper or live)
            script_name = (
                "run-paper.sh"
                if bot_config["mode"] == "paper"
                else "run-live.sh"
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
        if st.button(
            "🚨 EMERGENCY STOP", type="primary", use_container_width=True
        ):
            success, message = emergency_stop_all()
            if success:
                st.success(message)
            else:
                st.error(message)
            st.rerun()

        col3, col4 = st.columns(2)
        with col3:
            if st.button("🛑 Kill Switch ON", use_container_width=True):
                success, message = set_manual_kill_switch(active=True)
                if success:
                    st.success(message)
                else:
                    st.error(message)
                st.rerun()
        with col4:
            if st.button("✅ Kill Switch OFF", use_container_width=True):
                success, message = set_manual_kill_switch(active=False)
                if success:
                    st.success(message)
                else:
                    st.error(message)
                st.rerun()

        st.markdown("---")

        # Last update
        st.caption(
            f"Last update: {datetime.now(UTC).strftime('%H:%M:%S')} UTC"
        )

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
    col1, col2, col3, col4, col5, col6 = st.columns(6)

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
        endpoint_status = get_health_endpoint_status()
        if endpoint_status.available and endpoint_status.healthy is not None:
            value = "Healthy" if endpoint_status.healthy else "Unhealthy"
            bots = (
                f"{endpoint_status.running_bots}/{endpoint_status.total_bots} bots"
                if endpoint_status.running_bots is not None
                and endpoint_status.total_bots is not None
                else "Bot count unavailable"
            )
            st.metric("Health Monitor", value, delta=bots)
        else:
            st.metric("Health Monitor", "Unavailable")

    breaker_state = get_circuit_breaker_state()
    with col5:
        breaker_status = "🟢 Normal"
        if breaker_state.manual_kill_switch:
            breaker_status = "🔴 Kill Switch"
        elif breaker_state.active:
            breaker_status = "🟠 Active"
        st.metric("Circuit Breaker", breaker_status)

    regime_state = get_regime_state()
    with col6:
        regime_label = "Unavailable"
        if regime_state.available:
            regime_label = regime_state.strategy_bucket.title()
            if regime_state.manual_override:
                regime_label = f"{regime_label} (M)"
        st.metric("Market Regime", regime_label)

    st.subheader("Circuit Breaker State")
    c1, c2, c3, c4 = st.columns(4)
    with c1:
        st.metric("Daily Loss", f"{breaker_state.daily_loss_pct:.2%}")
    with c2:
        st.metric("Consecutive Losses", breaker_state.consecutive_losses)
    with c3:
        st.metric(
            "Position Multiplier",
            f"{breaker_state.position_size_multiplier:.2f}x",
        )
    with c4:
        entry_state = (
            "Blocked" if breaker_state.stop_new_entries else "Allowed"
        )
        st.metric("New Entries", entry_state)

    if breaker_state.last_trigger_message:
        st.warning(
            f"Last trigger ({breaker_state.last_trigger_type}): "
            f"{breaker_state.last_trigger_message}"
        )

    st.subheader("Market Regime State")
    r1, r2, r3, r4 = st.columns(4)
    with r1:
        st.metric("Effective Regime", regime_state.effective_regime)
    with r2:
        st.metric("Volatility", regime_state.volatility_regime)
    with r3:
        st.metric(
            "Position Multiplier",
            f"{regime_state.position_size_multiplier:.2f}x",
        )
    with r4:
        st.metric("Override", "ON" if regime_state.manual_override else "OFF")

    if regime_state.active_strategies:
        st.caption(
            "Active strategies: " + ", ".join(regime_state.active_strategies)
        )
    if regime_state.next_check_at:
        st.caption(f"Next regime check: {regime_state.next_check_at}")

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
                "Uptime": (
                    f"{status.uptime_seconds / 3600:.1f}h"
                    if status.uptime_seconds
                    else "-"
                ),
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
            db_path = get_db_path(
                bot["strategy"], bot["exchange"], bot["mode"]
            )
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
                    "Open Date": (
                        pos.open_date.strftime("%Y-%m-%d %H:%M")
                        if pos.open_date
                        else "-"
                    ),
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
                    "Open Date": (
                        trade.open_date.strftime("%Y-%m-%d %H:%M")
                        if trade.open_date
                        else "-"
                    ),
                    "Close Date": (
                        trade.close_date.strftime("%Y-%m-%d %H:%M")
                        if trade.close_date
                        else "Open"
                    ),
                    "Entry Price": f"${trade.open_rate:.4f}",
                    "Exit Price": (
                        f"${trade.close_rate:.4f}" if trade.close_rate else "-"
                    ),
                    "Amount": f"{trade.amount:.6f}",
                    "P&L": (
                        f"${trade.close_profit_abs:.2f}"
                        if trade.close_profit_abs
                        else "-"
                    ),
                    "P&L %": (
                        f"{trade.close_profit:.2f}%"
                        if trade.close_profit
                        else "-"
                    ),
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
                signal_text = "BULLISH"
            elif signal.combined_score < -0.3:
                signal_text = "BEARISH"
            else:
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
    endpoint_status = get_health_endpoint_status()
    breaker_state = get_circuit_breaker_state()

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

    st.subheader("Health Monitor Endpoint")
    st.caption(f"Endpoint: {HEALTH_ENDPOINT_URL}")
    if endpoint_status.available:
        if endpoint_status.healthy:
            st.success("Health checker reports healthy status")
        else:
            st.error("Health checker reports unhealthy status")

        col1, col2, col3 = st.columns(3)
        with col1:
            st.metric(
                "Monitor Status",
                "Healthy" if endpoint_status.healthy else "Unhealthy",
            )
        with col2:
            st.metric(
                "Running Bots",
                f"{endpoint_status.running_bots}/{endpoint_status.total_bots}",
            )
        with col3:
            st.metric("Last Check", endpoint_status.timestamp or "-")

        if endpoint_status.failures:
            st.warning("\n".join(endpoint_status.failures))
    else:
        st.warning("Health endpoint is not reachable")
        if endpoint_status.failures:
            st.caption(endpoint_status.failures[0])

    # Network
    st.subheader("Network I/O")

    col1, col2 = st.columns(2)

    with col1:
        st.metric("Sent", f"{health.network_sent_mb:.1f} MB")

    with col2:
        st.metric("Received", f"{health.network_recv_mb:.1f} MB")

    st.subheader("Risk Circuit Breakers")
    b1, b2, b3, b4 = st.columns(4)
    with b1:
        st.metric("Active", "Yes" if breaker_state.active else "No")
    with b2:
        st.metric(
            "Kill Switch", "ON" if breaker_state.manual_kill_switch else "OFF"
        )
    with b3:
        st.metric(
            "VIX Spike", "Yes" if breaker_state.vix_spike_detected else "No"
        )
    with b4:
        st.metric("API Errors", breaker_state.api_error_count)

    st.caption(
        "Last updated: "
        + (
            breaker_state.last_updated
            if breaker_state.last_updated
            else "No state file yet"
        )
    )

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
