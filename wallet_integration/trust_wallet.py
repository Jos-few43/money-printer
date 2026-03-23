"""Trust Wallet integration module for multi-chain staking."""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Dict, List, Optional, Any
import json
import logging
import sqlite3
from pathlib import Path

from wallet_integration.chains.cosmos import CosmosStaking
from wallet_integration.chains.polygon import PolygonStaking
from wallet_integration.chains.tron import TronStaking
from wallet_integration.chains.cardano import CardanoStaking
from wallet_integration.chains.solana import SolanaStaking


@dataclass
class StakingPosition:
    """Represents a staking position across any chain."""

    asset: str
    chain: str
    validator: str
    amount: Decimal
    rewards_apy: float
    rewards_accrued: Decimal
    usd_value: float
    last_updated: datetime


class TrustWalletConnector:
    """Connects to Trust Wallet for monitoring and transactions."""

    def __init__(self, config_path: str = "config/trust_wallet.json"):
        self.logger = logging.getLogger(__name__)
        self.config = self._load_config(config_path)
        self.addresses: Dict[str, str] = {}
        self._init_chain_clients()

    def _load_config(self, path: str) -> dict:
        """Load Trust Wallet configuration."""
        with open(path) as f:
            return json.load(f)

    def _init_chain_clients(self):
        """Initialize staking clients for each chain."""
        self.clients = {}
        chains = self.config.get("chains", {})

        if chains.get("cosmos", {}).get("enabled"):
            self.clients["cosmos"] = CosmosStaking()
        if chains.get("polygon", {}).get("enabled"):
            self.clients["polygon"] = PolygonStaking()
        if chains.get("tron", {}).get("enabled"):
            self.clients["tron"] = TronStaking()
        if chains.get("cardano", {}).get("enabled"):
            self.clients["cardano"] = CardanoStaking()
        if chains.get("solana", {}).get("enabled"):
            self.clients["solana"] = SolanaStaking()

    def add_address(self, chain: str, address: str):
        """Add a wallet address for monitoring."""
        self.addresses[chain] = address
        self.logger.info(f"Added {chain} address: {address}")

    def get_all_positions(self) -> List[StakingPosition]:
        """Fetch all staking positions across all chains."""
        positions = []

        for chain, address in self.addresses.items():
            if chain in self.clients:
                try:
                    chain_positions = self.clients[chain].get_staking_positions(address)
                    positions.extend(chain_positions)
                except Exception as e:
                    self.logger.error(f"Error fetching {chain} positions: {e}")

        return positions


