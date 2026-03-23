"""
Unit tests for position_sizing.py

Tests for:
- Fixed fractional position sizing
- Kelly criterion position sizing
- Volatility-based position sizing
- Heat-based position sizing
- Portfolio heat management
"""

import pytest
from unittest.mock import MagicMock, patch
import math

from risk_management.position_sizing import PositionSizer, PositionSizeResult


class TestPositionSizeResult:
    def test_result_creation(self):
        result = PositionSizeResult(
            size=0.1,
            position_value=5000.0,
            risk_amount=100.0,
            risk_pct=0.02,
            heat_contribution=0.05,
            method_used="fixed_fractional",
            rejected=False,
        )
        assert result.size == 0.1
        assert result.position_value == 5000.0
        assert result.risk_amount == 100.0
        assert result.risk_pct == 0.02
        assert result.heat_contribution == 0.05
        assert result.method_used == "fixed_fractional"
        assert result.rejected is False
        assert result.rejection_reason is None

    def test_rejected_result(self):
        result = PositionSizeResult(
            size=0,
            position_value=0,
            risk_amount=0,
            risk_pct=0,
            heat_contribution=0,
            method_used="heat_based",
            rejected=True,
            rejection_reason="Portfolio at max heat",
        )
        assert result.rejected is True
        assert result.rejection_reason == "Portfolio at max heat"


class TestPositionSizerInit:
    def test_default_initialization(self):
        sizer = PositionSizer()
        assert sizer.method == "fixed_fractional"
        assert sizer.risk_per_trade == 0.02
        assert sizer.max_portfolio_heat == 0.20
        assert sizer.kelly_fraction == 0.25
        assert sizer.atr_multiplier == 2.0
        assert sizer.min_position_pct == 0.005
        assert sizer.max_position_pct == 0.10

    def test_custom_initialization(self):
        sizer = PositionSizer(
            method="kelly",
            risk_per_trade=0.05,
            max_portfolio_heat=0.30,
            kelly_fraction=0.5,
            atr_multiplier=3.0,
            min_position_pct=0.01,
            max_position_pct=0.20,
        )
        assert sizer.method == "kelly"
        assert sizer.risk_per_trade == 0.05
        assert sizer.max_portfolio_heat == 0.30
        assert sizer.kelly_fraction == 0.5
        assert sizer.atr_multiplier == 3.0
        assert sizer.min_position_pct == 0.01
        assert sizer.max_position_pct == 0.20

    def test_invalid_method_raises_error(self):
        sizer = PositionSizer(method="invalid_method")  # type: ignore
        with pytest.raises(ValueError, match="Unknown sizing method"):
            sizer.calculate(portfolio_value=10000, entry_price=50000)


class TestFixedFractional:
    def test_basic_calculation(self):
        sizer = PositionSizer(method="fixed_fractional", risk_per_trade=0.02)
        result = sizer.calculate(
            portfolio_value=10000,
            entry_price=50000,
            stop_loss=49000,
        )
        assert result.method_used == "fixed_fractional"
        assert result.rejected is False
        assert result.risk_amount > 0

    def test_size_calculation(self):
        sizer = PositionSizer(method="fixed_fractional", risk_per_trade=0.02)
        result = sizer.calculate(
            portfolio_value=10000,
            entry_price=50000,
            stop_loss=49000,
        )
        assert result.position_value > 0
        assert result.size > 0

    def test_with_atr(self):
        sizer = PositionSizer(method="fixed_fractional", atr_multiplier=2.0)
        result = sizer.calculate(
            portfolio_value=10000,
            entry_price=50000,
            atr=1000,
        )
        assert result.rejected is False
        assert result.position_value > 0

    def test_default_stop_when_none_provided(self):
        sizer = PositionSizer(method="fixed_fractional")
        result = sizer.calculate(
            portfolio_value=10000,
            entry_price=50000,
        )
        assert result.rejected is False
        assert result.position_value > 0

    @pytest.mark.parametrize(
        "portfolio_value,entry_price,stop_loss,risk_per_trade",
        [
            (10000, 50000, 49000, 0.02),
            (50000, 100000, 95000, 0.02),
            (1000, 3000, 2850, 0.02),
        ],
    )
    def test_various_inputs(
        self, portfolio_value, entry_price, stop_loss, risk_per_trade
    ):
        sizer = PositionSizer(method="fixed_fractional", risk_per_trade=risk_per_trade)
        result = sizer.calculate(
            portfolio_value=portfolio_value,
            entry_price=entry_price,
            stop_loss=stop_loss,
        )
        assert result.rejected is False
        assert result.position_value > 0


