from __future__ import annotations

import argparse
import json
import logging
import os
import sqlite3
import sys
from datetime import datetime, UTC
from pathlib import Path
from typing import Optional

import ccxt


# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------

def _setup_logging(verbose: bool) -> logging.Logger:
    log = logging.getLogger("staking_manager")
    log.setLevel(logging.DEBUG if verbose else logging.INFO)
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(logging.Formatter("[%(levelname)s] %(message)s"))
    log.addHandler(handler)
    return log


# ---------------------------------------------------------------------------
# Kraken client
# ---------------------------------------------------------------------------

def _kraken_client() -> ccxt.kraken:
    api_key = os.environ.get("KRAKEN_API_KEY", "")
    secret = os.environ.get("KRAKEN_API_SECRET", "")
    return ccxt.kraken(
        {
            "apiKey": api_key,
            "secret": secret,
            "enableRateLimit": True,
            "options": {"defaultType": "spot"},
        }
    )


# ---------------------------------------------------------------------------
# Audit log
# ---------------------------------------------------------------------------

def _audit_log(log_path: Path, entry: dict) -> None:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with open(log_path, "a") as fh:
        fh.write(json.dumps(entry, default=str) + "\n")


# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

def _load_config(base_dir: Path) -> dict:
    config_path = base_dir / "config" / "staking" / "staking.json"
    with open(config_path) as fh:
        return json.load(fh)


# ---------------------------------------------------------------------------
# Data queries
# ---------------------------------------------------------------------------

def query_strategies(client: ccxt.kraken, log: logging.Logger) -> list[dict]:
    """Return list of Kraken Earn strategy dicts."""
    resp = client.privatePostEarnStrategies()
    items = resp.get("result", {}).get("items", [])
    log.debug("Fetched %d earn strategies", len(items))
    return items


def query_balances(client: ccxt.kraken, log: logging.Logger) -> dict[str, float]:
    """Return dict of asset -> free balance (only assets with balance > 0)."""
    balance = client.fetch_balance()
    free = balance.get("free", {})
    result = {asset: float(amt) for asset, amt in free.items() if float(amt or 0) > 0}
    log.debug("Non-zero free balances: %s", list(result.keys()))
    return result


def query_allocations(client: ccxt.kraken, log: logging.Logger) -> list[dict]:
    """Return list of Kraken Earn allocation dicts."""
    resp = client.privatePostEarnAllocations()
    items = resp.get("result", {}).get("items", [])
    log.debug("Fetched %d earn allocations", len(items))
    return items


# ---------------------------------------------------------------------------
# Status command helpers
# ---------------------------------------------------------------------------

def _best_strategy(
    strategies: list[dict],
    asset: str,
    lock_type: str,
) -> Optional[dict]:
    """Find the strategy with the highest APR for a given asset and lock_type."""
    candidates = [
        s for s in strategies
        if s.get("asset") == asset
        and s.get("lock_type", {}).get("type") == lock_type
    ]
    if not candidates:
        return None
    return max(
        candidates,
        key=lambda s: float(s.get("apr_estimate", {}).get("high", "0") or "0"),
    )


def cmd_status(client: ccxt.kraken, log: logging.Logger) -> int:
    """Show table of all assets with FREE, STAKED, FLEX APR, BONDED APR columns."""
    strategies = query_strategies(client, log)
    balances = query_balances(client, log)
    allocations = query_allocations(client, log)

    # Build staked amounts per asset (sum across all strategies of same asset)
    staked: dict[str, float] = {}
    for alloc in allocations:
        asset = alloc.get("native_asset", "")
        amt_obj = alloc.get("amount_allocated", {})
        total_obj = amt_obj.get("total", {})
        native = total_obj.get("native", "0") if isinstance(total_obj, dict) else "0"
        staked[asset] = staked.get(asset, 0.0) + float(native or "0")

    # Collect all relevant assets (union of free balances and staked assets)
    all_assets: set[str] = set(balances.keys()) | set(staked.keys())

    header = f"{'ASSET':<10} {'FREE':>14} {'STAKED':>14} {'FLEX APR':>10} {'BONDED APR':>12}  NOTE"
    print(header)
    print("-" * len(header))

    for asset in sorted(all_assets):
        free_bal = balances.get(asset, 0.0)
        staked_bal = staked.get(asset, 0.0)

        flex_strat = _best_strategy(strategies, asset, "flex")
        bonded_strat = _best_strategy(strategies, asset, "bonded")

        flex_apr = (
            float(flex_strat.get("apr_estimate", {}).get("high", "0") or "0")
            if flex_strat else 0.0
        )
        bonded_apr = (
            float(bonded_strat.get("apr_estimate", {}).get("high", "0") or "0")
            if bonded_strat else 0.0
        )

        # Mark stakeable idle assets with "*"
        note = ""
        if free_bal > 0 and flex_strat:
            note = "*"

        flex_str = f"{flex_apr:.2%}" if flex_apr else "—"
        bonded_str = f"{bonded_apr:.2%}" if bonded_apr else "—"

        print(
            f"{asset:<10} {free_bal:>14.6f} {staked_bal:>14.6f}"
            f" {flex_str:>10} {bonded_str:>12}  {note}"
        )

    print()
    print("* = stakeable idle balance (flex strategy available)")
    return 0


