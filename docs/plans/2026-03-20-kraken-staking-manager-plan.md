# Kraken Staking Manager Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Build a 3-layer staking manager that auto-stakes idle Kraken balances, optimizes flex/bonded allocation based on trade activity, and constructs a yield portfolio.

**Architecture:** Single Python module (`monitoring/staking_manager.py`) with bash wrapper (`scripts/run-staking.sh`). Uses CCXT private Kraken Earn API endpoints. Follows the reserve-rebalance pattern: dry-run by default, `--live` to execute, JSON-line audit logging.

**Tech Stack:** Python 3.12, CCXT 4.5.40, Kraken Earn API (`privatePostEarnStrategies`, `privatePostEarnAllocate`, `privatePostEarnAllocations`, `privatePostEarnDeallocate`), SQLite (trade history)

---

### Task 1: Create staking config file

**Files:**
- Create: `config/staking/staking.json`

**Step 1: Create config directory and file**

```json
{
    "exchange": "kraken",
    "liquid_buffer_pct": 5,
    "inactive_days_for_bonded": 30,
    "yield_allocation_pct": 10,
    "yield_top_n": 5,
    "yield_rebalance_days": 30,
    "min_stake_usdt_value": 1.0,
    "excluded_assets": [],
    "prefer_bonded": false
}
```

**Step 2: Commit**

```bash
git add config/staking/staking.json
git commit -m "feat(staking): add staking configuration"
```

---

### Task 2: Create staking manager — Kraken client and data queries

**Files:**
- Create: `monitoring/staking_manager.py`

**Step 1: Create the module with Kraken client, strategy/balance/allocation queries**

Follow the `reserve_rebalance.py` pattern (lines 1-95): argparse, logging, CCXT client factory, audit log helper.

```python
from __future__ import annotations

import argparse
import json
import logging
import os
import sqlite3
import sys
from datetime import datetime, timedelta, UTC
from pathlib import Path
from typing import Any, Optional

import ccxt


def _setup_logging(verbose: bool) -> logging.Logger:
    log = logging.getLogger("staking_manager")
    log.setLevel(logging.DEBUG if verbose else logging.INFO)
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(logging.Formatter("[%(levelname)s] %(message)s"))
    log.addHandler(handler)
    return log


def _kraken_client() -> ccxt.kraken:
    return ccxt.kraken({
        "apiKey": os.environ.get("KRAKEN_API_KEY", ""),
        "secret": os.environ.get("KRAKEN_API_SECRET", ""),
        "enableRateLimit": True,
        "options": {"defaultType": "spot"},
    })


def _audit_log(log_path: Path, entry: dict) -> None:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with open(log_path, "a") as fh:
        fh.write(json.dumps(entry, default=str) + "\n")


def _load_config(base_dir: Path) -> dict:
    cfg_path = base_dir / "config" / "staking" / "staking.json"
    with open(cfg_path) as f:
        return json.load(f)


def query_strategies(client: ccxt.kraken, log: logging.Logger) -> list[dict]:
    """Fetch all available Kraken Earn staking strategies."""
    result = client.privatePostEarnStrategies()
    items = result.get("result", {}).get("items", [])
    log.info("Found %d staking strategies", len(items))
    return items


def query_balances(client: ccxt.kraken, log: logging.Logger) -> dict[str, float]:
    """Fetch free (unstaked) balances for all assets."""
    balance = client.fetch_balance()
    free = {k: float(v) for k, v in balance.get("free", {}).items() if float(v) > 0}
    log.info("Found %d assets with free balance", len(free))
    return free


def query_allocations(client: ccxt.kraken, log: logging.Logger) -> list[dict]:
    """Fetch current staking allocations."""
    result = client.privatePostEarnAllocations()
    items = result.get("result", {}).get("items", [])
    log.info("Found %d active staking allocations", len(items))
    return items
```

**Step 2: Verify the queries work**

