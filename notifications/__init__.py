"""
Notifications Package

Telegram alerts and webhook notifications for trading events.

Modules:
    telegram_alerts: Send Telegram notifications for trades and errors
    webhook: Send HTTP webhooks for external integrations

Usage:
    from notifications import TelegramAlerter, WebhookNotifier
"""

from notifications.telegram_alerts import TelegramAlerter, TradeNotification

__all__ = [
    "TelegramAlerter",
    "TradeNotification",
]
