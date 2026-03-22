#!/usr/bin/env python3

from __future__ import annotations

import json


REFERENCE_TEXT = """
Money-Printer Telegram Alerts Reference
=======================================

1) Get a Telegram bot token
---------------------------
- Open Telegram and message @BotFather
- Run: /newbot
- Follow the bot name and username prompts
- Copy the token value and place it in exchange config telegram.token

2) Get your chat ID
-------------------
- Open Telegram and message @userinfobot
- Read your numeric chat ID
- Place it in exchange config telegram.chat_id

3) Configure per-exchange notification_settings
-----------------------------------------------
- Set notification_settings.notification_status to true
- Toggle notification types under notification_settings.notification_config
- Keep telegram.enabled true and allow_custom_messages true for strategy mixin messages

4) Notification type behavior
-----------------------------
- status.alert:status: Bot status / heartbeat alerts
- strategy_msg.alert:strategy_msg: Custom strategy messages from self.dp.send_msg
- buy.alert:buy: Entry order alerts (disabled in current config)
- sell.alert:sell: Exit order alerts
- sell.alert_sell_reason: Include reason for exit
- sell.alert_sell_signal: Include sell signal details
- protection.alert:protection_triggered: Protection-trigger alerts
- profit.alert:profit: Profit updates
- profit.alert_recurring_allow: Recurring profit reports

5) Strategy callback hooks for custom messages
----------------------------------------------
- TelegramAlertsMixin.get_telegram_emoji(direction, profit_pct)
- TelegramAlertsMixin.build_trade_message(pair, profit_pct, entry_price, exit_price, duration, exit_reason, direction)
- TelegramAlertsMixin.on_telegram_alert(message, context)

Current exchange settings
-------------------------
""".strip()


CURRENT_SETTINGS = {
    "config/exchange/binance-us-paper.json": {
        "notification_status": True,
        "notification_config": {
            "status": {"alert:status": True},
            "strategy_msg": {"alert:strategy_msg": True},
            "buy": {"alert:buy": False},
            "sell": {
                "alert:sell": True,
                "alert_sell_reason": True,
                "alert_sell_signal": True,
            },
            "protection": {"alert:protection_triggered": True},
            "profit": {"alert:profit": True, "alert_recurring_allow": True},
        },
        "telegram": {
            "enabled": True,
            "token": "YOUR_TELEGRAM_BOT_TOKEN",
            "chat_id": "YOUR_TELEGRAM_CHAT_ID",
            "allow_custom_messages": True,
        },
    },
    "config/exchange/binance-us-live.json": {
        "notification_status": True,
        "notification_config": {
            "status": {"alert:status": True},
            "strategy_msg": {"alert:strategy_msg": True},
            "buy": {"alert:buy": False},
            "sell": {
                "alert:sell": True,
                "alert_sell_reason": True,
                "alert_sell_signal": True,
            },
            "protection": {"alert:protection_triggered": True},
            "profit": {"alert:profit": True, "alert_recurring_allow": True},
        },
        "telegram": {
            "enabled": True,
            "token": "YOUR_TELEGRAM_BOT_TOKEN",
            "chat_id": "YOUR_TELEGRAM_CHAT_ID",
            "allow_custom_messages": True,
        },
    },
    "config/exchange/kraken-paper.json": {
        "notification_status": True,
        "notification_config": {
            "status": {"alert:status": True},
            "strategy_msg": {"alert:strategy_msg": True},
            "buy": {"alert:buy": False},
            "sell": {
                "alert:sell": True,
                "alert_sell_reason": True,
                "alert_sell_signal": True,
            },
            "protection": {"alert:protection_triggered": True},
            "profit": {"alert:profit": True, "alert_recurring_allow": True},
        },
        "telegram": {
            "enabled": True,
            "token": "YOUR_TELEGRAM_BOT_TOKEN",
            "chat_id": "YOUR_TELEGRAM_CHAT_ID",
            "allow_custom_messages": True,
        },
    },
    "config/exchange/kraken-live.json": {
        "notification_status": True,
        "notification_config": {
            "status": {"alert:status": True},
            "strategy_msg": {"alert:strategy_msg": True},
            "buy": {"alert:buy": False},
            "sell": {
                "alert:sell": True,
                "alert_sell_reason": True,
                "alert_sell_signal": True,
            },
            "protection": {"alert:protection_triggered": True},
            "profit": {"alert:profit": True, "alert_recurring_allow": True},
        },
        "telegram": {
            "enabled": True,
            "token": "YOUR_TELEGRAM_BOT_TOKEN",
            "chat_id": "YOUR_TELEGRAM_CHAT_ID",
            "allow_custom_messages": True,
        },
    },
}


def main() -> None:
    print(REFERENCE_TEXT)
    print(json.dumps(CURRENT_SETTINGS, indent=2))


if __name__ == "__main__":
    main()