# ---------------------------------------------------------------------------
# Stake command (Layer 1)
# ---------------------------------------------------------------------------

def _get_usdt_prices(
    client: ccxt.kraken,
    assets: list[str],
    log: logging.Logger,
) -> dict[str, float]:
    """Get USDT price per asset for threshold filtering."""
    prices: dict[str, float] = {}
    for asset in assets:
        if asset == "USDT":
            prices[asset] = 1.0
            continue
        pair = f"{asset}/USDT"
        try:
            ticker = client.fetch_ticker(pair)
            prices[asset] = float(ticker.get("last") or 0)
            log.debug("%s price: %.6f USDT", asset, prices[asset])
        except Exception as exc:
            log.debug("Could not fetch price for %s: %s", pair, exc)
            prices[asset] = 0.0
    return prices


def cmd_stake(
    client: ccxt.kraken,
    config: dict,
    base_dir: Path,
    live: bool,
    log: logging.Logger,
) -> int:
    """Flex-stake all idle balances above min threshold, keeping liquid_buffer_pct."""
    audit_path = base_dir / "user_data" / "logs" / "staking-audit.log"
    min_usdt = float(config.get("min_stake_usdt_value", 1.0))
    buffer_pct = float(config.get("liquid_buffer_pct", 5)) / 100.0
    excluded = set(config.get("excluded_assets", []))

    strategies = query_strategies(client, log)
    balances = query_balances(client, log)

    # Filter out excluded assets and USDT (don't stake USDT by default)
    stakeable_assets = [
        a for a in balances
        if a not in excluded and a != "USDT"
    ]

    prices = _get_usdt_prices(client, stakeable_assets, log)

    actions_taken = 0
    for asset in stakeable_assets:
        free_bal = balances[asset]
        price = prices.get(asset, 0.0)
        usdt_value = free_bal * price

        if usdt_value < min_usdt:
            log.debug(
                "SKIP %s: USDT value %.4f < min %.4f", asset, usdt_value, min_usdt
            )
            continue

        flex_strat = _best_strategy(strategies, asset, "flex")
        if not flex_strat:
            log.debug("SKIP %s: no flex strategy available", asset)
            continue

        # Keep liquid_buffer_pct in free balance
        stake_amount = free_bal * (1.0 - buffer_pct)
        if stake_amount <= 0:
            continue

        strategy_id = flex_strat.get("id", "")
        apr = float(flex_strat.get("apr_estimate", {}).get("high", "0") or "0")

        audit_entry = {
            "timestamp": datetime.now(UTC).isoformat(),
            "command": "stake",
            "dry_run": not live,
            "asset": asset,
            "free_balance": free_bal,
            "usdt_value": round(usdt_value, 4),
            "stake_amount": round(stake_amount, 8),
            "strategy_id": strategy_id,
            "lock_type": "flex",
            "apr_high": apr,
        }

        if live:
            try:
                client.privatePostEarnAllocate({
                    "strategy_id": strategy_id,
                    "amount": str(stake_amount),
                })
                log.info(
                    "STAKED %s: %.6f (%.2f%% APR flex, strategy %s)",
                    asset, stake_amount, apr * 100, strategy_id,
                )
                audit_entry["status"] = "executed"
            except Exception as exc:
                log.error("ERROR staking %s: %s", asset, exc)
                audit_entry["status"] = "error"
                audit_entry["error"] = str(exc)
        else:
            log.info(
                "[DRY RUN] Would stake %s: %.6f (~%.4f USDT) at %.2f%% APR flex",
                asset, stake_amount, usdt_value, apr * 100,
            )
            audit_entry["status"] = "dry_run"

        _audit_log(audit_path, audit_entry)
        actions_taken += 1

    if actions_taken == 0:
        log.info("No stakeable idle balances found above threshold.")
    else:
        log.info(
            "%s %d asset(s).",
            "Staked" if live else "[DRY RUN] Would stake",
            actions_taken,
        )
    return 0
