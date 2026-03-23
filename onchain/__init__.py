"""
On-Chain Analytics Package

Provides real-time blockchain data for trading signals:
- Whale tracking (>1000 BTC movements)
- Exchange inflow/outflow monitoring
- Funding rate arbitrage
- DEX price feeds (via arbitrage module)
"""

from onchain.whale_tracker import WhaleTracker, WhaleTransaction
from onchain.exchange_flows import ExchangeFlowTracker, ExchangeBalanceTracker
from onchain.funding_arbitrage import (
    FundingArbitrageStrategy,
    FundingRateFetcher,
    FundingRate,
    FundingArbOpportunity,
)
from onchain.signal_provider import OnChainSignal, OnChainSignalProvider

__all__ = [
    "WhaleTracker",
    "WhaleTransaction",
    "ExchangeFlowTracker",
    "ExchangeBalanceTracker",
    "FundingArbitrageStrategy",
    "FundingRateFetcher",
    "FundingRate",
    "FundingArbOpportunity",
    "OnChainSignal",
    "OnChainSignalProvider",
]
