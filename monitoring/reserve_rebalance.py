from __future__ import annotations

import argparse
import json
import logging
import os
import sqlite3
import sys
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from glob import glob
from pathlib import Path
from typing import Optional

import ccxt

RESERVE_PCT: float = 20.0
XMR_PAIR: str = "XMR/USDT"
MIN_WEEKLY_PROFIT: float = 10.0
MIN_BALANCE_USDT: float = 50.0
WEEK_DAYS: int = 7


@dataclass
class WeeklyProfit:
    total_profit_usd: float  # percentage sum
    total_profit_abs: float  # USD value
    closed_trades: int
    from_date: str
    to_date: str
    db_files: list[str]


@dataclass
class ReserveResult:
    action: str  # "placed" | "dry_run" | "skipped" | "error"
    xmr_amount: Optional[float]
    xmr_price: Optional[float]
    reserve_usd: Optional[float]
    weekly_profit: float
    message: str


def _configure_logging(verbose: bool = False) -> logging.Logger:
    log = logging.getLogger("reserve_rebalance")
    log.setLevel(logging.DEBUG if verbose else logging.INFO)
    handler = logging.StreamHandler(sys.stdout)
    fmt = "%(asctime)s [%(levelname)s] %(message)s"
    handler.setFormatter(logging.Formatter(fmt, datefmt="%Y-%m-%dT%H:%M:%S"))
    log.addHandler(handler)
    return log


def _env(key: str, default: str = "") -> str:
    return os.environ.get(key, default)


def _load_env(basedir: Path) -> None:
    env_path = basedir / ".env"
    if env_path.exists():
        with open(env_path) as fh:
            for line in fh:
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                if "=" in line:
                    k, _, v = line.partition("=")
                    os.environ.setdefault(k.strip(), v.strip())


def find_trade_dbs(basedir: Path) -> list[Path]:
    """Return all freqtrade SQLite DBs under user_data/."""
    pattern = str(basedir / "user_data" / "*.sqlite")
    return sorted(Path(p) for p in glob(pattern))


def query_weekly_profit(
    dbs: list[Path],
    log: logging.Logger,
    from_str: Optional[str] = None,
    to_str: Optional[str] = None,
) -> WeeklyProfit:
    """
    Aggregate closed-trade P&L from all Freqtrade SQLite databases.
    If dates are not provided, defaults to the current calendar week (Mon-Sun).

    Returns:
        WeeklyProfit with totals and metadata.
    """
    if not from_str or not to_str:
        now = datetime.now(timezone.utc)
        # Get Monday 00:00:00 UTC of the current week
        from_date = (now - timedelta(days=now.weekday())).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        # Get Monday 00:00:00 UTC of the NEXT week
        to_date = (from_date + timedelta(days=7)).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        from_str = from_date.strftime("%Y-%m-%dT%H:%M:%SZ")
        to_str = to_date.strftime("%Y-%m-%dT%H:%M:%SZ")

    total_profit_pct = 0.0
    total_profit_abs = 0.0
    closed = 0
    touched = []

    for db_path in dbs:
        try:
            conn = sqlite3.connect(db_path)
            cur = conn.cursor()

            # Detect table name (Freqtrade schema varies by version)
            for table in ("trades", " Trades "):
                try:
                    cur.execute(f"SELECT COUNT(*) FROM {table} LIMIT 1")
                    break
                except sqlite3.OperationalError:
                    continue
            else:
                conn.close()
                continue

            cur.execute(
                f"""
                SELECT COALESCE(SUM(close_profit), 0.0),
                       COALESCE(SUM(close_profit_abs), 0.0),
                       COUNT(*)
                FROM {table}
                WHERE close_date IS NOT NULL
                  AND close_date >= ?
                  AND close_date < ?
                  AND is_open = 0
                """,
                (from_str, to_str),
            )
            pct, abs_sum, cnt = cur.fetchone()
            conn.close()

            if cnt and int(cnt) > 0:
                total_profit_pct += float(pct)
                total_profit_abs += float(abs_sum)
                closed += int(cnt)
                touched.append(str(db_path))
                log.debug(
                    "%s: %d trades, abs=%.4f USD",
                    db_path.name,
                    int(cnt),
                    float(abs_sum),
                )
        except sqlite3.Error as e:
            log.debug("Skipping %s: %s", db_path.name, e)
            continue

    return WeeklyProfit(
        total_profit_usd=total_profit_pct,
        total_profit_abs=total_profit_abs,
        closed_trades=closed,
        from_date=from_str,
        to_date=to_str,
        db_files=touched,
    )