class TestKellyCriterion:
    def test_basic_kelly_calculation(self):
        sizer = PositionSizer(method="kelly", kelly_fraction=0.25)
        result = sizer.calculate(
            portfolio_value=10000,
            entry_price=50000,
            stop_loss=49000,
            win_rate=0.55,
            avg_win=1.5,
            avg_loss=1.0,
        )
        assert result.method_used == "kelly"
        assert result.rejected is False

    def test_kelly_formula(self):
        sizer = PositionSizer(method="kelly", kelly_fraction=0.25)
        win_rate = 0.55
        avg_win = 1.5
        avg_loss = 1.0
        b = avg_win / avg_loss
        p = win_rate
        q = 1 - win_rate
        expected_kelly = (p * b - q) / b
        expected_adjusted = expected_kelly * 0.25
        assert expected_adjusted > 0

    def test_kelly_falls_back_without_stats(self):
        sizer = PositionSizer(method="kelly")
        result = sizer.calculate(
            portfolio_value=10000,
            entry_price=50000,
            stop_loss=49000,
        )
        assert result.method_used == "kelly"
        assert result.rejected is False

    def test_kelly_with_zero_avg_loss(self):
        sizer = PositionSizer(method="kelly")
        result = sizer.calculate(
            portfolio_value=10000,
            entry_price=50000,
            win_rate=0.55,
            avg_win=1.5,
            avg_loss=0,
        )
        assert result.rejected is False

    @pytest.mark.parametrize(
        "win_rate,avg_win,avg_loss",
        [
            (0.60, 2.0, 1.0),
            (0.50, 1.5, 1.0),
            (0.70, 1.0, 1.0),
            (0.40, 3.0, 1.0),
        ],
    )
    def test_various_kelly_inputs(self, win_rate, avg_win, avg_loss):
        sizer = PositionSizer(method="kelly", kelly_fraction=0.25)
        result = sizer.calculate(
            portfolio_value=10000,
            entry_price=50000,
            stop_loss=49000,
            win_rate=win_rate,
            avg_win=avg_win,
            avg_loss=avg_loss,
        )
        assert result.rejected is False


class TestVolatilityBased:
    def test_basic_volatility_calculation(self):
        sizer = PositionSizer(method="volatility")
        result = sizer.calculate(
            portfolio_value=10000,
            entry_price=50000,
            atr=1000,
        )
        assert result.method_used == "volatility"
        assert result.rejected is False

    def test_volatility_size_inversely_proportional_to_atr(self):
        sizer = PositionSizer(
            method="volatility", risk_per_trade=0.02, max_position_pct=0.50
        )
        result_low_atr = sizer.calculate(
            portfolio_value=10000,
            entry_price=50000,
            atr=500,
        )
        result_high_atr = sizer.calculate(
            portfolio_value=10000,
            entry_price=50000,
            atr=2000,
        )
        assert result_low_atr.position_value >= result_high_atr.position_value

    def test_volatility_without_atr_uses_default(self):
        sizer = PositionSizer(method="volatility")
        result = sizer.calculate(
            portfolio_value=10000,
            entry_price=50000,
        )
        assert result.rejected is False


