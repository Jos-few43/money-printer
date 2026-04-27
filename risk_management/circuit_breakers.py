"""
Circuit breakers and risk kill switches for trading bots.

Monitors:
- Daily loss limits
- Consecutive losing trades
- Market volatility (VIX spike)
- API errors and exchange downtime

Provides:
- Automatic position size reduction under drawdown conditions
- Automatic pause / stop-new-entry controls
- Manual kill switch that can stop all bots
- Persistent state snapshots for dashboard visibility
"""

from __future__ import annotations

import json
import logging
import subprocess
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)


@dataclass
class CircuitBreakerTrigger:
    """Represents a circuit breaker trigger event."""

    timestamp: str
    trigger_type: str
    message: str


@dataclass
class CircuitBreakerState:
    """Current risk/circuit-breaker state."""

    active: bool = False
    paused: bool = False
    manual_kill_switch: bool = False
    stop_new_entries: bool = False

    daily_loss_pct: float = 0.0
    consecutive_losses: int = 0
    position_size_multiplier: float = 1.0

    vix_value: Optional[float] = None
    vix_spike_detected: bool = False

    api_error_count: int = 0
    exchange_down: bool = False
    exchange_down_since: Optional[str] = None

    last_updated: str = field(
        default_factory=lambda: datetime.now(UTC).isoformat()
    )
    last_trigger: Optional[CircuitBreakerTrigger] = None
    trigger_log: list[CircuitBreakerTrigger] = field(default_factory=list)


