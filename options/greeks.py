"""Options Greeks calculation."""

from dataclasses import dataclass
from typing import Literal

import numpy as np
from scipy import stats


@dataclass
class Greeks:
    """Option Greeks container."""

    delta: float
    gamma: float
    theta: float
    vega: float
    rho: float


class GreeksCalculator:
    """Calculate all option Greeks using Black-Scholes model."""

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

    @classmethod
    def delta(
        cls,
        S: float,
        K: float,
        T: float,
        r: float,
        sigma: float,
        option_type: Literal["call", "put"],
    ) -> float:
        """Calculate option delta.

        Delta measures the rate of change of option price with respect
        to the underlying asset price.

        Args:
            S: Current underlying price
            K: Strike price
            T: Time to expiry in years
            r: Risk-free interest rate
            sigma: Annual volatility
            option_type: "call" or "put"

        Returns:
            Delta value (-1 to 1 for puts, 0 to 1 for calls)
        """
        if T <= 0:
            if option_type == "call":
                return 1.0 if S > K else 0.0
            return -1.0 if K > S else 0.0

        d1 = cls._d1(S, K, T, r, sigma)

        if option_type == "call":
            return float(stats.norm.cdf(d1))
        return float(stats.norm.cdf(d1)) - 1

    @classmethod
    def gamma(
        cls,
        S: float,
        K: float,
        T: float,
        r: float,
        sigma: float,
    ) -> float:
        """Calculate option gamma.

        Gamma measures the rate of change of delta with respect to
        the underlying asset price. Same for calls and puts.

        Args:
            S: Current underlying price
            K: Strike price
            T: Time to expiry in years
            r: Risk-free interest rate
            sigma: Annual volatility

        Returns:
            Gamma value
        """
        if T <= 0 or sigma <= 0 or S <= 0:
            return 0.0

        d1 = cls._d1(S, K, T, r, sigma)
        return stats.norm.pdf(d1) / (S * sigma * np.sqrt(T))

    @classmethod
    def theta(
        cls,
        S: float,
        K: float,
        T: float,
        r: float,
        sigma: float,
        option_type: Literal["call", "put"],
    ) -> float:
        """Calculate option theta (daily).

        Theta measures the rate of change of option price with respect
        to time (time decay). Expressed as daily decay.

        Args:
            S: Current underlying price
            K: Strike price
            T: Time to expiry in years
            r: Risk-free interest rate
            sigma: Annual volatility
            option_type: "call" or "put"

        Returns:
            Theta value (daily, typically negative)
        """
        if T <= 0:
            return 0.0

        d1 = cls._d1(S, K, T, r, sigma)
        d2 = cls._d2(d1, sigma, T)

        first_term = -S * stats.norm.pdf(d1) * sigma / (2 * np.sqrt(T))

        if option_type == "call":
            second_term = -r * K * np.exp(-r * T) * stats.norm.cdf(d2)
        else:
            second_term = r * K * np.exp(-r * T) * stats.norm.cdf(-d2)

        return (first_term + second_term) / 365

    @classmethod
    def vega(
        cls,
        S: float,
        K: float,
        T: float,
        r: float,
        sigma: float,
    ) -> float:
        """Calculate option vega.

        Vega measures the rate of change of option price with respect
        to volatility. Same for calls and puts. Expressed per 1% vol change.

        Args:
            S: Current underlying price
            K: Strike price
            T: Time to expiry in years
            r: Risk-free interest rate
            sigma: Annual volatility

        Returns:
            Vega value (per 1% volatility change)
        """
        if T <= 0:
            return 0.0

        d1 = cls._d1(S, K, T, r, sigma)
        return S * stats.norm.pdf(d1) * np.sqrt(T) / 100

    @classmethod
    def rho(
        cls,
        S: float,
        K: float,
        T: float,
        r: float,
        sigma: float,
        option_type: Literal["call", "put"],
    ) -> float:
        """Calculate option rho.

        Rho measures the rate of change of option price with respect
        to interest rates. Expressed per 1% rate change.

        Args:
            S: Current underlying price
            K: Strike price
            T: Time to expiry in years
            r: Risk-free interest rate
            sigma: Annual volatility
            option_type: "call" or "put"

        Returns:
            Rho value (per 1% rate change)
        """
        if T <= 0:
            return 0.0

        d1 = cls._d1(S, K, T, r, sigma)
        d2 = cls._d2(d1, sigma, T)

        if option_type == "call":
            return K * T * np.exp(-r * T) * stats.norm.cdf(d2) / 100
        return -K * T * np.exp(-r * T) * stats.norm.cdf(-d2) / 100

    @classmethod
    def calculate_all(
        cls,
        S: float,
        K: float,
        T: float,
        r: float,
        sigma: float,
        option_type: Literal["call", "put"],
    ) -> Greeks:
        """Calculate all Greeks at once.

        Args:
            S: Current underlying price
            K: Strike price
            T: Time to expiry in years
            r: Risk-free interest rate
            sigma: Annual volatility
            option_type: "call" or "put"

        Returns:
            Greeks object with all five Greeks
        """
        return Greeks(
            delta=cls.delta(S, K, T, r, sigma, option_type),
            gamma=cls.gamma(S, K, T, r, sigma),
            theta=cls.theta(S, K, T, r, sigma, option_type),
            vega=cls.vega(S, K, T, r, sigma),
            rho=cls.rho(S, K, T, r, sigma, option_type),
        )
