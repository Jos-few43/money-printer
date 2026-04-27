"""Options strategy risk analysis."""

from dataclasses import dataclass
from typing import Literal

from .strategies import Strategy, StrategyType


@dataclass
class StrategyRisk:
    """Risk analysis for an options strategy."""

    max_profit: float
    max_loss: float
    breakeven_points: list[float]
    probability_of_profit: float | None = None
    risk_reward_ratio: float | None = None

    @property
    def is_defined_risk(self) -> bool:
        """Check if strategy has defined maximum loss."""
        return self.max_loss != float("inf")


class RiskAnalyzer:
    """Analyze risk metrics for options strategies."""

    @staticmethod
    def _payoff_at_expiry(
        strategy: Strategy,
        price: float,
    ) -> float:
        """Calculate strategy payoff at expiration for a given price."""
        total_payoff = 0.0

        for leg in strategy.legs:
            if leg.option_type == "call":
                intrinsic = max(0.0, price - leg.strike)
            else:
                intrinsic = max(0.0, leg.strike - price)

            if leg.direction == "long":
                total_payoff += intrinsic * abs(leg.quantity) * 100
                total_payoff -= leg.premium * abs(leg.quantity) * 100
            else:
                total_payoff -= intrinsic * abs(leg.quantity) * 100
                total_payoff += leg.premium * abs(leg.quantity) * 100

        return total_payoff

    @classmethod
    def analyze(cls, strategy: Strategy) -> StrategyRisk:
        """Analyze risk metrics for a strategy.

        Args:
            strategy: Strategy to analyze

        Returns:
            StrategyRisk with max profit, max loss, and breakeven points
        """
        strategy_type = strategy.strategy_type

        if strategy_type == StrategyType.PROTECTIVE_PUT:
            return cls._analyze_protective_put(strategy)
        elif strategy_type == StrategyType.COVERED_CALL:
            return cls._analyze_covered_call(strategy)
        elif strategy_type == StrategyType.STRADDLE:
            return cls._analyze_straddle(strategy)
        elif strategy_type == StrategyType.STRANGLE:
            return cls._analyze_strangle(strategy)
        elif strategy_type == StrategyType.IRON_CONDOR:
            return cls._analyze_iron_condor(strategy)
        elif strategy_type == StrategyType.BULL_CALL_SPREAD:
            return cls._analyze_vertical_spread(strategy, "bull_call")
        elif strategy_type == StrategyType.BEAR_PUT_SPREAD:
            return cls._analyze_vertical_spread(strategy, "bear_put")
        else:
            return cls._analyze_generic(strategy)

    @classmethod
    def _analyze_protective_put(cls, strategy: Strategy) -> StrategyRisk:
        """Analyze protective put strategy."""
        stock_leg = strategy.legs[0]
        put_leg = strategy.legs[1]

        put_cost = put_leg.premium * abs(put_leg.quantity) * 100
        max_loss = (stock_leg.strike - put_leg.strike) * abs(
            put_leg.quantity
        ) * 100 + put_cost

        max_profit = float("inf")

        breakeven = stock_leg.strike + put_cost / (abs(put_leg.quantity) * 100)

        return StrategyRisk(
            max_profit=max_profit,
            max_loss=max_loss,
            breakeven_points=[breakeven],
            risk_reward_ratio=None,
        )

    @classmethod
    def _analyze_covered_call(cls, strategy: Strategy) -> StrategyRisk:
        """Analyze covered call strategy."""
        stock_leg = strategy.legs[0]
        call_leg = strategy.legs[1]

        call_credit = call_leg.premium * abs(call_leg.quantity) * 100

        max_profit = (call_leg.strike - stock_leg.strike) * abs(
            call_leg.quantity
        ) * 100 + call_credit

        max_loss = stock_leg.strike * abs(stock_leg.quantity) - call_credit

        breakeven = stock_leg.strike - call_credit / (
            abs(call_leg.quantity) * 100
        )

        return StrategyRisk(
            max_profit=max_profit,
            max_loss=max_loss,
            breakeven_points=[breakeven],
            risk_reward_ratio=max_profit / max_loss if max_loss > 0 else None,
        )

    @classmethod
    def _analyze_straddle(cls, strategy: Strategy) -> StrategyRisk:
        """Analyze straddle strategy."""
        call_leg = strategy.legs[0]
        put_leg = strategy.legs[1]

        if call_leg.direction == "long":
            total_cost = (
                (call_leg.premium + put_leg.premium)
                * abs(call_leg.quantity)
                * 100
            )
            max_loss = total_cost
            max_profit = float("inf")

            upper_breakeven = call_leg.strike + total_cost / (
                abs(call_leg.quantity) * 100
            )
            lower_breakeven = put_leg.strike - total_cost / (
                abs(put_leg.quantity) * 100
            )
        else:
            total_credit = (
                (call_leg.premium + put_leg.premium)
                * abs(call_leg.quantity)
                * 100
            )
            max_profit = total_credit
            max_loss = float("inf")

            upper_breakeven = call_leg.strike + total_credit / (
                abs(call_leg.quantity) * 100
            )
            lower_breakeven = put_leg.strike - total_credit / (
                abs(put_leg.quantity) * 100
            )

        return StrategyRisk(
            max_profit=max_profit,
            max_loss=max_loss,
            breakeven_points=[lower_breakeven, upper_breakeven],
            risk_reward_ratio=None,
        )

    @classmethod
    def _analyze_strangle(cls, strategy: Strategy) -> StrategyRisk:
        """Analyze strangle strategy."""
        call_leg = strategy.legs[0]
        put_leg = strategy.legs[1]

        if call_leg.direction == "long":
            total_cost = (
                (call_leg.premium + put_leg.premium)
                * abs(call_leg.quantity)
                * 100
            )
            max_loss = total_cost
            max_profit = float("inf")

            upper_breakeven = call_leg.strike + total_cost / (
                abs(call_leg.quantity) * 100
            )
            lower_breakeven = put_leg.strike - total_cost / (
                abs(put_leg.quantity) * 100
            )
        else:
            total_credit = (
                (call_leg.premium + put_leg.premium)
                * abs(call_leg.quantity)
                * 100
            )
            max_profit = total_credit
            max_loss = float("inf")

            upper_breakeven = call_leg.strike + total_credit / (
                abs(call_leg.quantity) * 100
            )
            lower_breakeven = put_leg.strike - total_credit / (
                abs(put_leg.quantity) * 100
            )

        return StrategyRisk(
            max_profit=max_profit,
            max_loss=max_loss,
            breakeven_points=[lower_breakeven, upper_breakeven],
            risk_reward_ratio=None,
        )

    @classmethod
    def _analyze_iron_condor(cls, strategy: Strategy) -> StrategyRisk:
        """Analyze iron condor strategy."""
        put_short = strategy.legs[0]
        put_long = strategy.legs[1]
        call_long = strategy.legs[2]
        call_short = strategy.legs[3]

        net_credit = strategy.net_premium * abs(put_short.quantity) * 100

        put_width = put_long.strike - put_short.strike
        call_width = call_short.strike - call_long.strike
        max_width = max(put_width, call_width)

        max_loss = max_width * abs(put_short.quantity) * 100 - net_credit

        lower_breakeven = put_short.strike - net_credit / (
            abs(put_short.quantity) * 100
        )
        upper_breakeven = call_short.strike + net_credit / (
            abs(call_short.quantity) * 100
        )

        return StrategyRisk(
            max_profit=net_credit,
            max_loss=max_loss,
            breakeven_points=[lower_breakeven, upper_breakeven],
            risk_reward_ratio=net_credit / max_loss if max_loss > 0 else None,
        )

    @classmethod
    def _analyze_vertical_spread(
        cls,
        strategy: Strategy,
        spread_type: Literal["bull_call", "bear_put"],
    ) -> StrategyRisk:
        """Analyze vertical spread strategy."""
        long_leg = strategy.legs[0]
        short_leg = strategy.legs[1]

        net_debit = (
            (long_leg.premium - short_leg.premium)
            * abs(long_leg.quantity)
            * 100
        )

        width = abs(long_leg.strike - short_leg.strike)
        max_profit = width * abs(long_leg.quantity) * 100 - net_debit
        max_loss = net_debit

        if spread_type == "bull_call":
            breakeven = long_leg.strike + net_debit / (
                abs(long_leg.quantity) * 100
            )
        else:
            breakeven = long_leg.strike - net_debit / (
                abs(long_leg.quantity) * 100
            )

        return StrategyRisk(
            max_profit=max_profit,
            max_loss=max_loss,
            breakeven_points=[breakeven],
            risk_reward_ratio=max_profit / max_loss if max_loss > 0 else None,
        )

    @classmethod
    def _analyze_generic(cls, strategy: Strategy) -> StrategyRisk:
        """Generic analysis for unknown strategy types."""
        strikes = sorted(set(leg.strike for leg in strategy.legs))

        test_prices = (
            strikes + [s * 0.9 for s in strikes] + [s * 1.1 for s in strikes]
        )
        test_prices = sorted(set(test_prices))

        payoffs = [cls._payoff_at_expiry(strategy, p) for p in test_prices]

        max_profit = max(payoffs)
        max_loss = min(payoffs)

        breakeven_points = []
        for i in range(len(test_prices) - 1):
            p1, p2 = test_prices[i], test_prices[i + 1]
            payoff1, payoff2 = payoffs[i], payoffs[i + 1]

            if payoff1 * payoff2 < 0:
                breakeven = p1 + (p2 - p1) * abs(payoff1) / abs(
                    payoff2 - payoff1
                )
                breakeven_points.append(breakeven)

        return StrategyRisk(
            max_profit=(
                max_profit if max_profit != float("inf") else float("inf")
            ),
            max_loss=abs(max_loss) if max_loss < 0 else max_loss,
            breakeven_points=breakeven_points,
            risk_reward_ratio=None,
        )