class CircuitBreaker:
    """Risk circuit breaker manager for autonomous trading safety."""

    def __init__(
        self,
        daily_loss_limit_pct: float = 0.05,
        consecutive_loss_pause_threshold: int = 5,
        loss_reduce_50_threshold: int = 3,
        loss_reduce_75_threshold: int = 5,
        vix_spike_threshold: float = 35.0,
        vix_spike_multiple: float = 1.5,
        api_error_threshold: int = 5,
        api_error_window_minutes: int = 5,
        exchange_downtime_threshold_seconds: int = 120,
        state_file: Optional[Path] = None,
        emergency_stop_script: Optional[Path] = None,
    ):
        base_dir = Path(__file__).resolve().parent.parent

        self.daily_loss_limit_pct = daily_loss_limit_pct
        self.consecutive_loss_pause_threshold = (
            consecutive_loss_pause_threshold
        )
        self.loss_reduce_50_threshold = loss_reduce_50_threshold
        self.loss_reduce_75_threshold = loss_reduce_75_threshold
        self.vix_spike_threshold = vix_spike_threshold
        self.vix_spike_multiple = vix_spike_multiple
        self.api_error_threshold = api_error_threshold
        self.api_error_window = timedelta(minutes=api_error_window_minutes)
        self.exchange_downtime_threshold_seconds = (
            exchange_downtime_threshold_seconds
        )

        self.state_file = state_file or (
            base_dir / "user_data" / "circuit_breaker_state.json"
        )
        self.emergency_stop_script = emergency_stop_script or (
            base_dir / "scripts" / "emergency-stop.sh"
        )

        self.day_start_equity: Optional[float] = None
        self.current_equity: Optional[float] = None
        self._api_error_timestamps: list[datetime] = []
        self._exchange_up = True
        self._exchange_down_since: Optional[datetime] = None

        self.state = CircuitBreakerState()
        self._ensure_state_dir()
        self._load_state()

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def set_daily_baseline(self, equity: float) -> None:
        """Set the daily baseline equity used for daily-loss checks."""
        self.day_start_equity = max(equity, 1e-9)
        self.current_equity = equity
        self._update_daily_loss()
        self._persist_state()

    def reset_daily_counters(
        self, baseline_equity: Optional[float] = None
    ) -> None:
        """Reset daily counters (typically once per trading day)."""
        if baseline_equity is not None:
            self.day_start_equity = max(baseline_equity, 1e-9)
            self.current_equity = baseline_equity

        self.state.daily_loss_pct = 0.0
        self.state.stop_new_entries = False
        self.state.paused = False
        self.state.active = self.state.manual_kill_switch
        self.state.last_trigger = None
        self._persist_state()

    def record_trade_result(self, pnl: float) -> None:
        """Record a trade result and update consecutive-loss risk controls."""
        if pnl < 0:
            self.state.consecutive_losses += 1
            self._log_trigger(
                "losing_trade",
                f"Consecutive losses: {self.state.consecutive_losses}",
            )
        else:
            self.state.consecutive_losses = 0

        if (
            self.state.consecutive_losses
            > self.consecutive_loss_pause_threshold
        ):
            self.state.paused = True
            self.state.stop_new_entries = True
            self.state.active = True
            self._log_trigger(
                "consecutive_loss_pause",
                (
                    "Paused trading after consecutive losses exceeded threshold: "
                    f"{self.state.consecutive_losses} > {self.consecutive_loss_pause_threshold}"
                ),
            )

        self.state.position_size_multiplier = (
            self.get_position_size_multiplier()
        )
        self._persist_state()

    def update_equity(self, current_equity: float) -> None:
        """Update equity and enforce daily-loss limits."""
        self.current_equity = max(current_equity, 0.0)
        self._update_daily_loss()

        if self.state.daily_loss_pct > self.daily_loss_limit_pct:
            self.state.stop_new_entries = True
            self.state.paused = True
            self.state.active = True
            self._log_trigger(
                "daily_loss_limit",
                (
                    "Daily loss limit breached: "
                    f"{self.state.daily_loss_pct:.2%} > {self.daily_loss_limit_pct:.2%}"
                ),
            )

        self._persist_state()

    def update_market_volatility(
        self,
        vix_value: float,
        rolling_vix_average: Optional[float] = None,
    ) -> None:
        """Update volatility monitor and detect VIX spikes."""
        self.state.vix_value = vix_value

        threshold_trigger = vix_value >= self.vix_spike_threshold
        relative_trigger = (
            rolling_vix_average is not None
            and rolling_vix_average > 0
            and vix_value >= rolling_vix_average * self.vix_spike_multiple
        )

        self.state.vix_spike_detected = bool(
            threshold_trigger or relative_trigger
        )
        if self.state.vix_spike_detected:
            self.state.active = True
            self._log_trigger(
                "vix_spike",
                (
                    f"VIX spike detected: VIX={vix_value:.2f}, "
                    f"threshold={self.vix_spike_threshold:.2f}, "
                    f"rolling_avg={rolling_vix_average if rolling_vix_average is not None else 'n/a'}"
                ),
            )

        self._persist_state()

    def record_api_error(self, error_message: str) -> None:
        """Record API errors and trigger breaker when errors cluster."""
        now = datetime.now(UTC)
        self._api_error_timestamps.append(now)
        self._prune_api_errors(now)

        self.state.api_error_count = len(self._api_error_timestamps)
        if self.state.api_error_count >= self.api_error_threshold:
            self.state.active = True
            self.state.paused = True
            self._log_trigger(
                "api_error_cluster",
                (
                    f"API errors threshold reached ({self.state.api_error_count} in "
                    f"{int(self.api_error_window.total_seconds() // 60)}m): {error_message}"
                ),
            )

        self._persist_state()

    def record_api_recovery(self) -> None:
        """Mark API path as healthy and clear rolling API error counter."""
        self._api_error_timestamps.clear()
        self.state.api_error_count = 0
        self._persist_state()

    def update_exchange_status(self, is_up: bool) -> None:
        """Monitor exchange uptime and trigger on prolonged downtime."""
        now = datetime.now(UTC)
        self._exchange_up = is_up

        if is_up:
            self._exchange_down_since = None
            self.state.exchange_down = False
            self.state.exchange_down_since = None
            self._persist_state()
            return

        if self._exchange_down_since is None:
            self._exchange_down_since = now

        down_seconds = (now - self._exchange_down_since).total_seconds()
        self.state.exchange_down = True
        self.state.exchange_down_since = self._exchange_down_since.isoformat()

        if down_seconds >= self.exchange_downtime_threshold_seconds:
            self.state.active = True
            self.state.paused = True
            self.state.stop_new_entries = True
            self._log_trigger(
                "exchange_downtime",
                (
                    "Exchange downtime threshold reached: "
                    f"{down_seconds:.0f}s >= {self.exchange_downtime_threshold_seconds}s"
                ),
            )

        self._persist_state()

    def activate_manual_kill_switch(
        self,
        reason: str = "Manual emergency stop",
        stop_all_bots: bool = True,
    ) -> bool:
        """Activate manual kill switch and optionally stop all running bots."""
        self.state.manual_kill_switch = True
        self.state.active = True
        self.state.paused = True
        self.state.stop_new_entries = True
        self._log_trigger("manual_kill_switch", reason)

        stopped = True
        if stop_all_bots:
            stopped = self._run_emergency_stop_script()

        self._persist_state()
        return stopped

    def deactivate_manual_kill_switch(self) -> None:
        """Deactivate manual kill switch (does not clear other active breakers)."""
        self.state.manual_kill_switch = False
        self.state.active = self._is_any_breaker_active()
        self._persist_state()

    def can_open_new_position(self) -> tuple[bool, Optional[str]]:
        """Check whether new entries are currently allowed."""
        if self.state.manual_kill_switch:
            return False, "Manual kill switch active"
        if self.state.stop_new_entries:
            return False, "New entries disabled by circuit breaker"
        if self.state.paused:
            return False, "Trading paused by circuit breaker"
        return True, None

    def get_position_size_multiplier(self) -> float:
        """Get active position-size multiplier from loss streak controls."""
        losses = self.state.consecutive_losses

        if losses >= self.loss_reduce_75_threshold:
            return 0.25
        if losses >= self.loss_reduce_50_threshold:
            return 0.5
        return 1.0

    def get_state_snapshot(self) -> dict:
        """Return state as a JSON-serializable dict."""
        snapshot = asdict(self.state)
        snapshot["trigger_log"] = [
            asdict(entry) for entry in self.state.trigger_log
        ]
        if self.state.last_trigger:
            snapshot["last_trigger"] = asdict(self.state.last_trigger)
        return snapshot

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _ensure_state_dir(self) -> None:
        self.state_file.parent.mkdir(parents=True, exist_ok=True)

    def _load_state(self) -> None:
        if not self.state_file.exists():
            return

        try:
            data = json.loads(self.state_file.read_text(encoding="utf-8"))
            self.state.active = bool(data.get("active", False))
            self.state.paused = bool(data.get("paused", False))
            self.state.manual_kill_switch = bool(
                data.get("manual_kill_switch", False)
            )
            self.state.stop_new_entries = bool(
                data.get("stop_new_entries", False)
            )
            self.state.daily_loss_pct = float(data.get("daily_loss_pct", 0.0))
            self.state.consecutive_losses = int(
                data.get("consecutive_losses", 0)
            )
            self.state.position_size_multiplier = float(
                data.get("position_size_multiplier", 1.0)
            )
            self.state.vix_value = data.get("vix_value")
            self.state.vix_spike_detected = bool(
                data.get("vix_spike_detected", False)
            )
            self.state.api_error_count = int(data.get("api_error_count", 0))
            self.state.exchange_down = bool(data.get("exchange_down", False))
            self.state.exchange_down_since = data.get("exchange_down_since")
            self.state.last_updated = data.get(
                "last_updated", self.state.last_updated
            )

            raw_last_trigger = data.get("last_trigger")
            if isinstance(raw_last_trigger, dict):
                self.state.last_trigger = CircuitBreakerTrigger(
                    timestamp=str(raw_last_trigger.get("timestamp", "")),
                    trigger_type=str(
                        raw_last_trigger.get("trigger_type", "unknown")
                    ),
                    message=str(raw_last_trigger.get("message", "")),
                )

            self.state.trigger_log = []
            for entry in data.get("trigger_log", []):
                if isinstance(entry, dict):
                    self.state.trigger_log.append(
                        CircuitBreakerTrigger(
                            timestamp=str(entry.get("timestamp", "")),
                            trigger_type=str(
                                entry.get("trigger_type", "unknown")
                            ),
                            message=str(entry.get("message", "")),
                        )
                    )

        except Exception as exc:  # noqa: BLE001
            logger.warning("Could not load circuit breaker state: %s", exc)

    def _persist_state(self) -> None:
        self.state.position_size_multiplier = (
            self.get_position_size_multiplier()
        )
        self.state.last_updated = datetime.now(UTC).isoformat()

        payload = self.get_state_snapshot()
        self.state_file.write_text(
            json.dumps(payload, indent=2), encoding="utf-8"
        )

    def _update_daily_loss(self) -> None:
        if self.day_start_equity is None or self.current_equity is None:
            self.state.daily_loss_pct = 0.0
            return

        self.state.daily_loss_pct = max(
            0.0,
            (self.day_start_equity - self.current_equity)
            / self.day_start_equity,
        )

    def _prune_api_errors(self, now: datetime) -> None:
        cutoff = now - self.api_error_window
        self._api_error_timestamps = [
            timestamp
            for timestamp in self._api_error_timestamps
            if timestamp >= cutoff
        ]

    def _run_emergency_stop_script(self) -> bool:
        if not self.emergency_stop_script.exists():
            self._log_trigger(
                "manual_kill_switch_warning",
                f"Emergency stop script not found: {self.emergency_stop_script}",
            )
            return False

        try:
            subprocess.run(
                ["bash", str(self.emergency_stop_script)],
                check=True,
                capture_output=True,
                text=True,
                timeout=30,
            )
            return True
        except Exception as exc:  # noqa: BLE001
            self._log_trigger(
                "manual_kill_switch_error", f"Emergency stop failed: {exc}"
            )
            return False

    def _is_any_breaker_active(self) -> bool:
        return any(
            [
                self.state.paused,
                self.state.stop_new_entries,
                self.state.manual_kill_switch,
                self.state.vix_spike_detected,
                self.state.exchange_down,
                self.state.daily_loss_pct > self.daily_loss_limit_pct,
                self.state.api_error_count >= self.api_error_threshold,
            ]
        )

    def _log_trigger(self, trigger_type: str, message: str) -> None:
        entry = CircuitBreakerTrigger(
            timestamp=datetime.now(UTC).isoformat(),
            trigger_type=trigger_type,
            message=message,
        )
        self.state.last_trigger = entry
        self.state.trigger_log.append(entry)
        self.state.trigger_log = self.state.trigger_log[-100:]
        logger.warning(
            "Circuit breaker triggered [%s]: %s", trigger_type, message
        )