class MultiChainStakingTracker:
    """Tracks staking positions across multiple chains."""

    def __init__(self, db_path: str = "user_data/trust_wallet_staking.db"):
        self.db_path = Path(db_path)
        self.logger = logging.getLogger(__name__)
        self._init_db()

    def _init_db(self):
        """Initialize SQLite database for tracking."""
        self.db_path.parent.mkdir(parents=True, exist_ok=True)

        with sqlite3.connect(self.db_path) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS staking_positions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    asset TEXT NOT NULL,
                    chain TEXT NOT NULL,
                    validator TEXT NOT NULL,
                    amount TEXT NOT NULL,
                    rewards_apy REAL NOT NULL,
                    rewards_accrued TEXT NOT NULL,
                    usd_value REAL NOT NULL,
                    last_updated TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    UNIQUE(asset, chain, validator)
                )
            """)

            conn.execute("""
                CREATE TABLE IF NOT EXISTS apy_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    asset TEXT NOT NULL,
                    chain TEXT NOT NULL,
                    validator TEXT NOT NULL,
                    apy REAL NOT NULL,
                    timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)

            conn.execute("""
                CREATE TABLE IF NOT EXISTS rebalancing_proposals (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    proposal_type TEXT NOT NULL,
                    from_validator TEXT,
                    to_validator TEXT,
                    amount TEXT,
                    expected_apy_improvement REAL,
                    status TEXT DEFAULT 'pending',
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    executed_at TIMESTAMP
                )
            """)

    def save_positions(self, positions: List[StakingPosition]):
        """Save positions to database."""
        with sqlite3.connect(self.db_path) as conn:
            for pos in positions:
                conn.execute(
                    """
                    INSERT OR REPLACE INTO staking_positions 
                    (asset, chain, validator, amount, rewards_apy, rewards_accrued, usd_value, last_updated)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                    (
                        pos.asset,
                        pos.chain,
                        pos.validator,
                        str(pos.amount),
                        pos.rewards_apy,
                        str(pos.rewards_accrued),
                        pos.usd_value,
                        pos.last_updated,
                    ),
                )

                conn.execute(
                    """
                    INSERT INTO apy_history (asset, chain, validator, apy)
                    VALUES (?, ?, ?, ?)
                """,
                    (pos.asset, pos.chain, pos.validator, pos.rewards_apy),
                )

    def get_positions(self, chain: Optional[str] = None) -> List[StakingPosition]:
        """Retrieve positions from database."""
        with sqlite3.connect(self.db_path) as conn:
            if chain:
                cursor = conn.execute(
                    "SELECT * FROM staking_positions WHERE chain = ?", (chain,)
                )
            else:
                cursor = conn.execute("SELECT * FROM staking_positions")

            rows = cursor.fetchall()
            positions = []

            for row in rows:
                positions.append(
                    StakingPosition(
                        asset=row[1],
                        chain=row[2],
                        validator=row[3],
                        amount=Decimal(row[4]),
                        rewards_apy=row[5],
                        rewards_accrued=Decimal(row[6]),
                        usd_value=row[7],
                        last_updated=datetime.fromisoformat(row[8]),
                    )
                )

            return positions


class YieldAggregator:
    """Aggregates and compares yields across validators and chains."""

    def __init__(self, db_path: str = "user_data/trust_wallet_staking.db"):
        self.db_path = Path(db_path)
        self.logger = logging.getLogger(__name__)

    def get_current_yields(self) -> Dict[str, List[Dict]]:
        """Get current yields grouped by chain."""
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.execute("""
                SELECT chain, asset, validator, rewards_apy, usd_value
                FROM staking_positions
                ORDER BY chain, rewards_apy DESC
            """)

            results = {}
            for row in cursor.fetchall():
                chain = row[0]
                if chain not in results:
                    results[chain] = []

                results[chain].append(
                    {
                        "asset": row[1],
                        "validator": row[2],
                        "apy": row[3],
                        "usd_value": row[4],
                    }
                )

            return results

    def get_apy_changes(self, hours: int = 24) -> List[Dict]:
        """Get APY changes over time."""
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.execute(
                """
                SELECT asset, chain, validator, apy, timestamp
                FROM apy_history
                WHERE timestamp > datetime('now', '-{} hours')
                ORDER BY asset, chain, validator, timestamp
            """.format(hours)
            )

            return [
                {
                    "asset": row[0],
                    "chain": row[1],
                    "validator": row[2],
                    "apy": row[3],
                    "timestamp": row[4],
                }
                for row in cursor.fetchall()
            ]


class RebalancingEngine:
    """Generates rebalancing proposals based on yield optimization."""

    def __init__(self, config_path: str = "config/trust_wallet.json"):
        with open(config_path) as f:
            self.config = json.load(f)
        self.logger = logging.getLogger(__name__)

    def generate_proposals(self, positions: List[StakingPosition]) -> List[Dict]:
        """Generate rebalancing proposals based on yield differences."""
        proposals = []
        min_threshold = self.config["yield_optimization"]["rebalance_trigger_pct"]

        # Group by chain
        by_chain = {}
        for pos in positions:
            if pos.chain not in by_chain:
                by_chain[pos.chain] = []
            by_chain[pos.chain].append(pos)

        # Check each chain for better opportunities
        for chain, chain_positions in by_chain.items():
            if len(chain_positions) < 2:
                continue

            # Sort by APY
            sorted_positions = sorted(
                chain_positions, key=lambda x: x.rewards_apy, reverse=True
            )
            best = sorted_positions[0]

            for pos in sorted_positions[1:]:
                apy_diff = best.rewards_apy - pos.rewards_apy

                if apy_diff >= min_threshold:
                    proposal = {
                        "type": "redelegate",
                        "chain": chain,
                        "asset": pos.asset,
                        "from_validator": pos.validator,
                        "to_validator": best.validator,
                        "amount": float(pos.amount),
                        "current_apy": pos.rewards_apy,
                        "target_apy": best.rewards_apy,
                        "expected_improvement": apy_diff,
                        "usd_value": pos.usd_value,
                    }
                    proposals.append(proposal)

        return proposals

    def save_proposals(self, proposals: List[Dict]):
        """Save proposals to database for review."""
        db_path = Path("user_data/trust_wallet_staking.db")

        with sqlite3.connect(db_path) as conn:
            for prop in proposals:
                conn.execute(
                    """
                    INSERT INTO rebalancing_proposals 
                    (proposal_type, from_validator, to_validator, amount, expected_apy_improvement)
                    VALUES (?, ?, ?, ?, ?)
                """,
                    (
                        prop["type"],
                        prop["from_validator"],
                        prop["to_validator"],
                        str(prop["amount"]),
                        prop["expected_improvement"],
                    ),
                )

    def get_pending_proposals(self) -> List[Dict]:
        """Get pending proposals for review."""
        db_path = Path("user_data/trust_wallet_staking.db")

        with sqlite3.connect(db_path) as conn:
            cursor = conn.execute("""
                SELECT * FROM rebalancing_proposals
                WHERE status = 'pending'
                ORDER BY created_at DESC
            """)

            columns = [description[0] for description in cursor.description]
            return [dict(zip(columns, row)) for row in cursor.fetchall()]


def setup_logging(verbose: bool = False):
    """Setup logging configuration."""
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(level=level, format="[%(levelname)s] %(message)s")
