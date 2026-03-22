from __future__ import annotations

import argparse
import hmac
import hashlib
import json
import logging
import os
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import ccxt
import requests

STAKING_LOG = "user_data/logs/staking.log"
MIN_STAKE_AMOUNT = 10.0

STAKE_AMOUNTS = {
    "starter": 50.0,
    "growth": 200.0,
    "scale": 500.0,
    "full": 1000.0,
}

STAKABLE_ASSETS = ["ETH", "SOL"]

# Live price cache — keyed by asset symbol, value is (price, timestamp)
# Refreshes every 60 seconds per asset per run
_PRICE_CACHE: dict[str, tuple[float, float]] = {}
_PRICE_CACHE_TTL_SECS = 60.0


def _configure_logging(verbose: bool = False) -> None:
    level = logging.DEBUG if verbose else logging.INFO
    fmt = "%(asctime)s [%(levelname)s] %(message)s"
    logging.basicConfig(level=level, format=fmt, datefmt="%Y-%m-%dT%H:%M:%S")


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


def _kraken_sign(path: str, post_data: str, secret: str) -> str:
    msg = hashlib.sha256(post_data.encode()).digest()
    return hmac.new(secret.encode(), path.encode() + msg, hashlib.sha512).hexdigest()


def _kraken_request(
    api_key: str,
    api_secret: str,
    method: str,
    url_path: str,
    data: dict[str, Any] | None = None,
) -> dict[str, Any]:
    nonce = str(int(time.time() * 1000))
    body = f"nonce={nonce}"
    if data:
        for k, v in data.items():
            body += f"&{k}={v}"
    signature = _kraken_sign(url_path, body, api_secret)
    headers = {
        "API-Key": api_key,
        "API-Sign": signature,
        "Content-Type": "application/x-www-form-urlencoded",
    }
    resp = requests.post(
        f"https://api.kraken.com{url_path}",
        data=body,
        headers=headers,
        timeout=30,
    )
    resp.raise_for_status()
    result = resp.json()
    if result.get("error"):
        raise Exception(f"Kraken API error: {result['error']}")
    return result.get("result", {})


def get_staking_strategies(api_key: str, api_secret: str) -> dict[str, Any]:
    return _kraken_request(
        api_key,
        api_secret,
        "POST",
        "/0/private/Earn/Strategies",
    )


def get_staking_allocations(api_key: str, api_secret: str) -> dict[str, Any]:
    return _kraken_request(
        api_key,
        api_secret,
        "POST",
        "/0/private/Earn/Allocations",
    )


def stake_asset(
    api_key: str,
    api_secret: str,
    strategy_id: str,
    amount: float,
) -> dict[str, Any]:
    return _kraken_request(
        api_key,
        api_secret,
        "POST",
        "/0/private/Earn/Allocate",
        {"strategy_id": strategy_id, "amount": str(amount)},
    )


def get_ccxt_balance(api_key: str, api_secret: str) -> dict[str, Any]:
    exchange = ccxt.kraken(
        {
            "apiKey": api_key,
            "secret": api_secret,
            "enableRateLimit": True,
            "options": {"defaultMarketType": "spot"},
        }
    )
    return exchange.fetch_balance({"type": "spot"})


@dataclass
class StakingResult:
    action: str
    allocations: list[dict[str, Any]]
    message: str


def find_strategy_for_asset(strategies: dict, asset: str) -> str | None:
    for strat in strategies.get("strategies", []):
        if strat.get("asset", "").upper() == asset.upper():
            if strat.get("type", "").lower() == "flexible":
                return strat.get("strategy_id")
    return None


def get_currently_staked(allocations: dict, asset: str) -> float:
    total = 0.0
    for alloc in allocations.get("allocations", []):
        if alloc.get("asset", "").upper() == asset.upper():
            total += float(alloc.get("amount", 0))
    return total


