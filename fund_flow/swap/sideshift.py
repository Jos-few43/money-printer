"""SideShift swap service integration (sideshift.ai)."""

import logging
import os
import time

import requests

from .base import SwapService, SwapQuote, SwapOrder

logger = logging.getLogger(__name__)

BASE_URL = "https://sideshift.ai/api/v2"

# SideShift uses network-qualified tickers for tokens on multiple chains
# Native coins use just the ticker, tokens need coin-network format
SIDESHIFT_NETWORK_MAP = {
    "USDT": "USDT-tron",
    "USDC": "USDC-solana",
    "ETH": "ETH-ethereum",
    "SOL": "SOL-solana",
    "BTC": "BTC-bitcoin",
    "ADA": "ADA-cardano",
    "ATOM": "ATOM-cosmos",
    "TRX": "TRX-tron",
    "DOGE": "DOGE-dogecoin",
    "LTC": "LTC-litecoin",
    "AVAX": "AVAX-avax",
    "DOT": "DOT-polkadot",
    "LINK": "LINK-ethereum",
    "XRP": "XRP-ripple",
}


class SideShiftService(SwapService):
    """SideShift.ai — no KYC swap service.

    Note: SideShift may not support all coins (e.g. XMR removed).
    """

    service_name = "sideshift"
    base_url = BASE_URL

    def __init__(self, secret: str = "", affiliate_id: str = ""):
        self.secret = secret or os.environ.get("SIDESHIFT_SECRET", "")
        self.affiliate_id = affiliate_id
        self._supported_coins: set | None = None

    def _headers(self) -> dict:
        h = {}
        if self.secret:
            h["x-sideshift-secret"] = self.secret
        return h

    def _get(self, path: str, params: dict = None) -> dict | list:
        resp = requests.get(
            f"{BASE_URL}{path}",
            headers=self._headers(),
            params=params or {},
            timeout=15,
        )
        resp.raise_for_status()
        return resp.json()

    def _post(self, path: str, data: dict) -> dict:
        resp = requests.post(
            f"{BASE_URL}{path}",
            headers={**self._headers(), "Content-Type": "application/json"},
            json=data,
            timeout=15,
        )
        resp.raise_for_status()
        return resp.json()

    def _qualify(self, ticker: str) -> str:
        """Convert plain ticker to SideShift network-qualified format."""
        return SIDESHIFT_NETWORK_MAP.get(ticker.upper(), ticker.upper())

    def _load_supported(self):
        """Cache the set of supported coins."""
        if self._supported_coins is not None:
            return
        try:
            data = self._get("/coins")
            if isinstance(data, list):
                self._supported_coins = {
                    c.get("coin", "").upper() for c in data
                }
            else:
                self._supported_coins = set()
        except Exception:
            self._supported_coins = set()

    def get_supported_currencies(self) -> list[str]:
        """Get list of supported currency tickers."""
        self._load_supported()
        return sorted(self._supported_coins)

    def get_pair_info(self, from_cur: str, to_cur: str) -> dict:
        """Get min/max for a pair."""
        self._load_supported()
        if (
            from_cur.upper() not in self._supported_coins
            or to_cur.upper() not in self._supported_coins
        ):
            return {"available": False, "min": 0, "max": 0}
        try:
            from_q = self._qualify(from_cur)
            to_q = self._qualify(to_cur)
            data = self._get(f"/pair/{from_q}/{to_q}")
            return {
                "available": True,
                "min": float(data.get("min", 0)),
                "max": (
                    float(data.get("max", 0)) if data.get("max") else 999999
                ),
            }
        except requests.HTTPError as e:
            if e.response and e.response.status_code in (400, 404):
                return {"available": False, "min": 0, "max": 0}
            raise

    def get_estimate(
        self,
        from_cur: str,
        to_cur: str,
        amount: float,
    ) -> SwapQuote:
        """Get estimated rate from SideShift."""
        self._load_supported()
        if from_cur.upper() not in self._supported_coins:
            raise ValueError(f"{from_cur} not supported on SideShift")
        from_q = self._qualify(from_cur)
        to_q = self._qualify(to_cur)
        pair_data = self._get(f"/pair/{from_q}/{to_q}")

        rate = float(pair_data.get("rate", 0))
        to_amount = amount * rate if rate > 0 else 0
        network_fee = float(pair_data.get("networkFee", 0))

        return SwapQuote(
            service=self.service_name,
            from_currency=from_cur.upper(),
            to_currency=to_cur.upper(),
            from_amount=amount,
            to_amount=to_amount - network_fee,
            rate=rate,
            min_amount=float(pair_data.get("min", 0)),
            max_amount=(
                float(pair_data.get("max", 0))
                if pair_data.get("max")
                else 999999
            ),
            network_fee=network_fee,
            estimated_minutes=10,
        )

    def create_order(
        self,
        from_cur: str,
        to_cur: str,
        amount: float,
        receive_address: str,
        refund_address: str = "",
    ) -> SwapOrder:
        """Create a variable-rate shift."""
        from_q = self._qualify(from_cur)
        to_q = self._qualify(to_cur)
        payload = {
            "depositCoin": from_q,
            "settleCoin": to_q,
            "settleAddress": receive_address,
            "depositAmount": str(amount),
        }
        if refund_address:
            payload["refundAddress"] = refund_address
        if self.affiliate_id:
            payload["affiliateId"] = self.affiliate_id

        data = self._post("/shifts/variable", payload)

        return SwapOrder(
            id=data.get("id", ""),
            service=self.service_name,
            send_address=data.get("depositAddress", ""),
            send_amount=float(data.get("depositAmount", amount)),
            send_currency=from_cur.upper(),
            send_network=data.get("depositNetwork", from_cur.upper()),
            receive_address=receive_address,
            receive_amount=float(data.get("settleAmount", 0) or 0),
            receive_currency=to_cur.upper(),
            status=self._map_status(data.get("status", "waiting")),
            created_at=time.time(),
        )

    def get_order_status(self, order_id: str) -> SwapOrder:
        """Check shift status."""
        data = self._get(f"/shifts/{order_id}")

        return SwapOrder(
            id=order_id,
            service=self.service_name,
            send_address=data.get("depositAddress", ""),
            send_amount=float(data.get("depositAmount", 0) or 0),
            send_currency=(data.get("depositCoin", "") or "").upper(),
            send_network="",
            receive_address=data.get("settleAddress", ""),
            receive_amount=float(data.get("settleAmount", 0) or 0),
            receive_currency=(data.get("settleCoin", "") or "").upper(),
            status=self._map_status(data.get("status", "unknown")),
            tx_id_in=data.get("depositHash", "") or "",
            tx_id_out=data.get("settleHash", "") or "",
        )

    @staticmethod
    def _map_status(ss_status: str) -> str:
        mapping = {
            "waiting": "waiting",
            "pending": "confirming",
            "processing": "exchanging",
            "settling": "sending",
            "settled": "finished",
            "refund": "refunded",
            "refunding": "refunded",
            "expired": "failed",
        }
        return mapping.get(ss_status, ss_status)