Run:
```bash
distrobox enter finops-dev -- bash -c 'source /opt/finops/venv/bin/activate && source /var/home/yish/money-printer/.env && python3 -c "
import sys; sys.path.insert(0, \"/var/home/yish/money-printer/monitoring\")
from staking_manager import _setup_logging, _kraken_client, query_strategies, query_balances, query_allocations
log = _setup_logging(True)
client = _kraken_client()
strategies = query_strategies(client, log)
balances = query_balances(client, log)
allocs = query_allocations(client, log)
print(f\"Strategies: {len(strategies)}, Balances: {len(balances)}, Allocations: {len(allocs)}\")
"'
```

Expected: Prints strategy/balance/allocation counts without error.

**Step 3: Commit**

```bash
git add monitoring/staking_manager.py
git commit -m "feat(staking): add staking manager with Kraken client and data queries"
```

---

### Task 3: Implement `status` command

**Files:**
- Modify: `monitoring/staking_manager.py`

**Step 1: Add `cmd_status` function**

This is the read-only status display. Shows all balances, current staking positions, and available strategies with APRs.

```python
def _best_strategy(strategies: list[dict], asset: str, lock_type: str) -> Optional[dict]:
    """Find the best strategy for an asset+lock_type by APR."""
    matches = [
        s for s in strategies
        if s.get("asset") == asset and s.get("lock_type", {}).get("type") == lock_type
    ]
    if not matches:
        return None
    return max(matches, key=lambda s: float(s.get("apr_estimate", {}).get("high", 0)))


def cmd_status(client: ccxt.kraken, log: logging.Logger) -> int:
    """Show balances, staking positions, and available strategies."""
    strategies = query_strategies(client, log)
    balances = query_balances(client, log)
    allocations = query_allocations(client, log)

    # Build staked amounts by asset
    staked_by_asset: dict[str, dict] = {}
    for alloc in allocations:
        asset = alloc.get("native_asset", "?")
        amount = float(alloc.get("amount_allocated", {}).get("total", {}).get("native", 0))
        lock = alloc.get("strategy_id", "?")
        if asset not in staked_by_asset:
            staked_by_asset[asset] = {"total": 0.0, "positions": []}
        staked_by_asset[asset]["total"] += amount
        staked_by_asset[asset]["positions"].append(alloc)

    # Collect stakeable assets
    stakeable = set(s.get("asset", "") for s in strategies)

    print()
    print(f"{'ASSET':<8} {'FREE':>12} {'STAKED':>12} {'FLEX APR':>10} {'BONDED APR':>12}")
    print("=" * 60)

    all_assets = sorted(set(list(balances.keys()) + list(staked_by_asset.keys())))
    for asset in all_assets:
        free = balances.get(asset, 0.0)
        staked = staked_by_asset.get(asset, {}).get("total", 0.0)
        if free < 0.001 and staked < 0.001:
            continue
        flex = _best_strategy(strategies, asset, "flex")
        bonded = _best_strategy(strategies, asset, "bonded")
        flex_apr = f"{float(flex['apr_estimate']['high']):.2f}%" if flex else "-"
        bonded_apr = f"{float(bonded['apr_estimate']['high']):.2f}%" if bonded else "-"
        stakeable_flag = " *" if asset in stakeable and free > 0.001 else ""
        print(f"{asset:<8} {free:>12.6f} {staked:>12.6f} {flex_apr:>10} {bonded_apr:>12}{stakeable_flag}")

    print()
    print("  * = has idle balance that can be staked")
    return 0
```

**Step 2: Verify**

Run:
```bash
distrobox enter finops-dev -- bash -c 'source /opt/finops/venv/bin/activate && source /var/home/yish/money-printer/.env && python3 -c "
import sys; sys.path.insert(0, \"/var/home/yish/money-printer/monitoring\")
from staking_manager import _setup_logging, _kraken_client, cmd_status
log = _setup_logging(False)
client = _kraken_client()
cmd_status(client, log)
"'
```

