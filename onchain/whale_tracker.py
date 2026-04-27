"""
Whale Wallet Tracker for large cryptocurrency movements.

Monitors blockchain for transactions exceeding configurable thresholds
(e.g., >1000 BTC, >10000 ETH) and generates trading signals based on
accumulation/distribution patterns.

Sources:
- Whale Alert API (real-time alerts)
- Glassnode/IntoTheBlock (aggregated metrics)
- Direct RPC monitoring (if running own nodes)
"""

import logging
import time
from dataclasses import dataclass
from typing import Optional

import httpx

logger = logging.getLogger(__name__)

WHALE_THRESHOLDS = {
    "BTC": 1000,  # 1000 BTC
    "ETH": 10000,  # 10000 ETH
    "USDT": 10000000,  # $10M USDT
    "USDC": 10000000,  # $10M USDC
}

WHALE_ALERT_API = "https://api.whale-alert.io/v1"


@dataclass
class WhaleTransaction:
    blockchain: str
    symbol: str
    amount: float
    amount_usd: float
    from_address: str
    to_address: str
    timestamp: int
    tx_hash: str
    from_owner: Optional[str] = None
    to_owner: Optional[str] = None


class WhaleTracker:
    """Track large cryptocurrency movements for trading signals."""

    def __init__(self, api_key: str = "", min_usd_value: float = 1000000):
        """
        Args:
            api_key: Whale Alert API key (optional, higher rate limits)
            min_usd_value: Minimum USD value to consider a "whale" transaction
        """
        self.api_key = api_key
        self.min_usd_value = min_usd_value
        self.client = httpx.Client(timeout=30.0)
        self._last_cursor: Optional[str] = None

    def fetch_recent_transactions(
        self, symbols: list[str], hours: float = 1.0, limit: int = 100
    ) -> list[WhaleTransaction]:
        """Fetch recent whale transactions from Whale Alert API.

        Args:
            symbols: List of symbols to monitor (e.g., ["btc", "eth"])
            hours: How far back to look
            limit: Max transactions to fetch

        Returns:
            List of WhaleTransaction objects
        """
        if not self.api_key:
            logger.warning("No API key - using demo mode (limited data)")

        params = {
            "api_key": self.api_key or "demo",
            "min_value": int(self.min_usd_value),
            "limit": limit,
            "currency": ",".join(s.lower() for s in symbols),
        }

        try:
            resp = self.client.get(
                f"{WHALE_ALERT_API}/transactions",
                params=params,
            )
            resp.raise_for_status()
            data = resp.json()

            transactions = []
            for tx in data.get("transactions", []):
                wt = WhaleTransaction(
                    blockchain=tx.get("blockchain", "unknown"),
                    symbol=tx.get("symbol", "").upper(),
                    amount=float(tx.get("amount", 0)),
                    amount_usd=float(tx.get("amount_usd", 0)),
                    from_address=tx.get("from", {}).get("address", ""),
                    to_address=tx.get("to", {}).get("address", ""),
                    timestamp=int(tx.get("timestamp", time.time())),
                    tx_hash=tx.get("hash", ""),
                    from_owner=tx.get("from", {}).get("owner"),
                    to_owner=tx.get("to", {}).get("owner"),
                )
                transactions.append(wt)

            return transactions

        except Exception as e:
            logger.error("Failed to fetch whale transactions: %s", e)
            return []

    def calculate_net_flow(
        self,
        transactions: list[WhaleTransaction],
        exchange_addresses: dict[str, str],
    ) -> dict[str, float]:
        """Calculate net flow to/from exchanges.

        Args:
            transactions: List of whale transactions
            exchange_addresses: Map of exchange name to address patterns

        Returns:
            Dict of symbol -> net flow (positive = inflow to exchanges)
        """
        flows = {}

        for tx in transactions:
            sym = tx.symbol.upper()
            if sym not in flows:
                flows[sym] = 0.0

            # Check if to/from known exchanges
            is_to_exchange = any(
                ex_addr.lower() in tx.to_address.lower()
                for ex_addr in exchange_addresses.values()
            )
            is_from_exchange = any(
                ex_addr.lower() in tx.from_address.lower()
                for ex_addr in exchange_addresses.values()
            )

            if is_to_exchange and not is_from_exchange:
                # Inflow to exchange (potential sell pressure)
                flows[sym] += tx.amount
            elif is_from_exchange and not is_to_exchange:
                # Outflow from exchange (potential accumulation)
                flows[sym] -= tx.amount

        return flows

    def get_trading_signal(
        self, net_flows: dict[str, float], threshold_pct: float = 0.01
    ) -> dict[str, str]:
        """Generate trading signals from net flows.

        Args:
            net_flows: Net flow by symbol
            threshold_pct: Minimum flow % to generate signal

        Returns:
            Dict of symbol -> signal ("buy", "sell", "neutral")
        """
        signals = {}

        for symbol, flow in net_flows.items():
            # Threshold in absolute coins
            threshold = WHALE_THRESHOLDS.get(symbol, 1000) * threshold_pct

            if flow > threshold:
                # Large inflow to exchanges = sell pressure
                signals[symbol] = "sell"
            elif flow < -threshold:
                # Large outflow from exchanges = accumulation
                signals[symbol] = "buy"
            else:
                signals[symbol] = "neutral"

        return signals


class WhaleAlertFeed:
    """Real-time websocket feed for whale transactions."""

    def __init__(self, api_key: str, symbols: list[str]):
        self.api_key = api_key
        self.symbols = symbols
        self._running = False

    def start(self, callback):
        """Start the websocket feed."""
        self._running = True
        logger.info("Starting Whale Alert feed for %s", self.symbols)

        # WebSocket implementation would go here
        # For now, poll-based fallback
        tracker = WhaleTracker(self.api_key)

        while self._running:
            try:
                txs = tracker.fetch_recent_transactions(
                    self.symbols, hours=0.1
                )
                for tx in txs:
                    callback(tx)
                time.sleep(30)  # Poll every 30 seconds
            except Exception as e:
                logger.error("Whale feed error: %s", e)
                time.sleep(60)

    def stop(self):
        """Stop the feed."""
        self._running = False
