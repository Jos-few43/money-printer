from __future__ import annotations

import argparse
import json
import logging
import os
import re
import sqlite3
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, asdict
from datetime import datetime, timedelta, UTC
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Optional

import httpx
import psutil

PROJECT_ROOT = Path(__file__).parent.parent.resolve()
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from notifications.telegram_alerts import TelegramAlerter

# ---------------------------------------------------------------------------
# Dynamic bot registry — reads from trading-ctl.sh's BOTS associative array
# so we never go out of sync.
# ---------------------------------------------------------------------------


def _parse_trading_ctl_registry() -> list[dict[str, str]]:
    """Parse bot registry from trading-ctl.sh BOTS array.

    Format: [key]="strategy:exchange:mode:exchange_cfg:tier_cfg:pairlist_cfg:needs_keys"
    """
    ctl_path = PROJECT_ROOT / "scripts" / "trading-ctl.sh"
    if not ctl_path.exists():
        return []

    text = ctl_path.read_text()
    bots = []

    # Match lines like:  [bb-kraken-live]="BollingerBounceStrategy:kraken:live:..."
    pattern = re.compile(r'\[([^\]]+)\]="([^"]+)"')
    for match in pattern.finditer(text):
        key = match.group(1)
        fields = match.group(2).split(":")
        if len(fields) < 7:
            continue
        bots.append(
            {
                "key": key,
                "strategy": fields[0],
                "exchange": fields[1],
                "mode": fields[2],
                "exchange_cfg": fields[3],
                "tier_cfg": fields[4],
                "pairlist_cfg": fields[5],
                "needs_keys": fields[6],
            }
        )

    return bots


EXCHANGE_ENDPOINTS: dict[str, str] = {
    "kraken": "https://api.kraken.com/0/public/SystemStatus",
    "binance-us": "https://api.binance.us/api/v3/ping",
}


@dataclass
class HealthCheckResult:
    timestamp: str
    overall_healthy: bool
    bot_status: dict[str, Any]
    exchanges: dict[str, dict[str, Any]]
    database: dict[str, Any]
    resources: dict[str, Any]
    failures: list[str]