def kraken_spot_market_buy(
    api_key: str,
    api_secret: str,
    pair: str,
    quote_amount: float,
    log: logging.Logger,
) -> ReserveResult:
    """
    Execute a Kraken spot market buy for `pair` spending ~`quote_amount` USDT.
    """
    exchange = ccxt.kraken(
        {
            "apiKey": api_key,
            "secret": api_secret,
            "enableRateLimit": True,
            "options": {"defaultMarketType": "spot"},
        }
    )

    log.info("Fetching Kraken USDT balance...")
    try:
        balance = exchange.fetch_balance({"type": "spot"})
        usdt_free = float(balance["USDT"]["free"])
        log.info("KRK balance: USDT free=%.2f", usdt_free)
    except Exception as e:
        return ReserveResult(
            action="error",
            xmr_amount=None,
            xmr_price=None,
            reserve_usd=None,
            weekly_profit=0.0,
            message=f"Failed to fetch Kraken balance: {e}",
        )

    if usdt_free < MIN_BALANCE_USDT:
        return ReserveResult(
            action="skipped",
            xmr_amount=0.0,
            xmr_price=0.0,
            reserve_usd=0.0,
            weekly_profit=0.0,
            message=(
                f"KRK USDT balance ({usdt_free:.2f}) below minimum "
                f"({MIN_BALANCE_USDT}). Skipping."
            ),
        )

    spend = min(quote_amount, usdt_free)
    log.info("Fetching XMR/USDT price...")
    try:
        ticker = exchange.fetch_ticker(pair)
        price = float(ticker["last"])
        log.info("XMR/USDT last price: %.4f", price)
        amount = spend / price
        log.info("XMR amount: %.6f", amount)
    except Exception as e:
        return ReserveResult(
            action="error",
            xmr_amount=None,
            xmr_price=None,
            reserve_usd=None,
            weekly_profit=0.0,
            message=f"Failed to fetch XMR price: {e}",
        )

    log.info("Placing market buy: pair=%s, spend=%.2f USDT", pair, spend)
    try:
        order = exchange.create_market_buy_order(pair, amount)
        oid = order.get("id", "unknown")
        filled = order.get("filled", amount)
        avg_price = order.get("average", price)
        log.info(
            "Order placed: id=%s, filled=%.6f @ avg=%.4f",
            oid,
            float(filled),
            float(avg_price),
        )
        return ReserveResult(
            action="placed",
            xmr_amount=float(filled),
            xmr_price=float(avg_price),
            reserve_usd=spend,
            weekly_profit=0.0,
            message=f"XMR market buy placed — {float(filled):.6f} XMR @ {float(avg_price):.4f} USDT",
        )
    except Exception as e:
        return ReserveResult(
            action="error",
            xmr_amount=None,
            xmr_price=None,
            reserve_usd=None,
            weekly_profit=0.0,
            message=f"Order placement failed: {e}",
        )


def log_to_file(log_path: Path, entry: dict) -> None:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with open(log_path, "a") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")


def build_log_entry(
    action: str,
    weekly: WeeklyProfit,
    result: ReserveResult,
    reserve_pct: float,
) -> dict:
    return {
        "ts": datetime.now(timezone.utc).isoformat(),
        "action": action,
        "weekly_profit_abs": round(weekly.total_profit_abs, 4),
        "weekly_profit_pct": round(weekly.total_profit_usd, 4),
        "closed_trades": weekly.closed_trades,
        "from": weekly.from_date,
        "to": weekly.to_date,
        "reserve_pct": reserve_pct,
        "reserve_usd": round(result.reserve_usd, 2) if result.reserve_usd else 0.0,
        "xmr_amount": round(result.xmr_amount, 6) if result.xmr_amount else None,
        "xmr_price": round(result.xmr_price, 4) if result.xmr_price else None,
        "message": result.message,
        "db_files": weekly.db_files,
    }