def run(tier: str, dry_run: bool, verbose: bool = False) -> StakingResult:
    _configure_logging(verbose)
    log = logging.getLogger(__name__)

    base_dir = Path(__file__).parent.parent.resolve()
    _load_env(base_dir)

    stake_usd = STAKE_AMOUNTS.get(tier, STAKE_AMOUNTS["starter"])
    log.info("Kraken Earn Staking Manager — tier=%s, dry_run=%s", tier, dry_run)
    log.info("Stake amount: %.2f USD equivalent per cycle", stake_usd)

    api_key = _env("KRAKEN_API_KEY")
    api_secret = _env("KRAKEN_API_SECRET")

    if not api_key or not api_secret:
        msg = (
            "KRAKEN_API_KEY / KRAKEN_API_SECRET not set. "
            "Run: secrets inject money-printer"
        )
        log.warning(msg)
        result = StakingResult(action="skipped", allocations=[], message=msg)
        _log_to_file(base_dir, result)
        return result

    log.info("Fetching Kraken spot balance via CCXT …")
    try:
        balance = get_ccxt_balance(api_key, api_secret)
    except Exception as e:
        msg = f"Failed to fetch Kraken balance: {e}"
        log.error(msg)
        result = StakingResult(action="error", allocations=[], message=msg)
        _log_to_file(base_dir, result)
        return result

    log.info("Fetching Kraken Earn strategies …")
    try:
        strategies = get_staking_strategies(api_key, api_secret)
    except Exception as e:
        msg = f"Failed to fetch Earn strategies: {e}"
        log.error(msg)
        result = StakingResult(action="error", allocations=[], message=msg)
        _log_to_file(base_dir, result)
        return result

    log.info("Fetching current staking allocations …")
    try:
        allocations = get_staking_allocations(api_key, api_secret)
    except Exception as e:
        msg = f"Failed to fetch current allocations: {e}"
        log.error(msg)
        result = StakingResult(action="error", allocations=[], message=msg)
        _log_to_file(base_dir, result)
        return result

    placed: list[dict[str, Any]] = []
    messages: list[str] = []

    for asset in STAKABLE_ASSETS:
        strategy_id = find_strategy_for_asset(strategies, asset)
        if not strategy_id:
            log.info("No flexible Earn strategy found for %s — skipping", asset)
            messages.append(f"{asset}: no flexible strategy available")
            continue

        currently_staked = get_currently_staked(allocations, asset)
        free = float(balance.get(asset, {}).get("free", 0))
        if free < MIN_STAKE_AMOUNT:
            log.info(
                "%s: free balance %.4f < minimum %.1f — skipping",
                asset,
                free,
                MIN_STAKE_AMOUNT,
            )
            messages.append(
                f"{asset}: insufficient balance ({free:.4f} < {MIN_STAKE_AMOUNT})"
            )
            continue

        # Calculate stake amount: use free balance or configured amount, whichever is smaller
        asset_price = _get_live_price(asset, log)
        amount = min(free, stake_usd / asset_price)
        if amount < MIN_STAKE_AMOUNT:
            log.info(
                "%s: calculated stake amount %.4f < minimum — skipping",
                asset,
                amount,
            )
            messages.append(f"{asset}: calculated amount {amount:.4f} below minimum")
            continue

        log.info(
            "%s: strategy=%s, currently_staked=%.4f, free=%.4f, stake=%.4f",
            asset,
            strategy_id,
            currently_staked,
            free,
            amount,
        )

        if dry_run:
            msg = f"[DRY RUN] Would stake {amount:.4f} {asset} via {strategy_id}"
            log.warning(msg)
            messages.append(msg)
            placed.append(
                {
                    "asset": asset,
                    "strategy_id": strategy_id,
                    "amount": round(amount, 8),
                    "action": "dry_run",
                }
            )
            continue

        try:
            result = stake_asset(api_key, api_secret, strategy_id, amount)
            alloc_result = result.get("allocate", {})
            log.info(
                "Staked %s: %s",
                asset,
                alloc_result.get("transaction_id", "unknown tx"),
            )
            messages.append(
                f"{asset}: staked {amount:.4f} "
                f"(tx: {alloc_result.get('transaction_id', 'n/a')})"
            )
            placed.append(
                {
                    "asset": asset,
                    "strategy_id": strategy_id,
                    "amount": round(amount, 8),
                    "action": "placed",
                    "transaction_id": alloc_result.get("transaction_id"),
                }
            )
        except Exception as e:
            msg = f"{asset}: staking failed: {e}"
            log.error(msg)
            messages.append(msg)

    if not placed:
        summary = "No assets staked. " + " ".join(messages)
        action = "skipped"
    else:
        summary = " | ".join(messages)
        action = "placed"

    log.info("Staking complete: %s", summary)
    result = StakingResult(action=action, allocations=placed, message=summary)
    _log_to_file(base_dir, result)
    return result


