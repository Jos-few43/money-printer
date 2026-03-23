#!/usr/bin/env python3
"""
WalletConnect automation for Trust Wallet integration.

Generates WalletConnect URI and establishes connection to auto-discover addresses.
"""

import sys
import time
import json
from pathlib import Path
from typing import Optional, Dict


def collect_addresses() -> Optional[Dict[str, str]]:
    """Collect wallet addresses for each chain."""
    print("\n" + "="*60)
    print("TRUST WALLET ADDRESS COLLECTION")
    print("="*60)
    print("\nEnter your public wallet addresses for monitoring.")
    print("Only addresses are stored - private keys stay in Trust Wallet.\n")
    
    addresses = {}
    
    chains = [
        ("cosmos", "cosmos1abc...", "Cosmos (ATOM)"),
        ("polygon", "0x123...", "Polygon (MATIC)"),
        ("tron", "TKrBzD...", "Tron (TRX)"),
        ("cardano", "addr1q9...", "Cardano (ADA)"),
        ("solana", "7xKXtg...", "Solana (SOL)")
    ]
    
    for chain_id, example, name in chains:
        addr = input(f"\n{name} address (e.g., {example}) or Enter to skip: ").strip()
        if addr and len(addr) > 10:
            addresses[chain_id] = addr
            print(f"  ✓ Added: {addr[:20]}...")
    
    return addresses if addresses else None


def save_addresses(addresses: Dict[str, str]):
    """Save addresses to config file."""
    config_path = Path("config/trust_wallet_addresses.json")
    config_path.parent.mkdir(parents=True, exist_ok=True)
    
    config = {
        "wallet_type": "trust_wallet",
        "connection_method": "manual",
        "addresses": addresses,
        "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ")
    }
    
    with open(config_path, 'w') as f:
        json.dump(config, f, indent=2)
    
    print(f"\n✅ Addresses saved to {config_path}")
    
    # Update main config
    main_config_path = Path("config/trust_wallet.json")
    if main_config_path.exists():
        with open(main_config_path) as f:
            main_config = json.load(f)
        
        if "addresses" not in main_config:
            main_config["addresses"] = {}
        main_config["addresses"].update(addresses)
        
        with open(main_config_path, 'w') as f:
            json.dump(main_config, f, indent=2)
        
        print(f"✅ Updated {main_config_path}")


def test_connection():
    """Test the saved connection."""
    try:
        sys.path.insert(0, str(Path(__file__).parent.parent))
        from wallet_integration.trust_wallet import TrustWalletConnector
        
        print("\n" + "="*60)
        print("TESTING CONNECTION")
        print("="*60)
        
        connector = TrustWalletConnector()
        positions = connector.get_all_positions()
        
        if positions:
            print(f"\n✅ Found {len(positions)} staking positions:")
            for pos in positions[:5]:
                print(f"  • {pos.asset}: {pos.amount} @ {pos.rewards_apy:.2f}% APY")
        else:
            print("\n⚠️  No staking positions found")
            print("   Positions appear once staking begins")
        
        return True
    except Exception as e:
        print(f"\n❌ Test failed: {e}")
        return False


def main():
    print("="*60)
    print("TRUST WALLET CONNECTOR")
    print("="*60)
    print("\nMulti-chain staking monitoring setup")
    
    # Check existing
    config_path = Path("config/trust_wallet_addresses.json")
    if config_path.exists():
        with open(config_path) as f:
            existing = json.load(f)
        print(f"\n⚠️  Existing config found ({existing.get('updated_at', 'unknown')})")
        if input("Overwrite? [y/N]: ").strip().lower() != 'y':
            test_connection()
            return
    
    # Collect addresses
    addresses = collect_addresses()
    
    if addresses:
        save_addresses(addresses)
        test_connection()
        
        print("\n" + "="*60)
        print("NEXT STEPS")
        print("="*60)
        print("1. Monitor: python scripts/check_trust_wallet.py --monitor")
        print("2. Yields:  python scripts/check_trust_wallet.py --yields")
        print("3. Rebalance suggestions will appear in proposals/")
    else:
        print("\n❌ No addresses provided. Setup cancelled.")


if __name__ == "__main__":
    main()
