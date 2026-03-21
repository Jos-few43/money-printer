"""
venue_optimizer.py — Cross-exchange venue routing for multi-exchange Freqtrade setup.

Queries Binance.US and Kraken in parallel, computes all-in entry cost
(price × (1 + fee_rate)), and returns the cheaper venue.

Usage from a strategy hook:
    from automation.venue_optimizer import get_best_venue
    best_exchange, quote = get_best_venue(pair)
    if best_exchange != current_exchange:
        return False  # reject on current, route to best_exchange instance
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Optional
import ccxt


# ---------------------------------------------------------------------------
# Exchange definitions
# ---------------------------------------------------------------------------

EXCHANGES: dict[str, dict] = {
    "binanceus": {
        "id": "binanceus",
        "class": ccxt.binanceus,
        "maker_fee": 0.001,  # 0.10%
        "taker_fee": 0.001,  # 0.10%
    },
    "kraken": {
        "id": "kraken",
        "class": ccxt.kraken,
        "maker_fee": 0.0016,  # 0.16%
        "taker_fee": 0.0026,  # 0.26%
    },
}

# Per-exchange pair normalization: Freqtrade pair → CCXT symbol
# Binance.US uses USDT pairs; Kraken uses USD/EUR pairs for many assets.
PAIR_MAP: dict[str, dict[str, str]] = {
    # Binance.US (USDT pairs)
    "binanceus": {
        "BTC/USDT": "BTC/USDT",
        "ETH/USDT": "ETH/USDT",
        "SOL/USDT": "SOL/USDT",
        "AVAX/USDT": "AVAX/USDT",
        "LINK/USDT": "LINK/USDT",
        "DOT/USDT": "DOT/USDT",
        "MATIC/USDT": "MATIC/USDT",
        "ADA/USDT": "ADA/USDT",
        "ATOM/USDT": "ATOM/USDT",
        "NEAR/USDT": "NEAR/USDT",
        "XMR/USDT": "XMR/USDT",
        "ALGO/USDT": "ALGO/USDT",
        "XTZ/USDT": "XTZ/USDT",
    },
    # Kraken (USD/EUR pairs; some USDT pairs exist)
    "kraken": {
        "BTC/USDT": "XBT/USDT",  # Kraken uses XBT not BTC
        "ETH/USDT": "ETH/USDT",
        "SOL/USDT": "SOL/USDT",
        "AVAX/USDT": "AVAX/USDT",
        "LINK/USDT": "LINK/USD",
        "DOT/USDT": "DOT/USDT",
        "MATIC/USDT": "MATIC/USD",
        "ADA/USDT": "ADA/USD",
        "ATOM/USDT": "ATOM/USD",
        "NEAR/USDT": "NEAR/USD",
        "XMR/USDT": "XMR/USD",
        "ALGO/USDT": "ALGO/USD",
        "XTZ/USDT": "XTZ/USD",
    },
}


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------


@dataclass(slots=True)
class VenueQuote:
    exchange: str
    symbol: str
    bid: float  # best bid (sell price from exchange perspective)
    ask: float  # best ask (buy price from exchange perspective)
    spread_pct: float
    maker_fee: float
    taker_fee: float
    all_in_cost_bps: float  # all-in cost in basis points above mid (1 bps = 0.01%)

    @property
    def mid(self) -> float:
        return (self.bid + self.ask) / 2

    @property
    def all_in_cost_pct(self) -> float:
        """Total entry cost as a percentage (price impact + fees)."""
        return self.all_in_cost_bps / 100


@dataclass(slots=True)
class RoutingDecision:
    pair: str
    best_venue: str
    best_quote: VenueQuote
    second_venue: Optional[str]
    second_quote: Optional[VenueQuote]
    savings_bps: float  # how much cheaper the best venue is vs second-best

    @property
    def best_symbol(self) -> str:
        return PAIR_MAP[self.best_venue].get(self.pair, self.pair)

    @property
    def second_symbol(self) -> Optional[str]:
        if self.second_venue and self.second_quote:
            return PAIR_MAP[self.second_venue].get(self.pair, self.pair)
        return None


# ---------------------------------------------------------------------------
# Core routing logic
# ---------------------------------------------------------------------------


async def _fetch_quote(
    exchange_id: str,
    symbol: str,
    fee_rate: float,
) -> Optional[VenueQuote]:
    """
    Fetch best bid/ask from one exchange and compute all-in cost.

    The all-in cost metric is the effective entry price for a buy order:
        effective_price = ask * (1 + taker_fee)

    We express this as basis points above the mid price:
        all_in_cost_bps = ((ask * (1 + fee)) - mid) / mid * 10000

    Lower is better — indicates the cheapest all-in entry cost.
    """
    cfg = EXCHANGES[exchange_id]
    ex = cfg["class"]({"enableRateLimit": True})

    # Normalize symbol for CCXT
    normalized = PAIR_MAP.get(exchange_id, {}).get(symbol, symbol)

    try:
        order_book = await asyncio.wait_for(
            asyncio.get_event_loop().run_in_executor(
                None, ex.fetch_order_book, normalized, 1
            ),
            timeout=10.0,
        )
    except Exception:
        return None

    bid = order_book.get("bids", [[None]])[0][0]
    ask = order_book.get("asks", [[None]])[0][0]

    if bid is None or ask is None:
        return None

    spread_pct = (ask - bid) / bid * 100
    mid = (bid + ask) / 2

    # All-in cost: how many bps above mid does a taker buy cost?
    all_in_cost_bps = ((ask * (1 + fee_rate)) - mid) / mid * 10_000

    return VenueQuote(
        exchange=exchange_id,
        symbol=normalized,
        bid=bid,
        ask=ask,
        spread_pct=spread_pct,
        maker_fee=cfg["maker_fee"],
        taker_fee=fee_rate,
        all_in_cost_bps=all_in_cost_bps,
    )


async def get_venue_quotes(pair: str) -> dict[str, VenueQuote | None]:
    """
    Query all configured exchanges for the given pair.
    Returns {exchange_id: VenueQuote or None}.
    """
    tasks = {
        ex_id: _fetch_quote(ex_id, pair, EXCHANGES[ex_id]["taker_fee"])
        for ex_id in EXCHANGES
    }
    results = await asyncio.gather(*tasks.values())
    return dict(zip(EXCHANGES.keys(), results))


async def get_best_venue(pair: str) -> RoutingDecision:
    """
    Determine the cheapest all-in venue for entering a position.

    Returns RoutingDecision with best + second-best venues and savings.

    Usage in confirm_trade_entry:
        decision = await get_best_venue(pair)
        if decision.best_venue != current_exchange:
            return False  # reject here; other bot will pick it up
        return True
    """
    quotes = await get_venue_quotes(pair)

    # Filter to only exchanges that have a valid quote for this pair
    valid = {k: v for k, v in quotes.items() if v is not None}

    if not valid:
        raise ValueError(f"No venue returned quotes for {pair}")

    # Sort by all-in cost (lower is better)
    sorted_venues = sorted(valid.items(), key=lambda x: x[1].all_in_cost_bps)

    best_ex, best_quote = sorted_venues[0]
    second_ex, second_quote = (
        sorted_venues[1] if len(sorted_venues) > 1 else (None, None)
    )

    savings_bps = (
        (second_quote.all_in_cost_bps - best_quote.all_in_cost_bps)
        if second_quote
        else 0.0
    )

    return RoutingDecision(
        pair=pair,
        best_venue=best_ex,
        best_quote=best_quote,
        second_venue=second_ex,
        second_quote=second_quote,
        savings_bps=savings_bps,
    )


# ---------------------------------------------------------------------------
# Sync wrapper (for use in Freqtrade hooks — runs in async event loop)
# ---------------------------------------------------------------------------


def sync_get_best_venue(pair: str) -> RoutingDecision:
    """
    Synchronous wrapper around async get_best_venue.
    Creates a fresh event loop per call to avoid loop reuse issues.
    """
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(get_best_venue(pair))
    finally:
        loop.close()


def sync_get_venue_quotes(pair: str) -> dict[str, VenueQuote | None]:
    """Synchronous wrapper around async get_venue_quotes."""
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(get_venue_quotes(pair))
    finally:
        loop.close()


# ---------------------------------------------------------------------------
# CLI for quick testing
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    import sys

    pair = sys.argv[1] if len(sys.argv) > 1 else "XMR/USDT"
    print(f"\n=== Venue routing for {pair} ===\n")

    decision = sync_get_best_venue(pair)

    for ex_id, quote in [
        (decision.best_venue, decision.best_quote),
        *(
            [(decision.second_venue, decision.second_quote)]
            if decision.second_quote
            else []
        ),
    ]:
        if quote is None:
            continue
        print(f"  [{ex_id}]")
        print(f"    Bid:   ${quote.bid:.4f}")
        print(f"    Ask:   ${quote.ask:.4f}")
        print(f"    Mid:   ${quote.mid:.4f}")
        print(f"    Spread: {quote.spread_pct:.3f}%")
        print(f"    Taker fee: {quote.taker_fee * 100:.2f}%")
        print(
            f"    All-in cost: {quote.all_in_cost_bps:.1f} bps ({quote.all_in_cost_pct:.4f}%)"
        )
        print()

    print(f"  --> BEST: {decision.best_venue} ({decision.best_symbol})")
    if decision.second_venue:
        print(
            f"      Savings vs {decision.second_venue}: {decision.savings_bps:.1f} bps"
        )
