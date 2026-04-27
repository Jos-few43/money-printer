"""Trocador swap service integration (trocador.app) — aggregator of aggregators."""

import logging
import os
import time

import requests

from .base import SwapService, SwapQuote, SwapOrder

logger = logging.getLogger(__name__)

BASE_URL = "https://trocador.app/api"


class TrocadorService(SwapService):
    """Trocador.app — compares rates across multiple swap services."""

    service_name = "trocador"
    base_url = BASE_URL

    def __init__(self, api_key: str = "", affiliate_id: str = ""):
        self.api_key = api_key or os.environ.get("TROCADOR_API_KEY", "")
        self.affiliate_id = affiliate_id
        if not self.api_key:
            self._load_env()
            self.api_key = os.environ.get("TROCADOR_API_KEY", "")

    def _load_env(self):
        env_path = os.path.join(os.path.dirname(__file__), "..", "..", ".env")
        if os.path.exists(env_path):
            with open(env_path) as f:
                for line in f:
                    line = line.strip()
                    if line and not line.startswith("#") and "=" in line:
                        key, _, value = line.partition("=")
                        os.environ.setdefault(key.strip(), value.strip())

    def _params(self, extra: dict = None) -> dict:
        p = {"api_key": self.api_key}
        if self.affiliate_id:
            p["ref"] = self.affiliate_id
        if extra:
            p.update(extra)
        return p

    def _get(self, path: str, params: dict = None) -> dict | list:
        resp = requests.get(
            f"{BASE_URL}{path}",
            params=self._params(params),
            timeout=20,
        )
        resp.raise_for_status()
        return resp.json()

    def _post(self, path: str, params: dict = None) -> dict:
        resp = requests.post(
            f"{BASE_URL}{path}",
            params=self._params(params),
            timeout=20,
        )
        resp.raise_for_status()
        return resp.json()

    def get_supported_currencies(self) -> list[str]:
        """Get supported coins (Trocador supports what its sub-services support)."""
        data = self._get("/coins")
        if isinstance(data, list):
            return sorted(
                set(
                    c.get("ticker", "").upper()
                    for c in data
                    if c.get("ticker")
                )
            )
        return []

    def get_pair_info(self, from_cur: str, to_cur: str) -> dict:
        """Get min/max via a rate query."""
        try:
            data = self._get(
                "/new_rate",
                {
                    "ticker_from": from_cur.lower(),
                    "ticker_to": to_cur.lower(),
                    "network_from": from_cur.lower(),
                    "network_to": to_cur.lower(),
                },
            )
            if isinstance(data, list) and data:
                best = data[0]
                return {
                    "available": True,
                    "min": float(best.get("minimum", 0)),
                    "max": (
                        float(best.get("maximum", 0))
                        if best.get("maximum")
                        else 999999
                    ),
                }
            return {"available": False, "min": 0, "max": 0}
        except requests.HTTPError:
            return {"available": False, "min": 0, "max": 0}

    def get_estimate(
        self,
        from_cur: str,
        to_cur: str,
        amount: float,
    ) -> SwapQuote:
        """Get best rate across all Trocador sub-services."""
        data = self._get(
            "/new_rate",
            {
                "ticker_from": from_cur.lower(),
                "ticker_to": to_cur.lower(),
                "network_from": from_cur.lower(),
                "network_to": to_cur.lower(),
                "amount_from": str(amount),
            },
        )

        if not data or not isinstance(data, list):
            raise ValueError(f"No rates available for {from_cur}->{to_cur}")

        # Trocador returns a list of offers from different services, sorted by rate
        best = data[0]

        to_amount = float(best.get("amount_to", 0))
        rate = to_amount / amount if amount > 0 else 0

        return SwapQuote(
            service=f"{self.service_name}:{best.get('provider', '?')}",
            from_currency=from_cur.upper(),
            to_currency=to_cur.upper(),
            from_amount=amount,
            to_amount=to_amount,
            rate=rate,
            min_amount=float(best.get("minimum", 0)),
            max_amount=(
                float(best.get("maximum", 0))
                if best.get("maximum")
                else 999999
            ),
            network_fee=float(best.get("network_fee", 0) or 0),
            estimated_minutes=float(best.get("duration", 15) or 15),
        )

    def get_all_estimates(
        self,
        from_cur: str,
        to_cur: str,
        amount: float,
    ) -> list[SwapQuote]:
        """Get rates from ALL sub-services (unique to Trocador as aggregator)."""
        data = self._get(
            "/new_rate",
            {
                "ticker_from": from_cur.lower(),
                "ticker_to": to_cur.lower(),
                "network_from": from_cur.lower(),
                "network_to": to_cur.lower(),
                "amount_from": str(amount),
            },
        )

        quotes = []
        if not isinstance(data, list):
            return quotes

        for offer in data:
            to_amount = float(offer.get("amount_to", 0))
            quotes.append(
                SwapQuote(
                    service=f"{self.service_name}:{offer.get('provider', '?')}",
                    from_currency=from_cur.upper(),
                    to_currency=to_cur.upper(),
                    from_amount=amount,
                    to_amount=to_amount,
                    rate=to_amount / amount if amount > 0 else 0,
                    min_amount=float(offer.get("minimum", 0)),
                    max_amount=(
                        float(offer.get("maximum", 0))
                        if offer.get("maximum")
                        else 999999
                    ),
                    network_fee=float(offer.get("network_fee", 0) or 0),
                    estimated_minutes=float(offer.get("duration", 15) or 15),
                )
            )

        return sorted(quotes, key=lambda q: -q.to_amount)

    def create_order(
        self,
        from_cur: str,
        to_cur: str,
        amount: float,
        receive_address: str,
        refund_address: str = "",
    ) -> SwapOrder:
        """Create a trade via the best available provider."""
        params = {
            "ticker_from": from_cur.lower(),
            "ticker_to": to_cur.lower(),
            "network_from": from_cur.lower(),
            "network_to": to_cur.lower(),
            "amount_from": str(amount),
            "address": receive_address,
        }
        if refund_address:
            params["refund"] = refund_address

        data = self._post("/new_trade", params)

        return SwapOrder(
            id=data.get("trade_id", "") or data.get("id", ""),
            service=f"{self.service_name}:{data.get('provider', '?')}",
            send_address=data.get("address_provider", ""),
            send_amount=float(data.get("amount_from", amount)),
            send_currency=from_cur.upper(),
            send_network=from_cur.upper(),
            receive_address=receive_address,
            receive_amount=float(data.get("amount_to", 0) or 0),
            receive_currency=to_cur.upper(),
            status=self._map_status(data.get("status", "waiting")),
            created_at=time.time(),
        )

    def get_order_status(self, order_id: str) -> SwapOrder:
        """Check trade status."""
        data = self._get(f"/trade/{order_id}")

        return SwapOrder(
            id=order_id,
            service=self.service_name,
            send_address=data.get("address_provider", ""),
            send_amount=float(data.get("amount_from", 0) or 0),
            send_currency=(data.get("ticker_from", "") or "").upper(),
            send_network="",
            receive_address=data.get("address", ""),
            receive_amount=float(data.get("amount_to", 0) or 0),
            receive_currency=(data.get("ticker_to", "") or "").upper(),
            status=self._map_status(data.get("status", "unknown")),
            tx_id_in=data.get("hash_in", "") or "",
            tx_id_out=data.get("hash_out", "") or "",
        )

    @staticmethod
    def _map_status(t_status: str) -> str:
        mapping = {
            "waiting": "waiting",
            "confirming": "confirming",
            "exchanging": "exchanging",
            "sending": "sending",
            "completed": "finished",
            "finished": "finished",
            "failed": "failed",
            "refunded": "refunded",
            "expired": "failed",
        }
        return mapping.get(t_status, t_status)