class HealthChecker:
    def __init__(
        self,
        base_dir: Optional[Path] = None,
        check_interval_seconds: int = 60,
        request_timeout_seconds: int = 10,
        restart_cooldown_seconds: int = 180,
        endpoint_host: str = "127.0.0.1",
        endpoint_port: int = 8765,
        daily_digest_hour: int = 20,
        stale_hours: int = 6,
    ):
        self.base_dir = base_dir or PROJECT_ROOT
        self.user_data_dir = self.base_dir / "user_data"
        self.logs_dir = self.base_dir / "logs"
        self.scripts_dir = self.base_dir / "scripts"
        self.health_db_path = self.user_data_dir / "health_checks.sqlite"
        self.health_status_path = self.user_data_dir / "health_status.json"

        self.check_interval_seconds = check_interval_seconds
        self.request_timeout_seconds = request_timeout_seconds
        self.restart_cooldown_seconds = restart_cooldown_seconds
        self.endpoint_host = endpoint_host
        self.endpoint_port = endpoint_port
        self.daily_digest_hour = daily_digest_hour
        self.stale_hours = stale_hours

        self.cpu_threshold_percent = float(
            os.environ.get("HEALTHCHECK_CPU_THRESHOLD", "95")
        )
        self.memory_threshold_percent = float(
            os.environ.get("HEALTHCHECK_MEMORY_THRESHOLD", "95")
        )
        self.disk_threshold_percent = float(
            os.environ.get("HEALTHCHECK_DISK_THRESHOLD", "95")
        )
        self.min_disk_free_gb = float(
            os.environ.get("HEALTHCHECK_MIN_DISK_FREE_GB", "2")
        )

        self.logger = logging.getLogger("health_checker")
        self._latest_result: Optional[HealthCheckResult] = None
        self._last_alert_state: Optional[bool] = None
        self._last_restart_at: dict[str, float] = {}
        self._last_digest_date: Optional[str] = None
        self._http_server: Optional[ThreadingHTTPServer] = None

        # Load bot registry from trading-ctl.sh
        self._bot_registry = _parse_trading_ctl_registry()
        self.logger.info(
            "Loaded %d bots from trading-ctl registry", len(self._bot_registry)
        )

        self._load_env_file()
        self.alerter = self._build_telegram_alerter()
        self._ensure_health_db_schema()

    # ------------------------------------------------------------------
    # Setup helpers
    # ------------------------------------------------------------------

    def _load_env_file(self) -> None:
        env_path = self.base_dir / ".env"
        if not env_path.exists():
            return
        for raw_line in env_path.read_text().splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip())

    def _build_telegram_alerter(self) -> Optional[TelegramAlerter]:
        token = os.environ.get("TELEGRAM_BOT_TOKEN", "")
        chat_id = os.environ.get("TELEGRAM_CHAT_ID", "")
        if not token or not chat_id:
            self.logger.warning(
                "Telegram alerts disabled: TELEGRAM_BOT_TOKEN/TELEGRAM_CHAT_ID missing"
            )
            return None
        return TelegramAlerter(bot_token=token, chat_id=chat_id)

    def _ensure_health_db_schema(self) -> None:
        self.user_data_dir.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.health_db_path)
        try:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS health_checks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp TEXT NOT NULL,
                    overall_healthy INTEGER NOT NULL,
                    cpu_percent REAL NOT NULL,
                    memory_percent REAL NOT NULL,
                    disk_percent REAL NOT NULL,
                    disk_free_gb REAL NOT NULL,
                    running_bots INTEGER NOT NULL,
                    total_bots INTEGER NOT NULL,
                    checks_json TEXT NOT NULL
                )
                """)
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_health_checks_timestamp
                ON health_checks(timestamp DESC)
                """)
            conn.commit()
        finally:
            conn.close()

    # ------------------------------------------------------------------
    # Bot detection — PID file based (matches trading-ctl.sh)
    # ------------------------------------------------------------------

    def _pid_file_for(self, bot: dict[str, str]) -> Path:
        """PID file path matching trading-ctl.sh convention."""
        return self.user_data_dir / f".bot-{bot['key']}.pid"

    def _is_bot_running(
        self, bot: dict[str, str]
    ) -> tuple[bool, Optional[int]]:
        """Check if bot is running via its PID file."""
        pid_file = self._pid_file_for(bot)
        if not pid_file.exists():
            return False, None
        try:
            pid = int(pid_file.read_text().strip())
            os.kill(pid, 0)  # check if process exists
            return True, pid
        except (ValueError, OSError):
            return False, None

    def _restart_bot(self, bot: dict[str, str]) -> tuple[bool, str]:
        """Restart a bot via trading-ctl.sh."""
        key = bot["key"]
        now = time.time()
        last_restart = self._last_restart_at.get(key, 0.0)
        if now - last_restart < self.restart_cooldown_seconds:
            return False, "restart cooldown active"

        if bot["mode"] == "live":
            return (
                False,
                "auto-restart disabled for live bots (requires manual confirmation)",
            )

        ctl_path = self.scripts_dir / "trading-ctl.sh"
        if not ctl_path.exists():
            return False, "trading-ctl.sh not found"

        try:
            completed = subprocess.run(
                ["bash", str(ctl_path), "start", key],
                cwd=self.base_dir,
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
            self._last_restart_at[key] = now
            if completed.returncode == 0:
                return True, completed.stdout.strip() or "restart succeeded"
            return (
                False,
                completed.stderr.strip()
                or completed.stdout.strip()
                or "restart failed",
            )
        except Exception as exc:
            return False, str(exc)

    # ------------------------------------------------------------------
    # Stale bot detection
    # ------------------------------------------------------------------

    def _check_stale_bots(self) -> list[str]:
        """Detect running bots with no recent trade activity."""
        warnings = []
        cutoff = datetime.now(UTC) - timedelta(hours=self.stale_hours)
        cutoff_str = cutoff.isoformat()

        for bot in self._bot_registry:
            running, _ = self._is_bot_running(bot)
            if not running:
                continue

            db_path = (
                self.user_data_dir
                / f"{bot['mode']}-{bot['strategy']}-{bot['exchange']}.sqlite"
            )
            if not db_path.exists():
                # Bot is running but no DB yet — might be freshly started
                continue

            try:
                conn = sqlite3.connect(db_path)
                row = conn.execute(
                    "SELECT MAX(COALESCE(close_date, open_date)) FROM trades"
                ).fetchone()
                conn.close()

                if row and row[0]:
                    last_activity = row[0]
                    if last_activity < cutoff_str:
                        hours_ago = (
                            datetime.now(UTC)
                            - datetime.fromisoformat(
                                last_activity.replace("Z", "+00:00")
                            )
                        ).total_seconds() / 3600
                        warnings.append(
                            f"Stale bot: {bot['key']} — no trade activity for {hours_ago:.0f}h"
                        )
            except Exception:
                continue

        return warnings

    # ------------------------------------------------------------------
    # Health checks
    # ------------------------------------------------------------------

    def _check_bot_health(self) -> tuple[dict[str, Any], list[str]]:
        failures: list[str] = []
        bot_details: list[dict[str, Any]] = []
        running_bots = 0

        for bot in self._bot_registry:
            is_running, pid = self._is_bot_running(bot)
            restart_attempted = False
            restart_success = False
            restart_message = ""

            if is_running:
                running_bots += 1
            else:
                restart_attempted = True
                restart_success, restart_message = self._restart_bot(bot)
                if restart_success:
                    running_bots += 1
                else:
                    severity = (
                        "CRITICAL" if bot["mode"] == "live" else "Bot down"
                    )
                    failures.append(
                        f"{severity}: {bot['key']} ({restart_message})"
                    )

            bot_details.append(
                {
                    "key": bot["key"],
                    "strategy": bot["strategy"],
                    "exchange": bot["exchange"],
                    "mode": bot["mode"],
                    "is_running": is_running or restart_success,
                    "pid": pid,
                    "restart_attempted": restart_attempted,
                    "restart_success": restart_success,
                    "restart_message": restart_message,
                }
            )

        # Check for stale bots
        stale_warnings = self._check_stale_bots()
        failures.extend(stale_warnings)

        return {
            "running_bots": running_bots,
            "total_bots": len(self._bot_registry),
            "bots": bot_details,
        }, failures

    def _check_exchange_connectivity(
        self,
    ) -> tuple[dict[str, dict[str, Any]], list[str]]:
        failures: list[str] = []
        statuses: dict[str, dict[str, Any]] = {}

        with httpx.Client(timeout=self.request_timeout_seconds) as client:
            for exchange, url in EXCHANGE_ENDPOINTS.items():
                try:
                    response = client.get(url)
                    healthy = response.status_code == 200
                    statuses[exchange] = {
                        "ok": healthy,
                        "status_code": response.status_code,
                        "url": url,
                    }
                    if not healthy:
                        failures.append(
                            f"Exchange API unhealthy: {exchange} ({response.status_code})"
                        )
                except Exception as exc:
                    statuses[exchange] = {
                        "ok": False,
                        "status_code": None,
                        "url": url,
                        "error": str(exc),
                    }
                    failures.append(
                        f"Exchange API unreachable: {exchange} ({exc})"
                    )

        return statuses, failures

    def _check_database_connectivity(self) -> tuple[dict[str, Any], list[str]]:
        failures: list[str] = []
        db_results: list[dict[str, Any]] = []

        db_paths = sorted(self.user_data_dir.glob("*.sqlite"))

        connected_count = 0
        for db_path in db_paths:
            try:
                conn = sqlite3.connect(db_path)
                conn.execute("SELECT 1").fetchone()
                conn.close()
                connected_count += 1
                db_results.append({"path": str(db_path), "ok": True})
            except Exception as exc:
                db_results.append(
                    {"path": str(db_path), "ok": False, "error": str(exc)}
                )
                failures.append(
                    f"Database connectivity failed: {db_path.name} ({exc})"
                )

        return {
            "ok": len(failures) == 0,
            "connected_count": connected_count,
            "total_count": len(db_results),
            "databases": db_results,
        }, failures

    def _check_resources(self) -> tuple[dict[str, Any], list[str]]:
        failures: list[str] = []

        cpu_percent = psutil.cpu_percent(interval=0.1)
        memory = psutil.virtual_memory()
        disk = psutil.disk_usage(str(self.base_dir))

        if cpu_percent >= self.cpu_threshold_percent:
            failures.append(
                f"CPU usage high: {cpu_percent:.1f}% (threshold {self.cpu_threshold_percent:.1f}%)"
            )
        if memory.percent >= self.memory_threshold_percent:
            failures.append(
                f"Memory usage high: {memory.percent:.1f}% "
                f"(threshold {self.memory_threshold_percent:.1f}%)"
            )
        disk_free_gb = disk.free / (1024**3)
        if disk.percent >= self.disk_threshold_percent:
            failures.append(
                f"Disk usage high: {disk.percent:.1f}% (threshold {self.disk_threshold_percent:.1f}%)"
            )
        if disk_free_gb <= self.min_disk_free_gb:
            failures.append(
                f"Disk free space low: {disk_free_gb:.2f} GB "
                f"(minimum {self.min_disk_free_gb:.2f} GB)"
            )

        return {
            "cpu_percent": cpu_percent,
            "memory_percent": memory.percent,
            "disk_percent": disk.percent,
            "disk_free_gb": disk_free_gb,
            "thresholds": {
                "cpu_percent": self.cpu_threshold_percent,
                "memory_percent": self.memory_threshold_percent,
                "disk_percent": self.disk_threshold_percent,
                "min_disk_free_gb": self.min_disk_free_gb,
            },
        }, failures

    # ------------------------------------------------------------------
    # Daily P&L digest
    # ------------------------------------------------------------------

    def _maybe_send_daily_digest(self) -> None:
        """Send daily P&L digest at the configured hour (once per day)."""
        now = datetime.now(UTC)
        today_str = now.strftime("%Y-%m-%d")

        if self._last_digest_date == today_str:
            return
        if now.hour != self.daily_digest_hour:
            return

        self._last_digest_date = today_str
        self._send_daily_digest()

    def _send_daily_digest(self) -> None:
        """Aggregate P&L from all bot DBs and send Telegram summary."""
        if self.alerter is None:
            return

        total_trades = 0
        total_winning = 0
        total_pnl = 0.0
        open_positions = 0
        bot_summaries: list[str] = []

        live_pnl = 0.0
        paper_pnl = 0.0

        for bot in self._bot_registry:
            db_path = (
                self.user_data_dir
                / f"{bot['mode']}-{bot['strategy']}-{bot['exchange']}.sqlite"
            )
            if not db_path.exists():
                continue

            try:
                conn = sqlite3.connect(db_path)
                conn.row_factory = sqlite3.Row

                # Today's closed trades
                today_start = datetime.now(UTC).strftime("%Y-%m-%d 00:00:00")
                row = conn.execute(
                    "SELECT COUNT(*) as cnt, "
                    "COALESCE(SUM(close_profit_abs), 0) as pnl, "
                    "SUM(CASE WHEN close_profit > 0 THEN 1 ELSE 0 END) as wins "
                    "FROM trades WHERE close_date IS NOT NULL AND close_date >= ?",
                    (today_start,),
                ).fetchone()

                # All-time stats
                all_row = conn.execute(
                    "SELECT COUNT(*) as cnt, "
                    "COALESCE(SUM(close_profit_abs), 0) as pnl "
                    "FROM trades WHERE close_date IS NOT NULL"
                ).fetchone()

                # Open trades
                open_row = conn.execute(
                    "SELECT COUNT(*) as cnt FROM trades WHERE close_date IS NULL"
                ).fetchone()

                conn.close()

                day_trades = row["cnt"]
                day_pnl = row["pnl"]
                day_wins = row["wins"] or 0
                bot_open = open_row["cnt"]
                all_pnl = all_row["pnl"]

                total_trades += day_trades
                total_winning += day_wins
                total_pnl += day_pnl
                open_positions += bot_open

                if bot["mode"] == "live":
                    live_pnl += day_pnl
                else:
                    paper_pnl += day_pnl

                mode_tag = "LIVE" if bot["mode"] == "live" else "paper"
                running, _ = self._is_bot_running(bot)
                status_icon = "●" if running else "○"

                if day_trades > 0 or bot_open > 0:
                    wr = f"{day_wins}/{day_trades}" if day_trades > 0 else "-"
                    bot_summaries.append(
                        f"  {status_icon} <b>{bot['key']}</b> [{mode_tag}]\n"
                        f"    Today: {day_pnl:+.2f} ({wr} W/T) | All-time: {all_pnl:+.2f} | Open: {bot_open}"
                    )
            except Exception:
                continue

        # Build message
        win_rate = (
            (total_winning / total_trades * 100) if total_trades > 0 else 0
        )
        emoji = "📈" if total_pnl >= 0 else "📉"

        lines = [
            f"{emoji} <b>Daily Trading Digest</b>",
            f"<i>{datetime.now(UTC).strftime('%Y-%m-%d %H:%M UTC')}</i>",
            "",
            f"<b>Today's P&L:</b> {total_pnl:+.2f} USDT",
        ]

        if live_pnl != 0:
            lines.append(f"  Live: {live_pnl:+.2f} | Paper: {paper_pnl:+.2f}")

        lines.extend(
            [
                f"<b>Trades:</b> {total_trades} ({total_winning} wins, {win_rate:.0f}% WR)",
                f"<b>Open positions:</b> {open_positions}",
                "",
            ]
        )

        # Running bot count
        running_count = sum(
            1 for b in self._bot_registry if self._is_bot_running(b)[0]
        )
        lines.append(
            f"<b>Bots:</b> {running_count}/{len(self._bot_registry)} running"
        )
        lines.append("")

        if bot_summaries:
            lines.append("<b>Per-bot breakdown:</b>")
            lines.extend(bot_summaries)
        else:
            lines.append("<i>No trade activity today</i>")

        self.alerter._send_message("\n".join(lines))
        self.logger.info(
            "Daily digest sent: %d trades, P&L %+.2f", total_trades, total_pnl
        )

    # ------------------------------------------------------------------
    # Storage & alerting
    # ------------------------------------------------------------------

    def _store_health_status(self, result: HealthCheckResult) -> None:
        payload = asdict(result)
        conn = sqlite3.connect(self.health_db_path)
        try:
            conn.execute(
                """
                INSERT INTO health_checks (
                    timestamp, overall_healthy, cpu_percent, memory_percent,
                    disk_percent, disk_free_gb, running_bots, total_bots, checks_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    result.timestamp,
                    1 if result.overall_healthy else 0,
                    result.resources["cpu_percent"],
                    result.resources["memory_percent"],
                    result.resources["disk_percent"],
                    result.resources["disk_free_gb"],
                    result.bot_status["running_bots"],
                    result.bot_status["total_bots"],
                    json.dumps(payload),
                ),
            )
            conn.commit()
        finally:
            conn.close()

        self.health_status_path.write_text(json.dumps(payload, indent=2))

    def _send_alerts(self, result: HealthCheckResult) -> None:
        if self.alerter is None:
            return

        # Separate critical failures (live bot down) from warnings
        critical = [f for f in result.failures if f.startswith("CRITICAL")]
        warnings = [f for f in result.failures if not f.startswith("CRITICAL")]

        # Always send critical alerts immediately
        for failure in critical:
            self.alerter._send_message(
                f"🚨 <b>{failure}</b>\n\n"
                f"<i>Live bot is down and requires manual restart.</i>\n"
                f"<code>bash scripts/trading-ctl.sh start &lt;bot-key&gt;</code>"
            )
            self.logger.warning("CRITICAL alert sent: %s", failure)

        # State-change alerts for overall health (avoid spamming)
        if not result.overall_healthy:
            non_stale = [f for f in result.failures if "Stale bot" not in f]
            if non_stale and self._last_alert_state is not False:
                failures_text = "\n".join(
                    f"- {item}" for item in result.failures
                )
                message = (
                    "Health check failed.\n\n"
                    f"Running bots: {result.bot_status['running_bots']}/{result.bot_status['total_bots']}\n"
                    f"CPU: {result.resources['cpu_percent']:.1f}%\n"
                    f"Memory: {result.resources['memory_percent']:.1f}%\n"
                    f"Disk: {result.resources['disk_percent']:.1f}%\n\n"
                    f"Failures:\n{failures_text}"
                )
                self.alerter.send_system_status(
                    message=message, is_healthy=False
                )
        elif self._last_alert_state is False:
            self.alerter.send_system_status(
                message="Health checks recovered and all monitored systems are healthy.",
                is_healthy=True,
            )

        self._last_alert_state = result.overall_healthy

    # ------------------------------------------------------------------
    # Main check loop
    # ------------------------------------------------------------------

    def run_once(self) -> HealthCheckResult:
        bot_status, bot_failures = self._check_bot_health()
        exchanges, exchange_failures = self._check_exchange_connectivity()
        database, db_failures = self._check_database_connectivity()
        resources, resource_failures = self._check_resources()

        failures = [
            *bot_failures,
            *exchange_failures,
            *db_failures,
            *resource_failures,
        ]
        overall_healthy = len(failures) == 0

        result = HealthCheckResult(
            timestamp=datetime.now(UTC).isoformat(),
            overall_healthy=overall_healthy,
            bot_status=bot_status,
            exchanges=exchanges,
            database=database,
            resources=resources,
            failures=failures,
        )

        self._latest_result = result
        self._store_health_status(result)
        self._send_alerts(result)

        status = "healthy" if result.overall_healthy else "unhealthy"
        self.logger.info(
            "Health check complete: %s (%d failure(s), %d/%d bots running)",
            status,
            len(failures),
            result.bot_status["running_bots"],
            result.bot_status["total_bots"],
        )
        return result

    def _start_http_endpoint(self) -> None:
        checker = self

        class HealthEndpointHandler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                if self.path != "/health":
                    self.send_response(404)
                    self.end_headers()
                    self.wfile.write(b"Not Found")
                    return

                payload: dict[str, Any]
                if checker._latest_result is None:
                    payload = {
                        "status": "initializing",
                        "timestamp": datetime.now(UTC).isoformat(),
                    }
                else:
                    payload = asdict(checker._latest_result)

                body = json.dumps(payload).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, format: str, *args: Any) -> None:
                checker.logger.debug("health endpoint: " + format, *args)

        self._http_server = ThreadingHTTPServer(
            (self.endpoint_host, self.endpoint_port), HealthEndpointHandler
        )
        thread = threading.Thread(
            target=self._http_server.serve_forever, daemon=True
        )
        thread.start()
        self.logger.info(
            "Health endpoint listening on http://%s:%d/health",
            self.endpoint_host,
            self.endpoint_port,
        )

    def run_forever(self) -> None:
        self._start_http_endpoint()
        self.logger.info(
            "Starting health checker loop (interval=%ss, digest_hour=%d UTC, stale_threshold=%dh)",
            self.check_interval_seconds,
            self.daily_digest_hour,
            self.stale_hours,
        )
        while True:
            try:
                self.run_once()
                self._maybe_send_daily_digest()
            except Exception as exc:
                self.logger.exception("Health checker loop failed: %s", exc)
                if self.alerter is not None:
                    self.alerter.send_error(
                        f"Health checker loop exception: {exc}",
                        strategy="health_checker",
                    )
            time.sleep(self.check_interval_seconds)


def _configure_logging(verbose: bool) -> None:
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Money-printer health checker with crash alerting and daily digest"
    )
    parser.add_argument(
        "--interval",
        type=int,
        default=60,
        help="Health check interval in seconds",
    )
    parser.add_argument(
        "--once", action="store_true", help="Run one check and exit"
    )
    parser.add_argument(
        "--digest", action="store_true", help="Send daily digest now and exit"
    )
    parser.add_argument(
        "--digest-hour",
        type=int,
        default=20,
        help="Hour (UTC) to send daily digest (default: 20 = 8pm UTC)",
    )
    parser.add_argument(
        "--stale-hours",
        type=int,
        default=6,
        help="Hours without trade activity before flagging bot as stale",
    )
    parser.add_argument(
        "--endpoint-port",
        type=int,
        default=8765,
        help="Local health endpoint port",
    )
    parser.add_argument(
        "--verbose", action="store_true", help="Enable debug logging"
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    _configure_logging(args.verbose)

    checker = HealthChecker(
        check_interval_seconds=args.interval,
        endpoint_port=args.endpoint_port,
        daily_digest_hour=args.digest_hour,
        stale_hours=args.stale_hours,
    )

    if args.digest:
        checker._send_daily_digest()
        return 0

    if args.once:
        result = checker.run_once()
        print(json.dumps(asdict(result), indent=2))
        return 0

    checker.run_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
