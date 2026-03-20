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
