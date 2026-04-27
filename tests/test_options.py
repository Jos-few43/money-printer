"""Unit tests for options module."""

import pytest

from options import (
    BlackScholesPricer,
    GreeksCalculator,
    Greeks,
    StrategyBuilder,
    StrategyType,
    RiskAnalyzer,
    PortfolioGreeks,
    Position,
)


class TestBlackScholesPricer:
    """Tests for Black-Scholes pricing."""

    def test_call_price_atm(self):
        """ATM call should have positive time value."""
        pricer = BlackScholesPricer(risk_free_rate=0.05)
        price = pricer.price(
            S=100, K=100, T=0.25, sigma=0.2, option_type="call"
        )
        assert price > 0
        assert price < 100

    def test_put_price_atm(self):
        """ATM put should have positive time value."""
        pricer = BlackScholesPricer(risk_free_rate=0.05)
        price = pricer.price(
            S=100, K=100, T=0.25, sigma=0.2, option_type="put"
        )
        assert price > 0
        assert price < 100

    def test_call_itm(self):
        """ITM call should have higher price than ATM."""
        pricer = BlackScholesPricer(risk_free_rate=0.05)
        atm_price = pricer.price(
            S=100, K=100, T=0.25, sigma=0.2, option_type="call"
        )
        itm_price = pricer.price(
            S=110, K=100, T=0.25, sigma=0.2, option_type="call"
        )
        assert itm_price > atm_price

    def test_put_itm(self):
        """ITM put should have higher price than ATM."""
        pricer = BlackScholesPricer(risk_free_rate=0.05)
        atm_price = pricer.price(
            S=100, K=100, T=0.25, sigma=0.2, option_type="put"
        )
        itm_price = pricer.price(
            S=90, K=100, T=0.25, sigma=0.2, option_type="put"
        )
        assert itm_price > atm_price

    def test_expired_option(self):
        """Expired option should have only intrinsic value."""
        pricer = BlackScholesPricer(risk_free_rate=0.05)
        call_price = pricer.price(
            S=110, K=100, T=0, sigma=0.2, option_type="call"
        )
        put_price = pricer.price(
            S=90, K=100, T=0, sigma=0.2, option_type="put"
        )
        assert call_price == 10
        assert put_price == 10

    def test_price_with_details(self):
        """Price with details should return all components."""
        pricer = BlackScholesPricer(risk_free_rate=0.05)
        result = pricer.price_with_details(
            S=100, K=100, T=0.25, sigma=0.2, option_type="call"
        )
        assert result.price > 0
        assert result.intrinsic_value == 0
        assert result.time_value > 0
        assert 0 < result.delta < 1

    def test_implied_volatility(self):
        """Implied volatility should converge to input sigma."""
        pricer = BlackScholesPricer(risk_free_rate=0.05)
        price = pricer.price(
            S=100, K=100, T=0.25, sigma=0.25, option_type="call"
        )
        iv = pricer.implied_volatility(
            price=price, S=100, K=100, T=0.25, option_type="call"
        )
        assert abs(iv - 0.25) < 0.01


class TestGreeksCalculator:
    """Tests for Greeks calculation."""

    def test_delta_call_positive(self):
        """Call delta should be between 0 and 1."""
        delta = GreeksCalculator.delta(
            S=100, K=100, T=0.25, r=0.05, sigma=0.2, option_type="call"
        )
        assert 0 < delta < 1

    def test_delta_put_negative(self):
        """Put delta should be between -1 and 0."""
        delta = GreeksCalculator.delta(
            S=100, K=100, T=0.25, r=0.05, sigma=0.2, option_type="put"
        )
        assert -1 < delta < 0

    def test_gamma_positive(self):
        """Gamma should always be positive."""
        gamma = GreeksCalculator.gamma(S=100, K=100, T=0.25, r=0.05, sigma=0.2)
        assert gamma > 0

    def test_theta_negative(self):
        """Theta should typically be negative (time decay)."""
        theta_call = GreeksCalculator.theta(
            S=100, K=100, T=0.25, r=0.05, sigma=0.2, option_type="call"
        )
        theta_put = GreeksCalculator.theta(
            S=100, K=100, T=0.25, r=0.05, sigma=0.2, option_type="put"
        )
        assert theta_call < 0
        assert theta_put < 0

    def test_vega_positive(self):
        """Vega should always be positive."""
        vega = GreeksCalculator.vega(S=100, K=100, T=0.25, r=0.05, sigma=0.2)
        assert vega > 0

    def test_rho_call_positive(self):
        """Call rho should be positive (higher rates help calls)."""
        rho = GreeksCalculator.rho(
            S=100, K=100, T=0.25, r=0.05, sigma=0.2, option_type="call"
        )
        assert rho > 0

    def test_rho_put_negative(self):
        """Put rho should be negative (higher rates hurt puts)."""
        rho = GreeksCalculator.rho(
            S=100, K=100, T=0.25, r=0.05, sigma=0.2, option_type="put"
        )
        assert rho < 0

    def test_calculate_all(self):
        """Calculate all Greeks at once."""
        greeks = GreeksCalculator.calculate_all(
            S=100, K=100, T=0.25, r=0.05, sigma=0.2, option_type="call"
        )
        assert isinstance(greeks, Greeks)
        assert 0 < greeks.delta < 1
        assert greeks.gamma > 0
        assert greeks.theta < 0
        assert greeks.vega > 0
        assert greeks.rho > 0


