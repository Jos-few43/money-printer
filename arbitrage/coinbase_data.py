import logging
from typing import Optional
from .coinbase_client import CoinbaseClient, CoinbaseConfig


logger = logging.getLogger(__name__)


class CoinbaseDataFetcher:
    PAIR_MAP = {
        "BTC/USDT": "BTC-USD",
        "ETH/USDT": "ETH-USD",
        "SOL/USDT": "SOL-USD",
        "XRP/USDT": "XRP-USD",
        "ADA/USDT": "ADA-USD",
        "DOGE/USDT": "DOGE-USD",
        "LINK/USDT": "LINK-USD",
        "AVAX/USDT": "AVAX-USD",
        "DOT/USDT": "DOT-USD",
        "ATOM/USDT": "ATOM-USD",
        "SHIB/USDT": "SHIB-USD",
        "APE/USDT": "APE-USD",
        "ETH/BTC": "ETH-BTC",
        "SOL/BTC": "SOL-BTC",
        "LINK/ETH": "LINK-ETH",
        "LINK/BTC": "LINK-BTC",
    }

    def __init__(self, config: Optional[CoinbaseConfig] = None):
        self.client = CoinbaseClient(config)

    def fetch_ticker(self, pair: str) -> Optional[dict]:
        product_id = self.PAIR_MAP.get(pair, pair.replace("/", "-"))
        result = self.client.get_spot_price(product_id)

        if not result:
            return None

        price = float(result["price"])
        spread = price * 0.001
        return {
            "symbol": pair,
            "bid": price - spread,
            "ask": price + spread,
            "last": price,
            "timestamp": int(result["timestamp"] * 1000),
            "quoteVolume": 0,
        }

    def fetch_tickers(self, pairs: list[str]) -> dict:
        result = {}
        for pair in pairs:
            ticker = self.fetch_ticker(pair)
            if ticker:
                result[pair] = ticker
        return result

    def fetch_order_book(self, pair: str, limit: int = 100) -> Optional[dict]:
        product_id = self.PAIR_MAP.get(pair, pair.replace("/", "-"))
        result = self.client.get_order_book(product_id, limit)

        if not result:
            ticker = self.fetch_ticker(pair)
            if not ticker:
                return None
            price = ticker["last"]
            return {
                "symbol": pair,
                "bids": [[price * 0.999, 0.1]] * limit,
                "asks": [[price * 1.001, 0.1]] * limit,
                "timestamp": ticker["timestamp"],
            }

        return {
            "symbol": pair,
            "bids": result.get("bids", [])[:limit],
            "asks": result.get("asks", [])[:limit],
            "timestamp": int(result.get("timestamp", 0)),
        }
