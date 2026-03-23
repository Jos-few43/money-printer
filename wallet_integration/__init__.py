"""Wallet integration package."""

from wallet_integration.models import StakingPosition
from wallet_integration.trust_wallet import (
    TrustWalletConnector,
    MultiChainStakingTracker,
    YieldAggregator,
    RebalancingEngine,
    setup_logging,
)

__all__ = [
    "TrustWalletConnector",
    "MultiChainStakingTracker",
    "YieldAggregator",
    "RebalancingEngine",
    "StakingPosition",
    "setup_logging",
]
