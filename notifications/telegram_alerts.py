"""
Telegram Alert System for Trading Bots

Sends real-time notifications for:
- Trade entries and exits
- Stop loss / take profit hits
- Error conditions
- Daily P&L summaries
- System status updates

Usage:
    from notifications.telegram_alerts import TelegramAlerter

    alerter = TelegramAlerter(
        bot_token='YOUR_BOT_TOKEN',
        chat_id='YOUR_CHAT_ID',
    )

    alerter.send_trade_entry(
        pair='BTC/EUR',
        side='long',
        size=0.01,
        entry_price=50000,
    )
"""

import logging
from dataclasses import dataclass
from typing import Optional
from datetime import datetime

import httpx

logger = logging.getLogger(__name__)

TELEGRAM_API = "https://api.telegram.org/bot{token}"


@dataclass
class TradeNotification:
    """Trade notification data."""

    pair: str
    side: str
    size: float
    price: float
    pnl: Optional[float] = None
    pnl_pct: Optional[float] = None
    timestamp: Optional[datetime] = None
    strategy: Optional[str] = None
    exchange: Optional[str] = None

    def __post_init__(self):
        if self.timestamp is None:
            self.timestamp = datetime.utcnow()


class TelegramAlerter:
    """Send Telegram alerts for trading events."""

    def __init__(
        self,
        bot_token: str,
        chat_id: str,
        timeout: int = 10,
        rate_limit_seconds: float = 1.0,
    ):
        """Initialize Telegram alerter.

        Args:
            bot_token: Telegram bot token from @BotFather
            chat_id: Chat ID to send messages to
            timeout: HTTP request timeout
            rate_limit_seconds: Minimum seconds between messages
        """
        self.bot_token = bot_token
        self.chat_id = chat_id
        self.timeout = timeout
        self.rate_limit_seconds = rate_limit_seconds

        self._base_url = TELEGRAM_API.format(token=bot_token)
        self._last_sent: Optional[datetime] = None
        self._enabled = bool(bot_token and chat_id)

        if not self._enabled:
            logger.warning(
                "Telegram alerter disabled - missing token or chat_id"
            )

    def _rate_limited(self) -> bool:
        """Check if we're rate limited."""
        if self._last_sent is None:
            return False

        elapsed = (datetime.utcnow() - self._last_sent).total_seconds()
        return elapsed < self.rate_limit_seconds

    def _send_message(self, text: str, parse_mode: str = "HTML") -> bool:
        """Send a message to Telegram."""
        if not self._enabled:
            logger.debug("Telegram disabled, would send: %s", text[:100])
            return False

        if self._rate_limited():
            logger.debug("Rate limited, skipping message")
            return False

        url = f"{self._base_url}/sendMessage"
        payload = {
            "chat_id": self.chat_id,
            "text": text,
            "parse_mode": parse_mode,
            "disable_notification": False,
        }

        try:
            response = httpx.post(
                url,
                json=payload,
                timeout=self.timeout,
            )
            response.raise_for_status()
            self._last_sent = datetime.utcnow()
            logger.debug("Telegram message sent successfully")
            return True
        except Exception as e:
            logger.error("Failed to send Telegram message: %s", e)
            return False

    def _format_timestamp(self, timestamp: Optional[datetime]) -> str:
        """Format timestamp for display."""
        if timestamp:
            return timestamp.strftime("%Y-%m-%d %H:%M:%S UTC")
        return datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S UTC")

    def send_trade_entry(self, notification: TradeNotification) -> bool:
        """Send trade entry notification."""
        emoji = "🟢" if notification.side == "long" else "🔴"
        strategy_info = (
            f" | <b>{notification.strategy}</b>"
            if notification.strategy
            else ""
        )

        text = f"""{emoji} <b>Trade Entry</b>{strategy_info}

<b>Pair:</b> {notification.pair}
<b>Side:</b> {notification.side.upper()}
<b>Size:</b> {notification.size:.6f}
<b>Price:</b> {notification.price:,.2f}
<b>Time:</b> {self._format_timestamp(notification.timestamp)}
"""
        if notification.exchange:
            text += f"<b>Exchange:</b> {notification.exchange}\n"

        return self._send_message(text)

    def send_trade_exit(self, notification: TradeNotification) -> bool:
        """Send trade exit notification with P&L."""
        if notification.pnl is None:
            return self.send_trade_entry(notification)  # Just basic info

        emoji = "🟢" if notification.pnl >= 0 else "🔴"
        pnl_emoji = "✅" if notification.pnl >= 0 else "❌"
        strategy_info = (
            f" | <b>{notification.strategy}</b>"
            if notification.strategy
            else ""
        )

        text = f"""{emoji} <b>Trade Exit</b>{strategy_info}

<b>Pair:</b> {notification.pair}
<b>Side:</b> {notification.side.upper()}
<b>Size:</b> {notification.size:.6f}
<b>Exit Price:</b> {notification.price:,.2f}
<b>Time:</b> {notification.timestamp.strftime("%Y-%m-%d %H:%M:%S UTC")}

{pnl_emoji} <b>P&L: {notification.pnl:+.2f} ({notification.pnl_pct:+.2f}%)</b>
"""
        if notification.exchange:
            text += f"<b>Exchange:</b> {notification.exchange}\n"

        return self._send_message(text)

    def send_stop_loss(self, notification: TradeNotification) -> bool:
        """Send stop loss hit notification."""
        text = f"""🛑 <b>Stop Loss Hit</b>

<b>Pair:</b> {notification.pair}
<b>Side:</b> {notification.side.upper()}
<b>Size:</b> {notification.size:.6f}
<b>Exit Price:</b> {notification.price:,.2f}
<b>Time:</b> {notification.timestamp.strftime("%Y-%m-%d %H:%M:%S UTC")}

❌ <b>Loss: {notification.pnl:+.2f}</b>"""

        return self._send_message(text)

    def send_take_profit(self, notification: TradeNotification) -> bool:
        """Send take profit hit notification."""
        text = f"""🎯 <b>Take Profit Hit</b>

<b>Pair:</b> {notification.pair}
<b>Side:</b> {notification.side.upper()}
<b>Size:</b> {notification.size:.6f}
<b>Exit Price:</b> {notification.price:,.2f}
<b>Time:</b> {notification.timestamp.strftime("%Y-%m-%d %H:%M:%S UTC")}

✅ <b>Profit: {notification.pnl:+.2f}</b>"""

        return self._send_message(text)

    def send_error(
        self, error_message: str, strategy: Optional[str] = None
    ) -> bool:
        """Send error notification."""
        strategy_info = f" | <b>{strategy}</b>" if strategy else ""

        text = f"""⚠️ <b>Error Alert</b>{strategy_info}

<code>{error_message[:400]}</code>

<i>{datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S UTC")}</i>"""

        return self._send_message(text)

    def send_daily_summary(
        self,
        total_trades: int,
        winning_trades: int,
        total_pnl: float,
        total_pnl_pct: float,
        open_positions: int,
        portfolio_value: float,
    ) -> bool:
        """Send daily P&L summary."""
        win_rate = (
            (winning_trades / total_trades * 100) if total_trades > 0 else 0
        )
        emoji = "🟢" if total_pnl >= 0 else "🔴"

        text = f"""{emoji} <b>Daily Trading Summary</b>

<b>Trades:</b> {total_trades} ({winning_trades} wins, {win_rate:.1f}% WR)
<b>Total P&L:</b> {total_pnl:+.2f} ({total_pnl_pct:+.2f}%)
<b>Open Positions:</b> {open_positions}
<b>Portfolio Value:</b> {portfolio_value:,.2f}

<i>{datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S UTC")}</i>"""

        return self._send_message(text)

    def send_system_status(
        self, message: str, is_healthy: bool = True
    ) -> bool:
        """Send system status update."""
        emoji = "✅" if is_healthy else "⚠️"

        text = f"""{emoji} <b>System Status</b>

{message}

<i>{datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S UTC")}</i>"""

        return self._send_message(text)

    def test_connection(self) -> bool:
        """Test Telegram connection."""
        if not self._enabled:
            logger.error("Telegram alerter not configured")
            return False

        url = f"{self._base_url}/getMe"
        try:
            response = httpx.get(url, timeout=self.timeout)
            response.raise_for_status()
            data = response.json()
            if data.get("ok"):
                bot_info = data["result"]
                logger.info(
                    "Telegram connection OK - Bot: %s (@%s)",
                    bot_info.get("first_name"),
                    bot_info.get("username"),
                )
                return True
            return False
        except Exception as e:
            logger.error("Telegram connection test failed: %s", e)
            return False
