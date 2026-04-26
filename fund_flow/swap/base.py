"""Base classes for swap service integrations."""

from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass
class SwapQuote:
    """A rate estimate from a swap service."""

    service: str
    from_currency: str
    to_currency: str
    from_amount: float
    to_amount: float
    rate: float  # effective rate (to_amount / from_amount)
    min_amount: float
    max_amount: float
    network_fee: float  # estimated fee in destination currency
    estimated_minutes: float  # estimated arrival time


@dataclass
class SwapOrder:
    """An active swap order."""

    id: str
    service: str
    send_address: str  # where to send the from_currency
    send_amount: float
    send_currency: str
    send_network: str
    receive_address: str
    receive_amount: float
    receive_currency: str
    status: str  # waiting, confirming, exchanging, sending, finished, failed, refunded
    created_at: float = 0.0
    tx_id_in: str = ""
    tx_id_out: str = ""


class SwapService(ABC):
    """Abstract base class for swap service APIs."""

    service_name: str = ""
    base_url: str = ""

    @abstractmethod
    def get_supported_currencies(self) -> list[str]:
        """Get list of supported currency tickers."""

    @abstractmethod
    def get_pair_info(self, from_cur: str, to_cur: str) -> dict:
        """Get min/max amounts and availability for a pair.

        Returns: {"available": bool, "min": float, "max": float}
        """

    @abstractmethod
    def get_estimate(
        self,
        from_cur: str,
        to_cur: str,
        amount: float,
    ) -> SwapQuote:
        """Get estimated exchange rate and output amount."""

    @abstractmethod
    def create_order(
        self,
        from_cur: str,
        to_cur: str,
        amount: float,
        receive_address: str,
        refund_address: str = "",
    ) -> SwapOrder:
        """Create a swap order. Returns order with send_address to deposit to."""

    @abstractmethod
    def get_order_status(self, order_id: str) -> SwapOrder:
        """Check status of an existing order."""
