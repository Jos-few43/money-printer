"""
Monte Carlo Simulation Module

Risk assessment and strategy evaluation through simulation.

Features:
- Portfolio return simulation with various distributions
- Drawdown probability estimation
- VaR (Value at Risk) calculation
- Strategy performance simulation
- Confidence intervals for projections

Usage:
    from monte_carlo.simulator import MonteCarloSimulator

    sim = MonteCarloSimulator()
    results = sim.simulate_portfolio(
        initial_value=10000,
        expected_return=0.001,
        volatility=0.02,
        days=252,
        n_sims=10000
    )
    print(f"95% VaR: {results['var_95']:.2f}")
"""

import logging
from dataclasses import dataclass
from typing import Optional

import numpy as np

logger = logging.getLogger(__name__)


@dataclass
class SimulationResult:
    """Monte Carlo simulation results."""

    final_values: np.ndarray
    max_drawdowns: np.ndarray
    total_returns: np.ndarray
    sharpe_ratios: np.ndarray
    var_95: float
    var_99: float
    cvar_95: float  # Conditional VaR
    probability_of_profit: float
    probability_of_drawdown_10pct: float
    probability_of_drawdown_20pct: float
    median_final_value: float
    confidence_interval_95: tuple


@dataclass
class GARCHParameters:
    """GARCH(1,1) parameters."""

    omega: float  # Long-run variance
    alpha: float  # ARCH parameter
    beta: float  # GARCH parameter
    persistence: float  # alpha + beta