class TestStrategyBuilder:
    """Tests for strategy builders."""

    @pytest.fixture
    def builder(self):
        return StrategyBuilder(risk_free_rate=0.05)

    def test_protective_put(self, builder):
        """Protective put should have stock and put legs."""
        strategy = builder.protective_put(
            underlying="BTC",
            current_price=50000,
            strike=48000,
            days_to_expiry=30,
            volatility=0.6,
        )
        assert strategy.strategy_type == StrategyType.PROTECTIVE_PUT
        assert len(strategy.legs) == 2
        assert strategy.underlying == "BTC"

    def test_covered_call(self, builder):
        """Covered call should have stock and short call legs."""
        strategy = builder.covered_call(
            underlying="BTC",
            current_price=50000,
            strike=52000,
            days_to_expiry=30,
            volatility=0.6,
        )
        assert strategy.strategy_type == StrategyType.COVERED_CALL
        assert len(strategy.legs) == 2
        assert strategy.legs[1].direction == "short"

    def test_straddle_long(self, builder):
        """Long straddle should have long call and put."""
        strategy = builder.straddle(
            underlying="BTC",
            current_price=50000,
            strike=50000,
            days_to_expiry=30,
            volatility=0.6,
            direction="long",
        )
        assert strategy.strategy_type == StrategyType.STRADDLE
        assert strategy.legs[0].direction == "long"
        assert strategy.legs[1].direction == "long"
        assert strategy.net_premium < 0

    def test_straddle_short(self, builder):
        """Short straddle should have short call and put."""
        strategy = builder.straddle(
            underlying="BTC",
            current_price=50000,
            strike=50000,
            days_to_expiry=30,
            volatility=0.6,
            direction="short",
        )
        assert strategy.legs[0].direction == "short"
        assert strategy.legs[1].direction == "short"
        assert strategy.net_premium > 0

    def test_strangle(self, builder):
        """Strangle should have OTM call and put."""
        strategy = builder.strangle(
            underlying="BTC",
            current_price=50000,
            call_strike=52000,
            put_strike=48000,
            days_to_expiry=30,
            volatility=0.6,
        )
        assert strategy.strategy_type == StrategyType.STRANGLE
        assert strategy.legs[0].strike > strategy.legs[1].strike

    def test_iron_condor(self, builder):
        """Iron condor should have 4 legs."""
        strategy = builder.iron_condor(
            underlying="BTC",
            current_price=50000,
            put_strike_low=48000,
            put_strike_high=49000,
            call_strike_low=51000,
            call_strike_high=52000,
            days_to_expiry=30,
            volatility=0.6,
        )
        assert strategy.strategy_type == StrategyType.IRON_CONDOR
        assert len(strategy.legs) == 4

    def test_bull_call_spread(self, builder):
        """Bull call spread should be a debit spread."""
        strategy = builder.bull_call_spread(
            underlying="BTC",
            current_price=50000,
            lower_strike=49000,
            upper_strike=51000,
            days_to_expiry=30,
            volatility=0.6,
        )
        assert strategy.strategy_type == StrategyType.BULL_CALL_SPREAD
        assert strategy.legs[0].direction == "long"
        assert strategy.legs[1].direction == "short"
        assert not strategy.is_credit

    def test_bear_put_spread(self, builder):
        """Bear put spread should be a debit spread."""
        strategy = builder.bear_put_spread(
            underlying="BTC",
            current_price=50000,
            upper_strike=51000,
            lower_strike=49000,
            days_to_expiry=30,
            volatility=0.6,
        )
        assert strategy.strategy_type == StrategyType.BEAR_PUT_SPREAD
        assert strategy.legs[0].direction == "long"
        assert strategy.legs[1].direction == "short"
        assert not strategy.is_credit


