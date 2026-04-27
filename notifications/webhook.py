"""
Webhook Notification System

Sends HTTP webhooks for trading events and system alerts.
Integrates with external systems like Discord, Slack, or custom endpoints.

Usage:
    from notifications.webhook import WebhookNotifier

    notifier = WebhookNotifier(
        url='https://hooks.slack.com/services/...',
        headers={'Authorization': 'Bearer token'},
    )

    notifier.send_trade_notification(
        event='entry',
        pair='BTC/EUR',
        side='long',
        size=0.01,
        price=50000,
    )
"""

import logging
from dataclasses import dataclass, asdict
from typing import Optional
from datetime import datetime

import httpx

logger = logging.getLogger(__name__)


@dataclass
class WebhookPayload:
    """Standard webhook payload structure."""

    event: str
    timestamp: str
    pair: Optional[str] = None
    side: Optional[str] = None
    size: Optional[float] = None
    price: Optional[float] = None
    pnl: Optional[float] = None
    pnl_pct: Optional[float] = None
    strategy: Optional[str] = None
    exchange: Optional[str] = None
    message: Optional[str] = None
    severity: Optional[str] = None


class WebhookNotifier:
    """Send webhook notifications to external systems."""

    def __init__(
        self,
        url: str,
        headers: Optional[dict] = None,
        timeout: int = 10,
        retries: int = 3,
        rate_limit_seconds: float = 0.5,
    ):
        """Initialize webhook notifier.

        Args:
            url: Webhook endpoint URL
            headers: Additional HTTP headers
            timeout: Request timeout in seconds
            retries: Number of retry attempts
            rate_limit_seconds: Minimum seconds between requests
        """
        self.url = url
        self.headers = headers or {}
        self.timeout = timeout
        self.retries = retries
        self.rate_limit_seconds = rate_limit_seconds

        self._last_sent: Optional[datetime] = None
        self._enabled = bool(url)

        if not self._enabled:
            logger.warning("Webhook notifier disabled - missing URL")

    def _rate_limited(self) -> bool:
        """Check if rate limited."""
        if self._last_sent is None:
            return False
        elapsed = (datetime.utcnow() - self._last_sent).total_seconds()
        return elapsed < self.rate_limit_seconds

    def _send(self, payload: dict) -> bool:
        """Send webhook with retries."""
        if not self._enabled:
            logger.debug("Webhook disabled, would send: %s", payload)
            return False

        if self._rate_limited():
            logger.debug("Rate limited, skipping webhook")
            return False

        headers = {
            "Content-Type": "application/json",
            **self.headers,
        }

        for attempt in range(self.retries):
            try:
                response = httpx.post(
                    self.url,
                    json=payload,
                    headers=headers,
                    timeout=self.timeout,
                )
                response.raise_for_status()
                self._last_sent = datetime.utcnow()
                logger.debug("Webhook sent successfully")
                return True
            except Exception as e:
                logger.warning(
                    "Webhook attempt %d/%d failed: %s",
                    attempt + 1,
                    self.retries,
                    e,
                )

        logger.error("All webhook attempts failed")
        return False

    def send_trade_notification(
        self,
        event: str,  # 'entry', 'exit', 'stop_loss', 'take_profit'
        pair: str,
        side: str,
        size: float,
        price: float,
        pnl: Optional[float] = None,
        pnl_pct: Optional[float] = None,
        strategy: Optional[str] = None,
        exchange: Optional[str] = None,
    ) -> bool:
        """Send trade event notification."""
        payload = WebhookPayload(
            event=f"trade_{event}",
            timestamp=datetime.utcnow().isoformat(),
            pair=pair,
            side=side,
            size=size,
            price=price,
            pnl=pnl,
            pnl_pct=pnl_pct,
            strategy=strategy,
            exchange=exchange,
        )
        return self._send(asdict(payload))

    def send_error(
        self,
        message: str,
        severity: str = "error",
        strategy: Optional[str] = None,
    ) -> bool:
        """Send error notification."""
        payload = WebhookPayload(
            event="system_error",
            timestamp=datetime.utcnow().isoformat(),
            message=message,
            severity=severity,
            strategy=strategy,
        )
        return self._send(asdict(payload))

    def send_system_status(
        self,
        status: str,
        details: Optional[dict] = None,
    ) -> bool:
        """Send system status update."""
        payload = {
            "event": "system_status",
            "timestamp": datetime.utcnow().isoformat(),
            "status": status,
            **(details or {}),
        }
        return self._send(payload)

    def send_custom(self, data: dict) -> bool:
        """Send custom webhook payload."""
        payload = {
            "event": "custom",
            "timestamp": datetime.utcnow().isoformat(),
            **data,
        }
        return self._send(payload)


class DiscordWebhook(WebhookNotifier):
    """Discord-specific webhook formatter."""

    def send_trade_notification(
        self,
        event: str,
        pair: str,
        side: str,
        size: float,
        price: float,
        pnl: Optional[float] = None,
        pnl_pct: Optional[float] = None,
        strategy: Optional[str] = None,
        exchange: Optional[str] = None,
    ) -> bool:
        """Send Discord-formatted trade notification."""
        color = (
            0x00FF00
            if event == "entry"
            else (0x00FF00 if (pnl or 0) >= 0 else 0xFF0000)
        )

        embed = {
            "title": f"Trade {event.title()}",
            "color": color,
            "fields": [
                {"name": "Pair", "value": pair, "inline": True},
                {"name": "Side", "value": side.upper(), "inline": True},
                {"name": "Size", "value": f"{size:.6f}", "inline": True},
                {"name": "Price", "value": f"{price:,.2f}", "inline": True},
            ],
            "timestamp": datetime.utcnow().isoformat(),
        }

        if pnl is not None:
            embed["fields"].append(
                {
                    "name": "P&L",
                    "value": f"{pnl:+.2f} ({pnl_pct:+.2f}%)",
                    "inline": False,
                }
            )

        if strategy:
            embed["footer"] = {"text": f"Strategy: {strategy}"}

        payload = {"embeds": [embed]}
        return self._send(payload)


class SlackWebhook(WebhookNotifier):
    """Slack-specific webhook formatter."""

    def send_trade_notification(
        self,
        event: str,
        pair: str,
        side: str,
        size: float,
        price: float,
        pnl: Optional[float] = None,
        pnl_pct: Optional[float] = None,
        strategy: Optional[str] = None,
        exchange: Optional[str] = None,
    ) -> bool:
        """Send Slack-formatted trade notification."""
        emoji = (
            ":chart_with_upwards_trend:" if event == "entry" else ":moneybag:"
        )

        text = f"{emoji} *Trade {event.title()}*\n"
        text += f"*Pair:* {pair}\n"
        text += f"*Side:* {side.upper()}\n"
        text += f"*Size:* {size:.6f}\n"
        text += f"*Price:* {price:,.2f}\n"

        if pnl is not None:
            text += f"*P&L:* {pnl:+.2f} ({pnl_pct:+.2f}%)\n"

        if strategy:
            text += f"*Strategy:* {strategy}\n"

        payload = {
            "text": text,
            "username": "Trading Bot",
            "icon_emoji": emoji,
        }
        return self._send(payload)