Expected: Table showing assets with balances, staking amounts, and APRs.

**Step 3: Commit**

```bash
git add monitoring/staking_manager.py
git commit -m "feat(staking): add status command showing balances and staking positions"
```

---

### Task 4: Implement `stake` command (Layer 1)

**Files:**
- Modify: `monitoring/staking_manager.py`

**Step 1: Add `cmd_stake` function**

Stakes all idle balances into flex strategies. Respects liquid_buffer_pct and min_stake_usdt_value.

```python
def _get_usdt_prices(client: ccxt.kraken, assets: list[str], log: logging.Logger) -> dict[str, float]:
    """Get approximate USDT value for each asset."""
    prices = {"USDT": 1.0, "USDC": 1.0, "USDG": 1.0}
    for asset in assets:
        if asset in prices:
            continue
        try:
            ticker = client.fetch_ticker(f"{asset}/USDT")
            prices[asset] = float(ticker.get("last", 0))
        except Exception:
            log.debug("No USDT pair for %s, skipping price lookup", asset)
            prices[asset] = 0.0
    return prices


def cmd_stake(client: ccxt.kraken, config: dict, base_dir: Path,
              live: bool, log: logging.Logger) -> int:
    """Layer 1: Stake idle balances into flex strategies."""
    log_file = base_dir / "user_data" / "logs" / "staking.log"
    strategies = query_strategies(client, log)
    balances = query_balances(client, log)
    allocations = query_allocations(client, log)

    buffer_pct = config.get("liquid_buffer_pct", 5) / 100.0
    min_usdt = config.get("min_stake_usdt_value", 1.0)
    excluded = set(config.get("excluded_assets", []))

    prices = _get_usdt_prices(client, list(balances.keys()), log)

    actions = []
    for asset, free in balances.items():
        if asset in excluded:
            continue
        flex = _best_strategy(strategies, asset, "flex")
        if not flex:
            continue
        stake_amount = free * (1.0 - buffer_pct)
        usdt_value = stake_amount * prices.get(asset, 0)
        if usdt_value < min_usdt:
            continue
        strategy_id = flex.get("id", "")
        apr = float(flex.get("apr_estimate", {}).get("high", 0))
        actions.append({
            "asset": asset,
            "amount": stake_amount,
            "usdt_value": usdt_value,
            "strategy_id": strategy_id,
            "apr": apr,
            "type": "flex",
        })

    if not actions:
        log.info("No idle balances to stake")
        return 0

    print()
    print(f"{'ACTION':<8} {'ASSET':<8} {'AMOUNT':>14} {'~USDT':>10} {'APR':>8} {'TYPE':<8}")
    print("=" * 62)
    for a in actions:
        mode = "STAKE" if live else "DRY-RUN"
        print(f"{mode:<8} {a['asset']:<8} {a['amount']:>14.6f} {a['usdt_value']:>10.2f} {a['apr']:>7.2f}% {a['type']:<8}")

    if live:
        for a in actions:
            try:
                client.privatePostEarnAllocate({
                    "strategy_id": a["strategy_id"],
                    "amount": str(a["amount"]),
                })
                log.info("Staked %.6f %s into %s (%.2f%% APR)",
                         a["amount"], a["asset"], a["type"], a["apr"])
                _audit_log(log_file, {
                    "ts": datetime.now(UTC).isoformat(),
                    "action": "stake", "asset": a["asset"],
                    "amount": a["amount"], "type": a["type"],
                    "apr": a["apr"], "strategy_id": a["strategy_id"],
                    "mode": "live",
                })
            except Exception as e:
                log.error("Failed to stake %s: %s", a["asset"], e)
                _audit_log(log_file, {
                    "ts": datetime.now(UTC).isoformat(),
                    "action": "stake_error", "asset": a["asset"],
                    "error": str(e), "mode": "live",
                })
    else:
        for a in actions:
            _audit_log(log_file, {
                "ts": datetime.now(UTC).isoformat(),
                "action": "stake", "asset": a["asset"],
                "amount": a["amount"], "type": a["type"],
                "apr": a["apr"], "mode": "dry-run",
            })

    print()
    total_usdt = sum(a["usdt_value"] for a in actions)
    print(f"Total: {len(actions)} assets, ~${total_usdt:.2f} USDT value")
    return 0
```

