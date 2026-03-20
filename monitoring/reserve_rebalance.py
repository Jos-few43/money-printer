from __future__ import annotations

import argparse
import json
import logging
import os
import sqlite3
import sys
from datetime import datetime, timedelta, UTC
from pathlib import Path
from typing import Optional

import ccxt


RESERVE_PCT: float = 20.0
RESERVE_PAIR: str = "XMR/USDT"
MIN_WEEKLY_PROFIT: float = 10.0
MIN_BALANCE_USDT: float = 50.0
WEEK_DAYS: int = 7


def _setup_logging(verbose: bool) -> logging.Logger:
    log = logging.getLogger("reserve_rebalance")
    log.setLevel(logging.DEBUG if verbose else logging.INFO)
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(logging.Formatter("[%(levelname)s] %(message)s"))
    log.addHandler(handler)
    return log


def _find_dbs(base_dir: Path) -> list[Path]:
    return sorted((base_dir / "user_data").glob("*.sqlite"))


def _weekly_profit(db_path: Path, log: logging.Logger) -> float:
    cutoff = (datetime.now(UTC) - timedelta(days=WEEK_DAYS)).isoformat()
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()
    try:
        cursor.execute(
            "SELECT COALESCE(SUM(close_profit_abs), 0.0) "
            "FROM trades WHERE close_date IS NOT NULL AND close_date >= ?",
            (cutoff,),
        )
    except sqlite3.OperationalError:
        cursor.execute(
            "SELECT COALESCE(SUM(close_profit * stake_amount), 0.0) "
            "FROM trades WHERE close_date IS NOT NULL AND close_date >= ?",
            (cutoff,),
        )
    row = cursor.fetchone()
    conn.close()
    return float(row[0]) if row else 0.0


def total_weekly_profit(base_dir: Path, log: logging.Logger) -> float:
    total = 0.0
    for db in _find_dbs(base_dir):
        total += _weekly_profit(db, log)
    log.info(
        "Total weekly profit across %d DB(s): %.4f USD", len(_find_dbs(base_dir)), total
    )
    return total


def _kraken_client(api_key: str, secret: str) -> ccxt.kraken:
    return ccxt.kraken(
        {
            "apiKey": api_key,
            "secret": secret,
            "enableRateLimit": True,
            "options": {"defaultType": "spot"},
        }
    )


def _check_balance(client: ccxt.kraken, log: logging.Logger) -> float:
    balance = client.fetch_balance()
    usdt = balance.get("free", {}).get("USDT", 0.0)
    log.debug("Kraken USDT free balance: %.4f", usdt)
    return float(usdt)


def _place_buy(client: ccxt.kraken, amount: float, log: logging.Logger) -> dict:
    order = client.create_market_buy_order(RESERVE_PAIR, amount)
    log.info("Order placed: %s %.6f @ market", RESERVE_PAIR, amount)
    return order


def _audit_log(log_path: Path, entry: dict) -> None:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with open(log_path, "a") as fh:
        fh.write(json.dumps(entry, default=str) + "\n")


def _build_audit_entry(
    dry_run: bool,
    weekly_profit: float,
    reserve_usd: float,
    xmr_amount: float,
    xmr_price: float,
    kraken_balance: Optional[float],
    order_id: Optional[str],
    reason: Optional[str],
) -> dict:
    return {
        "timestamp": datetime.now(UTC).isoformat(),
        "dry_run": dry_run,
        "weekly_profit_usd": round(weekly_profit, 4),
        "reserve_pct": RESERVE_PCT,
        "reserve_usd": round(reserve_usd, 4),
        "xmr_amount": round(xmr_amount, 8),
        "xmr_price": round(xmr_price, 8) if xmr_price else None,
        "kraken_usdt_balance": round(kraken_balance, 4) if kraken_balance else None,
        "order_id": order_id,
        "reason": reason,
    }


