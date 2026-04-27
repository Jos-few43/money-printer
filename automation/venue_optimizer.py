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
import logging
import time
from collections import defaultdict
from dataclasses import dataclass
from typing import Optional

import ccxt

logger = logging.getLogger("venue_optimizer")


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
# Circuit breaker + health tracking
# ---------------------------------------------------------------------------

DEFAULT_CIRCUIT_BREAKER_THRESHOLD = (
    5  # consecutive failures before marking unhealthy
)
DEFAULT_CIRCUIT_BREAKER_RESET_SECS = 300  # 5 minutes
DEFAULT_FETCH_TIMEOUT_SECS = 5.0
DEFAULT_MAX_RETRIES = 3


@dataclass
class VenueHealth:
    consecutive_failures: int = 0
    total_requests: int = 0
    total_successes: int = 0
    last_failure_ts: float = 0.0
    last_success_ts: float = 0.0
    avg_latency_ms: float = 0.0
    _latency_sum_ms: float = 0.0

    def record_success(self, latency_ms: float) -> None:
        self.consecutive_failures = 0
        self.total_requests += 1
        self.total_successes += 1
        self.last_success_ts = time.time()
        self._latency_sum_ms += latency_ms
        self.avg_latency_ms = self._latency_sum_ms / self.total_successes

    def record_failure(self) -> None:
        self.consecutive_failures += 1
        self.total_requests += 1
        self.last_failure_ts = time.time()

    @property
    def is_healthy(self) -> bool:
        return self.consecutive_failures < DEFAULT_CIRCUIT_BREAKER_THRESHOLD

    @property
    def success_rate(self) -> float:
        if self.total_requests == 0:
            return 1.0
        return self.total_successes / self.total_requests


class CircuitBreaker:
    """
    Per-venue circuit breaker that tracks consecutive failures and
    prevents routing to venues that are consistently degraded.
    """

    def __init__(
        self, threshold: int = DEFAULT_CIRCUIT_BREAKER_THRESHOLD
    ) -> None:
        self._health: dict[str, VenueHealth] = defaultdict(VenueHealth)
        self._threshold = threshold

    def record_success(self, venue: str, latency_ms: float) -> None:
        self._health[venue].record_success(latency_ms)
        logger.debug(
            "[health] %s success (%.1fms, %d/%d total, rate=%.1f%%)",
            venue,
            latency_ms,
            self._health[venue].total_successes,
            self._health[venue].total_requests,
            self._health[venue].success_rate * 100,
        )

    def record_failure(self, venue: str) -> None:
        self._health[venue].record_failure()
        logger.warning(
            "[health] %s failure (consecutive=%d, threshold=%d)",
            venue,
            self._health[venue].consecutive_failures,
            self._threshold,
        )

    def is_healthy(self, venue: str) -> bool:
        health = self._health[venue]
        if health.consecutive_failures >= self._threshold:
            logger.warning(
                "[health] %s circuit OPEN (%d consecutive failures, threshold=%d)",
                venue,
                health.consecutive_failures,
                self._threshold,
            )
        return health.consecutive_failures < self._threshold

    def get_health(self, venue: str) -> VenueHealth:
        return self._health[venue]

    def reset(self, venue: str) -> None:
        """Reset circuit breaker for a venue (e.g., after manual override)."""
        self._health[venue] = VenueHealth()


# Global circuit breaker instance (shared across calls)
_circuit_breaker = CircuitBreaker()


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
    all_in_cost_bps: (
        float  # all-in cost in basis points above mid (1 bps = 0.01%)
    )
    latency_ms: float = 0.0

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
    second_venue: Optional[str] = None
    second_quote: Optional[VenueQuote] = None
    savings_bps: float = (
        0.0  # how much cheaper the best venue is vs second-best
    )

    @property
    def best_symbol(self) -> str:
        return PAIR_MAP[self.best_venue].get(self.pair, self.pair)

    @property
    def second_symbol(self) -> Optional[str]:
        if self.second_venue and self.second_quote:
            return PAIR_MAP[self.second_venue].get(self.pair, self.pair)
        return None