**Step 2: Verify dry-run**

Run:
```bash
distrobox enter finops-dev -- bash -c 'source /opt/finops/venv/bin/activate && source /var/home/yish/money-printer/.env && python3 -c "
import sys; sys.path.insert(0, \"/var/home/yish/money-printer/monitoring\")
from staking_manager import _setup_logging, _kraken_client, _load_config, cmd_stake
from pathlib import Path
log = _setup_logging(False)
client = _kraken_client()
config = _load_config(Path(\"/var/home/yish/money-printer\"))
cmd_stake(client, config, Path(\"/var/home/yish/money-printer\"), False, log)
"'
```

Expected: Table showing what would be staked (dry-run mode).

**Step 3: Commit**

```bash
git add monitoring/staking_manager.py
git commit -m "feat(staking): add stake command (Layer 1 — flex-stake idle balances)"
```

---

### Task 5: Implement `optimize` command (Layer 2)

**Files:**
- Modify: `monitoring/staking_manager.py`

**Step 1: Add trade history analysis and `cmd_optimize`**

```python
def _last_trade_dates(base_dir: Path, log: logging.Logger) -> dict[str, datetime]:
    """Find the most recent trade date per asset from all SQLite DBs."""
    last_dates: dict[str, datetime] = {}
    for db_path in sorted((base_dir / "user_data").glob("*.sqlite")):
        try:
            conn = sqlite3.connect(db_path)
            cursor = conn.cursor()
            cursor.execute(
                "SELECT pair, MAX(close_date) FROM trades "
                "WHERE close_date IS NOT NULL GROUP BY pair"
            )
            for pair, close_date in cursor.fetchall():
                if not close_date:
                    continue
                # pair format: "ATOM/USDT" -> asset = "ATOM"
                asset = pair.split("/")[0]
                dt = datetime.fromisoformat(close_date.replace("Z", "+00:00"))
                if asset not in last_dates or dt > last_dates[asset]:
                    last_dates[asset] = dt
            conn.close()
        except Exception as e:
            log.debug("Error reading %s: %s", db_path, e)
    return last_dates


def cmd_optimize(client: ccxt.kraken, config: dict, base_dir: Path,
                 live: bool, log: logging.Logger) -> int:
    """Layer 2: Move flex→bonded for assets not recently traded."""
    log_file = base_dir / "user_data" / "logs" / "staking.log"
    strategies = query_strategies(client, log)
    allocations = query_allocations(client, log)
    inactive_days = config.get("inactive_days_for_bonded", 30)
    last_trades = _last_trade_dates(base_dir, log)
    now = datetime.now(UTC)

    actions = []
    for alloc in allocations:
        asset = alloc.get("native_asset", "?")
        lock_type = alloc.get("lock_type", {}).get("type", "?")
        amount = float(alloc.get("amount_allocated", {}).get("total", {}).get("native", 0))

        if lock_type != "flex" or amount < 0.001:
            continue

        # Check if asset was traded recently
        last_trade = last_trades.get(asset)
        if last_trade and (now - last_trade).days < inactive_days:
            log.debug("%s traded %d days ago, keeping flex", asset, (now - last_trade).days)
            continue

        bonded = _best_strategy(strategies, asset, "bonded")
        flex = _best_strategy(strategies, asset, "flex")
        if not bonded or not flex:
            continue

        flex_apr = float(flex.get("apr_estimate", {}).get("high", 0))
        bonded_apr = float(bonded.get("apr_estimate", {}).get("high", 0))
        apr_gain = bonded_apr - flex_apr
        days_inactive = (now - last_trade).days if last_trade else 999

        actions.append({
            "asset": asset,
            "amount": amount,
            "from_type": "flex",
            "to_type": "bonded",
            "flex_apr": flex_apr,
            "bonded_apr": bonded_apr,
            "apr_gain": apr_gain,
            "days_inactive": days_inactive,
            "bonded_strategy_id": bonded.get("id", ""),
        })

    if not actions:
        log.info("No flex→bonded optimizations available")
        return 0

    print()
    print(f"{'ACTION':<8} {'ASSET':<8} {'AMOUNT':>12} {'FLEX APR':>10} {'BONDED APR':>12} {'GAIN':>8} {'INACTIVE':>10}")
    print("=" * 75)
    for a in actions:
        mode = "MOVE" if live else "DRY-RUN"
        print(f"{mode:<8} {a['asset']:<8} {a['amount']:>12.6f} {a['flex_apr']:>9.2f}% {a['bonded_apr']:>11.2f}% {a['apr_gain']:>7.2f}% {a['days_inactive']:>8}d")

    if live:
        for a in actions:
            try:
                # Deallocate from flex, then allocate to bonded
                # Note: Kraken may require separate deallocate+allocate
                client.privatePostEarnDeallocate({
                    "strategy_id": a.get("flex_strategy_id", ""),
                    "amount": str(a["amount"]),
                })
                client.privatePostEarnAllocate({
                    "strategy_id": a["bonded_strategy_id"],
                    "amount": str(a["amount"]),
                })
                log.info("Moved %.6f %s from flex to bonded (+%.2f%% APR)",
                         a["amount"], a["asset"], a["apr_gain"])
                _audit_log(log_file, {
                    "ts": datetime.now(UTC).isoformat(),
                    "action": "optimize", "asset": a["asset"],
                    "amount": a["amount"], "from": "flex", "to": "bonded",
                    "apr_gain": a["apr_gain"], "mode": "live",
                })
            except Exception as e:
                log.error("Failed to optimize %s: %s", a["asset"], e)

    return 0
```

