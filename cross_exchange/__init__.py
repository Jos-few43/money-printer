"""
Cross-Exchange Arbitrage Package

Multi-exchange arbitrage detection and analysis.

Modules:
    arbitrage: Simple, triangular, and latency arbitrage detection

Usage:
    from cross_exchange import CrossExchangeArbitrage

    arb = CrossExchangeArbitrage()
    arb.update_price("kraken", "BTC/USD", bid=50000, ask=50100)
    arb.update_price("binance", "BTC/USD", bid=50200, ask=50300)
    opportunities = arb.find_simple_arbitrage("BTC/USD")
"""

from cross_exchange.arbitrage import (
    CrossExchangeArbitrage,
    LatencyArbitrageDetector,
    ArbitrageOpportunity,
    TriangularArbPath,
    PriceSnapshot,
)

__all__ = [
    "CrossExchangeArbitrage",
    "LatencyArbitrageDetector",
    "ArbitrageOpportunity",
    "TriangularArbPath",
    "PriceSnapshot",
]
