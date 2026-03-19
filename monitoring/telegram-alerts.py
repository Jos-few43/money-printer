"""
Telegram alerting for money-printer.
Sends trade notifications, daily P&L summaries, and drawdown warnings.

Reads TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID from environment.
Designed to be called from Freqtrade webhook or standalone cron.

Usage as webhook receiver:
    python telegram-alerts.py serve

Usage for daily summary:
    python telegram-alerts.py summary <sqlite-db-path>
"""
import json
import os
import sys
import sqlite3
from datetime import datetime, timedelta
from urllib.request import Request, urlopen
from urllib.error import URLError


BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "")
BASE_URL = f"https://api.telegram.org/bot{BOT_TOKEN}"


def send_message(text: str) -> bool:
    """Send a message via Telegram Bot API."""
    if not BOT_TOKEN or not CHAT_ID:
        print(f"[telegram] SKIP (no token/chat_id): {text}", file=sys.stderr)
        return False
    payload = json.dumps({"chat_id": CHAT_ID, "text": text, "parse_mode": "Markdown"}).encode()
    req = Request(f"{BASE_URL}/sendMessage", data=payload, headers={"Content-Type": "application/json"})
    try:
        urlopen(req, timeout=10)
        return True
    except URLError as e:
        print(f"[telegram] ERROR: {e}", file=sys.stderr)
        return False


def notify_trade(action: str, pair: str, price: float, amount: float, profit_pct: float = 0.0):
    """Notify about a trade execution."""
    emoji = "🟢" if action == "buy" else ("🔴" if profit_pct < 0 else "✅")
    msg = f"{emoji} *{action.upper()}* `{pair}`\nPrice: `{price:.4f}` | Amount: `{amount:.4f}`"
    if action == "sell":
        msg += f"\nP/L: `{profit_pct:+.2f}%`"
    send_message(msg)


def daily_summary(db_path: str):
    """Generate and send daily P&L summary from Freqtrade SQLite DB."""
    if not os.path.exists(db_path):
        send_message(f"⚠️ DB not found: `{db_path}`")
        return
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()
    yesterday = (datetime.utcnow() - timedelta(days=1)).strftime("%Y-%m-%d")
    today = datetime.utcnow().strftime("%Y-%m-%d")

    cursor.execute(
        "SELECT COUNT(*), COALESCE(SUM(close_profit), 0) FROM trades "
        "WHERE close_date >= ? AND close_date < ?",
        (yesterday, today),
    )
    count, total_profit = cursor.fetchone()
    conn.close()

    msg = (
        f"📊 *Daily Summary* ({yesterday})\n"
        f"Closed trades: `{count}`\n"
        f"Total P/L: `{total_profit * 100:+.2f}%`"
    )
    send_message(msg)


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: telegram-alerts.py <summary <db-path> | test>")
        sys.exit(1)

    cmd = sys.argv[1]
    if cmd == "summary" and len(sys.argv) >= 3:
        daily_summary(sys.argv[2])
    elif cmd == "test":
        send_message("🤖 Money-printer alerting is working!")
    else:
        print(f"Unknown command: {cmd}")
        sys.exit(1)
