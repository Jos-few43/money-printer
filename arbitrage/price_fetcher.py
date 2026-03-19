from dataclasses import dataclass
import ccxt
import time
import logging

logger = logging.getLogger(__name__)

EXCHANGE_FEES = {
    "binanceus": {"maker": 0.001, "taker": 0.001},
    "bybit": {"maker": 0.001, "taker": 0.001},
    "kraken": {"maker": 0.0016, "taker": 0.0026},
}


@dataclass
class ArbOpportunity:
    timestamp: float
    type: str          # "cross" or "triangular"
    route: str         # e.g. "BTC/USDT:binanceus->bybit" or "USDT->BTC->ETH->USDT@binanceus"
    spread_pct: float  # gross spread before fees
    net_profit_pct: float  # net after fees + slippage
    volume_usd: float  # min 24h volume across legs
    exchange_a: str
    exchange_b: str    # same as exchange_a for triangular


class PriceFetcher:
    def __init__(self, exchanges: list[str], slippage_pct: float = 0.05):
        self.exchanges: dict[str, ccxt.Exchange] = {}
        self.fees = {}
        self.slippage_pct = slippage_pct / 100  # store as fraction

        for name in exchanges:
            exchange_class = getattr(ccxt, name)
            self.exchanges[name] = exchange_class({"enableRateLimit": True})
            self.fees[name] = EXCHANGE_FEES.get(
                name, {"maker": 0.002, "taker": 0.002}
            )