**Step 2: Verify dry-run**

Run:
```bash
distrobox enter finops-dev -- bash -c 'source /opt/finops/venv/bin/activate && source /var/home/yish/money-printer/.env && python3 -c "
import sys; sys.path.insert(0, \"/var/home/yish/money-printer/monitoring\")
from staking_manager import _setup_logging, _kraken_client, _load_config, cmd_optimize
from pathlib import Path
log = _setup_logging(True)
client = _kraken_client()
config = _load_config(Path(\"/var/home/yish/money-printer\"))
cmd_optimize(client, config, Path(\"/var/home/yish/money-printer\"), False, log)
"'
```

Expected: Shows flex→bonded recommendations (or "No optimizations" if nothing staked yet).

**Step 3: Commit**

```bash
git add monitoring/staking_manager.py
git commit -m "feat(staking): add optimize command (Layer 2 — smart flex/bonded split)"
```

---

### Task 6: Implement `yield` command (Layer 3)

**Files:**
- Modify: `monitoring/staking_manager.py`

**Step 1: Add `cmd_yield` function**

```python
def cmd_yield(client: ccxt.kraken, config: dict, base_dir: Path,
              live: bool, log: logging.Logger) -> int:
    """Layer 3: Buy and stake high-yield assets with USDT allocation."""
    log_file = base_dir / "user_data" / "logs" / "staking.log"
    strategies = query_strategies(client, log)
    balances = query_balances(client, log)
    excluded = set(config.get("excluded_assets", []))

    usdt_free = balances.get("USDT", 0.0)
    alloc_pct = config.get("yield_allocation_pct", 10) / 100.0
    top_n = config.get("yield_top_n", 5)
    budget = usdt_free * alloc_pct

    if budget < 5.0:
        log.info("USDT budget too small (%.2f), skipping yield portfolio", budget)
        return 0

    # Rank strategies by APR, pick top N unique assets (prefer bonded)
    ranked = sorted(strategies,
                    key=lambda s: float(s.get("apr_estimate", {}).get("high", 0)),
                    reverse=True)

    seen_assets = set()
    picks = []
    stablecoins = {"USDT", "USDC", "USDG", "DAI"}
    for s in ranked:
        asset = s.get("asset", "")
        if asset in seen_assets or asset in excluded or asset in stablecoins:
            continue
        # Check if tradeable on Kraken
        pair = f"{asset}/USDT"
        if pair not in client.markets:
            continue
        seen_assets.add(asset)
        picks.append({
            "asset": asset,
            "pair": pair,
            "apr": float(s.get("apr_estimate", {}).get("high", 0)),
            "type": s.get("lock_type", {}).get("type", "flex"),
            "strategy_id": s.get("id", ""),
        })
        if len(picks) >= top_n:
            break

    if not picks:
        log.info("No suitable yield assets found")
        return 0

    per_asset = budget / len(picks)

    print()
    print(f"USDT budget: ${budget:.2f} ({config.get('yield_allocation_pct', 10)}% of ${usdt_free:.2f})")
    print(f"Buying top {len(picks)} yield assets @ ${per_asset:.2f} each")
    print()
    print(f"{'ACTION':<8} {'ASSET':<8} {'BUY USDT':>10} {'APR':>8} {'TYPE':<8}")
    print("=" * 48)
    for p in picks:
        mode = "BUY+STK" if live else "DRY-RUN"
        print(f"{mode:<8} {p['asset']:<8} {per_asset:>10.2f} {p['apr']:>7.2f}% {p['type']:<8}")

    if live:
        for p in picks:
            try:
                # Buy the asset
                order = client.create_market_buy_order(p["pair"], None, {"cost": per_asset})
                filled = float(order.get("filled", 0))
                log.info("Bought %.6f %s for ~$%.2f", filled, p["asset"], per_asset)

                # Stake it
                client.privatePostEarnAllocate({
                    "strategy_id": p["strategy_id"],
                    "amount": str(filled),
                })
                log.info("Staked %.6f %s at %.2f%% APR", filled, p["asset"], p["apr"])

                _audit_log(log_file, {
                    "ts": datetime.now(UTC).isoformat(),
                    "action": "yield_buy_stake", "asset": p["asset"],
                    "usdt_spent": per_asset, "amount": filled,
                    "apr": p["apr"], "type": p["type"], "mode": "live",
                })
            except Exception as e:
                log.error("Failed yield buy+stake for %s: %s", p["asset"], e)

    return 0
```

