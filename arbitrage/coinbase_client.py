"""Coinbase Advanced Trade API client."""

import time
import hmac
import hashlib
import base64
import logging
import requests
from typing import Optional
from dataclasses import dataclass

logger = logging.getLogger(__name__)


@dataclass
class CoinbaseConfig:
    api_key: str = ""
    api_secret: str = ""
    sandbox: bool = False


class CoinbaseClient:
    BASE_URL = "https://api.coinbase.com"
    SANDBOX_URL = "https://api-public.sandbox.coinbase.com"

    def __init__(self, config: Optional[CoinbaseConfig] = None):
        self.config = config or CoinbaseConfig()
        self.base_url = (
            self.SANDBOX_URL if self.config.sandbox else self.BASE_URL
        )
        self.session = requests.Session()
        self.session.headers.update(
            {
                "Content-Type": "application/json",
                "Accept": "application/json",
            }
        )

    def _generate_signature(
        self, method: str, path: str, timestamp: str, body: str = ""
    ) -> str:
        message = timestamp + method + path + body
        signature = hmac.new(
            base64.b64decode(self.config.api_secret),
            message.encode(),
            hashlib.sha256,
        ).digest()
        return base64.b64encode(signature).decode()

    def _authenticate_request(
        self, method: str, path: str, body: str = ""
    ) -> dict:
        if not self.config.api_key:
            return {}

        timestamp = str(int(time.time()))
        signature = self._generate_signature(method, path, timestamp, body)

        return {
            "CB-ACCESS-KEY": self.config.api_key,
            "CB-ACCESS-SIGN": signature,
            "CB-ACCESS-TIMESTAMP": timestamp,
        }

    def get_spot_price(self, product_id: str) -> Optional[dict]:
        url = f"{self.base_url}/api/v3/brokerage/products/{product_id}"

        headers = self._authenticate_request(
            "GET", f"/api/v3/brokerage/products/{product_id}"
        )
        if headers:
            self.session.headers.update(headers)

        try:
            response = self.session.get(url, timeout=10)

            if response.status_code == 200:
                data = response.json()
                return {
                    "price": float(data.get("price", 0)),
                    "product_id": product_id,
                    "timestamp": time.time(),
                }
            elif response.status_code == 401:
                return self._get_public_price(product_id)
            else:
                logger.warning(
                    f"Coinbase API error {response.status_code}: {response.text[:100]}"
                )
                return self._get_public_price(product_id)
        except Exception as e:
            logger.error(f"Coinbase request failed: {e}")
            return self._get_public_price(product_id)

    def _get_public_price(self, product_id: str) -> Optional[dict]:
        try:
            url = f"{self.base_url}/v2/prices/{product_id}/spot"
            response = self.session.get(url, timeout=10)
            if response.status_code == 200:
                data = response.json()
                return {
                    "price": float(data.get("data", {}).get("amount", 0)),
                    "product_id": product_id,
                    "timestamp": time.time(),
                }
        except Exception as e:
            logger.warning(f"Public price fallback failed: {e}")
        return None

    def get_products(self) -> list:
        url = f"{self.base_url}/api/v3/brokerage/products"
        try:
            response = self.session.get(url, timeout=10)
            if response.status_code == 200:
                return response.json().get("products", [])
        except Exception as e:
            logger.error(f"Failed to get products: {e}")
        return []

    def get_candles(
        self,
        product_id: str,
        granularity: str = "ONE_MINUTE",
        start: Optional[str] = None,
        end: Optional[str] = None,
    ) -> list:
        params = {"product_id": product_id, "granularity": granularity}
        if start:
            params["start"] = start
        if end:
            params["end"] = end

        url = f"{self.base_url}/api/v3/brokerage/products/{product_id}/candles"
        try:
            response = self.session.get(url, params=params, timeout=10)
            if response.status_code == 200:
                return response.json().get("candles", [])
        except Exception as e:
            logger.error(f"Failed to get candles: {e}")
        return []

    def get_fees(self) -> Optional[dict]:
        if not self.config.api_key:
            logger.info("No API key - using default fee rates")
            return None

        url = f"{self.base_url}/api/v3/brokerage/fees"

        headers = self._authenticate_request("GET", "/api/v3/brokerage/fees")
        if not headers:
            return None

        self.session.headers.update(headers)
        try:
            response = self.session.get(url, timeout=10)
            if response.status_code == 200:
                return response.json()
        except Exception as e:
            logger.error(f"Failed to get fees: {e}")
        return None

    def get_order_book(
        self, product_id: str, limit: int = 100
    ) -> Optional[dict]:
        url = f"{self.base_url}/api/v3/brokerage/products/{product_id}/book"
        params = {"limit": limit}

        headers = self._authenticate_request(
            "GET", f"/api/v3/brokerage/products/{product_id}/book"
        )
        if headers:
            self.session.headers.update(headers)

        try:
            response = self.session.get(url, params=params, timeout=10)
            if response.status_code == 200:
                data = response.json()
                return {
                    "bids": data.get("bids", []),
                    "asks": data.get("asks", []),
                    "product_id": product_id,
                }
        except Exception as e:
            logger.error(f"Failed to get order book: {e}")
        return None