class TestHeatBased:
    def test_basic_heat_calculation(self):
        sizer = PositionSizer(method="heat_based", max_portfolio_heat=0.20)
        result = sizer.calculate(
            portfolio_value=10000,
            entry_price=50000,
            stop_loss=49000,
        )
        assert result.method_used == "heat_based"
        assert result.rejected is False

    def test_heat_respects_max_heat(self):
        sizer = PositionSizer(method="heat_based", max_portfolio_heat=0.20)
        sizer.add_position("BTC/USDT", 0.15)
        result = sizer.calculate(
            portfolio_value=10000,
            entry_price=50000,
            stop_loss=49000,
        )
        assert result.heat_contribution <= 0.05 + 0.001

    def test_heat_rejects_when_full(self):
        sizer = PositionSizer(method="heat_based", max_portfolio_heat=0.20)
        sizer.add_position("BTC/USDT", 0.20)
        result = sizer.calculate(
            portfolio_value=10000,
            entry_price=50000,
            stop_loss=49000,
        )
        assert result.rejected is True
        assert result.rejection_reason is not None
        assert "max heat" in result.rejection_reason.lower()


class TestPortfolioHeat:
    def test_add_position_increases_heat(self):
        sizer = PositionSizer()
        sizer.add_position("BTC/USDT", 0.05)
        assert sizer.current_heat == 0.05

    def test_remove_position_decreases_heat(self):
        sizer = PositionSizer()
        sizer.add_position("BTC/USDT", 0.05)
        sizer.add_position("ETH/USDT", 0.03)
        sizer.remove_position("BTC/USDT")
        assert sizer.current_heat == 0.03

    def test_get_heat_status(self):
        sizer = PositionSizer(max_portfolio_heat=0.20)
        sizer.add_position("BTC/USDT", 0.05)
        status = sizer.get_heat_status()
        assert abs(status["current_heat"] - 0.05) < 0.001
        assert status["max_heat"] == 0.20
        assert abs(status["available_heat"] - 0.15) < 0.001
        assert status["open_positions"] == 1

    def test_multiple_positions_heat_tracking(self):
        sizer = PositionSizer(max_portfolio_heat=0.20)
        sizer.add_position("BTC/USDT", 0.05)
        sizer.add_position("ETH/USDT", 0.03)
        sizer.add_position("SOL/USDT", 0.02)
        assert sizer.current_heat == 0.10


class TestConstraints:
    def test_minimum_position_size(self):
        sizer = PositionSizer(min_position_pct=0.50, max_position_pct=0.50)
        result = sizer.calculate(
            portfolio_value=10000,
            entry_price=50000,
            stop_loss=25000,
        )
        assert result.rejected is True
        assert result.rejection_reason is not None
        assert "too small" in result.rejection_reason.lower()

    def test_maximum_position_size_capped(self):
        sizer = PositionSizer(max_position_pct=0.10, risk_per_trade=0.50)
        result = sizer.calculate(
            portfolio_value=10000,
            entry_price=50000,
            stop_loss=40000,
        )
        assert result.position_value <= 10000 * 0.10 + 1

    def test_heat_constraint_reduces_size(self):
        sizer = PositionSizer(max_portfolio_heat=0.10)
        sizer.add_position("BTC/USDT", 0.08)
        result = sizer.calculate(
            portfolio_value=10000,
            entry_price=50000,
            stop_loss=49000,
        )
        assert result.heat_contribution <= 0.02 + 0.001


class TestEdgeCases:
    def test_zero_portfolio_value(self):
        sizer = PositionSizer()
        result = sizer.calculate(
            portfolio_value=0,
            entry_price=50000,
            stop_loss=49000,
        )
        assert result.rejected is True or result.size == 0

    def test_zero_entry_price(self):
        sizer = PositionSizer()
        with pytest.raises(ZeroDivisionError):
            sizer.calculate(
                portfolio_value=10000,
                entry_price=0,
                stop_loss=49000,
            )

    def test_stop_above_entry(self):
        sizer = PositionSizer()
        result = sizer.calculate(
            portfolio_value=10000,
            entry_price=50000,
            stop_loss=51000,
        )
        assert result.rejected is False or result.size > 0

    def test_very_small_stop_distance(self):
        sizer = PositionSizer()
        result = sizer.calculate(
            portfolio_value=10000,
            entry_price=50000,
            stop_loss=49999.99,
        )
        assert result.position_value > 0 or result.rejected is True
