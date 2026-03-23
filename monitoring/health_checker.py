from __future__ import annotations

import argparse
import json
import logging
import os
import sqlite3
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, asdict
from datetime import datetime, UTC
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Optional

import httpx
import psutil

PROJECT_ROOT = Path(__file__).parent.parent.resolve()
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from notifications.telegram_alerts import TelegramAlerter


BOT_CONFIGS: list[dict[str, str]] = [
    {
        "name": "BollingerBounce-Kraken-Live",
        "strategy": "BollingerBounceStrategy",
        "exchange": "kraken",
        "mode": "live",
        "tier": "starter",
        "pairlist": "spot-btc-eth",
    },
    {
        "name": "BollingerBounce-BinanceUS-Paper",
        "strategy": "BollingerBounceStrategy",
        "exchange": "binance-us",
        "mode": "paper",
        "tier": "starter",
        "pairlist": "spot-btc-eth",
    },
    {
        "name": "EMATrend-BinanceUS-Paper",
        "strategy": "EMATrendStrategy",
        "exchange": "binance-us",
        "mode": "paper",
        "tier": "starter",
        "pairlist": "spot-btc-eth",
    },
    {
        "name": "MACDCross-BinanceUS-Paper",
        "strategy": "MACDCrossStrategy",
        "exchange": "binance-us",
        "mode": "paper",
        "tier": "starter",
        "pairlist": "spot-btc-eth",
    },
    {
        "name": "RSIMACD-BinanceUS-Paper",
        "strategy": "RSIMACDStrategy",
        "exchange": "binance-us",
        "mode": "paper",
        "tier": "starter",
        "pairlist": "spot-btc-eth",
    },
    {
        "name": "Brr-BinanceUS-Paper",
        "strategy": "BrrStrategy",
        "exchange": "binance-us",
        "mode": "paper",
        "tier": "starter",
        "pairlist": "spot-btc-eth",
    },
]