**Step 2: Verify dry-run**

Run:
```bash
distrobox enter finops-dev -- bash -c 'source /opt/finops/venv/bin/activate && source /var/home/yish/money-printer/.env && python3 -c "
import sys; sys.path.insert(0, \"/var/home/yish/money-printer/monitoring\")
from staking_manager import _setup_logging, _kraken_client, _load_config, cmd_yield
from pathlib import Path
log = _setup_logging(False)
client = _kraken_client()
client.load_markets()
config = _load_config(Path(\"/var/home/yish/money-printer\"))
cmd_yield(client, config, Path(\"/var/home/yish/money-printer\"), False, log)
"'
```

Expected: Shows top-5 yield assets with buy amounts (dry-run).

**Step 3: Commit**

```bash
git add monitoring/staking_manager.py
git commit -m "feat(staking): add yield command (Layer 3 — buy and stake high-yield assets)"
```

---

### Task 7: Add CLI main() and bash wrapper

**Files:**
- Modify: `monitoring/staking_manager.py`
- Create: `scripts/run-staking.sh`

**Step 1: Add argparse main() to staking_manager.py**

```python
def main() -> int:
    parser = argparse.ArgumentParser(
        description="Kraken staking manager — stake idle balances, optimize locks, build yield portfolio.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "command",
        choices=["status", "stake", "optimize", "yield"],
        help="Action to perform",
    )
    parser.add_argument(
        "--live", action="store_true",
        help="Execute mutations (default is dry-run)",
    )
    parser.add_argument(
        "-v", "--verbose", action="store_true",
        help="Enable debug logging",
    )
    args = parser.parse_args()

    log = _setup_logging(args.verbose)
    base_dir = Path(__file__).parent.resolve().parent

    if not os.environ.get("KRAKEN_API_KEY") or not os.environ.get("KRAKEN_API_SECRET"):
        log.error("KRAKEN_API_KEY / KRAKEN_API_SECRET not set")
        return 1

    try:
        client = _kraken_client()
        config = _load_config(base_dir)

        if args.command == "status":
            return cmd_status(client, log)
        elif args.command == "stake":
            return cmd_stake(client, config, base_dir, args.live, log)
        elif args.command == "optimize":
            return cmd_optimize(client, config, base_dir, args.live, log)
        elif args.command == "yield":
            client.load_markets()
            return cmd_yield(client, config, base_dir, args.live, log)
    except Exception as e:
        log.error("Unexpected error: %s", e)
        log_file = base_dir / "user_data" / "logs" / "staking.log"
        _audit_log(log_file, {
            "ts": datetime.now(UTC).isoformat(),
            "action": "error", "error": str(e),
            "command": args.command,
        })
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
```

