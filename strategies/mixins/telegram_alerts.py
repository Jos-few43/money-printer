from __future__ import annotations

from datetime import datetime
from typing import Any, Optional


class TelegramAlertsMixin:
    def get_telegram_emoji(
        self, direction: str, profit_pct: Optional[float] = None
    ) -> str:
        normalized = (direction or "").lower()

        if normalized in {"long", "buy", "entry"}:
            return "📊"

        if normalized in {"exit", "sell"}:
            if profit_pct is None:
                return "✅"
            return "✅" if profit_pct >= 0 else "❌"

        if normalized in {"profit", "pnl"}:
            return "💰"

        return "🚨"

    def build_trade_message(
        self,
        pair: str,
        profit_pct: float,
        entry_price: float,
        exit_price: float,
        duration: str,
        exit_reason: str,
        direction: str = "exit",
    ) -> str:
        emoji = self.get_telegram_emoji(
            direction=direction, profit_pct=profit_pct
        )
        return (
            f"{emoji} {pair} | Profit: {profit_pct:+.2f}%\n"
            f"Entry: {entry_price:.8f} | Exit: {exit_price:.8f}\n"
            f"Duration: {duration} | Exit reason: {exit_reason}"
        )

    def on_telegram_alert(
        self, message: str, context: Optional[dict[str, Any]] = None
    ) -> None:
        _ = (message, context, datetime.utcnow())
