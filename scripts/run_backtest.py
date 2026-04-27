#!/usr/bin/env python3
"""
Multi-Year Backtest Runner

Run comprehensive backtests across multiple years and market conditions.
Generates performance reports and compares strategies.

Usage:
    python scripts/run_backtest.py --strategy BollingerBounceStrategy --years 3
    python scripts/run_backtest.py --strategy all --years 5 --export
"""

import argparse
import json
import logging
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


def parse_args():
    """Parse command line arguments."""
    parser = argparse.ArgumentParser(
        description="Run multi-year backtests on trading strategies"
    )
    parser.add_argument(
        "--strategy",
        type=str,
        required=True,
        help="Strategy name or 'all' for all strategies",
    )
    parser.add_argument(
        "--years",
        type=int,
        default=3,
        help="Number of years to backtest (default: 3)",
    )
    parser.add_argument(
        "--exchange",
        type=str,
        default="kraken",
        help="Exchange to use (default: kraken)",
    )
    parser.add_argument(
        "--timeframe",
        type=str,
        default="15m",
        help="Timeframe (default: 15m)",
    )
    parser.add_argument(
        "--stake",
        type=float,
        default=100,
        help="Stake amount in quote currency (default: 100)",
    )
    parser.add_argument(
        "--export",
        action="store_true",
        help="Export results to JSON and CSV",
    )
    parser.add_argument(
        "--output-dir",
        type=str,
        default="backtest_results",
        help="Output directory for results",
    )
    parser.add_argument(
        "--timerange",
        type=str,
        help="Custom timerange (YYYYMMDD-YYYYMMDD), overrides --years",
    )
    parser.add_argument(
        "--fee",
        type=float,
        default=0.001,
        help="Trading fee as decimal (default: 0.001 = 0.1%)",
    )
    return parser.parse_args()


def get_timerange(years: int) -> str:
    """Generate timerange string for freqtrade."""
    end_date = datetime.utcnow()
    start_date = end_date - timedelta(days=365 * years)
    return f"{start_date.strftime('%Y%m%d')}-{end_date.strftime('%Y%m%d')}"


def get_strategy_path(strategy_name: str) -> Optional[Path]:
    """Find strategy file path."""
    strategies_dir = Path(__file__).parent.parent / "strategies" / "crypto"
    strategy_file = strategies_dir / f"{strategy_name}.py"
    if strategy_file.exists():
        return strategy_file
    return None


def get_available_strategies() -> list[str]:
    """Get list of available strategy names."""
    strategies_dir = Path(__file__).parent.parent / "strategies" / "crypto"
    strategies = []
    for f in strategies_dir.glob("*.py"):
        if not f.name.startswith("_") and f.name != "__init__.py":
            strategies.append(f.stem)
    return sorted(strategies)


def create_config(strategy: str, args) -> dict:
    """Create backtest configuration."""
    return {
        "strategy": strategy,
        "timeframe": args.timeframe,
        "exchange": {
            "name": args.exchange,
            "pair_whitelist": ["BTC/EUR", "ETH/EUR", "ADA/EUR"],
        },
        "stake_currency": "EUR",
        "stake_amount": args.stake,
        "dry_run_wallet": args.stake * 10,  # 10x stake for dry run
        "fee": args.fee,
        "max_open_trades": 3,
        "trailing_stop": True,
        "trailing_stop_positive": 0.02,
        "trailing_stop_positive_offset": 0.03,
    }


def run_backtest(strategy: str, timerange: str, args) -> Optional[dict]:
    """Run backtest for a strategy."""
    logger.info("Running backtest for %s (%s)", strategy, timerange)

    strategy_path = get_strategy_path(strategy)
    if not strategy_path:
        logger.error("Strategy not found: %s", strategy)
        return None

    # Create temp config file
    config = create_config(strategy, args)
    config_file = Path(f"/tmp/backtest_config_{strategy}.json")
    config_file.write_text(json.dumps(config, indent=2))

    cmd = [
        "freqtrade",
        "backtesting",
        "--config",
        str(config_file),
        "--strategy",
        strategy,
        "--timeframe",
        args.timeframe,
        "--timerange",
        timerange,
        "--export",
        "trades",
        "--export-filename",
        f"/tmp/backtest_{strategy}",
    ]

    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=3600,  # 1 hour timeout
        )

        if result.returncode != 0:
            logger.error("Backtest failed for %s: %s", strategy, result.stderr)
            return None

        # Parse results from output
        return parse_backtest_output(result.stdout, strategy)
    except subprocess.TimeoutExpired:
        logger.error("Backtest timeout for %s", strategy)
        return None
    except Exception as e:
        logger.error("Backtest error for %s: %s", strategy, e)
        return None
    finally:
        # Cleanup
        config_file.unlink(missing_ok=True)


