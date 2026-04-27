"""Black-Scholes option pricing implementation."""

from dataclasses import dataclass
from typing import Literal

import numpy as np
from scipy import stats


@dataclass
class OptionPrice:
    """Option pricing result with all components."""

    price: float
    intrinsic_value: float
    time_value: float
    delta: float
    d1: float
    d2: float


class BlackScholesPricer:
    """Black-Scholes option pricing model.

    Implements the Black-Scholes-Merton model for European options
    on non-dividend paying assets.
    """

    def __init__(self, risk_free_rate: float = 0.05):
        """Initialize pricer.

        Args:
            risk_free_rate: Annual risk-free interest rate (default 5%)
        """
        self.r = risk_free_rate

    @staticmethod
    def _d1(S: float, K: float, T: float, r: float, sigma: float) -> float:
        """Calculate d1 parameter."""
        if T <= 0 or sigma <= 0:
            return 0.0
        return (np.log(S / K) + (r + 0.5 * sigma**2) * T) / (
            sigma * np.sqrt(T)
        )

    @staticmethod
    def _d2(d1: float, sigma: float, T: float) -> float:
        """Calculate d2 parameter."""
        if T <= 0 or sigma <= 0:
            return 0.0
        return d1 - sigma * np.sqrt(T)

    def price(
        self,
        S: float,
        K: float,
        T: float,
        sigma: float,
        option_type: Literal["call", "put"],
        r: float | None = None,
    ) -> float:
        """Calculate option price using Black-Scholes.

        Args:
            S: Current underlying price
            K: Strike price
            T: Time to expiry in years
            sigma: Annual volatility
            option_type: "call" or "put"
            r: Risk-free rate (uses instance default if None)

        Returns:
            Option price
        """
        rate = r if r is not None else self.r

        if T <= 0:
            if option_type == "call":
                return max(0.0, S - K)
            return max(0.0, K - S)

        d1 = self._d1(S, K, T, rate, sigma)
        d2 = self._d2(d1, sigma, T)

        if option_type == "call":
            price = S * stats.norm.cdf(d1) - K * np.exp(
                -rate * T
            ) * stats.norm.cdf(d2)
        else:
            price = K * np.exp(-rate * T) * stats.norm.cdf(
                -d2
            ) - S * stats.norm.cdf(-d1)

        return max(0.0, price)

    def price_with_details(
        self,
        S: float,
        K: float,
        T: float,
        sigma: float,
        option_type: Literal["call", "put"],
        r: float | None = None,
    ) -> OptionPrice:
        """Calculate option price with all components.

        Args:
            S: Current underlying price
            K: Strike price
            T: Time to expiry in years
            sigma: Annual volatility
            option_type: "call" or "put"
            r: Risk-free rate (uses instance default if None)

        Returns:
            OptionPrice with price, intrinsic value, time value, and delta
        """
        rate = r if r is not None else self.r

        if T <= 0:
            intrinsic = (
                max(0.0, S - K) if option_type == "call" else max(0.0, K - S)
            )
            delta = (
                1.0
                if (option_type == "call" and S > K)
                else -1.0 if (option_type == "put" and K > S) else 0.0
            )
            return OptionPrice(
                price=intrinsic,
                intrinsic_value=intrinsic,
                time_value=0.0,
                delta=delta,
                d1=0.0,
                d2=0.0,
            )

        d1 = self._d1(S, K, T, rate, sigma)
        d2 = self._d2(d1, sigma, T)

        if option_type == "call":
            price = S * float(stats.norm.cdf(d1)) - K * np.exp(
                -rate * T
            ) * float(stats.norm.cdf(d2))
            intrinsic = max(0.0, S - K)
            delta = float(stats.norm.cdf(d1))
        else:
            price = K * np.exp(-rate * T) * float(
                stats.norm.cdf(-d2)
            ) - S * float(stats.norm.cdf(-d1))
            intrinsic = max(0.0, K - S)
            delta = float(stats.norm.cdf(d1)) - 1

        time_value = max(0.0, price - intrinsic)

        return OptionPrice(
            price=max(0.0, price),
            intrinsic_value=intrinsic,
            time_value=time_value,
            delta=delta,
            d1=d1,
            d2=d2,
        )

    def implied_volatility(
        self,
        price: float,
        S: float,
        K: float,
        T: float,
        option_type: Literal["call", "put"],
        r: float | None = None,
        max_iterations: int = 100,
        tolerance: float = 1e-6,
    ) -> float:
        """Calculate implied volatility using Newton-Raphson.

        Args:
            price: Observed option price
            S: Current underlying price
            K: Strike price
            T: Time to expiry in years
            option_type: "call" or "put"
            r: Risk-free rate (uses instance default if None)
            max_iterations: Maximum Newton-Raphson iterations
            tolerance: Convergence tolerance

        Returns:
            Implied volatility
        """
        rate = r if r is not None else self.r

        if T <= 0 or price <= 0:
            return 0.0

        sigma = 0.3

        for _ in range(max_iterations):
            d1 = self._d1(S, K, T, rate, sigma)
            d2 = self._d2(d1, sigma, T)

            if option_type == "call":
                model_price = S * stats.norm.cdf(d1) - K * np.exp(
                    -rate * T
                ) * stats.norm.cdf(d2)
            else:
                model_price = K * np.exp(-rate * T) * stats.norm.cdf(
                    -d2
                ) - S * stats.norm.cdf(-d1)

            vega = S * stats.norm.pdf(d1) * np.sqrt(T)

            if abs(vega) < 1e-10:
                break

            diff = model_price - price

            if abs(diff) < tolerance:
                break

            sigma = sigma - diff / vega

            if sigma <= 0:
                sigma = 0.01

        return max(0.01, sigma)