EXCHANGE_ENDPOINTS: dict[str, str] = {
    "kraken": "https://api.kraken.com/0/public/SystemStatus",
    "binance-us": "https://api.binance.us/api/v3/ping",
    "coinbase": "https://api.exchange.coinbase.com/time",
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
    ):
        self.base_dir = base_dir or PROJECT_ROOT
        self.user_data_dir = self.base_dir / "user_data"
        self.scripts_dir = self.base_dir / "scripts"
        self.health_db_path = self.user_data_dir / "health_checks.sqlite"
        self.health_status_path = self.user_data_dir / "health_status.json"

        self.check_interval_seconds = check_interval_seconds
        self.request_timeout_seconds = request_timeout_seconds
        self.restart_cooldown_seconds = restart_cooldown_seconds
        self.endpoint_host = endpoint_host
        self.endpoint_port = endpoint_port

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
        self._http_server: Optional[ThreadingHTTPServer] = None

        self._load_env_file()
        self.alerter = self._build_telegram_alerter()
        self._ensure_health_db_schema()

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
            conn.execute(
                """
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
                """
            )
            conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_health_checks_timestamp
                ON health_checks(timestamp DESC)
                """
            )
            conn.commit()
        finally:
            conn.close()

    def _find_bot_processes(self) -> dict[str, Optional[int]]:
        bot_pids: dict[str, Optional[int]] = {bot["name"]: None for bot in BOT_CONFIGS}

        for process in psutil.process_iter(["pid", "cmdline"]):
            try:
                cmdline_parts = process.info.get("cmdline") or []
                if not cmdline_parts:
                    continue
                cmdline = " ".join(cmdline_parts)
                if "freqtrade" not in cmdline:
                    continue

                for bot in BOT_CONFIGS:
                    if bot["strategy"] in cmdline and bot["exchange"] in cmdline:
                        bot_pids[bot["name"]] = int(process.info["pid"])
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue

        return bot_pids

    def _restart_bot(self, bot: dict[str, str]) -> tuple[bool, str]:
        bot_name = bot["name"]
        now = time.time()
        last_restart = self._last_restart_at.get(bot_name, 0.0)
        if now - last_restart < self.restart_cooldown_seconds:
            return False, "restart cooldown active"

        if bot["mode"] != "paper":
            return False, "auto-restart disabled for live bots"

        script_path = self.scripts_dir / "run-paper.sh"
        if not script_path.exists():
            return False, f"script not found: {script_path}"

        command = [
            "bash",
            str(script_path),
            "start",
            bot["strategy"],
            bot["exchange"],
            bot["tier"],
            bot["pairlist"],
        ]

        try:
            completed = subprocess.run(
                command,
                cwd=self.base_dir,
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
            self._last_restart_at[bot_name] = now
            if completed.returncode == 0:
                return True, completed.stdout.strip() or "restart command succeeded"
            return (
                False,
                completed.stderr.strip()
                or completed.stdout.strip()
                or "restart failed",
            )
        except Exception as exc:
            return False, str(exc)

    def _check_bot_health(self) -> tuple[dict[str, Any], list[str]]:
        failures: list[str] = []
        bot_details: list[dict[str, Any]] = []
        running_bots = 0
        bot_pids = self._find_bot_processes()

        for bot in BOT_CONFIGS:
            pid = bot_pids.get(bot["name"])
            is_running = pid is not None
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
                    failures.append(f"Bot down: {bot['name']} ({restart_message})")

            bot_details.append(
                {
                    "name": bot["name"],
                    "strategy": bot["strategy"],
                    "exchange": bot["exchange"],
                    "mode": bot["mode"],
                    "is_running": is_running,
                    "pid": pid,
                    "restart_attempted": restart_attempted,
                    "restart_success": restart_success,
                    "restart_message": restart_message,
                }
            )

        return {
            "running_bots": running_bots,
            "total_bots": len(BOT_CONFIGS),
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
                    failures.append(f"Exchange API unreachable: {exchange} ({exc})")

        return statuses, failures

    def _check_database_connectivity(self) -> tuple[dict[str, Any], list[str]]:
        failures: list[str] = []
        db_results: list[dict[str, Any]] = []

        db_paths = sorted(self.user_data_dir.glob("*.sqlite"))
        if self.health_db_path not in db_paths:
            db_paths.append(self.health_db_path)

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
                failures.append(f"Database connectivity failed: {db_path.name} ({exc})")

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

    def _store_health_status(self, result: HealthCheckResult) -> None:
        payload = asdict(result)
        conn = sqlite3.connect(self.health_db_path)
        try:
            conn.execute(
                """
                INSERT INTO health_checks (
                    timestamp,
                    overall_healthy,
                    cpu_percent,
                    memory_percent,
                    disk_percent,
                    disk_free_gb,
                    running_bots,
                    total_bots,
                    checks_json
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

        if not result.overall_healthy:
            failures_text = "\n".join(f"- {item}" for item in result.failures)
            message = (
                "Health check failed.\n\n"
                f"Running bots: {result.bot_status['running_bots']}/{result.bot_status['total_bots']}\n"
                f"CPU: {result.resources['cpu_percent']:.1f}%\n"
                f"Memory: {result.resources['memory_percent']:.1f}%\n"
                f"Disk: {result.resources['disk_percent']:.1f}%\n\n"
                f"Failures:\n{failures_text}"
            )

            if self._last_alert_state is not False:
                self.alerter.send_system_status(message=message, is_healthy=False)
        elif self._last_alert_state is False:
            self.alerter.send_system_status(
                message="Health checks recovered and all monitored systems are healthy.",
                is_healthy=True,
            )

        self._last_alert_state = result.overall_healthy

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
            "Health check complete: %s (%d failure(s))", status, len(failures)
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
        thread = threading.Thread(target=self._http_server.serve_forever, daemon=True)
        thread.start()
        self.logger.info(
            "Health endpoint listening on http://%s:%d/health",
            self.endpoint_host,
            self.endpoint_port,
        )

    def run_forever(self) -> None:
        self._start_http_endpoint()
        self.logger.info(
            "Starting health checker loop (interval=%ss)", self.check_interval_seconds
        )
        while True:
            try:
                self.run_once()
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
        description="Money-printer health checker and auto-restart service"
    )
    parser.add_argument(
        "--interval", type=int, default=60, help="Health check interval in seconds"
    )
    parser.add_argument("--once", action="store_true", help="Run one check and exit")
    parser.add_argument(
        "--endpoint-port", type=int, default=8765, help="Local health endpoint port"
    )
    parser.add_argument("--verbose", action="store_true", help="Enable debug logging")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    _configure_logging(args.verbose)

    checker = HealthChecker(
        check_interval_seconds=args.interval,
        endpoint_port=args.endpoint_port,
    )

    if args.once:
        result = checker.run_once()
        print(json.dumps(asdict(result), indent=2))
        return 0

    checker.run_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