def run(dry_run: bool, base_dir: Path, log: logging.Logger) -> int:
    log_file = base_dir / "user_data" / "logs" / "reserve-rebalance.log"
    api_key = os.environ.get("KRAKEN_API_KEY", "")
    secret = os.environ.get("KRAKEN_API_SECRET", "")

    weekly_profit = total_weekly_profit(base_dir, log)

    if weekly_profit < MIN_WEEKLY_PROFIT:
        reason = f"weekly_profit ({weekly_profit:.2f}) < MIN_WEEKLY_PROFIT ({MIN_WEEKLY_PROFIT})"
        log.info("SKIP: %s", reason)
        _audit_log(
            log_file,
            _build_audit_entry(
                dry_run, weekly_profit, 0.0, 0.0, 0.0, None, None, reason
            ),
        )
        return 0

    reserve_usd = weekly_profit * (RESERVE_PCT / 100.0)
    log.info(
        "Weekly profit: %.4f USD -> %.1f%% reserve = %.4f USD",
        weekly_profit,
        RESERVE_PCT,
        reserve_usd,
    )

    if not api_key or not secret:
        reason = "KRAKEN_API_KEY / KRAKEN_SECRET not set"
        log.warning(reason)
        _audit_log(
            log_file,
            _build_audit_entry(
                dry_run, weekly_profit, reserve_usd, 0.0, 0.0, None, None, reason
            ),
        )
        return 1

    client = _kraken_client(api_key, secret)
    ticker = client.fetch_ticker(RESERVE_PAIR)
    xmr_price = float(ticker["last"])
    log.info("XMR/USDT market price: %.6f", xmr_price)
    xmr_amount = reserve_usd / xmr_price
    log.info("XMR amount to buy: %.6f", xmr_amount)

    kraken_balance = _check_balance(client, log)
    if kraken_balance < MIN_BALANCE_USDT:
        reason = f"kraken_usdt_balance ({kraken_balance:.2f}) < MIN_BALANCE_USDT ({MIN_BALANCE_USDT})"
        log.info("SKIP: %s", reason)
        _audit_log(
            log_file,
            _build_audit_entry(
                dry_run,
                weekly_profit,
                reserve_usd,
                xmr_amount,
                xmr_price,
                kraken_balance,
                None,
                reason,
            ),
        )
        return 0

    if dry_run:
        log.info(
            "[DRY RUN] Would buy %.6f XMR (%.4f USD) at ~%.6f",
            xmr_amount,
            reserve_usd,
            xmr_price,
        )
        _audit_log(
            log_file,
            _build_audit_entry(
                dry_run,
                weekly_profit,
                reserve_usd,
                xmr_amount,
                xmr_price,
                kraken_balance,
                None,
                None,
            ),
        )
    else:
        order = _place_buy(client, xmr_amount, log)
        order_id = order.get("id")
        log.info("Order confirmed. ID: %s", order_id)
        _audit_log(
            log_file,
            _build_audit_entry(
                dry_run,
                weekly_profit,
                reserve_usd,
                xmr_amount,
                xmr_price,
                kraken_balance,
                order_id,
                None,
            ),
        )

    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Convert a percentage of weekly trading profits to XMR on Kraken.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Environment variables:\n"
            "  KRAKEN_API_KEY    Kraken API key\n"
            "  KRAKEN_API_SECRET Kraken API secret\n\n"
            "Guardrails:\n"
            f"  MIN_WEEKLY_PROFIT = {MIN_WEEKLY_PROFIT} USD\n"
            f"  MIN_BALANCE_USDT  = {MIN_BALANCE_USDT} USD\n"
            f"  RESERVE_PCT       = {RESERVE_PCT}%%\n"
        ),
    )
    parser.add_argument(
        "--dry-run", action="store_true", help="Simulate without placing an order"
    )
    parser.add_argument(
        "-v", "--verbose", action="store_true", help="Enable debug logging"
    )
    args = parser.parse_args()

    log = _setup_logging(args.verbose)
    base_dir = Path(__file__).parent.resolve().parent

    try:
        return run(args.dry_run, base_dir, log)
    except Exception as e:
        log.error("Unexpected error: %s", e)
        log_file = base_dir / "user_data" / "logs" / "reserve-rebalance.log"
        _audit_log(
            log_file,
            {
                "timestamp": datetime.now(UTC).isoformat(),
                "error": str(e),
                "dry_run": args.dry_run,
            },
        )
        return 1


if __name__ == "__main__":
    sys.exit(main())
