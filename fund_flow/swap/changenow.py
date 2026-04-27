"""ChangeNow swap service integration (changenow.io/api)."""

import logging
import os
import time

import requests

from .base import SwapService, SwapQuote, SwapOrder

logger = logging.getLogger(__name__)

BASE_URL = "https://api.changenow.io/v2"


class ChangeNowService(SwapService):
    service_name = "changenow"
    base_url = BASE_URL

    def __init__(self, api_key: str = ""):
        self.api_key = api_key or os.environ.get("CHANGENOW_API_KEY", "")
        if not self.api_key:
            self._load_env()
            self.api_key = os.environ.get("CHANGENOW_API_KEY", "")

    def _load_env(self):
        env_path = os.path.join(os.path.dirname(__file__), "..", "..", ".env")
        if os.path.exists(env_path):
            with open(env_path) as f:
                for line in f:
                    line = line.strip()
                    if line and not line.startswith("#") and "=" in line:
                        key, _, value = line.partition("=")
                        os.environ.setdefault(key.strip(), value.strip())

    def _headers(self) -> dict:
        return {"x-changenow-api-key": self.api_key}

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

    def get_supported_currencies(self) -> list[str]:
        """Get list of supported currency tickers."""
        data = self._get("/exchange/currencies", {"active": "true"})
        return sorted(
            set(c["ticker"].upper() for c in data if c.get("ticker"))
        )

    def get_pair_info(self, from_cur: str, to_cur: str) -> dict:
        """Get min/max amounts for a pair."""
        from_cur = from_cur.lower()
        to_cur = to_cur.lower()
        try:
            data = self._get(
                "/exchange/min-amount",
                {
                    "fromCurrency": from_cur,
                    "toCurrency": to_cur,
                    "flow": "standard",
                },
            )
            return {
                "available": True,
                "min": float(data.get("minAmount", 0)),
                "max": (
                    float(data.get("maxAmount", 0))
                    if data.get("maxAmount")
                    else 999999
                ),
            }
        except requests.HTTPError as e:
            if e.response and e.response.status_code == 400:
                return {"available": False, "min": 0, "max": 0}
            raise

    def get_estimate(
        self,
        from_cur: str,
        to_cur: str,
        amount: float,
    ) -> SwapQuote:
        """Get estimated exchange rate."""
        from_cur_lower = from_cur.lower()
        to_cur_lower = to_cur.lower()

        data = self._get(
            "/exchange/estimated-amount",
            {
                "fromCurrency": from_cur_lower,
                "toCurrency": to_cur_lower,
                "fromAmount": str(amount),
                "flow": "standard",
            },
        )

        to_amount = float(data.get("toAmount", 0))
        network_fee = float(data.get("networkFee", 0))

        pair_info = self.get_pair_info(from_cur, to_cur)

        return SwapQuote(
            service=self.service_name,
            from_currency=from_cur.upper(),
            to_currency=to_cur.upper(),
            from_amount=amount,
            to_amount=to_amount,
            rate=to_amount / amount if amount > 0 else 0,
            min_amount=pair_info.get("min", 0),
            max_amount=pair_info.get("max", 999999),
            network_fee=network_fee,
            estimated_minutes=15,  # ChangeNow typical
        )

    def create_order(
        self,
        from_cur: str,
        to_cur: str,
        amount: float,
        receive_address: str,
        refund_address: str = "",
    ) -> SwapOrder:
        """Create a swap order."""
        payload = {
            "fromCurrency": from_cur.lower(),
            "toCurrency": to_cur.lower(),
            "fromAmount": str(amount),
            "address": receive_address,
            "flow": "standard",
        }
        if refund_address:
            payload["refundAddress"] = refund_address

        data = self._post("/exchange", payload)

        return SwapOrder(
            id=data.get("id", ""),
            service=self.service_name,
            send_address=data.get("payinAddress", ""),
            send_amount=float(data.get("fromAmount", amount)),
            send_currency=from_cur.upper(),
            send_network=data.get("payinExtraIdName", from_cur.upper()),
            receive_address=receive_address,
            receive_amount=float(data.get("toAmount", 0)),
            receive_currency=to_cur.upper(),
            status=self._map_status(data.get("status", "new")),
            created_at=time.time(),
        )

    def get_order_status(self, order_id: str) -> SwapOrder:
        """Check status of an existing order."""
        data = self._get(f"/exchange/by-id/{order_id}")

        return SwapOrder(
            id=order_id,
            service=self.service_name,
            send_address=data.get("payinAddress", ""),
            send_amount=float(data.get("fromAmount", 0) or 0),
            send_currency=(data.get("fromCurrency", "") or "").upper(),
            send_network="",
            receive_address=data.get("payoutAddress", ""),
            receive_amount=float(data.get("toAmount", 0) or 0),
            receive_currency=(data.get("toCurrency", "") or "").upper(),
            status=self._map_status(data.get("status", "unknown")),
            tx_id_in=data.get("payinHash", "") or "",
            tx_id_out=data.get("payoutHash", "") or "",
        )

    @staticmethod
    def _map_status(cn_status: str) -> str:
        """Map ChangeNow status to our standard status."""
        mapping = {
            "new": "waiting",
            "waiting": "waiting",
            "confirming": "confirming",
            "exchanging": "exchanging",
            "sending": "sending",
            "finished": "finished",
            "failed": "failed",
            "refunded": "refunded",
            "verifying": "confirming",
        }
        return mapping.get(cn_status, cn_status)