class MonteCarloSimulator:
    """Monte Carlo simulation for risk assessment."""

    def __init__(self, random_seed: Optional[int] = None):
        """Initialize simulator.

        Args:
            random_seed: Seed for reproducibility
        """
        if random_seed:
            np.random.seed(random_seed)

    def simulate_portfolio(
        self,
        initial_value: float,
        expected_return: float,
        volatility: float,
        days: int = 252,
        n_sims: int = 10000,
        distribution: str = "normal",
    ) -> SimulationResult:
        """Run portfolio Monte Carlo simulation.

        Args:
            initial_value: Starting portfolio value
            expected_return: Daily expected return
            volatility: Daily volatility
            days: Simulation horizon in days
            n_sims: Number of simulations
            distribution: "normal" or "t" (Student's t)

        Returns:
            SimulationResult with statistics
        """
        # Generate random returns
        if distribution == "normal":
            returns = np.random.normal(
                expected_return, volatility, (n_sims, days)
            )
        elif distribution == "t":
            # Student's t with 5 degrees of freedom (fat tails)
            returns = expected_return + volatility * np.random.standard_t(
                df=5, size=(n_sims, days)
            )
        else:
            raise ValueError(f"Unknown distribution: {distribution}")

        # Calculate portfolio values
        cumulative_returns = np.cumprod(1 + returns, axis=1)
        portfolio_values = initial_value * cumulative_returns

        # Calculate metrics for each simulation
        final_values = portfolio_values[:, -1]
        total_returns = (final_values - initial_value) / initial_value

        # Max drawdown for each path
        max_drawdowns = np.array(
            [self._calculate_max_drawdown(path) for path in portfolio_values]
        )

        # Sharpe ratios (annualized)
        sharpe_ratios = np.array(
            [
                (
                    (np.mean(returns[i]) * 252)
                    / (np.std(returns[i]) * np.sqrt(252))
                    if np.std(returns[i]) > 0
                    else 0
                )
                for i in range(n_sims)
            ]
        )

        # VaR and CVaR
        var_95 = np.percentile(final_values, 5)
        var_99 = np.percentile(final_values, 1)
        cvar_95 = np.mean(final_values[final_values <= var_95])

        # Probabilities
        prob_profit = np.mean(final_values > initial_value)
        prob_dd_10 = np.mean(max_drawdowns > 0.10)
        prob_dd_20 = np.mean(max_drawdowns > 0.20)

        return SimulationResult(
            final_values=final_values,
            max_drawdowns=max_drawdowns,
            total_returns=total_returns,
            sharpe_ratios=sharpe_ratios,
            var_95=float(var_95),
            var_99=float(var_99),
            cvar_95=float(cvar_95),
            probability_of_profit=float(prob_profit),
            probability_of_drawdown_10pct=float(prob_dd_10),
            probability_of_drawdown_20pct=float(prob_dd_20),
            median_final_value=float(np.median(final_values)),
            confidence_interval_95=(
                float(np.percentile(final_values, 2.5)),
                float(np.percentile(final_values, 97.5)),
            ),
        )

    def _calculate_max_drawdown(self, equity_curve: np.ndarray) -> float:
        """Calculate max drawdown for a single path."""
        running_max = np.maximum.accumulate(equity_curve)
        drawdown = (running_max - equity_curve) / running_max
        return np.max(drawdown)

    def simulate_strategy(
        self,
        win_rate: float,
        avg_win: float,
        avg_loss: float,
        trades_per_month: int = 10,
        months: int = 12,
        n_sims: int = 10000,
    ) -> dict:
        """Simulate strategy performance.

        Args:
            win_rate: Probability of winning trade
            avg_win: Average win amount
            avg_loss: Average loss amount (positive number)
            trades_per_month: Number of trades per month
            months: Simulation horizon
            n_sims: Number of simulations

        Returns:
            Simulation statistics
        """
        n_trades = trades_per_month * months

        results = []
        for _ in range(n_sims):
            # Generate trade outcomes
            wins = np.random.random(n_trades) < win_rate
            trades = np.where(wins, avg_win, -avg_loss)
            cumulative_pnl = np.cumsum(trades)
            final_pnl = cumulative_pnl[-1]
            max_dd = self._calculate_max_drawdown_from_pnl(cumulative_pnl)

            results.append(
                {
                    "final_pnl": final_pnl,
                    "max_drawdown": max_dd,
                    "profit_factor": (
                        abs(np.sum(trades[trades > 0]))
                        / abs(np.sum(trades[trades < 0]))
                        if np.sum(trades[trades < 0]) != 0
                        else float("inf")
                    ),
                }
            )

        final_pnls = [r["final_pnl"] for r in results]
        max_dds = [r["max_drawdown"] for r in results]

        return {
            "probability_profit": np.mean([p > 0 for p in final_pnls]),
            "expected_return": np.mean(final_pnls),
            "median_return": np.median(final_pnls),
            "worst_case": np.percentile(final_pnls, 1),
            "best_case": np.percentile(final_pnls, 99),
            "expected_max_drawdown": np.mean(max_dds),
            "prob_drawdown_20pct": np.mean([d > 0.20 for d in max_dds]),
        }

    def _calculate_max_drawdown_from_pnl(self, pnl_curve: np.ndarray) -> float:
        """Calculate max drawdown from PnL curve."""
        equity = np.cumsum(pnl_curve)
        running_max = np.maximum.accumulate(equity)
        drawdown = (running_max - equity) / (running_max + 1e-10)
        return np.max(drawdown)

    def estimate_position_size(
        self,
        capital: float,
        risk_per_trade: float,
        win_rate: float,
        payoff_ratio: float,
        n_sims: int = 5000,
    ) -> dict:
        """Estimate optimal position size using Kelly Criterion simulation.

        Args:
            capital: Total capital
            risk_per_trade: Risk percentage per trade
            win_rate: Probability of win
            payoff_ratio: Average win / average loss
            n_sims: Number of simulations

        Returns:
            Position sizing recommendations
        """
        # Kelly formula
        kelly = (
            win_rate - ((1 - win_rate) / payoff_ratio)
            if payoff_ratio > 0
            else 0
        )
        kelly = max(0, min(kelly, 0.5))  # Cap at 50%

        # Test different position sizes
        position_sizes = [0.01, 0.02, 0.05, 0.1, 0.15, 0.2, kelly]
        results = []

        for size in position_sizes:
            sim_result = self.simulate_strategy(
                win_rate=win_rate,
                avg_win=payoff_ratio * risk_per_trade * capital,
                avg_loss=risk_per_trade * capital,
                trades_per_month=10,
                months=12,
                n_sims=n_sims // 5,
            )
            results.append(
                {
                    "position_size": size,
                    "prob_profit": sim_result["probability_profit"],
                    "expected_return": sim_result["expected_return"],
                    "expected_drawdown": sim_result["expected_max_drawdown"],
                }
            )

        # Find optimal (highest prob profit with reasonable drawdown)
        valid = [r for r in results if r["expected_drawdown"] < 0.30]
        if valid:
            optimal = max(valid, key=lambda x: x["expected_return"])
        else:
            optimal = min(results, key=lambda x: x["expected_drawdown"])

        return {
            "kelly_criterion": kelly,
            "half_kelly": kelly / 2,
            "quarter_kelly": kelly / 4,
            "optimal_simulated": optimal["position_size"],
            "position_size_comparison": results,
        }