class TestRiskAnalyzer:
    """Tests for risk analysis."""

    @pytest.fixture
    def builder(self):
        return StrategyBuilder(risk_free_rate=0.05)

    def test_protective_put_risk(self, builder):
        """Protective put should have defined max loss."""
        strategy = builder.protective_put(
            underlying="BTC",
            current_price=50000,
            strike=48000,
            days_to_expiry=30,
            volatility=0.6,
        )
        risk = RiskAnalyzer.analyze(strategy)
        assert risk.is_defined_risk
        assert risk.max_loss > 0
        assert len(risk.breakeven_points) == 1

    def test_covered_call_risk(self, builder):
        """Covered call should have defined max profit."""
        strategy = builder.covered_call(
            underlying="BTC",
            current_price=50000,
            strike=52000,
            days_to_expiry=30,
            volatility=0.6,
        )
        risk = RiskAnalyzer.analyze(strategy)
        assert risk.max_profit > 0
        assert len(risk.breakeven_points) == 1

    def test_iron_condor_risk(self, builder):
        """Iron condor should have defined risk and reward."""
        strategy = builder.iron_condor(
            underlying="BTC",
            current_price=50000,
            put_strike_low=48000,
            put_strike_high=49000,
            call_strike_low=51000,
            call_strike_high=52000,
            days_to_expiry=30,
            volatility=0.6,
        )
        risk = RiskAnalyzer.analyze(strategy)
        assert risk.is_defined_risk
        assert len(risk.breakeven_points) == 2

    def test_long_straddle_risk(self, builder):
        """Long straddle should have unlimited profit potential."""
        strategy = builder.straddle(
            underlying="BTC",
            current_price=50000,
            strike=50000,
            days_to_expiry=30,
            volatility=0.6,
            direction="long",
        )
        risk = RiskAnalyzer.analyze(strategy)
        assert risk.max_profit == float("inf")
        assert risk.max_loss > 0
        assert len(risk.breakeven_points) == 2

    def test_short_straddle_risk(self, builder):
        """Short straddle should have unlimited loss potential."""
        strategy = builder.straddle(
            underlying="BTC",
            current_price=50000,
            strike=50000,
            days_to_expiry=30,
            volatility=0.6,
            direction="short",
        )
        risk = RiskAnalyzer.analyze(strategy)
        assert risk.max_loss == float("inf")
        assert risk.max_profit > 0


class TestPortfolioGreeks:
    """Tests for portfolio Greeks tracking."""

    @pytest.fixture
    def portfolio(self):
        return PortfolioGreeks(risk_free_rate=0.05)

    @pytest.fixture
    def position(self):
        return Position(
            underlying="BTC",
            option_type="call",
            strike=50000,
            quantity=1,
            direction="long",
            premium=2000,
            days_to_expiry=30,
            volatility=0.6,
            current_underlying_price=50000,
        )

    def test_add_position(self, portfolio, position):
        """Adding position should calculate Greeks."""
        portfolio.add_position(position)
        assert len(portfolio.positions) == 1
        assert position.greeks is not None

    def test_remove_position(self, portfolio, position):
        """Removing position should work."""
        portfolio.add_position(position)
        result = portfolio.remove_position(position.position_id)
        assert result is True
        assert len(portfolio.positions) == 0

    def test_aggregate_greeks(self, portfolio, position):
        """Aggregate Greeks should sum position Greeks."""
        portfolio.add_position(position)
        greeks = portfolio.get_aggregate_greeks()
        assert greeks.delta == position.greeks.delta
        assert greeks.gamma == position.greeks.gamma

    def test_delta_neutral_adjustment(self, portfolio, position):
        """Delta neutral adjustment should return opposite delta."""
        portfolio.add_position(position)
        adjustment = portfolio.delta_neutral_adjustment("BTC")
        assert adjustment == -position.greeks.delta

    def test_theta_decay_estimate(self, portfolio, position):
        """Theta decay estimate should be daily theta."""
        portfolio.add_position(position)
        decay = portfolio.theta_decay_estimate(days=1)
        assert abs(decay - position.greeks.theta) < 0.01

    def test_vega_impact_estimate(self, portfolio, position):
        """Vega impact estimate should scale with vol change."""
        portfolio.add_position(position)
        impact = portfolio.vega_impact_estimate(vol_change=0.01)
        assert abs(impact - position.greeks.vega) < 0.01

    def test_risk_summary(self, portfolio, position):
        """Risk summary should contain all key metrics."""
        portfolio.add_position(position)
        summary = portfolio.risk_summary()
        assert "total_positions" in summary
        assert "aggregate_greeks" in summary
        assert "net_premium" in summary

    def test_multiple_positions(self, portfolio):
        """Multiple positions should aggregate correctly."""
        call_position = Position(
            underlying="BTC",
            option_type="call",
            strike=50000,
            quantity=1,
            direction="long",
            premium=2000,
            days_to_expiry=30,
            volatility=0.6,
            current_underlying_price=50000,
        )
        put_position = Position(
            underlying="BTC",
            option_type="put",
            strike=50000,
            quantity=1,
            direction="long",
            premium=2000,
            days_to_expiry=30,
            volatility=0.6,
            current_underlying_price=50000,
        )
        portfolio.add_position(call_position)
        portfolio.add_position(put_position)

        assert len(portfolio.positions) == 2
        greeks = portfolio.get_aggregate_greeks()
        assert abs(greeks.delta) < 20
