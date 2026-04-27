"""Options strategy builders."""

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Literal

from .greeks import Greeks
from .pricing import BlackScholesPricer


class StrategyType(Enum):
    """Types of options strategies."""

    PROTECTIVE_PUT = "protective_put"
    COVERED_CALL = "covered_call"
    STRADDLE = "straddle"
    STRANGLE = "strangle"
    IRON_CONDOR = "iron_condor"
    BULL_CALL_SPREAD = "bull_call_spread"
    BEAR_PUT_SPREAD = "bear_put_spread"


@dataclass
class Leg:
    """Single option position (leg)."""

    option_type: Literal["call", "put"]
    strike: float
    quantity: int
    direction: Literal["long", "short"]
    premium: float = 0.0
    greeks: Greeks | None = None


@dataclass
class Strategy:
    """Complete options strategy with all legs."""

    name: str
    strategy_type: StrategyType
    underlying: str
    current_price: float
    legs: list[Leg]
    days_to_expiry: int
    volatility: float
    risk_free_rate: float
    created_at: datetime = field(default_factory=datetime.utcnow)

    @property
    def net_premium(self) -> float:
        """Calculate net premium (positive = credit, negative = debit)."""
        total = 0.0
        for leg in self.legs:
            if leg.direction == "long":
                total -= leg.premium * abs(leg.quantity)
            else:
                total += leg.premium * abs(leg.quantity)
        return total

    @property
    def is_credit(self) -> bool:
        """Check if strategy is a credit spread."""
        return self.net_premium > 0