def _approx_price(asset: str, balance: dict[str, Any]) -> float:
    prices = {
        "ETH": 3500.0,
        "SOL": 150.0,
    }
    if asset in prices:
        return prices[asset]
    return 1.0


def _get_live_price(asset: str, log: logging.Logger) -> float:
    """
    Fetch live price for an asset from Kraken public ticker API.

    Uses an in-run cache with TTL to avoid redundant API calls.
    Falls back to hardcoded estimate on failure, with a logged warning.
    """
    global _PRICE_CACHE

    now = time.time()
    cached_price, cached_ts = _PRICE_CACHE.get(asset, (0.0, 0.0))
    if now - cached_ts < _PRICE_CACHE_TTL_SECS:
        log.debug(
            "%s: using cached price %.4f (age=%.0fs)",
            asset,
            cached_price,
            now - cached_ts,
        )
        return cached_price

    # Kraken uses XBT for BTC, and various quote currencies
    # Map asset → Kraken pair
    KRAKEN_PAIRS = {
        "BTC": "XXBTZUSD",
        "ETH": "XETHZUSD",
        "SOL": "SOLUSD",
        "USDT": "USDTUSD",
    }
    pair = KRAKEN_PAIRS.get(asset)
    if not pair:
        log.warning("%s: no Kraken pair mapping — using 1.0", asset)
        return 1.0

    try:
        url = f"https://api.kraken.com/0/public/Ticker?pair={pair}"
        resp = requests.get(url, timeout=10)
        resp.raise_for_status()
        data = resp.json()
        if data.get("error"):
            raise Exception(f"Kraken API error: {data['error']}")
        result = data.get("result", {})
        if not result:
            raise Exception("empty result")
        # First result value has ['c'] = [close price, volume]
        ticker_data = list(result.values())[0]
        price = float(ticker_data["c"][0])
        _PRICE_CACHE[asset] = (price, now)
        log.info("%s: live price %.4f (from Kraken)", asset, price)
        return price
    except Exception as e:
        # Fallback to hardcoded estimate
        fallback = {"ETH": 3500.0, "SOL": 150.0}.get(asset, 1.0)
        log.warning(
            "%s: live price fetch failed (%s) — using fallback %.4f",
            asset,
            e,
            fallback,
        )
        return fallback


def _log_to_file(base_dir: Path, result: StakingResult) -> None:
    log_path = base_dir / STAKING_LOG
    log_path.parent.mkdir(parents=True, exist_ok=True)
    entry = {
        "ts": datetime.now(timezone.utc).isoformat(),
        "action": result.action,
        "allocations": result.allocations,
        "message": result.message,
    }
    with open(log_path, "a") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Kraken Earn Staking — deploy idle capital to flexible staking"
    )
    parser.add_argument(
        "--tier",
        default="starter",
        choices=["starter", "growth", "scale", "full"],
        help="Capital tier (determines monthly stake amount)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Simulate staking without placing orders",
    )
    parser.add_argument(
        "-v", "--verbose", action="store_true", help="Enable debug logging"
    )
    args = parser.parse_args()

    result = run(tier=args.tier, dry_run=args.dry_run, verbose=args.verbose)

    print()
    print("=" * 52)
    print(f"  Action:   {result.action.upper()}")
    for alloc in result.allocations:
        print(f"  {alloc['asset']:5s}:  {alloc['action']:8s}  {alloc['amount']:.4f}")
    print(f"  Message:  {result.message}")
    print("=" * 52)

    return 0 if result.action in ("placed", "dry_run", "skipped") else 1


if __name__ == "__main__":
    sys.exit(main())
