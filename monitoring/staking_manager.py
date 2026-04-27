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


def query_balances(
    client: ccxt.kraken, log: logging.Logger
) -> dict[str, float]:
    """Return dict of asset -> free balance (only assets with balance > 0)."""
    balance = client.fetch_balance()
    free = balance.get("free", {})
    result = {
        asset: float(amt) for asset, amt in free.items() if float(amt or 0) > 0
    }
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
        s
        for s in strategies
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
        native = (
            total_obj.get("native", "0")
            if isinstance(total_obj, dict)
            else "0"
        )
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
            if flex_strat
            else 0.0
        )
        bonded_apr = (
            float(bonded_strat.get("apr_estimate", {}).get("high", "0") or "0")
            if bonded_strat
            else 0.0
        )

        # Mark stakeable idle assets with "*"
        note = ""
        if free_bal > 0.000001 and flex_strat:
            note = "*"

        flex_str = f"{flex_apr:.2f}%" if flex_apr else "—"
        bonded_str = f"{bonded_apr:.2f}%" if bonded_apr else "—"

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
    audit_path = base_dir / "user_data" / "logs" / "staking.log"
    min_usdt = float(config.get("min_stake_usdt_value", 1.0))
    buffer_pct = float(config.get("liquid_buffer_pct", 5)) / 100.0
    excluded = set(config.get("excluded_assets", []))

    strategies = query_strategies(client, log)
    balances = query_balances(client, log)

    # Filter out excluded assets and USDT (don't stake USDT by default)
    stakeable_assets = [
        a for a in balances if a not in excluded and a != "USDT"
    ]

    prices = _get_usdt_prices(client, stakeable_assets, log)

    actions_taken = 0
    for asset in stakeable_assets:
        free_bal = balances[asset]
        price = prices.get(asset, 0.0)
        usdt_value = free_bal * price

        if usdt_value < min_usdt:
            log.debug(
                "SKIP %s: USDT value %.4f < min %.4f",
                asset,
                usdt_value,
                min_usdt,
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
                client.privatePostEarnAllocate(
                    {
                        "strategy_id": strategy_id,
                        "amount": str(stake_amount),
                    }
                )
                log.info(
                    "STAKED %s: %.6f (%.2f%% APR flex, strategy %s)",
                    asset,
                    stake_amount,
                    apr,
                    strategy_id,
                )
                audit_entry["status"] = "executed"
            except Exception as exc:
                log.error("ERROR staking %s: %s", asset, exc)
                audit_entry["status"] = "error"
                audit_entry["error"] = str(exc)
        else:
            log.info(
                "[DRY RUN] Would stake %s: %.6f (~%.4f USDT) at %.2f%% APR flex",
                asset,
                stake_amount,
                usdt_value,
                apr,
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


# ---------------------------------------------------------------------------
# Optimize command (Layer 2)
# ---------------------------------------------------------------------------


def _last_trade_dates(
    base_dir: Path,
    log: logging.Logger,
) -> dict[str, datetime]:
    """Scan SQLite trade DBs for most recent trade per asset."""
    last_trades: dict[str, datetime] = {}
    db_paths = sorted((base_dir / "user_data").glob("*.sqlite"))
    log.debug("Scanning %d SQLite trade DBs", len(db_paths))

    for db_path in db_paths:
        try:
            conn = sqlite3.connect(db_path)
            cursor = conn.cursor()
            try:
                cursor.execute(
                    "SELECT pair, MAX(close_date) FROM trades "
                    "WHERE close_date IS NOT NULL GROUP BY pair"
                )
            except sqlite3.OperationalError:
                conn.close()
                continue
            rows = cursor.fetchall()
            conn.close()

            for pair, close_date_str in rows:
                if not close_date_str:
                    continue
                # Extract base asset from pair (e.g. "BTC/USDT" -> "BTC")
                base_asset = pair.split("/")[0]
                try:
                    close_dt = datetime.fromisoformat(
                        close_date_str.replace("Z", "+00:00")
                    )
                    if close_dt.tzinfo is None:
                        close_dt = close_dt.replace(tzinfo=UTC)
                except ValueError:
                    continue
                existing = last_trades.get(base_asset)
                if existing is None or close_dt > existing:
                    last_trades[base_asset] = close_dt
        except Exception as exc:
            log.debug("Error reading %s: %s", db_path, exc)

    log.debug("Last trade dates found for: %s", list(last_trades.keys()))
    return last_trades


def cmd_optimize(
    client: ccxt.kraken,
    config: dict,
    base_dir: Path,
    live: bool,
    log: logging.Logger,
) -> int:
    """Find flex-staked assets not traded in N days, recommend/execute flex->bonded move."""
    audit_path = base_dir / "user_data" / "logs" / "staking.log"
    inactive_days = int(config.get("inactive_days_for_bonded", 30))
    excluded = set(config.get("excluded_assets", []))

    strategies = query_strategies(client, log)
    allocations = query_allocations(client, log)
    last_trades = _last_trade_dates(base_dir, log)

    now = datetime.now(UTC)

    # Build a map of flex allocations: asset -> list of {strategy_id, amount}
    flex_allocs: dict[str, list[dict]] = {}
    for alloc in allocations:
        asset = alloc.get("native_asset", "")
        if asset in excluded:
            continue
        # Determine lock type from the strategy
        strat_id = alloc.get("strategy_id", "")
        strat = next((s for s in strategies if s.get("id") == strat_id), None)
        if not strat:
            continue
        lock_type = strat.get("lock_type", {}).get("type", "")
        if lock_type != "flex":
            continue

        amt_obj = alloc.get("amount_allocated", {})
        total_obj = amt_obj.get("total", {})
        native = (
            total_obj.get("native", "0")
            if isinstance(total_obj, dict)
            else "0"
        )
        amount = float(native or "0")

        if amount <= 0:
            continue

        if asset not in flex_allocs:
            flex_allocs[asset] = []
        flex_allocs[asset].append({"strategy_id": strat_id, "amount": amount})

    actions_taken = 0
    for asset, flex_list in flex_allocs.items():
        last_trade = last_trades.get(asset)
        if last_trade:
            days_inactive = (now - last_trade).days
        else:
            # Never traded = treat as fully inactive
            days_inactive = inactive_days + 1

        if days_inactive < inactive_days:
            log.debug(
                "SKIP %s: last traded %d days ago (threshold %d)",
                asset,
                days_inactive,
                inactive_days,
            )
            continue

        bonded_strat = _best_strategy(strategies, asset, "bonded")
        if not bonded_strat:
            log.debug("SKIP %s: no bonded strategy available", asset)
            continue

        bonded_id = bonded_strat.get("id", "")
        bonded_apr = float(
            bonded_strat.get("apr_estimate", {}).get("high", "0") or "0"
        )

        total_flex = sum(f["amount"] for f in flex_list)
        if total_flex < 0.000001:
            log.debug("SKIP %s: dust amount %.8f", asset, total_flex)
            continue

        audit_entry = {
            "timestamp": datetime.now(UTC).isoformat(),
            "command": "optimize",
            "dry_run": not live,
            "asset": asset,
            "days_inactive": days_inactive,
            "total_flex_amount": round(total_flex, 8),
            "flex_strategy_ids": [f["strategy_id"] for f in flex_list],
            "bonded_strategy_id": bonded_id,
            "bonded_apr_high": bonded_apr,
        }

        if live:
            try:
                # Deallocate all flex positions for this asset
                for flex in flex_list:
                    client.privatePostEarnDeallocate(
                        {
                            "strategy_id": flex["strategy_id"],
                            "amount": str(flex["amount"]),
                        }
                    )
                    log.info(
                        "DEALLOCATED flex %s: %.6f (strategy %s)",
                        asset,
                        flex["amount"],
                        flex["strategy_id"],
                    )

                # Allocate to best bonded strategy
                client.privatePostEarnAllocate(
                    {
                        "strategy_id": bonded_id,
                        "amount": str(total_flex),
                    }
                )
                log.info(
                    "BONDED %s: %.6f (%.2f%% APR bonded, strategy %s)",
                    asset,
                    total_flex,
                    bonded_apr,
                    bonded_id,
                )
                audit_entry["status"] = "executed"
            except Exception as exc:
                log.error("ERROR optimizing %s: %s", asset, exc)
                audit_entry["status"] = "error"
                audit_entry["error"] = str(exc)
        else:
            log.info(
                "[DRY RUN] Would move %s: %.6f from flex -> bonded (%.2f%% APR, "
                "inactive %d days)",
                asset,
                total_flex,
                bonded_apr,
                days_inactive,
            )
            audit_entry["status"] = "dry_run"

        _audit_log(audit_path, audit_entry)
        actions_taken += 1

    if actions_taken == 0:
        log.info("No flex positions eligible for bonded optimization.")
    else:
        log.info(
            "%s %d asset(s) from flex to bonded.",
            "Moved" if live else "[DRY RUN] Would move",
            actions_taken,
        )
    return 0


# ---------------------------------------------------------------------------
# Yield command (Layer 3)
# ---------------------------------------------------------------------------


def cmd_yield(
    client: ccxt.kraken,
    config: dict,
    base_dir: Path,
    live: bool,
    log: logging.Logger,
) -> int:
    """Rank strategies by APR, buy top N assets, and stake them."""
    audit_path = base_dir / "user_data" / "logs" / "staking.log"
    yield_pct = float(config.get("yield_allocation_pct", 10)) / 100.0
    top_n = int(config.get("yield_top_n", 5))
    excluded = set(config.get("excluded_assets", []))

    # Known stablecoins to skip
    stablecoins = {
        "USDT",
        "USDC",
        "DAI",
        "BUSD",
        "TUSD",
        "USDP",
        "GUSD",
        "LUSD",
        "FRAX",
    }

    strategies = query_strategies(client, log)
    balances = query_balances(client, log)

    # Ensure markets are loaded so we can check tradeable pairs
    if not client.markets:
        log.debug("Loading Kraken markets...")
        client.load_markets()

    # Rank strategies by APR (descending), deduplicate by asset
    ranked: list[dict] = sorted(
        strategies,
        key=lambda s: float(s.get("apr_estimate", {}).get("high", "0") or "0"),
        reverse=True,
    )

    seen_assets: set[str] = set()
    top_strategies: list[dict] = []
    for strat in ranked:
        asset = strat.get("asset", "")
        if asset in seen_assets:
            continue
        if asset in stablecoins:
            continue
        if asset in excluded:
            continue
        seen_assets.add(asset)
        # Must have a tradeable USDT pair on Kraken
        pair = f"{asset}/USDT"
        if pair not in client.markets:
            log.debug("SKIP %s: no %s pair on Kraken", asset, pair)
            continue
        top_strategies.append(strat)
        if len(top_strategies) >= top_n:
            break

    if not top_strategies:
        log.info("No eligible high-yield strategies found.")
        return 0

    free_usdt = balances.get("USDT", 0.0)
    budget = free_usdt * yield_pct
    per_asset_budget = budget / len(top_strategies) if top_strategies else 0.0

    log.info(
        "Yield budget: %.4f USDT (%.1f%% of %.4f free) / %d assets = %.4f USDT each",
        budget,
        yield_pct * 100,
        free_usdt,
        len(top_strategies),
        per_asset_budget,
    )

    for strat in top_strategies:
        asset = strat.get("asset", "")
        strategy_id = strat.get("id", "")
        apr = float(strat.get("apr_estimate", {}).get("high", "0") or "0")
        pair = f"{asset}/USDT"

        audit_entry = {
            "timestamp": datetime.now(UTC).isoformat(),
            "command": "yield",
            "dry_run": not live,
            "asset": asset,
            "pair": pair,
            "strategy_id": strategy_id,
            "apr_high": apr,
            "usdt_budget": round(per_asset_budget, 4),
        }

        if per_asset_budget <= 0:
            log.warning("SKIP %s: per-asset budget is 0", asset)
            continue

        if live:
            try:
                # Buy the asset with market order using quote quantity
                order = client.create_market_buy_order(
                    pair, None, params={"quoteOrderQty": per_asset_budget}
                )
                bought_amount = float(
                    order.get("filled") or order.get("amount") or 0
                )
                order_id = order.get("id", "")
                log.info(
                    "BOUGHT %s: %.6f via %s (order %s)",
                    asset,
                    bought_amount,
                    pair,
                    order_id,
                )
                audit_entry["order_id"] = order_id
                audit_entry["bought_amount"] = bought_amount

                # Stake the bought amount
                if bought_amount > 0:
                    client.privatePostEarnAllocate(
                        {
                            "strategy_id": strategy_id,
                            "amount": str(bought_amount),
                        }
                    )
                    log.info(
                        "STAKED %s: %.6f (%.2f%% APR, strategy %s)",
                        asset,
                        bought_amount,
                        apr,
                        strategy_id,
                    )
                    audit_entry["staked_amount"] = bought_amount
                audit_entry["status"] = "executed"
            except Exception as exc:
                log.error("ERROR in yield for %s: %s", asset, exc)
                audit_entry["status"] = "error"
                audit_entry["error"] = str(exc)
        else:
            log.info(
                "[DRY RUN] Would buy %.4f USDT of %s and stake at %.2f%% APR",
                per_asset_budget,
                asset,
                apr,
            )
            audit_entry["status"] = "dry_run"

        _audit_log(audit_path, audit_entry)

    return 0


# ---------------------------------------------------------------------------
# CLI main
# ---------------------------------------------------------------------------


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Kraken Earn staking manager — 3-layer automated staking.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Commands:\n"
            "  status    Show current balances, staked positions, and APRs\n"
            "  stake     Layer 1 — flex-stake all idle balances above threshold\n"
            "  optimize  Layer 2 — move inactive flex positions to bonded\n"
            "  yield     Layer 3 — buy and stake top high-yield assets\n\n"
            "Environment variables:\n"
            "  KRAKEN_API_KEY     Kraken API key\n"
            "  KRAKEN_API_SECRET  Kraken API secret\n"
        ),
    )
    parser.add_argument(
        "command",
        choices=["status", "stake", "optimize", "yield"],
        help="Command to run",
    )
    parser.add_argument(
        "--live",
        action="store_true",
        help="Execute real trades/stakes (default: dry-run)",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Enable debug logging",
    )
    args = parser.parse_args()

    log = _setup_logging(args.verbose)
    base_dir = Path(__file__).resolve().parent.parent

    # Check required env vars
    api_key = os.environ.get("KRAKEN_API_KEY", "")
    api_secret = os.environ.get("KRAKEN_API_SECRET", "")
    if not api_key or not api_secret:
        log.error(
            "KRAKEN_API_KEY and KRAKEN_API_SECRET must be set in environment"
        )
        return 1

    client = _kraken_client()
    config = _load_config(base_dir)

    try:
        if args.command == "status":
            return cmd_status(client, log)

        elif args.command == "stake":
            return cmd_stake(client, config, base_dir, args.live, log)

        elif args.command == "optimize":
            return cmd_optimize(client, config, base_dir, args.live, log)

        elif args.command == "yield":
            # Load markets before yield command needs them
            log.debug("Loading Kraken markets for yield command...")
            client.load_markets()
            return cmd_yield(client, config, base_dir, args.live, log)

        else:
            log.error("Unknown command: %s", args.command)
            return 1

    except Exception as exc:
        log.error("Unexpected error: %s", exc)
        audit_path = base_dir / "user_data" / "logs" / "staking.log"
        _audit_log(
            audit_path,
            {
                "timestamp": datetime.now(UTC).isoformat(),
                "command": args.command,
                "error": str(exc),
            },
        )
        return 1


if __name__ == "__main__":
    sys.exit(main())