class StrategyBuilder:
    """Build common options strategies."""

    def __init__(self, risk_free_rate: float = 0.05, trading_days: int = 365):
        """Initialize builder.

        Args:
            risk_free_rate: Annual risk-free rate
            trading_days: Trading days per year
        """
        self.pricer = BlackScholesPricer(risk_free_rate)
        self.r = risk_free_rate
        self.trading_days = trading_days

    def _time_to_expiry(self, days: int) -> float:
        """Convert days to years."""
        return days / self.trading_days

    def _price_option(
        self,
        S: float,
        K: float,
        T: float,
        sigma: float,
        option_type: Literal["call", "put"],
    ) -> float:
        """Price an option."""
        return self.pricer.price(S, K, T, sigma, option_type, self.r)

    def protective_put(
        self,
        underlying: str,
        current_price: float,
        strike: float,
        days_to_expiry: int,
        volatility: float,
        contracts: int = 1,
    ) -> Strategy:
        """Build protective put strategy (long stock + long put).

        Args:
            underlying: Underlying symbol
            current_price: Current underlying price
            strike: Put strike price
            days_to_expiry: Days until expiration
            volatility: Annual volatility
            contracts: Number of contracts (100 shares each)

        Returns:
            Strategy object
        """
        T = self._time_to_expiry(days_to_expiry)
        put_premium = self._price_option(
            current_price, strike, T, volatility, "put"
        )

        stock_leg = Leg(
            option_type="call",
            strike=current_price,
            quantity=contracts * 100,
            direction="long",
            premium=current_price,
        )

        put_leg = Leg(
            option_type="put",
            strike=strike,
            quantity=contracts,
            direction="long",
            premium=put_premium,
        )

        return Strategy(
            name=f"Protective Put {underlying}",
            strategy_type=StrategyType.PROTECTIVE_PUT,
            underlying=underlying,
            current_price=current_price,
            legs=[stock_leg, put_leg],
            days_to_expiry=days_to_expiry,
            volatility=volatility,
            risk_free_rate=self.r,
        )

    def covered_call(
        self,
        underlying: str,
        current_price: float,
        strike: float,
        days_to_expiry: int,
        volatility: float,
        contracts: int = 1,
    ) -> Strategy:
        """Build covered call strategy (long stock + short call).

        Args:
            underlying: Underlying symbol
            current_price: Current underlying price
            strike: Call strike price
            days_to_expiry: Days until expiration
            volatility: Annual volatility
            contracts: Number of contracts (100 shares each)

        Returns:
            Strategy object
        """
        T = self._time_to_expiry(days_to_expiry)
        call_premium = self._price_option(
            current_price, strike, T, volatility, "call"
        )

        stock_leg = Leg(
            option_type="call",
            strike=current_price,
            quantity=contracts * 100,
            direction="long",
            premium=current_price,
        )

        call_leg = Leg(
            option_type="call",
            strike=strike,
            quantity=contracts,
            direction="short",
            premium=call_premium,
        )

        return Strategy(
            name=f"Covered Call {underlying}",
            strategy_type=StrategyType.COVERED_CALL,
            underlying=underlying,
            current_price=current_price,
            legs=[stock_leg, call_leg],
            days_to_expiry=days_to_expiry,
            volatility=volatility,
            risk_free_rate=self.r,
        )

    def straddle(
        self,
        underlying: str,
        current_price: float,
        strike: float,
        days_to_expiry: int,
        volatility: float,
        contracts: int = 1,
        direction: Literal["long", "short"] = "long",
    ) -> Strategy:
        """Build straddle strategy (call + put at same strike).

        Args:
            underlying: Underlying symbol
            current_price: Current underlying price
            strike: Strike price for both options
            days_to_expiry: Days until expiration
            volatility: Annual volatility
            contracts: Number of contracts
            direction: "long" or "short"

        Returns:
            Strategy object
        """
        T = self._time_to_expiry(days_to_expiry)
        call_premium = self._price_option(
            current_price, strike, T, volatility, "call"
        )
        put_premium = self._price_option(
            current_price, strike, T, volatility, "put"
        )

        call_leg = Leg(
            option_type="call",
            strike=strike,
            quantity=contracts,
            direction=direction,
            premium=call_premium,
        )

        put_leg = Leg(
            option_type="put",
            strike=strike,
            quantity=contracts,
            direction=direction,
            premium=put_premium,
        )

        name = f"{'Long' if direction == 'long' else 'Short'} Straddle {underlying}"
        return Strategy(
            name=name,
            strategy_type=StrategyType.STRADDLE,
            underlying=underlying,
            current_price=current_price,
            legs=[call_leg, put_leg],
            days_to_expiry=days_to_expiry,
            volatility=volatility,
            risk_free_rate=self.r,
        )

    def strangle(
        self,
        underlying: str,
        current_price: float,
        call_strike: float,
        put_strike: float,
        days_to_expiry: int,
        volatility: float,
        contracts: int = 1,
        direction: Literal["long", "short"] = "long",
    ) -> Strategy:
        """Build strangle strategy (OTM call + OTM put).

        Args:
            underlying: Underlying symbol
            current_price: Current underlying price
            call_strike: Call strike (above current price)
            put_strike: Put strike (below current price)
            days_to_expiry: Days until expiration
            volatility: Annual volatility
            contracts: Number of contracts
            direction: "long" or "short"

        Returns:
            Strategy object
        """
        T = self._time_to_expiry(days_to_expiry)
        call_premium = self._price_option(
            current_price, call_strike, T, volatility, "call"
        )
        put_premium = self._price_option(
            current_price, put_strike, T, volatility, "put"
        )

        call_leg = Leg(
            option_type="call",
            strike=call_strike,
            quantity=contracts,
            direction=direction,
            premium=call_premium,
        )

        put_leg = Leg(
            option_type="put",
            strike=put_strike,
            quantity=contracts,
            direction=direction,
            premium=put_premium,
        )

        name = f"{'Long' if direction == 'long' else 'Short'} Strangle {underlying}"
        return Strategy(
            name=name,
            strategy_type=StrategyType.STRANGLE,
            underlying=underlying,
            current_price=current_price,
            legs=[call_leg, put_leg],
            days_to_expiry=days_to_expiry,
            volatility=volatility,
            risk_free_rate=self.r,
        )

    def iron_condor(
        self,
        underlying: str,
        current_price: float,
        put_strike_low: float,
        put_strike_high: float,
        call_strike_low: float,
        call_strike_high: float,
        days_to_expiry: int,
        volatility: float,
        contracts: int = 1,
    ) -> Strategy:
        """Build iron condor strategy (credit spread combination).

        Args:
            underlying: Underlying symbol
            current_price: Current underlying price
            put_strike_low: Lower put strike (short)
            put_strike_high: Higher put strike (long)
            call_strike_low: Lower call strike (long)
            call_strike_high: Higher call strike (short)
            days_to_expiry: Days until expiration
            volatility: Annual volatility
            contracts: Number of contracts

        Returns:
            Strategy object
        """
        T = self._time_to_expiry(days_to_expiry)

        put_low_premium = self._price_option(
            current_price, put_strike_low, T, volatility, "put"
        )
        put_high_premium = self._price_option(
            current_price, put_strike_high, T, volatility, "put"
        )
        call_low_premium = self._price_option(
            current_price, call_strike_low, T, volatility, "call"
        )
        call_high_premium = self._price_option(
            current_price, call_strike_high, T, volatility, "call"
        )

        legs = [
            Leg(
                option_type="put",
                strike=put_strike_low,
                quantity=contracts,
                direction="short",
                premium=put_low_premium,
            ),
            Leg(
                option_type="put",
                strike=put_strike_high,
                quantity=contracts,
                direction="long",
                premium=put_high_premium,
            ),
            Leg(
                option_type="call",
                strike=call_strike_low,
                quantity=contracts,
                direction="long",
                premium=call_low_premium,
            ),
            Leg(
                option_type="call",
                strike=call_strike_high,
                quantity=contracts,
                direction="short",
                premium=call_high_premium,
            ),
        ]

        return Strategy(
            name=f"Iron Condor {underlying}",
            strategy_type=StrategyType.IRON_CONDOR,
            underlying=underlying,
            current_price=current_price,
            legs=legs,
            days_to_expiry=days_to_expiry,
            volatility=volatility,
            risk_free_rate=self.r,
        )

    def bull_call_spread(
        self,
        underlying: str,
        current_price: float,
        lower_strike: float,
        upper_strike: float,
        days_to_expiry: int,
        volatility: float,
        contracts: int = 1,
    ) -> Strategy:
        """Build bull call spread (debit spread).

        Args:
            underlying: Underlying symbol
            current_price: Current underlying price
            lower_strike: Lower strike (long call)
            upper_strike: Upper strike (short call)
            days_to_expiry: Days until expiration
            volatility: Annual volatility
            contracts: Number of contracts

        Returns:
            Strategy object
        """
        T = self._time_to_expiry(days_to_expiry)
        lower_premium = self._price_option(
            current_price, lower_strike, T, volatility, "call"
        )
        upper_premium = self._price_option(
            current_price, upper_strike, T, volatility, "call"
        )

        legs = [
            Leg(
                option_type="call",
                strike=lower_strike,
                quantity=contracts,
                direction="long",
                premium=lower_premium,
            ),
            Leg(
                option_type="call",
                strike=upper_strike,
                quantity=contracts,
                direction="short",
                premium=upper_premium,
            ),
        ]

        return Strategy(
            name=f"Bull Call Spread {underlying}",
            strategy_type=StrategyType.BULL_CALL_SPREAD,
            underlying=underlying,
            current_price=current_price,
            legs=legs,
            days_to_expiry=days_to_expiry,
            volatility=volatility,
            risk_free_rate=self.r,
        )

    def bear_put_spread(
        self,
        underlying: str,
        current_price: float,
        upper_strike: float,
        lower_strike: float,
        days_to_expiry: int,
        volatility: float,
        contracts: int = 1,
    ) -> Strategy:
        """Build bear put spread (debit spread).

        Args:
            underlying: Underlying symbol
            current_price: Current underlying price
            upper_strike: Upper strike (long put)
            lower_strike: Lower strike (short put)
            days_to_expiry: Days until expiration
            volatility: Annual volatility
            contracts: Number of contracts

        Returns:
            Strategy object
        """
        T = self._time_to_expiry(days_to_expiry)
        upper_premium = self._price_option(
            current_price, upper_strike, T, volatility, "put"
        )
        lower_premium = self._price_option(
            current_price, lower_strike, T, volatility, "put"
        )

        legs = [
            Leg(
                option_type="put",
                strike=upper_strike,
                quantity=contracts,
                direction="long",
                premium=upper_premium,
            ),
            Leg(
                option_type="put",
                strike=lower_strike,
                quantity=contracts,
                direction="short",
                premium=lower_premium,
            ),
        ]

        return Strategy(
            name=f"Bear Put Spread {underlying}",
            strategy_type=StrategyType.BEAR_PUT_SPREAD,
            underlying=underlying,
            current_price=current_price,
            legs=legs,
            days_to_expiry=days_to_expiry,
            volatility=volatility,
            risk_free_rate=self.r,
        )
