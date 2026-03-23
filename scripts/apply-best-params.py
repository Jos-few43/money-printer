#!/usr/bin/env python3
"""
Apply optimized hyperopt parameters to strategy configurations.

Usage:
    python3 scripts/apply-best-params.py <strategy_name> [date_suffix]

Example:
    python3 scripts/apply-best-params.py BollingerBounceStrategy 20260323
"""

import json
import sys
from pathlib import Path
from datetime import datetime

BASE_DIR = Path("/var/home/yish/money-printer")
RESULTS_DIR = BASE_DIR / "user_data" / "hyperopt_results"
CONFIG_DIR = BASE_DIR / "config" / "strategies"


def load_best_params(strategy: str, date_suffix: str | None = None):
    """Load best parameters from hyperopt results."""
    strategy_dir = RESULTS_DIR / strategy

    if not strategy_dir.exists():
        print(f"No results found for {strategy}")
        return None

    if date_suffix:
        params_file = strategy_dir / f"best_params_{date_suffix}.json"
    else:
        # Find most recent
        params_files = sorted(strategy_dir.glob("best_params_*.json"))
        if not params_files:
            print(f"No params files found for {strategy}")
            return None
        params_file = params_files[-1]

    with open(params_file) as f:
        return json.load(f)


def create_strategy_config(strategy: str, params: dict):
    """Create strategy-specific config with optimized parameters."""
    config = {
        "strategy": strategy,
        "optimized_at": datetime.now().isoformat(),
        "params": {},
    }

    # Extract buy/sell params
    buy_params = params.get("params", {}).get("buy", {})
    sell_params = params.get("params", {}).get("sell", {})

    # Build params dict
    for key, value in buy_params.items():
        config["params"][f"buy_{key}"] = value
    for key, value in sell_params.items():
        config["params"][f"sell_{key}"] = value

    return config


def main():
    if len(sys.argv) < 2:
        print(
            "Usage: python3 scripts/apply-best-params.py <strategy_name> [date_suffix]"
        )
        sys.exit(1)

    strategy = sys.argv[1]
    date_suffix = sys.argv[2] if len(sys.argv) > 2 else None

    print(f"Loading optimized params for {strategy}...")

    params = load_best_params(strategy, date_suffix)
    if not params:
        sys.exit(1)

    print(f"\nFound optimization results:")
    print(f"  Total profit: {params.get('total_profit', 'N/A')}")
    print(f"  Win rate: {params.get('win_rate', 'N/A')}")
    print(f"  Profit factor: {params.get('profit_factor', 'N/A')}")

    config = create_strategy_config(strategy, params)

    # Save config
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    config_file = CONFIG_DIR / f"{strategy.lower()}_optimized.json"

    with open(config_file, "w") as f:
        json.dump(config, f, indent=2)

    print(f"\nConfig saved to: {config_file}")
    print("\nTo use in live trading, update your run script to include:")
    print(f"  --config {config_file}")


if __name__ == "__main__":
    main()
