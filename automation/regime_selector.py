from __future__ import annotations

import json
import logging
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Event, Thread
from typing import Callable, Literal, Optional

import numpy as np

from regime.detector import RegimeDetector, RegimeType, VolatilityRegime
from risk_management.position_sizing import PositionSizer

logger = logging.getLogger(__name__)


StrategyBucket = Literal["trending", "ranging"]


@dataclass
class RegimeTransitionEvent:
    timestamp: str
    from_regime: str
    to_regime: str
    from_bucket: str
    to_bucket: str
    reason: str


@dataclass
class RegimeSelectionState:
    timestamp: str
    detected_regime: str
    effective_regime: str
    strategy_bucket: str
    volatility_regime: str
    position_size_multiplier: float
    active_strategies: list[str]
    confidence: float
    manual_override: bool
    next_check_at: str


@dataclass
class ManualRegimeOverride:
    effective_regime: RegimeType
    strategy_bucket: StrategyBucket
    volatility_regime: Optional[VolatilityRegime]
    reason: str
    set_at: str


class RegimeStrategySelector:
    TRENDING_STRATEGIES = [
        "SupertrendMomentumStrategy",
        "MACDCrossStrategy",
    ]
    RANGING_STRATEGIES = [
        "BollingerBounceStrategy",
        "SentimentMeanReversionStrategy",
    ]

    VOLATILITY_POSITION_MULTIPLIER: dict[VolatilityRegime, float] = {
        VolatilityRegime.LOW: 1.20,
        VolatilityRegime.NORMAL: 1.00,
        VolatilityRegime.HIGH: 0.60,
        VolatilityRegime.EXTREME: 0.40,
    }

    def __init__(
        self,
        detector: Optional[RegimeDetector] = None,
        check_interval_hours: int = 4,
        state_file: Optional[Path] = None,
        transitions_file: Optional[Path] = None,
    ) -> None:
        self.detector = detector or RegimeDetector()
        self.check_interval = timedelta(hours=check_interval_hours)

        base_dir = Path(__file__).resolve().parent.parent
        user_data_dir = base_dir / "user_data"
        self.state_file = state_file or (user_data_dir / "regime_state.json")
        self.transitions_file = transitions_file or (
            user_data_dir / "regime_transitions.jsonl"
        )

        self.last_checked_at: Optional[datetime] = None
        self.current_state: Optional[RegimeSelectionState] = None
        self.manual_override: Optional[ManualRegimeOverride] = None
        self.transition_history: list[RegimeTransitionEvent] = []

        self._scheduler_thread: Optional[Thread] = None
        self._stop_event = Event()

        self._ensure_storage()
        self._load_state()

    def should_run_check(self, now: Optional[datetime] = None) -> bool:
        current_time = now or datetime.now(UTC)
        if self.last_checked_at is None:
            return True
        return current_time - self.last_checked_at >= self.check_interval

    def run_regime_check(
        self,
        closes: np.ndarray,
        highs: Optional[np.ndarray] = None,
        lows: Optional[np.ndarray] = None,
        volumes: Optional[np.ndarray] = None,
        *,
        force: bool = False,
        now: Optional[datetime] = None,
    ) -> Optional[RegimeSelectionState]:
        current_time = now or datetime.now(UTC)
        if not force and not self.should_run_check(current_time):
            return self.current_state

        regime_data = self.detector.detect_regime(
            closes=closes,
            highs=highs,
            lows=lows,
            volumes=volumes,
        )

        detected_regime = self._ensure_regime_type(regime_data["type"])
        confidence = float(regime_data.get("confidence", 0.0))

        effective_regime = (
            self.manual_override.effective_regime
            if self.manual_override is not None
            else detected_regime
        )
        strategy_bucket = self._resolve_strategy_bucket(regime_data)
        if self.manual_override is not None:
            strategy_bucket = self.manual_override.strategy_bucket

        volatility_regime = self._resolve_volatility_regime(
            regime_data, effective_regime
        )
        if (
            self.manual_override
            and self.manual_override.volatility_regime is not None
        ):
            volatility_regime = self.manual_override.volatility_regime

        strategies = self.get_strategies_for_bucket(strategy_bucket)
        position_multiplier = self.get_position_size_multiplier(
            volatility_regime
        )

        next_check_at = current_time + self.check_interval
        new_state = RegimeSelectionState(
            timestamp=current_time.isoformat(),
            detected_regime=detected_regime.value,
            effective_regime=effective_regime.value,
            strategy_bucket=strategy_bucket,
            volatility_regime=volatility_regime.value,
            position_size_multiplier=position_multiplier,
            active_strategies=strategies,
            confidence=confidence,
            manual_override=self.manual_override is not None,
            next_check_at=next_check_at.isoformat(),
        )

        self._log_transition_if_needed(new_state)
        self.current_state = new_state
        self.last_checked_at = current_time
        self._persist_state()

        logger.info(
            "Regime selector updated: effective=%s bucket=%s vol=%s strategies=%s multiplier=%.2fx",
            new_state.effective_regime,
            new_state.strategy_bucket,
            new_state.volatility_regime,
            ", ".join(new_state.active_strategies),
            new_state.position_size_multiplier,
        )

        return new_state

    def get_active_strategies(self) -> list[str]:
        if self.current_state is None:
            return self.TRENDING_STRATEGIES.copy()
        return list(self.current_state.active_strategies)

    def get_position_size_multiplier(
        self, volatility_regime: VolatilityRegime | str
    ) -> float:
        vol_regime = self._ensure_volatility_regime(volatility_regime)
        return self.VOLATILITY_POSITION_MULTIPLIER.get(vol_regime, 1.0)

    def apply_to_position_sizer(self, position_sizer: PositionSizer) -> float:
        multiplier = (
            self.current_state.position_size_multiplier
            if self.current_state is not None
            else 1.0
        )
        baseline_risk = getattr(
            position_sizer, "baseline_risk_per_trade", None
        )
        if baseline_risk is None:
            baseline_risk = position_sizer.risk_per_trade
            setattr(position_sizer, "baseline_risk_per_trade", baseline_risk)

        adjusted_risk = max(0.001, min(0.10, baseline_risk * multiplier))
        position_sizer.risk_per_trade = adjusted_risk

        logger.info(
            "PositionSizer risk_per_trade adjusted: baseline=%.4f multiplier=%.2fx adjusted=%.4f",
            baseline_risk,
            multiplier,
            adjusted_risk,
        )
        return adjusted_risk

    def set_manual_override(
        self,
        regime: RegimeType | str,
        *,
        volatility_regime: Optional[VolatilityRegime | str] = None,
        reason: str = "Manual regime override",
    ) -> None:
        effective_regime, strategy_bucket = self._parse_override_regime(regime)
        manual_vol_regime = (
            self._ensure_volatility_regime(volatility_regime)
            if volatility_regime is not None
            else None
        )

        self.manual_override = ManualRegimeOverride(
            effective_regime=effective_regime,
            strategy_bucket=strategy_bucket,
            volatility_regime=manual_vol_regime,
            reason=reason,
            set_at=datetime.now(UTC).isoformat(),
        )
        logger.warning(
            "Manual regime override enabled: regime=%s bucket=%s volatility=%s reason=%s",
            effective_regime.value,
            strategy_bucket,
            manual_vol_regime.value if manual_vol_regime else "detected",
            reason,
        )
        self._persist_state()

    def clear_manual_override(
        self, reason: str = "Manual override cleared"
    ) -> None:
        if self.manual_override is None:
            return
        logger.info("Manual regime override cleared: %s", reason)
        self.manual_override = None
        self._persist_state()

    def get_dashboard_indicator(self) -> dict:
        if self.current_state is None:
            return {
                "available": False,
                "status": "No regime state",
            }

        return {
            "available": True,
            "effective_regime": self.current_state.effective_regime,
            "strategy_bucket": self.current_state.strategy_bucket,
            "active_strategies": self.current_state.active_strategies,
            "volatility_regime": self.current_state.volatility_regime,
            "position_size_multiplier": self.current_state.position_size_multiplier,
            "manual_override": self.current_state.manual_override,
            "next_check_at": self.current_state.next_check_at,
            "timestamp": self.current_state.timestamp,
        }

    def start_scheduler(
        self,
        market_data_provider: Callable[
            [],
            tuple[
                np.ndarray,
                Optional[np.ndarray],
                Optional[np.ndarray],
                Optional[np.ndarray],
            ],
        ],
        *,
        poll_interval_seconds: int = 60,
    ) -> None:
        if (
            self._scheduler_thread is not None
            and self._scheduler_thread.is_alive()
        ):
            return

        self._stop_event.clear()

        def _runner() -> None:
            logger.info(
                "Regime scheduler started (check_interval=%sh, poll_interval=%ss)",
                int(self.check_interval.total_seconds() // 3600),
                poll_interval_seconds,
            )
            while not self._stop_event.is_set():
                try:
                    if self.should_run_check():
                        closes, highs, lows, volumes = market_data_provider()
                        self.run_regime_check(
                            closes=closes,
                            highs=highs,
                            lows=lows,
                            volumes=volumes,
                        )
                except Exception as exc:  # noqa: BLE001
                    logger.exception(
                        "Regime scheduler iteration failed: %s", exc
                    )
                self._stop_event.wait(poll_interval_seconds)
            logger.info("Regime scheduler stopped")

        self._scheduler_thread = Thread(target=_runner, daemon=True)
        self._scheduler_thread.start()

    def stop_scheduler(self) -> None:
        self._stop_event.set()
        if self._scheduler_thread is not None:
            self._scheduler_thread.join(timeout=2)
            self._scheduler_thread = None

    def get_strategies_for_bucket(self, bucket: StrategyBucket) -> list[str]:
        if bucket == "trending":
            return self.TRENDING_STRATEGIES.copy()
        return self.RANGING_STRATEGIES.copy()

    def _resolve_strategy_bucket(self, regime_data: dict) -> StrategyBucket:
        primary = self._ensure_regime_type(regime_data["type"])
        if primary in (RegimeType.TRENDING_UP, RegimeType.TRENDING_DOWN):
            return "trending"
        if primary in (RegimeType.RANGING, RegimeType.MEAN_REVERTING):
            return "ranging"

        trend_strength = float(regime_data.get("trend_strength", 0.0))
        momentum = float(regime_data.get("momentum", 0.0))
        if trend_strength >= 25.0 or abs(momentum) >= 0.01:
            return "trending"
        return "ranging"

    def _resolve_volatility_regime(
        self,
        regime_data: dict,
        effective_regime: RegimeType,
    ) -> VolatilityRegime:
        if effective_regime == RegimeType.HIGH_VOLATILITY:
            return VolatilityRegime.EXTREME
        if effective_regime == RegimeType.LOW_VOLATILITY:
            return VolatilityRegime.LOW

        raw_volatility = regime_data.get(
            "volatility_regime", VolatilityRegime.NORMAL
        )
        return self._ensure_volatility_regime(raw_volatility)

    def _parse_override_regime(
        self,
        regime: RegimeType | str,
    ) -> tuple[RegimeType, StrategyBucket]:
        if isinstance(regime, RegimeType):
            if regime in (RegimeType.TRENDING_UP, RegimeType.TRENDING_DOWN):
                return regime, "trending"
            if regime in (RegimeType.RANGING, RegimeType.MEAN_REVERTING):
                return regime, "ranging"
            return regime, "trending"

        normalized = regime.strip().lower()
        if normalized == "trending":
            return RegimeType.TRENDING_UP, "trending"
        if normalized == "ranging":
            return RegimeType.RANGING, "ranging"

        by_value = {member.value: member for member in RegimeType}
        if normalized in by_value:
            enum_value = by_value[normalized]
            if enum_value in (RegimeType.RANGING, RegimeType.MEAN_REVERTING):
                return enum_value, "ranging"
            return enum_value, "trending"

        raise ValueError(
            "Invalid manual regime override. Use 'trending', 'ranging', or a RegimeType value."
        )

    def _ensure_regime_type(self, regime: RegimeType | str) -> RegimeType:
        if isinstance(regime, RegimeType):
            return regime
        text = str(regime).lower()
        if text.startswith("regimetype."):
            text = text.split(".", maxsplit=1)[1]
        by_value = {member.value: member for member in RegimeType}
        return by_value.get(text, RegimeType.RANGING)

    def _ensure_volatility_regime(
        self,
        regime: VolatilityRegime | str,
    ) -> VolatilityRegime:
        if isinstance(regime, VolatilityRegime):
            return regime
        text = str(regime).lower()
        if text.startswith("volatilityregime."):
            text = text.split(".", maxsplit=1)[1]
        by_value = {member.value: member for member in VolatilityRegime}
        return by_value.get(text, VolatilityRegime.NORMAL)

    def _log_transition_if_needed(
        self, new_state: RegimeSelectionState
    ) -> None:
        if self.current_state is None:
            return

        transitioned = (
            self.current_state.effective_regime != new_state.effective_regime
            or self.current_state.strategy_bucket != new_state.strategy_bucket
        )
        if not transitioned:
            return

        reason = (
            self.manual_override.reason
            if self.manual_override is not None
            else "Automatic regime detection"
        )
        event = RegimeTransitionEvent(
            timestamp=new_state.timestamp,
            from_regime=self.current_state.effective_regime,
            to_regime=new_state.effective_regime,
            from_bucket=self.current_state.strategy_bucket,
            to_bucket=new_state.strategy_bucket,
            reason=reason,
        )
        self.transition_history.append(event)
        self.transition_history = self.transition_history[-200:]

        logger.info(
            "Regime transition: %s (%s) -> %s (%s) [%s]",
            event.from_regime,
            event.from_bucket,
            event.to_regime,
            event.to_bucket,
            reason,
        )

        with self.transitions_file.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(asdict(event)) + "\n")

    def _ensure_storage(self) -> None:
        self.state_file.parent.mkdir(parents=True, exist_ok=True)
        self.transitions_file.parent.mkdir(parents=True, exist_ok=True)

    def _persist_state(self) -> None:
        serialized_override = None
        if self.manual_override is not None:
            serialized_override = {
                "effective_regime": self.manual_override.effective_regime.value,
                "strategy_bucket": self.manual_override.strategy_bucket,
                "volatility_regime": (
                    self.manual_override.volatility_regime.value
                    if self.manual_override.volatility_regime is not None
                    else None
                ),
                "reason": self.manual_override.reason,
                "set_at": self.manual_override.set_at,
            }

        payload = {
            "last_checked_at": (
                self.last_checked_at.isoformat()
                if self.last_checked_at
                else None
            ),
            "check_interval_hours": int(
                self.check_interval.total_seconds() // 3600
            ),
            "current_state": (
                asdict(self.current_state) if self.current_state else None
            ),
            "manual_override": serialized_override,
        }
        self.state_file.write_text(
            json.dumps(payload, indent=2), encoding="utf-8"
        )

    def _load_state(self) -> None:
        if not self.state_file.exists():
            return

        try:
            data = json.loads(self.state_file.read_text(encoding="utf-8"))
            raw_last_checked = data.get("last_checked_at")
            if raw_last_checked:
                self.last_checked_at = datetime.fromisoformat(raw_last_checked)

            raw_state = data.get("current_state")
            if isinstance(raw_state, dict):
                self.current_state = RegimeSelectionState(
                    timestamp=str(raw_state.get("timestamp")),
                    detected_regime=str(
                        raw_state.get("detected_regime", "ranging")
                    ),
                    effective_regime=str(
                        raw_state.get("effective_regime", "ranging")
                    ),
                    strategy_bucket=str(
                        raw_state.get("strategy_bucket", "ranging")
                    ),
                    volatility_regime=str(
                        raw_state.get(
                            "volatility_regime", VolatilityRegime.NORMAL.value
                        )
                    ),
                    position_size_multiplier=float(
                        raw_state.get("position_size_multiplier", 1.0)
                    ),
                    active_strategies=list(
                        raw_state.get("active_strategies", [])
                    ),
                    confidence=float(raw_state.get("confidence", 0.0)),
                    manual_override=bool(
                        raw_state.get("manual_override", False)
                    ),
                    next_check_at=str(raw_state.get("next_check_at", "")),
                )

            raw_override = data.get("manual_override")
            if isinstance(raw_override, dict):
                override_regime = self._ensure_regime_type(
                    str(
                        raw_override.get(
                            "effective_regime", RegimeType.RANGING.value
                        )
                    )
                )
                override_vol = raw_override.get("volatility_regime")
                self.manual_override = ManualRegimeOverride(
                    effective_regime=override_regime,
                    strategy_bucket=(
                        "trending"
                        if str(raw_override.get("strategy_bucket", "ranging"))
                        == "trending"
                        else "ranging"
                    ),
                    volatility_regime=(
                        self._ensure_volatility_regime(override_vol)
                        if override_vol
                        else None
                    ),
                    reason=str(raw_override.get("reason", "Manual override")),
                    set_at=str(raw_override.get("set_at", "")),
                )
        except Exception as exc:  # noqa: BLE001
            logger.warning("Could not load regime selector state: %s", exc)
