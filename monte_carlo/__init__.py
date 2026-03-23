"""
Monte Carlo Simulation Package

Risk assessment and strategy evaluation through simulation.

Modules:
    simulator: Portfolio simulation, GARCH volatility, stress testing

Usage:
    from monte_carlo import MonteCarloSimulator, GARCHModel, StressTestSimulator

    sim = MonteCarloSimulator()
    results = sim.simulate_portfolio(
        initial_value=10000,
        expected_return=0.001,
        volatility=0.02,
        days=252
    )
"""

from monte_carlo.simulator import (
    MonteCarloSimulator,
    GARCHModel,
    StressTestSimulator,
    SimulationResult,
    GARCHParameters,
)

__all__ = [
    "MonteCarloSimulator",
    "GARCHModel",
    "StressTestSimulator",
    "SimulationResult",
    "GARCHParameters",
]
