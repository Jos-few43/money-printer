#!/usr/bin/env python3
"""CLI tool for checking Trust Wallet staking positions."""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from wallet_integration.trust_wallet import (
    TrustWalletConnector,
    MultiChainStakingTracker,
    YieldAggregator,
    RebalancingEngine,
    setup_logging,
)


def check_positions(args):
    """Check all staking positions."""
    setup_logging(args.verbose)

    connector = TrustWalletConnector()
    tracker = MultiChainStakingTracker()

    # Add addresses from config or command line
    if args.addresses:
        for chain_addr in args.addresses:
            chain, address = chain_addr.split(":")
            connector.add_address(chain, address)
    else:
        addresses_file = Path("config/trust_wallet_addresses.json")
        if addresses_file.exists():
            with open(addresses_file) as f:
                addr_config = json.load(f)
                for chain, address in addr_config.get("addresses", {}).items():
                    connector.add_address(chain, address)

    # Fetch positions
    positions = connector.get_all_positions()

    if not positions:
        print("No staking positions found.")
        return

    # Save to database
    tracker.save_positions(positions)

    # Display
    print(f"\n{'=' * 80}")
    print(f"STAKING POSITIONS ({len(positions)} found)")
    print(f"{'=' * 80}\n")

    total_value = 0
    for pos in positions:
        print(f"Chain: {pos.chain.upper()}")
        print(f"  Asset: {pos.asset}")
        print(f"  Amount: {float(pos.amount):,.4f}")
        print(f"  Validator: {pos.validator[:20]}...")
        print(f"  APY: {pos.rewards_apy:.2f}%")
        print(f"  Rewards: {float(pos.rewards_accrued):,.4f}")
        print(f"  USD Value: ${pos.usd_value:,.2f}")
        print()
        total_value += pos.usd_value

    print(f"{'=' * 80}")
    print(f"Total USD Value: ${total_value:,.2f}")
    print(f"{'=' * 80}\n")


def check_yields(args):
    """Check current yields across chains."""
    aggregator = YieldAggregator()
    yields = aggregator.get_current_yields()

    print(f"\n{'=' * 80}")
    print("CURRENT YIELDS BY CHAIN")
    print(f"{'=' * 80}\n")

    for chain, positions in yields.items():
        print(f"{chain.upper()}:")
        for pos in positions:
            print(
                f"  {pos['asset']}: {pos['apy']:.2f}% APY (${pos['usd_value']:,.2f})"
            )
            print(f"    Validator: {pos['validator'][:30]}...")
        print()


def generate_proposals(args):
    """Generate rebalancing proposals."""
    tracker = MultiChainStakingTracker()
    engine = RebalancingEngine()

    positions = tracker.get_positions()

    if not positions:
        print("No positions found. Run 'check' first.")
        return

    proposals = engine.generate_proposals(positions)

    if not proposals:
        print("No rebalancing opportunities found.")
        return

    print(f"\n{'=' * 80}")
    print(f"REBALANCING PROPOSALS ({len(proposals)} found)")
    print(f"{'=' * 80}\n")

    for i, prop in enumerate(proposals, 1):
        print(f"{i}. {prop['type'].upper()} on {prop['chain'].upper()}")
        print(f"   Asset: {prop['asset']}")
        print(f"   From: {prop['from_validator'][:30]}...")
        print(f"   To: {prop['to_validator'][:30]}...")
        print(f"   Amount: {prop['amount']:,.4f} (${prop['usd_value']:,.2f})")
        print(f"   Current APY: {prop['current_apy']:.2f}%")
        print(f"   Target APY: {prop['target_apy']:.2f}%")
        print(f"   Improvement: +{prop['expected_improvement']:.2f}%")
        print()

    if args.save:
        engine.save_proposals(proposals)
        print("Proposals saved to database for review.")

    print(f"{'=' * 80}\n")


def pending_proposals(args):
    """Show pending proposals."""
    engine = RebalancingEngine()
    proposals = engine.get_pending_proposals()

    if not proposals:
        print("No pending proposals.")
        return

    print(f"\n{'=' * 80}")
    print(f"PENDING PROPOSALS ({len(proposals)})")
    print(f"{'=' * 80}\n")

    for prop in proposals:
        print(f"ID: {prop['id']}")
        print(f"  Type: {prop['proposal_type']}")
        print(f"  From: {prop['from_validator']}")
        print(f"  To: {prop['to_validator']}")
        print(f"  Amount: {prop['amount']}")
        print(
            f"  Expected Improvement: {prop['expected_apy_improvement']:.2f}%"
        )
        print(f"  Created: {prop['created_at']}")
        print()


def main():
    parser = argparse.ArgumentParser(
        description="Trust Wallet Staking Monitor"
    )
    parser.add_argument(
        "-v", "--verbose", action="store_true", help="Enable verbose logging"
    )

    subparsers = parser.add_subparsers(dest="command", help="Commands")

    # Check command
    check_parser = subparsers.add_parser(
        "check", help="Check all staking positions"
    )
    check_parser.add_argument(
        "-a",
        "--addresses",
        nargs="+",
        help="Addresses to check (format: chain:address)",
    )

    # Yields command
    subparsers.add_parser("yields", help="Show current yields by chain")

    # Proposals command
    proposals_parser = subparsers.add_parser(
        "proposals", help="Generate rebalancing proposals"
    )
    proposals_parser.add_argument(
        "-s", "--save", action="store_true", help="Save proposals to database"
    )

    # Pending command
    subparsers.add_parser("pending", help="Show pending proposals")

    args = parser.parse_args()

    if not args.command:
        parser.print_help()
        sys.exit(1)

    if args.command == "check":
        check_positions(args)
    elif args.command == "yields":
        check_yields(args)
    elif args.command == "proposals":
        generate_proposals(args)
    elif args.command == "pending":
        pending_proposals(args)


if __name__ == "__main__":
    main()