**Step 2: Create bash wrapper**

Create `scripts/run-staking.sh`:

```bash
#!/bin/bash
# Kraken staking manager.
# Usage: run-staking.sh {status|stake|optimize|yield} [--live] [-v]
#
# Commands:
#   status   — show balances, staking positions, and APRs
#   stake    — stake idle balances into flex (dry-run unless --live)
#   optimize — move flex→bonded for inactive assets (dry-run unless --live)
#   yield    — buy + stake high-yield assets (dry-run unless --live)
set -euo pipefail

COMMAND="${1:-status}"
shift || true

BASE_DIR="$(cd "$(dirname "$0")/.." && pwd)"
PYTHON_BIN="${PYTHON_BIN:-/opt/finops/venv/bin/python}"
PYTHON_SCRIPT="$BASE_DIR/monitoring/staking_manager.py"

if [ -f /opt/finops/venv/bin/activate ]; then
    source /opt/finops/venv/bin/activate
fi

if [ -f "$BASE_DIR/.env" ]; then
    set -a
    source "$BASE_DIR/.env"
    set +a
fi

if [ ! -f "$PYTHON_SCRIPT" ]; then
    echo "ERROR: $PYTHON_SCRIPT not found" >&2
    exit 1
fi

"$PYTHON_BIN" "$PYTHON_SCRIPT" "$COMMAND" "$@"
```

**Step 3: Make executable and test**

Run:
```bash
chmod +x scripts/run-staking.sh
distrobox enter finops-dev -- bash /var/home/yish/money-printer/scripts/run-staking.sh status
```

Expected: Status table with balances and APRs.

**Step 4: Commit**

```bash
git add monitoring/staking_manager.py scripts/run-staking.sh
git commit -m "feat(staking): add CLI main() and bash wrapper for all commands"
```

---

### Task 8: Update project CLAUDE.md

**Files:**
- Modify: `CLAUDE.md`

**Step 1: Add staking commands to the Commands section**

Add after the `# Arb monitor` line:

```markdown
# Staking manager
bash scripts/run-staking.sh status              # show staking positions
bash scripts/run-staking.sh stake [--live]       # stake idle balances (flex)
bash scripts/run-staking.sh optimize [--live]    # flex→bonded for inactive assets
bash scripts/run-staking.sh yield [--live]       # buy + stake high-yield assets
```

**Step 2: Add staking config to Key Paths**

Add to the Key Paths list:
```
- Staking config: `config/staking/staking.json`
```

**Step 3: Commit**

```bash
git add CLAUDE.md
git commit -m "docs: add staking manager commands to CLAUDE.md"
```
