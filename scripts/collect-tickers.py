#!/usr/bin/env python3
import argparse
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from arbitrage.ticker_collector import TickerCollector


def main():
    parser = argparse.ArgumentParser(
        description="Collect ticker snapshots for arbitrage/backtesting"
    )
    parser.add_argument(
        "--exchanges",
        "-e",
        nargs="+",
        default=["coinbase"],
        help="Exchanges to collect from",
    )
    parser.add_argument(
        "--db",
        "-d",
        default="arbitrage/ticker_data.db",
        help="SQLite database path",
    )
    parser.add_argument(
        "--interval",
        "-i",
        type=int,
        default=60,
        help="Seconds between snapshots",
    )
    parser.add_argument(
        "--batch", "-b", type=int, default=100, help="Snapshots per flush"
    )
    parser.add_argument(
        "--pairs", "-p", nargs="+", help="Override default pairs"
    )
    parser.add_argument("--verbose", "-v", action="store_true")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    collector = TickerCollector(
        exchanges=args.exchanges,
        db_path=args.db,
        interval=args.interval,
        batch_size=args.batch,
    )
    if args.pairs:
        collector.PAIRS = args.pairs

    collector.collect()


if __name__ == "__main__":
    main()