class GARCHModel:
    """GARCH(1,1) volatility model."""

    def __init__(self):
        """Initialize GARCH model."""
        self.params: Optional[GARCHParameters] = None
        self.conditional_variances: Optional[np.ndarray] = None

    def fit(self, returns: np.ndarray) -> GARCHParameters:
        """Fit GARCH(1,1) model to returns.

        Args:
            returns: Array of returns

        Returns:
            Fitted parameters
        """
        # Simple moment-based estimation
        # In practice, use MLE or specialized packages

        returns = np.array(returns)
        squared_returns = returns**2

        # Estimate unconditional variance
        omega = np.var(returns) * 0.1

        # Estimate alpha (ARCH effect) from squared return autocorrelation
        if len(squared_returns) > 1:
            alpha = np.corrcoef(squared_returns[:-1], squared_returns[1:])[
                0, 1
            ]
            alpha = max(0.05, min(0.2, alpha if not np.isnan(alpha) else 0.1))
        else:
            alpha = 0.1

        # Estimate beta (GARCH effect)
        beta = 0.85  # Typical value

        # Ensure stationarity
        if alpha + beta >= 1:
            beta = 0.99 - alpha

        self.params = GARCHParameters(
            omega=float(omega),
            alpha=float(alpha),
            beta=float(beta),
            persistence=float(alpha + beta),
        )

        return self.params

    def forecast_volatility(
        self,
        returns: np.ndarray,
        horizon: int = 1,
    ) -> np.ndarray:
        """Forecast future volatility.

        Args:
            returns: Historical returns
            horizon: Forecast horizon

        Returns:
            Array of forecasted volatilities
        """
        if self.params is None:
            self.fit(returns)

        assert self.params is not None, "GARCH parameters not fitted"

        # Calculate conditional variances
        n = len(returns)
        conditional_vars = np.zeros(n)
        conditional_vars[0] = np.var(returns)

        for t in range(1, n):
            conditional_vars[t] = (
                self.params.omega
                + self.params.alpha * returns[t - 1] ** 2
                + self.params.beta * conditional_vars[t - 1]
            )

        self.conditional_variances = conditional_vars

        # Forecast
        forecasts = np.zeros(horizon)
        last_var = conditional_vars[-1]

        for h in range(horizon):
            if h == 0:
                forecasts[h] = np.sqrt(last_var)
            else:
                # Converge to long-run variance
                assert self.params is not None
                forecasts[h] = np.sqrt(
                    float(self.params.omega / (1 - self.params.persistence))
                )

        return forecasts

    def get_volatility_targeting_position(
        self,
        current_vol: float,
        target_vol: float,
        current_position: float,
    ) -> float:
        """Calculate position size for volatility targeting.

        Args:
            current_vol: Current annualized volatility
            target_vol: Target annualized volatility
            current_position: Current position size

        Returns:
            Adjusted position size
        """
        if current_vol <= 0:
            return current_position

        vol_ratio = target_vol / current_vol
        return current_position * vol_ratio


class StressTestSimulator:
    """Simulate portfolio under stress scenarios."""

    SCENARIOS = {
        "flash_crash": {"return": -0.20, "vol_multiplier": 3.0},
        "bear_market": {
            "return": -0.50,
            "vol_multiplier": 2.0,
            "duration_days": 180,
        },
        "market_crash": {
            "return": -0.80,
            "vol_multiplier": 4.0,
            "duration_days": 30,
        },
        "high_volatility": {"vol_multiplier": 2.5},
        "liquidity_crisis": {
            "spread_multiplier": 5.0,
            "slippage_multiplier": 3.0,
        },
    }

    def run_stress_test(
        self,
        portfolio_value: float,
        positions: dict[str, float],
        scenario: str,
        correlations: Optional[dict] = None,
    ) -> dict:
        """Run stress test scenario.

        Args:
            portfolio_value: Current portfolio value
            positions: Dict of asset -> position size
            scenario: Scenario name
            correlations: Asset correlation matrix

        Returns:
            Stress test results
        """
        if scenario not in self.SCENARIOS:
            raise ValueError(f"Unknown scenario: {scenario}")

        params = self.SCENARIOS[scenario]

        # Simulate scenario impact
        total_impact = 0
        asset_impacts = {}

        for asset, position in positions.items():
            # Apply scenario shock
            shock = params.get("return", -0.10)
            impact = position * shock
            asset_impacts[asset] = impact
            total_impact += impact

        # Calculate new portfolio value
        new_value = portfolio_value + total_impact
        drawdown = (portfolio_value - new_value) / portfolio_value

        return {
            "scenario": scenario,
            "initial_value": portfolio_value,
            "final_value": new_value,
            "total_impact": total_impact,
            "drawdown_pct": drawdown * 100,
            "asset_impacts": asset_impacts,
            "survival": new_value > 0,
            "parameters": params,
        }

    def run_all_scenarios(
        self,
        portfolio_value: float,
        positions: dict[str, float],
    ) -> list[dict]:
        """Run all stress test scenarios."""
        return [
            self.run_stress_test(portfolio_value, positions, scenario)
            for scenario in self.SCENARIOS.keys()
        ]