# ---------------------------------------------------------------------------
# Retry + fetch helpers
# ---------------------------------------------------------------------------


async def _fetch_order_book_with_retry(
    exchange: ccxt.Exchange,
    symbol: str,
    limit: int = 1,
    max_retries: int = DEFAULT_MAX_RETRIES,
    timeout: float = DEFAULT_FETCH_TIMEOUT_SECS,
) -> dict:
    """
    Fetch order book with exponential-backoff retry.

    Retries on transient CCXT errors (rate limit, network). Does not retry
    on authentication errors or symbol-not-found.
    """
    last_error: Optional[Exception] = None
    for attempt in range(max_retries):
        try:
            loop = asyncio.get_event_loop()
            return await asyncio.wait_for(
                loop.run_in_executor(
                    None, exchange.fetch_order_book, symbol, limit
                ),
                timeout=timeout,
            )
        except asyncio.TimeoutError:
            logger.warning(
                "[venue] %s/%s timeout after %.1fs (attempt %d/%d)",
                exchange.id,
                symbol,
                timeout,
                attempt + 1,
                max_retries,
            )
            last_error = Exception(f"timeout after {timeout}s")
        except ccxt.RateLimitExceeded as e:
            wait = 2**attempt
            logger.warning(
                "[venue] %s/%s rate limit (attempt %d/%d), retrying in %ds: %s",
                exchange.id,
                symbol,
                attempt + 1,
                max_retries,
                wait,
                e,
            )
            await asyncio.sleep(wait)
            last_error = e
        except (ccxt.NetworkError, ccxt.ExchangeError) as e:
            # Transient network errors — retry
            if attempt < max_retries - 1:
                wait = 2**attempt
                logger.warning(
                    "[venue] %s/%s network error (attempt %d/%d), retrying in %ds: %s",
                    exchange.id,
                    symbol,
                    attempt + 1,
                    max_retries,
                    wait,
                    e,
                )
                await asyncio.sleep(wait)
                last_error = e
            else:
                logger.error(
                    "[venue] %s/%s all retries exhausted: %s",
                    exchange.id,
                    symbol,
                    e,
                )
                last_error = e
        except Exception as e:
            # Unexpected errors — don't retry
            logger.error(
                "[venue] %s/%s unexpected error: %s",
                exchange.id,
                symbol,
                e,
            )
            last_error = e
            break

    raise last_error or Exception(
        f"all retries exhausted for {exchange.id}/{symbol}"
    )


async def _fetch_quote(
    exchange_id: str,
    symbol: str,
    fee_rate: float,
    cb: CircuitBreaker,
) -> Optional[VenueQuote]:
    """
    Fetch best bid/ask from one exchange and compute all-in cost.

    The all-in cost metric is the effective entry price for a buy order:
        effective_price = ask * (1 + taker_fee)

    We express this as basis points above the mid price:
        all_in_cost_bps = ((ask * (1 + fee)) - mid) / mid * 10000

    Lower is better — indicates the cheapest all-in entry cost.
    """
    # Circuit breaker check
    if not cb.is_healthy(exchange_id):
        logger.warning(
            "[venue] %s circuit breaker open — skipping",
            exchange_id,
        )
        return None

    cfg = EXCHANGES[exchange_id]
    ex = cfg["class"]({"enableRateLimit": True})

    # Normalize symbol for CCXT
    normalized = PAIR_MAP.get(exchange_id, {}).get(symbol, symbol)

    try:
        t0 = time.perf_counter()
        order_book = await _fetch_order_book_with_retry(ex, normalized)
        latency_ms = (time.perf_counter() - t0) * 1000
    except Exception as e:
        cb.record_failure(exchange_id)
        logger.error(
            "[venue] %s/%s fetch failed: %s",
            exchange_id,
            symbol,
            e,
        )
        return None

    bid = order_book.get("bids", [[None]])[0][0]
    ask = order_book.get("asks", [[None]])[0][0]

    if bid is None or ask is None:
        cb.record_failure(exchange_id)
        logger.warning("[venue] %s/%s empty order book", exchange_id, symbol)
        return None

    cb.record_success(exchange_id, latency_ms)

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
        latency_ms=latency_ms,
    )