def parse_backtest_output(output: str, strategy: str) -> dict:
    """Parse freqtrade backtest output."""
    result = {
        "strategy": strategy,
        "total_trades": 0,
        "winning_trades": 0,
        "losing_trades": 0,
        "profit_pct": 0.0,
        "profit_eur": 0.0,
        "avg_trade_pct": 0.0,
        "max_drawdown_pct": 0.0,
        "sharpe_ratio": 0.0,
        "sortino_ratio": 0.0,
    }

    for line in output.split("\n"):
        if "Total trades" in line:
            try:
                result["total_trades"] = int(line.split(":")[-1].strip())
            except:
                pass
        elif "Winning trades" in line:
            try:
                result["winning_trades"] = int(line.split(":")[-1].strip())
            except:
                pass
        elif "Losing trades" in line:
            try:
                result["losing_trades"] = int(line.split(":")[-1].strip())
            except:
                pass
        elif "Total profit" in line and "%" in line:
            try:
                pct_str = line.split("%")[0].split()[-1]
                result["profit_pct"] = float(pct_str)
            except:
                pass
        elif "Max drawdown" in line and "%" in line:
            try:
                pct_str = line.split("%")[0].split()[-1]
                result["max_drawdown_pct"] = float(pct_str)
            except:
                pass
        elif "Sharpe ratio" in line:
            try:
                result["sharpe_ratio"] = float(line.split(":")[-1].strip())
            except:
                pass
        elif "Sortino ratio" in line:
            try:
                result["sortino_ratio"] = float(line.split(":")[-1].strip())
            except:
                pass

    # Calculate derived metrics
    if result["total_trades"] > 0:
        result["win_rate"] = (
            result["winning_trades"] / result["total_trades"] * 100
        )
        result["avg_trade_pct"] = result["profit_pct"] / result["total_trades"]
    else:
        result["win_rate"] = 0.0
        result["avg_trade_pct"] = 0.0

    return result


def export_results(results: list[dict], output_dir: str, timerange: str):
    """Export results to files."""
    output_path = Path(output_dir)
    output_path.mkdir(exist_ok=True)

    timestamp = datetime.utcnow().strftime("%Y%m%d_%H%M%S")

    # JSON export
    json_file = output_path / f"backtest_{timerange}_{timestamp}.json"
    json_file.write_text(json.dumps(results, indent=2))
    logger.info("Results exported to %s", json_file)

    # CSV export
    csv_file = output_path / f"backtest_{timerange}_{timestamp}.csv"
    if results:
        import csv

        with open(csv_file, "w", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=results[0].keys())
            writer.writeheader()
            writer.writerows(results)
        logger.info("Results exported to %s", csv_file)


def print_summary(results: list[dict]):
    """Print formatted results summary."""
    print("\n" + "=" * 80)
    print("BACKTEST RESULTS SUMMARY")
    print("=" * 80)

    for result in results:
        print(f"\n📊 {result['strategy']}")
        print("-" * 40)
        print(f"  Total Trades:     {result['total_trades']}")
        print(f"  Win Rate:         {result['win_rate']:.1f}%")
        print(f"  Profit:           {result['profit_pct']:+.2f}%")
        print(f"  Avg Trade:        {result['avg_trade_pct']:+.2f}%")
        print(f"  Max Drawdown:     {result['max_drawdown_pct']:.2f}%")
        print(f"  Sharpe Ratio:     {result['sharpe_ratio']:.2f}")
        print(f"  Sortino Ratio:    {result['sortino_ratio']:.2f}")

    # Best and worst
    if results:
        best = max(results, key=lambda x: x["profit_pct"])
        worst = min(results, key=lambda x: x["profit_pct"])
        print(f"\n🏆 Best: {best['strategy']} ({best['profit_pct']:+.2f}%)")
        print(f"💀 Worst: {worst['strategy']} ({worst['profit_pct']:+.2f}%)")


def main():
    """Main entry point."""
    args = parse_args()

    # Determine timerange
    if args.timerange:
        timerange = args.timerange
    else:
        timerange = get_timerange(args.years)

    logger.info("Backtest timerange: %s", timerange)

    # Determine strategies to test
    if args.strategy.lower() == "all":
        strategies = get_available_strategies()
        logger.info("Testing all %d strategies", len(strategies))
    else:
        strategies = [args.strategy]

    # Run backtests
    results = []
    for strategy in strategies:
        result = run_backtest(strategy, timerange, args)
        if result:
            results.append(result)

    # Print summary
    if results:
        print_summary(results)

        # Export if requested
        if args.export:
            export_results(results, args.output_dir, timerange)

        return 0
    else:
        logger.error("No backtest results generated")
        return 1


if __name__ == "__main__":
    sys.exit(main())