def run(
    dry_run: bool,
    verbose: bool = False,
    from_date: Optional[str] = None,
    to_date: Optional[str] = None,
) -> ReserveResult:
    log = _configure_logging(verbose)

    base_dir = Path(__file__).parent.parent.resolve()
    _load_env(base_dir)

    log.info("XMR Reserve Rebalancer — dry_run=%s", dry_run)
    log.info("Reserve allocation: %.1f%% of weekly profits → XMR", RESERVE_PCT)

    dbs = find_trade_dbs(base_dir)
    if not dbs:
        log.warning("No Freqtrade SQLite databases found under %s/user_data/", base_dir)
        return ReserveResult(
            action="skipped",
            xmr_amount=None,
            xmr_price=None,
            reserve_usd=None,
            weekly_profit=0.0,
            message="No trade databases found. Run paper/live trading first.",
        )

    log.info("Found %d trade DB(s): %s", len(dbs), [d.name for d in dbs])
    weekly = query_weekly_profit(dbs, log, from_date, to_date)

    log.info(
        "Weekly P&L (%s → %s): %.4f USD absolute | %d closed trades",
        weekly.from_date[:10],
        weekly.to_date[:10],
        weekly.total_profit_abs,
        weekly.closed_trades,
    )

    if weekly.total_profit_abs < MIN_WEEKLY_PROFIT:
        msg = (
            f"Weekly profit ({weekly.total_profit_abs:.2f} USD) below minimum "
            f"({MIN_WEEKLY_PROFIT} USD). Skipping XMR purchase."
        )
        log.warning(msg)
        result = ReserveResult(
            action="skipped",
            xmr_amount=0.0,
            xmr_price=None,
            reserve_usd=0.0,
            weekly_profit=weekly.total_profit_abs,
            message=msg,
        )
        log_entry = build_log_entry(result.action, weekly, result, RESERVE_PCT)
        log_to_file(base_dir / "user_data/logs/reserve-rebalance.log", log_entry)
        return result

    reserve_usd = weekly.total_profit_abs * (RESERVE_PCT / 100.0)
    log.info(
        "Reserve amount: %.2f USDT (%.1f%% of %.4f USD)",
        reserve_usd,
        RESERVE_PCT,
        weekly.total_profit_abs,
    )

    api_key = _env("KRAKEN_API_KEY")
    api_secret = _env("KRAKEN_API_SECRET")

    if not api_key or not api_secret:
        msg = (
            "KRAKEN_API_KEY / KRAKEN_API_SECRET not set. "
            "Run: secrets inject money-printer"
        )
        log.warning(msg)
        result = ReserveResult(
            action="skipped",
            xmr_amount=None,
            xmr_price=None,
            reserve_usd=reserve_usd,
            weekly_profit=weekly.total_profit_abs,
            message=msg,
        )
        log_entry = build_log_entry(result.action, weekly, result, RESERVE_PCT)
        log_to_file(base_dir / "user_data/logs/reserve-rebalance.log", log_entry)
        return result

    if dry_run:
        msg = (
            f"[DRY RUN] Would buy XMR/USDT worth ~{reserve_usd:.2f} USDT "
            f"({weekly.total_profit_abs:.4f} × {RESERVE_PCT}%)"
        )
        log.warning(msg)
        result = ReserveResult(
            action="dry_run",
            xmr_amount=None,
            xmr_price=None,
            reserve_usd=reserve_usd,
            weekly_profit=weekly.total_profit_abs,
            message=msg,
        )
        log_entry = build_log_entry(result.action, weekly, result, RESERVE_PCT)
        log_to_file(base_dir / "user_data/logs/reserve-rebalance.log", log_entry)
        return result

    # Live execution
    kraken_result = kraken_spot_market_buy(
        api_key, api_secret, XMR_PAIR, reserve_usd, log
    )
    kraken_result.weekly_profit = weekly.total_profit_abs

    log_entry = build_log_entry(
        kraken_result.action, weekly, kraken_result, RESERVE_PCT
    )
    log_to_file(base_dir / "user_data/logs/reserve-rebalance.log", log_entry)

    return kraken_result


def main() -> int:
    parser = argparse.ArgumentParser(
        description="XMR Reserve Rebalancing — convert weekly trading profits to XMR",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Environment variables:\n"
            "  KRAKEN_API_KEY    Kraken API key\n"
            "  KRAKEN_API_SECRET Kraken API secret\n\n"
            "Guardrails:\n"
            f"  MIN_WEEKLY_PROFIT = {MIN_WEEKLY_PROFIT} USD\n"
            f"  MIN_BALANCE_USDT  = {MIN_BALANCE_USDT} USD\n"
            f"  RESERVE_PCT       = {RESERVE_PCT}%%\n"
            f"  WEEK_DAYS         = {WEEK_DAYS} days\n"
        ),
    )
    parser.add_argument(
        "--dry-run", action="store_true", help="Simulate without placing an order"
    )
    parser.add_argument(
        "--from",
        dest="from_date",
        help="Start date (ISO 8601, e.g. 2026-03-23T00:00:00Z)",
    )
    parser.add_argument(
        "--to", dest="to_date", help="End date (ISO 8601, e.g. 2026-03-29T23:59:59Z)"
    )
    parser.add_argument(
        "-v", "--verbose", action="store_true", help="Enable debug logging"
    )
    args = parser.parse_args()

    result = run(
        dry_run=args.dry_run,
        verbose=args.verbose,
        from_date=args.from_date,
        to_date=args.to_date,
    )

    print()
    print("=" * 52)
    print(f"  Action:   {result.action.upper()}")
    print(f"  Profit:  {result.weekly_profit:+.4f} USD")
    print(
        f"  Reserve:  {result.reserve_usd:+.2f} USDT"
        if result.reserve_usd is not None
        else "  Reserve:  —"
    )
    print(
        f"  XMR:      {result.xmr_amount:.6f} @ {result.xmr_price:.4f}"
        if result.xmr_amount
        else "  XMR:      —"
    )
    print(f"  Message: {result.message}")
    print("=" * 52)

    return 0 if result.action in ("placed", "dry_run", "skipped") else 1


if __name__ == "__main__":
    sys.exit(main())
