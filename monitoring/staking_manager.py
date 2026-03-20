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
