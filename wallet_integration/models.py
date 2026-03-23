"""Data models for wallet integration."""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal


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
