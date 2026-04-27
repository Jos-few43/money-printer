"""
Exchange Inflow/Outflow Tracker

Monitors cryptocurrency flows into and out of exchanges.
Large inflows often precede sell pressure (distribution).
Large outflows often indicate accumulation (removing from exchanges).

Uses:
- Glassnode API (on-chain analytics)
- IntoTheBlock API (exchange flows)
- Direct exchange wallet monitoring
"""

import logging
import time
from dataclasses import dataclass
from typing import Optional

import httpx

logger = logging.getLogger(__name__)


@dataclass
class ExchangeFlow:
    symbol: str
    exchange: str
    inflow: float  # Coins flowing INTO exchange
    outflow: float  # Coins flowing OUT of exchange
    netflow: float  # inflow - outflow
    inflow_usd: float
    outflow_usd: float
    netflow_usd: float
    timestamp: int


class ExchangeFlowTracker:
    """Track exchange inflows and outflows for trading signals."""

    def __init__(self, glassnode_api_key: str = ""):
        self.glassnode_api_key = glassnode_api_key
        self.client = httpx.Client(timeout=30.0)

    def fetch_glassnode_flows(
        self,
        symbol: str,
        exchange: str = "aggregated",
        lookback_hours: int = 24,
    ) -> Optional[ExchangeFlow]:
        """Fetch exchange flows from Glassnode API.

        Args:
            symbol: Asset symbol (btc, eth)
            exchange: Exchange name or "aggregated"
            lookback_hours: How far back to look

        Returns:
            ExchangeFlow object or None
        """
        if not self.glassnode_api_key:
            logger.warning("No Glassnode API key configured")
            return None

        try:
            # Glassnode endpoint for exchange flows
            endpoint = f"https://api.glassnode.com/v1/metrics/transactions/transfers_to_exchanges_{exchange}"

            resp = self.client.get(
                endpoint,
                params={
                    "a": symbol.lower(),
                    "i": "24h",
                    "api_key": self.glassnode_api_key,
                },
            )
            resp.raise_for_status()
            data = resp.json()

            if not data:
                return None

            # Get most recent data point
            latest = data[-1]
            inflow = float(latest.get("v", 0))

            # Fetch outflows
            outflow_endpoint = endpoint.replace("to", "from")
            resp = self.client.get(
                outflow_endpoint,
                params={
                    "a": symbol.lower(),
                    "i": "24h",
                    "api_key": self.glassnode_api_key,
                },
            )
            resp.raise_for_status()
            outflow_data = resp.json()
            outflow = (
                float(outflow_data[-1].get("v", 0)) if outflow_data else 0
            )

            # Get price for USD conversion
            price = self._get_price(symbol)

            return ExchangeFlow(
                symbol=symbol.upper(),
                exchange=exchange,
                inflow=inflow,
                outflow=outflow,
                netflow=inflow - outflow,
                inflow_usd=inflow * price,
                outflow_usd=outflow * price,
                netflow_usd=(inflow - outflow) * price,
                timestamp=int(time.time()),
            )

        except Exception as e:
            logger.error("Glassnode API error: %s", e)
            return None

    def _get_price(self, symbol: str) -> float:
        """Get current price for USD conversion."""
        try:
            resp = self.client.get(
                "https://api.coingecko.com/api/v3/simple/price",
                params={
                    "ids": symbol.lower(),
                    "vs_currencies": "usd",
                },
            )
            resp.raise_for_status()
            data = resp.json()
            return float(data.get(symbol.lower(), {}).get("usd", 0))
        except Exception:
            # Fallback prices
            prices = {"btc": 65000, "eth": 3500}
            return prices.get(symbol.lower(), 0)

    def get_trading_signal(
        self,
        flow: ExchangeFlow,
        threshold_usd: float = 10000000,  # $10M
    ) -> str:
        """Generate trading signal from exchange flow.

        Args:
            flow: ExchangeFlow data
            threshold_usd: Minimum flow to generate signal

        Returns:
            Signal: "buy", "sell", or "neutral"
        """
        if abs(flow.netflow_usd) < threshold_usd:
            return "neutral"

        if flow.netflow > 0:
            # Large inflow = potential sell pressure
            return "sell"
        else:
            # Large outflow = potential accumulation
            return "buy"


class ExchangeBalanceTracker:
    """Track exchange balances over time for trend analysis."""

    def __init__(self):
        self.balances: dict[str, dict[str, float]] = {}
        self._history: list[dict] = []

    def update_balance(self, exchange: str, symbol: str, balance: float):
        """Record exchange balance."""
        if exchange not in self.balances:
            self.balances[exchange] = {}

        old_balance = self.balances[exchange].get(symbol, 0)
        self.balances[exchange][symbol] = balance

        # Record change
        self._history.append(
            {
                "timestamp": int(time.time()),
                "exchange": exchange,
                "symbol": symbol,
                "balance": balance,
                "change": balance - old_balance,
            }
        )

    def get_balance_trend(
        self, exchange: str, symbol: str, hours: int = 24
    ) -> dict:
        """Get balance trend for an exchange.

        Returns:
            Dict with trend info
        """
        cutoff = int(time.time()) - (hours * 3600)
        relevant = [
            h
            for h in self._history
            if h["exchange"] == exchange
            and h["symbol"] == symbol
            and h["timestamp"] > cutoff
        ]

        if not relevant:
            return {"trend": "neutral", "change_pct": 0}

        first = relevant[0]["balance"]
        last = relevant[-1]["balance"]

        if first == 0:
            change_pct = 0
        else:
            change_pct = (last - first) / first * 100

        if change_pct > 5:
            trend = "increasing"
        elif change_pct < -5:
            trend = "decreasing"
        else:
            trend = "stable"

        return {
            "trend": trend,
            "change_pct": change_pct,
            "start_balance": first,
            "end_balance": last,
        }

    def get_accumulation_signal(
        self, symbol: str, threshold_pct: float = 5.0
    ) -> str:
        """Detect accumulation/distribution across all exchanges.

        Returns:
            "accumulation", "distribution", or "neutral"
        """
        total_change = 0
        total_start = 0

        for exchange in self.balances:
            trend = self.get_balance_trend(
                exchange, symbol, hours=168
            )  # 7 days
            total_change += trend.get("change_pct", 0)
            total_start += trend.get("start_balance", 0)

        if total_start == 0:
            return "neutral"

        avg_change = total_change / len(self.balances) if self.balances else 0

        if avg_change < -threshold_pct:
            # Balances decreasing = accumulation
            return "accumulation"
        elif avg_change > threshold_pct:
            # Balances increasing = distribution
            return "distribution"
        else:
            return "neutral"
