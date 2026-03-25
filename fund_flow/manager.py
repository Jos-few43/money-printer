"""FundFlowManager — unified balance view, threshold evaluation, transfer orchestration."""

import json
import logging
import os
import sqlite3
import sys
import time
from dataclasses import asdict
from datetime import datetime, timezone, timedelta

from .config import (
    FundFlowConfig, load_config, load_wallet_addresses, PROJECT_ROOT
)
from .transfers import (
    TransferProposal, fetch_exchange_balance, get_deposit_address,
    execute_withdrawal, check_withdrawal_capability,
)
from .xmr_wallet import XMRWalletClient, XMRWalletError

logger = logging.getLogger(__name__)

EXCHANGES = ["binanceus", "kraken"]


class FundFlowManager:
    def __init__(self, config: FundFlowConfig | None = None):
        self.config = config or load_config()
        self.wallet_addresses = load_wallet_addresses()

    # ------------------------------------------------------------------
    # Balance aggregation
    # ------------------------------------------------------------------

    def get_all_balances(self) -> dict:
        """Fetch balances from all venues.

        Returns: {
            "exchanges": {"binanceus": {...}, "kraken": {...}},
            "wallets": {"solana": {...}, "cosmos": {...}, ...},
            "total_usdt": float,
        }
        """
        result = {"exchanges": {}, "wallets": {}, "total_usdt": 0.0}

        # Exchange balances
        for exchange_name in EXCHANGES:
            try:
                bal = fetch_exchange_balance(exchange_name)
                result["exchanges"][exchange_name] = bal
                result["total_usdt"] += bal.get("usdt_value", 0)
            except Exception as e:
                logger.warning("Failed to fetch %s balance: %s", exchange_name, e)
                result["exchanges"][exchange_name] = {
                    "free": {}, "total": {}, "usdt_value": 0, "error": str(e)
                }

        # Wallet balances
        result["wallets"] = self._fetch_wallet_balances()
        for chain, data in result["wallets"].items():
            result["total_usdt"] += data.get("usdt_value", 0)

        result["total_usdt"] = round(result["total_usdt"], 2)
        return result

    def _fetch_wallet_balances(self) -> dict:
        """Fetch balances from Trust Wallet chain clients."""
        wallets = {}

        # Add project root to path for wallet_integration module
        if PROJECT_ROOT not in sys.path:
            sys.path.insert(0, PROJECT_ROOT)

        chain_modules = {
            "solana": ("wallet_integration.chains.solana", "SolanaStaking", "SOL"),
            "cosmos": ("wallet_integration.chains.cosmos", "CosmosStaking", "ATOM"),
            "cardano": ("wallet_integration.chains.cardano", "CardanoStaking", "ADA"),
            "tron": ("wallet_integration.chains.tron", "TronStaking", "TRX"),
        }

        for chain, (module_path, class_name, asset) in chain_modules.items():
            address = self.wallet_addresses.get(chain, "")
            if not address:
                continue

            try:
                module = __import__(module_path, fromlist=[class_name])
                client_class = getattr(module, class_name)
                client = client_class()
                positions = client.get_staking_positions(address)

                total_staked = sum(float(p.amount) for p in positions)
                total_rewards = sum(float(p.rewards_accrued) for p in positions)
                avg_apy = (
                    sum(p.rewards_apy for p in positions) / len(positions)
                    if positions else 0
                )

                # Estimate USD value (rough — use CCXT for major assets)
                usdt_value = self._estimate_asset_value(asset, total_staked)

                wallets[chain] = {
                    "asset": asset,
                    "address": address[:12] + "..." + address[-6:],
                    "staked": round(total_staked, 4),
                    "rewards": round(total_rewards, 4),
                    "apy_pct": round(avg_apy, 2),
                    "usdt_value": round(usdt_value, 2),
                    "positions": len(positions),
                }
            except Exception as e:
                logger.warning("Failed to fetch %s wallet: %s", chain, e)
                wallets[chain] = {
                    "asset": asset, "address": address[:12] + "...",
                    "error": str(e), "usdt_value": 0,
                }

        # XMR agentic wallet (via wallet RPC)
        try:
            xmr = XMRWalletClient()
            if xmr.is_available():
                bal = xmr.get_balance()
                xmr_amount = bal["balance_xmr"]
                usdt_value = self._estimate_asset_value("XMR", xmr_amount)
                wallets["xmr"] = {
                    "asset": "XMR",
                    "address": xmr.get_address()[:12] + "...",
                    "staked": 0,
                    "rewards": 0,
                    "apy_pct": 0,
                    "balance": round(xmr_amount, 12),
                    "unlocked": round(bal["unlocked_xmr"], 12),
                    "usdt_value": round(usdt_value, 2),
                    "positions": 0,
                }
            else:
                logger.debug("XMR wallet RPC not available — skipping")
        except Exception as e:
            logger.warning("Failed to fetch XMR wallet: %s", e)

        return wallets

    def _estimate_asset_value(self, asset: str, amount: float) -> float:
        """Estimate USDT value of an asset amount."""
        if amount <= 0:
            return 0.0
        try:
            import ccxt
            exchange = ccxt.binanceus({"enableRateLimit": True})
            ticker = exchange.fetch_ticker(f"{asset}/USDT")
            if ticker and ticker.get("last"):
                return amount * ticker["last"]
        except Exception:
            pass
        return 0.0

    # ------------------------------------------------------------------
    # Weekly profit calculation
    # ------------------------------------------------------------------

    def get_weekly_profit(self) -> float:
        """Calculate total closed trade profit from last 7 days across all DBs."""
        total = 0.0
        db_dir = os.path.join(PROJECT_ROOT, "user_data")
        cutoff = datetime.now(timezone.utc) - timedelta(days=7)
        cutoff_str = cutoff.strftime("%Y-%m-%d %H:%M:%S")

        for f in os.listdir(db_dir):
            if not f.endswith(".sqlite"):
                continue
            db_path = os.path.join(db_dir, f)
            try:
                conn = sqlite3.connect(db_path)
                cursor = conn.execute(
                    "SELECT COALESCE(SUM(close_profit_abs), 0) FROM trades "
                    "WHERE close_date >= ? AND close_date IS NOT NULL",
                    (cutoff_str,),
                )
                row = cursor.fetchone()
                if row:
                    total += float(row[0])
                conn.close()
            except Exception:
                pass

        return round(total, 2)

    # ------------------------------------------------------------------
    # Threshold evaluation
    # ------------------------------------------------------------------

    def evaluate_thresholds(self, balances: dict | None = None) -> list[TransferProposal]:
        """Evaluate all threshold rules and generate transfer proposals."""
        if balances is None:
            balances = self.get_all_balances()

        proposals = []
        t = self.config.thresholds
        ca = self.config.capital_allocation

        # Rule 1: Profit distribution
        weekly_profit = self.get_weekly_profit()
        if weekly_profit > t.min_profit_to_withdraw:
            withdraw_amount = weekly_profit * ca.withdraw_pct / 100
            if withdraw_amount >= 5:  # minimum $5 to bother
                proposals.append(TransferProposal(
                    id=f"profit-wd-{int(time.time())}",
                    type="exchange_to_wallet",
                    source="kraken",
                    destination="trust_wallet",
                    asset="USDT",
                    amount=round(withdraw_amount, 2),
                    amount_usdt=round(withdraw_amount, 2),
                    network="TRC20",
                    destination_address=self.config.withdrawal_destinations.get(
                        "USDT", type("", (), {"address": ""})()
                    ).address,
                    reason=f"Weekly profit ${weekly_profit} → {ca.withdraw_pct}% withdraw",
                ))

        # Rule 2: Exchange balance cap
        for exchange_name, bal in balances.get("exchanges", {}).items():
            usdt_value = bal.get("usdt_value", 0)
            if usdt_value > t.max_exchange_balance_usdt:
                excess = usdt_value - t.max_exchange_balance_usdt
                withdraw = round(excess * 0.5, 2)  # withdraw half the excess
                if withdraw >= 10:
                    proposals.append(TransferProposal(
                        id=f"cap-{exchange_name}-{int(time.time())}",
                        type="exchange_to_wallet",
                        source=exchange_name,
                        destination="trust_wallet",
                        asset="USDT",
                        amount=withdraw,
                        amount_usdt=withdraw,
                        network="TRC20",
                        destination_address="",
                        reason=f"{exchange_name} balance ${usdt_value:.0f} exceeds "
                               f"cap ${t.max_exchange_balance_usdt:.0f}",
                    ))

        # Rule 3: Exchange balance floor
        for exchange_name, bal in balances.get("exchanges", {}).items():
            usdt_value = bal.get("usdt_value", 0)
            if usdt_value < t.min_exchange_balance_usdt and usdt_value > 0:
                deficit = round(t.min_exchange_balance_usdt - usdt_value, 2)
                proposals.append(TransferProposal(
                    id=f"floor-{exchange_name}-{int(time.time())}",
                    type="wallet_to_exchange",
                    source="trust_wallet",
                    destination=exchange_name,
                    asset="USDT",
                    amount=deficit,
                    amount_usdt=deficit,
                    network="TRC20",
                    destination_address="",  # filled by deposit-address lookup
                    reason=f"{exchange_name} balance ${usdt_value:.0f} below "
                           f"floor ${t.min_exchange_balance_usdt:.0f}",
                    status="manual",
                ))

        # Rule 4: Cross-exchange imbalance
        exchange_balances = {
            name: bal.get("usdt_value", 0)
            for name, bal in balances.get("exchanges", {}).items()
            if not bal.get("error")
        }
        if len(exchange_balances) >= 2:
            total = sum(exchange_balances.values())
            if total > 0:
                for name_a, val_a in exchange_balances.items():
                    for name_b, val_b in exchange_balances.items():
                        if name_a >= name_b:
                            continue
                        diff = abs(val_a - val_b)
                        if diff / total * 100 > t.rebalance_trigger_pct:
                            higher = name_a if val_a > val_b else name_b
                            lower = name_b if val_a > val_b else name_a
                            transfer_amount = round(diff * 0.25, 2)  # move 25% of diff
                            if transfer_amount >= 20:
                                proposals.append(TransferProposal(
                                    id=f"rebal-{higher}-{lower}-{int(time.time())}",
                                    type="exchange_to_exchange",
                                    source=higher,
                                    destination=lower,
                                    asset="USDT",
                                    amount=transfer_amount,
                                    amount_usdt=transfer_amount,
                                    network="TRC20",
                                    destination_address="",
                                    reason=f"Imbalance: {higher} ${exchange_balances[higher]:.0f} "
                                           f"vs {lower} ${exchange_balances[lower]:.0f}",
                                ))

        return proposals

    # ------------------------------------------------------------------
    # CLI commands
    # ------------------------------------------------------------------

    def cmd_status(self):
        """Print unified balance dashboard."""
        balances = self.get_all_balances()
        weekly_profit = self.get_weekly_profit()

        print()
        print("=" * 65)
        print("  Fund Flow Dashboard")
        print("=" * 65)
        print()

        # Exchanges
        print("  EXCHANGES")
        print("  " + "-" * 40)
        for name, bal in balances.get("exchanges", {}).items():
            if bal.get("error"):
                print(f"  {name:<14s}  ERROR: {bal['error'][:40]}")
                continue
            usdt = bal.get("usdt_value", 0)
            free = bal.get("free", {})
            # Show top assets
            top = sorted(free.items(), key=lambda x: -x[1])[:5]
            asset_str = "  ".join(f"{a}: {v:.4g}" for a, v in top if v > 0.001)
            print(f"  {name:<14s}  ${usdt:>10,.2f}   ({asset_str})")
        print()

        # Wallets
        print("  WALLETS")
        print("  " + "-" * 40)
        for chain, data in balances.get("wallets", {}).items():
            if data.get("error"):
                print(f"  Trust/{chain:<9s}  ERROR: {data['error'][:40]}")
                continue
            asset = data.get("asset", "?")
            usdt_val = data.get("usdt_value", 0)
            if chain == "xmr":
                bal = data.get("balance", 0)
                unlocked = data.get("unlocked", 0)
                print(f"  XMR/agentic     ${usdt_val:>10,.2f}   "
                      f"(XMR: {bal:.6f} bal, {unlocked:.6f} unlocked)")
            else:
                staked = data.get("staked", 0)
                rewards = data.get("rewards", 0)
                apy = data.get("apy_pct", 0)
                print(f"  Trust/{chain:<9s}  ${usdt_val:>10,.2f}   "
                      f"({asset}: {staked:.2f} staked, {rewards:.4f} rewards, {apy:.1f}% APY)")
        print()

        total = balances.get("total_usdt", 0)
        print(f"  TOTAL           ${total:>10,.2f}")
        print(f"  Weekly Profit   ${weekly_profit:>10,.2f}")
        print()

        # Proposals
        proposals = self.evaluate_thresholds(balances)
        if proposals:
            print("  PROPOSALS (threshold-triggered)")
            print("  " + "-" * 40)
            for p in proposals:
                icon = "!" if p.status == "manual" else ">"
                print(f"  {icon} [{p.type}] {p.reason}")
                print(f"    -> {p.asset} ${p.amount:.2f} from {p.source} to {p.destination}")
            print()
        else:
            print("  No threshold-triggered proposals at this time.")
            print()

    def cmd_rebalance(self, dry_run: bool = True):
        """Evaluate thresholds and execute or display proposals."""
        balances = self.get_all_balances()
        proposals = self.evaluate_thresholds(balances)

        if not proposals:
            print("No rebalancing needed — all thresholds within range.")
            return

        print(f"\n{'DRY RUN — ' if dry_run else ''}Rebalancing Proposals:\n")
        for i, p in enumerate(proposals, 1):
            print(f"  {i}. [{p.type}] {p.reason}")
            print(f"     {p.asset} ${p.amount:.2f}: {p.source} -> {p.destination}")
            if p.status == "manual":
                print(f"     ** MANUAL ACTION REQUIRED **")
            print()

        if dry_run:
            print("Run with --live to execute automated transfers.")
            return

        if not self.config.enabled:
            print("Fund flow is disabled in config. Set enabled: true to execute.")
            return

        if self.config.mode != "execute":
            print(f"Mode is '{self.config.mode}'. Set mode: 'execute' to auto-execute.")
            return

        for p in proposals:
            if p.type == "wallet_to_exchange":
                self._handle_manual_deposit(p)
            elif p.type == "exchange_to_wallet":
                self._handle_exchange_withdrawal(p, balances)
            elif p.type == "exchange_to_exchange":
                self._handle_cross_exchange(p, balances)

    def cmd_withdraw(self, asset: str, amount: float, exchange_name: str,
                     dry_run: bool = True):
        """Manual withdrawal command."""
        dest = self.config.withdrawal_destinations.get(asset)
        if not dest or not dest.address:
            print(f"No withdrawal destination configured for {asset}")
            return

        print(f"\nWithdraw {amount} {asset} from {exchange_name}")
        print(f"  To: {dest.address}")
        print(f"  Network: {dest.network}")

        if dry_run:
            print("\n  DRY RUN — no transfer executed.")
            return

        if self.config.safety.require_confirmation:
            confirm = input("\n  Type YES to confirm: ")
            if confirm != "YES":
                print("  Cancelled.")
                return

        result = execute_withdrawal(
            exchange_name, asset, amount, dest.address,
            network=dest.network, config=self.config,
        )
        if result.success:
            print(f"  Withdrawal executed. TX: {result.tx_id}")
        else:
            print(f"  FAILED: {result.error}")

    def cmd_deposit_address(self, exchange_name: str, asset: str):
        """Show deposit address for an asset on an exchange."""
        try:
            info = get_deposit_address(exchange_name, asset)
            print(f"\nDeposit {asset} to {exchange_name}:")
            print(f"  Address: {info['address']}")
            if info.get("tag"):
                print(f"  Tag/Memo: {info['tag']}")
            print(f"  Network: {info['network']}")
        except Exception as e:
            print(f"Failed to get deposit address: {e}")

    def cmd_history(self):
        """Show transfer history from log."""
        log_path = self.config.log_path
        if not os.path.exists(log_path):
            print("No transfer history found.")
            return

        with open(log_path) as f:
            entries = json.load(f)

        if not entries:
            print("No transfers logged.")
            return

        print(f"\nTransfer History ({len(entries)} entries):\n")
        for entry in entries[-20:]:  # show last 20
            ts = datetime.fromtimestamp(entry.get("timestamp", 0)).strftime("%Y-%m-%d %H:%M")
            print(f"  {ts}  {entry.get('type', '?'):<12s}  "
                  f"{entry.get('asset', '?')} {entry.get('amount', 0):.4f}  "
                  f"{entry.get('exchange', '?')} -> {entry.get('address', '?')[:16]}...  "
                  f"{entry.get('status', '?')}")

    # ------------------------------------------------------------------
    # Execution helpers
    # ------------------------------------------------------------------

    def _handle_manual_deposit(self, proposal: TransferProposal):
        """Generate deposit instructions for wallet→exchange transfers."""
        print(f"\n  MANUAL DEPOSIT NEEDED: {proposal.reason}")
        try:
            info = get_deposit_address(proposal.destination, proposal.asset)
            print(f"  Send {proposal.amount} {proposal.asset} to:")
            print(f"    Address: {info['address']}")
            if info.get("tag"):
                print(f"    Tag/Memo: {info['tag']}")
            print(f"    Network: {info['network']}")
        except Exception as e:
            print(f"  Could not fetch deposit address: {e}")

    def _handle_exchange_withdrawal(self, proposal: TransferProposal,
                                    balances: dict):
        """Execute exchange→wallet withdrawal."""
        dest = self.config.withdrawal_destinations.get(proposal.asset)
        if not dest or not dest.address:
            print(f"  No destination address for {proposal.asset} — skipping")
            return

        amount = min(proposal.amount,
                     self.config.safety.max_single_withdrawal_usdt)

        if self.config.safety.require_confirmation:
            print(f"\n  WITHDRAW {amount} {proposal.asset} from {proposal.source}")
            print(f"  To: {dest.address}")
            confirm = input("  Type YES to confirm: ")
            if confirm != "YES":
                print("  Skipped.")
                return

        result = execute_withdrawal(
            proposal.source, proposal.asset, amount, dest.address,
            network=dest.network, config=self.config,
        )
        if result.success:
            print(f"  Executed. TX: {result.tx_id}")
        else:
            print(f"  FAILED: {result.error}")

    def _handle_cross_exchange(self, proposal: TransferProposal,
                               balances: dict):
        """Handle exchange→exchange transfer (withdraw from A, deposit to B)."""
        try:
            deposit_info = get_deposit_address(
                proposal.destination, proposal.asset
            )
        except Exception as e:
            print(f"  Cannot get deposit address for {proposal.destination}: {e}")
            return

        amount = min(proposal.amount,
                     self.config.safety.max_single_withdrawal_usdt)

        if self.config.safety.require_confirmation:
            print(f"\n  CROSS-EXCHANGE: {amount} {proposal.asset}")
            print(f"  From: {proposal.source}")
            print(f"  To: {proposal.destination} ({deposit_info['address'][:20]}...)")
            confirm = input("  Type YES to confirm: ")
            if confirm != "YES":
                print("  Skipped.")
                return

        result = execute_withdrawal(
            proposal.source, proposal.asset, amount,
            deposit_info["address"],
            network=deposit_info.get("network", ""),
            tag=deposit_info.get("tag", ""),
            config=self.config,
        )
        if result.success:
            print(f"  Withdrawal initiated. TX: {result.tx_id}")
            print(f"  Monitor {proposal.destination} for incoming deposit.")
        else:
            print(f"  FAILED: {result.error}")