async def get_venue_quotes(pair: str) -> dict[str, Optional[VenueQuote]]:
    """
    Query all configured exchanges for the given pair.
    Returns {exchange_id: VenueQuote or None}.
    """
    cb = _circuit_breaker
    tasks = {
        ex_id: _fetch_quote(ex_id, pair, EXCHANGES[ex_id]["taker_fee"], cb)
        for ex_id in EXCHANGES
    }
    results = await asyncio.gather(*tasks.values(), return_exceptions=True)

    # Handle any unexpected exceptions from gather
    quotes: dict[str, Optional[VenueQuote]] = {}
    for ex_id, result in zip(EXCHANGES.keys(), results):
        if result is None:
            quotes[ex_id] = None
        elif isinstance(result, BaseException):
            cb.record_failure(ex_id)
            logger.error(
                "[venue] %s unexpected exception in gather: %s", ex_id, result
            )
            quotes[ex_id] = None
        else:
            quotes[ex_id] = result

    return quotes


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
    logger.debug("[venue] querying venues for %s", pair)
    quotes = await get_venue_quotes(pair)

    # Filter to only exchanges that have a valid quote for this pair
    valid = {k: v for k, v in quotes.items() if v is not None}

    if not valid:
        logger.warning(
            "[venue] no venue returned quotes for %s — allowing entry", pair
        )
        # Graceful degradation: allow trade if all venues failed
        # Log a warning but don't block — better to trade than not trade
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

    logger.info(
        "[venue] %s: best=%s (%.1f bps, %.1fms), second=%s (%.1f bps), "
        "savings=%.1f bps",
        pair,
        best_ex,
        best_quote.all_in_cost_bps,
        best_quote.latency_ms,
        second_ex or "none",
        second_quote.all_in_cost_bps if second_quote else 0.0,
        savings_bps,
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


def sync_get_venue_quotes(pair: str) -> dict[str, Optional[VenueQuote]]:
    """Synchronous wrapper around async get_venue_quotes."""
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(get_venue_quotes(pair))
    finally:
        loop.close()


# ---------------------------------------------------------------------------
# Health inspection
# ---------------------------------------------------------------------------


def get_venue_health(venue: str) -> VenueHealth:
    """Return health metrics for a venue."""
    return _circuit_breaker.get_health(venue)


def reset_circuit_breaker(venue: str) -> None:
    """Manually reset the circuit breaker for a venue."""
    _circuit_breaker.reset(venue)
    logger.info("[health] %s circuit breaker reset", venue)


# ---------------------------------------------------------------------------
# CLI for quick testing
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    import sys

    # Configure basic logging for CLI use
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%Y-%m-%dT%H:%M:%S",
    )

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
        print(f"    Latency: {quote.latency_ms:.1f}ms")
        print()

    print(f"  --> BEST: {decision.best_venue} ({decision.best_symbol})")
    if decision.second_venue:
        print(
            f"      Savings vs {decision.second_venue}: {decision.savings_bps:.1f} bps"
        )

    print("\n  [Health]")
    for venue_id in EXCHANGES:
        h = get_venue_health(venue_id)
        status = "HEALTHY" if h.is_healthy else "CIRCUIT OPEN"
        print(
            f"    {venue_id}: {status}, "
            f"success_rate={h.success_rate:.1%}, "
            f"avg_latency={h.avg_latency_ms:.0f}ms, "
            f"consecutive_failures={h.consecutive_failures}"
        )
