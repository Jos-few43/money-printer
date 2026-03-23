"""Wallet integration package."""

from wallet_integration.trust_wallet import (
    TrustWalletConnector,
    MultiChainStakingTracker,
    YieldAggregator,
    RebalancingEngine,
    StakingPosition,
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
