"""Unified rate comparison across swap services and CEX prices."""

import json
import logging
import os
from dataclasses import dataclass

from .base import SwapService
from .changenow import ChangeNowService
from .sideshift import SideShiftService
from .trocador import TrocadorService

logger = logging.getLogger(__name__)

CONFIG_PATH = os.path.join(
    os.path.dirname(__file__), "..", "..", "config", "swap-services.json"
)


@dataclass
class RateComparison:
    """A rate from any source (swap service or CEX)."""

    source: (
        str  # "changenow", "sideshift", "trocador:provider", "kraken", etc.
    )
    source_type: str  # "swap" or "cex"
    from_currency: str
    to_currency: str
    rate: float
    net_amount: float  # what you actually receive after fees
    fee_estimate: float  # total fees (swap fee + network fee)
    estimated_minutes: float
    min_amount: float
    max_amount: float


def load_swap_config() -> dict:
    """Load swap service config."""
    if not os.path.exists(CONFIG_PATH):
        return {"enabled_services": []}
    with open(CONFIG_PATH) as f:
        return json.load(f)


def create_services(config: dict = None) -> list[SwapService]:
    """Instantiate enabled swap services."""
    if config is None:
        config = load_swap_config()

    services = []
    enabled = config.get("enabled_services", [])

    if "changenow" in enabled:
        services.append(ChangeNowService())
    if "sideshift" in enabled:
        sscfg = config.get("sideshift", {})
        services.append(
            SideShiftService(
                affiliate_id=sscfg.get("affiliate_id", ""),
            )
        )
    if "trocador" in enabled:
        tcfg = config.get("trocador", {})
        services.append(
            TrocadorService(
                affiliate_id=tcfg.get("affiliate_id", ""),
            )
        )

    return services


class SwapRateComparator:
    """Compare rates across swap services and CEX spot prices."""

    def __init__(self, services: list[SwapService] = None):
        if services is None:
            services = create_services()
        self.services = services

    def compare_rates(
        self,
        from_cur: str,
        to_cur: str,
        amount: float,
    ) -> list[RateComparison]:
        """Get rates from all enabled swap services and CEX.

        Returns sorted by net_amount (best rate first).
        """
        results = []

        # Swap service quotes
        for svc in self.services:
            try:
                if isinstance(svc, TrocadorService):
                    # Trocador returns multiple quotes from sub-services
                    quotes = svc.get_all_estimates(from_cur, to_cur, amount)
                    for q in quotes[:5]:  # top 5 from trocador
                        results.append(
                            RateComparison(
                                source=q.service,
                                source_type="swap",
                                from_currency=from_cur.upper(),
                                to_currency=to_cur.upper(),
                                rate=q.rate,
                                net_amount=q.to_amount,
                                fee_estimate=q.network_fee,
                                estimated_minutes=q.estimated_minutes,
                                min_amount=q.min_amount,
                                max_amount=q.max_amount,
                            )
                        )
                else:
                    q = svc.get_estimate(from_cur, to_cur, amount)
                    results.append(
                        RateComparison(
                            source=svc.service_name,
                            source_type="swap",
                            from_currency=from_cur.upper(),
                            to_currency=to_cur.upper(),
                            rate=q.rate,
                            net_amount=q.to_amount,
                            fee_estimate=q.network_fee,
                            estimated_minutes=q.estimated_minutes,
                            min_amount=q.min_amount,
                            max_amount=q.max_amount,
                        )
                    )
            except Exception as e:
                logger.warning(
                    "Failed to get %s rate from %s: %s",
                    f"{from_cur}/{to_cur}",
                    svc.service_name,
                    e,
                )

        # CEX spot prices for comparison
        cex_rate = self._get_cex_rate(from_cur, to_cur)
        if cex_rate:
            for exchange, rate in cex_rate.items():
                results.append(
                    RateComparison(
                        source=exchange,
                        source_type="cex",
                        from_currency=from_cur.upper(),
                        to_currency=to_cur.upper(),
                        rate=rate,
                        net_amount=amount * rate,  # before trading fees
                        fee_estimate=0,  # CEX fees vary
                        estimated_minutes=0,
                        min_amount=0,
                        max_amount=999999,
                    )
                )

        return sorted(results, key=lambda r: -r.net_amount)

    def find_arb_opportunities(
        self,
        from_cur: str,
        to_cur: str,
        amount: float,
        min_spread_pct: float = 1.0,
    ) -> list[dict]:
        """Find profitable spreads between swap services and CEX."""
        rates = self.compare_rates(from_cur, to_cur, amount)
        if not rates:
            return []

        swap_rates = [r for r in rates if r.source_type == "swap"]
        cex_rates = [r for r in rates if r.source_type == "cex"]

        if not swap_rates or not cex_rates:
            return []

        opportunities = []
        best_cex = max(cex_rates, key=lambda r: r.rate)

        for swap in swap_rates:
            # Arb: buy on swap (lower rate), sell on CEX (higher rate)
            if best_cex.rate > 0:
                spread_pct = (swap.rate - best_cex.rate) / best_cex.rate * 100
                if abs(spread_pct) >= min_spread_pct:
                    opportunities.append(
                        {
                            "swap_source": swap.source,
                            "cex_source": best_cex.source,
                            "swap_rate": swap.rate,
                            "cex_rate": best_cex.rate,
                            "spread_pct": round(spread_pct, 3),
                            "profit_estimate": round(
                                abs(swap.net_amount - best_cex.net_amount), 4
                            ),
                            "pair": f"{from_cur}/{to_cur}",
                            "amount": amount,
                        }
                    )

        return sorted(opportunities, key=lambda o: -abs(o["spread_pct"]))

    @staticmethod
    def _get_cex_rate(from_cur: str, to_cur: str) -> dict:
        """Get spot rates from available CEXes via CCXT."""
        rates = {}
        try:
            import ccxt

            # Only check exchanges we have configured
            for name in ["kraken", "binanceus"]:
                try:
                    exchange = getattr(ccxt, name)({"enableRateLimit": True})
                    pair = f"{from_cur.upper()}/{to_cur.upper()}"
                    ticker = exchange.fetch_ticker(pair)
                    if ticker and ticker.get("last"):
                        rates[name] = ticker["last"]
                except Exception:
                    pass
        except ImportError:
            pass
        return rates
