# Arbitrage Tracker Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Add cross-exchange and triangular arbitrage opportunity tracking to money-printer, running as a Freqtrade strategy on 1-minute candles.

**Architecture:** A new `ArbitrageStrategy` (IStrategy subclass) fetches tickers from Binance.US, Bybit, and Kraken via a reusable `PriceFetcher` (CCXT wrapper) each candle. It calculates fee-adjusted cross-exchange spreads and triangular paths, logs opportunities to CSV, and generates entry signals above configurable thresholds. The `PriceFetcher` is decoupled so it can be reused in a standalone daemon (Approach B fallback) if 1-minute polling proves too slow.

**Tech Stack:** Python 3.11, Freqtrade 2026.2, CCXT 4.5.40, SQLite (via Freqtrade), Telegram (via Freqtrade)

**Design doc:** `docs/plans/2026-03-18-arbitrage-tracker-design.md`

---

### Task 1: PriceFetcher — Data Models and Constructor

**Files:**
- Create: `arbitrage/__init__.py`
- Create: `arbitrage/price_fetcher.py`
- Create: `tests/arbitrage/__init__.py`
- Create: `tests/arbitrage/test_price_fetcher.py`

**Step 1: Create package init files**

```python
# arbitrage/__init__.py
# (empty)
```

```python
# tests/arbitrage/__init__.py
# (empty)
```

**Step 2: Write failing tests for data models and constructor**

```python
# tests/arbitrage/test_price_fetcher.py
import pytest
from arbitrage.price_fetcher import PriceFetcher, ArbOpportunity


class TestArbOpportunity:
    def test_fields(self):
        opp = ArbOpportunity(
            timestamp=1710000000.0,
            type="cross",
            route="BTC/USDT:binanceus->bybit",
            spread_pct=0.45,
            net_profit_pct=0.15,
            volume_usd=50000.0,
            exchange_a="binanceus",
            exchange_b="bybit",
        )
        assert opp.type == "cross"
        assert opp.net_profit_pct == 0.15


class TestPriceFetcherInit:
    def test_creates_ccxt_instances(self):
        pf = PriceFetcher(exchanges=["binanceus", "bybit", "kraken"])
        assert len(pf.exchanges) == 3
        assert "binanceus" in pf.exchanges
        assert "bybit" in pf.exchanges
        assert "kraken" in pf.exchanges

    def test_default_fees(self):
        pf = PriceFetcher(exchanges=["binanceus"])
        assert pf.fees["binanceus"]["taker"] == 0.001
```

**Step 3: Run tests to verify they fail**

Run: `cd /home/yish/money-printer && python -m pytest tests/arbitrage/test_price_fetcher.py -v`
Expected: FAIL (ModuleNotFoundError)

**Step 4: Implement data models and constructor**

```python
# arbitrage/price_fetcher.py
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
```

**Step 5: Run tests to verify they pass**

Run: `cd /home/yish/money-printer && python -m pytest tests/arbitrage/test_price_fetcher.py -v`
Expected: PASS

**Step 6: Commit**

```bash
git add arbitrage/ tests/arbitrage/
git commit -m "feat(arbitrage): add PriceFetcher data models and constructor"
```

---

### Task 2: PriceFetcher — fetch_all_tickers

**Files:**
- Modify: `arbitrage/price_fetcher.py`
- Modify: `tests/arbitrage/test_price_fetcher.py`

**Step 1: Write failing tests for fetch_all_tickers**

Append to `tests/arbitrage/test_price_fetcher.py`:

```python
from unittest.mock import MagicMock, patch


class TestFetchAllTickers:
    def _mock_fetcher(self):
        pf = PriceFetcher.__new__(PriceFetcher)
        pf.exchanges = {}
        pf.fees = {}
        pf.slippage_pct = 0.0005
        for name in ["binanceus", "bybit"]:
            mock_ex = MagicMock()
            pf.exchanges[name] = mock_ex
            pf.fees[name] = {"maker": 0.001, "taker": 0.001}
        return pf

    def test_returns_tickers_per_exchange(self):
        pf = self._mock_fetcher()
        pf.exchanges["binanceus"].fetch_tickers.return_value = {
            "BTC/USDT": {"bid": 60000, "ask": 60010, "quoteVolume": 1000000, "timestamp": 1710000000000},
        }
        pf.exchanges["bybit"].fetch_tickers.return_value = {
            "BTC/USDT": {"bid": 60050, "ask": 60060, "quoteVolume": 2000000, "timestamp": 1710000000000},
        }
        result = pf.fetch_all_tickers(["BTC/USDT"])
        assert "binanceus" in result
        assert "bybit" in result
        assert result["binanceus"]["BTC/USDT"]["bid"] == 60000

    def test_skips_exchange_on_timeout(self):
        pf = self._mock_fetcher()
        pf.exchanges["binanceus"].fetch_tickers.side_effect = Exception("timeout")
        pf.exchanges["bybit"].fetch_tickers.return_value = {
            "BTC/USDT": {"bid": 60050, "ask": 60060, "quoteVolume": 2000000, "timestamp": 1710000000000},
        }
        result = pf.fetch_all_tickers(["BTC/USDT"])
        assert "binanceus" not in result
        assert "bybit" in result

    def test_discards_stale_tickers(self):
        pf = self._mock_fetcher()
        old_ts = int((time.time() - 60) * 1000)  # 60 seconds ago
        pf.exchanges["binanceus"].fetch_tickers.return_value = {
            "BTC/USDT": {"bid": 60000, "ask": 60010, "quoteVolume": 100000, "timestamp": old_ts},
        }
        pf.exchanges["bybit"].fetch_tickers.return_value = {}
        result = pf.fetch_all_tickers(["BTC/USDT"])
        assert "BTC/USDT" not in result.get("binanceus", {})
```

**Step 2: Run tests to verify they fail**

Run: `cd /home/yish/money-printer && python -m pytest tests/arbitrage/test_price_fetcher.py::TestFetchAllTickers -v`
Expected: FAIL

**Step 3: Implement fetch_all_tickers**

Add to `PriceFetcher` class in `arbitrage/price_fetcher.py`:

```python
    def fetch_all_tickers(self, pairs: list[str], max_age_seconds: float = 30.0) -> dict:
        """Fetch tickers from all exchanges. Returns {exchange: {pair: {bid, ask, volume, timestamp}}}."""
        result = {}
        now_ms = time.time() * 1000

        for name, exchange in self.exchanges.items():
            try:
                raw = exchange.fetch_tickers(pairs)
            except Exception as e:
                logger.warning("Failed to fetch tickers from %s: %s", name, e)
                continue

            filtered = {}
            for pair, ticker in raw.items():
                if pair not in pairs:
                    continue
                ts = ticker.get("timestamp", 0) or 0
                if (now_ms - ts) > max_age_seconds * 1000:
                    logger.debug("Stale ticker for %s on %s (age %.1fs)", pair, name, (now_ms - ts) / 1000)
                    continue
                if not ticker.get("bid") or not ticker.get("ask"):
                    continue
                filtered[pair] = {
                    "bid": ticker["bid"],
                    "ask": ticker["ask"],
                    "volume": ticker.get("quoteVolume", 0) or 0,
                    "timestamp": ts,
                }

            if filtered:
                result[name] = filtered

        return result
```

**Step 4: Run tests to verify they pass**

Run: `cd /home/yish/money-printer && python -m pytest tests/arbitrage/test_price_fetcher.py -v`
Expected: PASS

**Step 5: Commit**

```bash
git add arbitrage/price_fetcher.py tests/arbitrage/test_price_fetcher.py
git commit -m "feat(arbitrage): add fetch_all_tickers with staleness and error handling"
```

---

### Task 3: PriceFetcher — Cross-Exchange Spread Calculation

**Files:**
- Modify: `arbitrage/price_fetcher.py`
- Modify: `tests/arbitrage/test_price_fetcher.py`

**Step 1: Write failing tests for get_cross_exchange_spreads**

Append to `tests/arbitrage/test_price_fetcher.py`:

```python
class TestCrossExchangeSpreads:
    def test_finds_profitable_spread(self):
        pf = PriceFetcher.__new__(PriceFetcher)
        pf.fees = {
            "binanceus": {"maker": 0.001, "taker": 0.001},
            "bybit": {"maker": 0.001, "taker": 0.001},
        }
        pf.slippage_pct = 0.0005  # 0.05%
        tickers = {
            "binanceus": {"BTC/USDT": {"bid": 60000, "ask": 59800, "volume": 1000000, "timestamp": 1}},
            "bybit": {"BTC/USDT": {"bid": 60300, "ask": 60100, "volume": 2000000, "timestamp": 1}},
        }
        # Buy on binanceus at ask=59800, sell on bybit at bid=60300
        # Gross spread = (60300 - 59800) / 59800 = 0.836%
        # Fees = 0.1% + 0.1% = 0.2%, slippage = 0.05%*2 = 0.1%
        # Net = 0.836% - 0.3% = 0.536%
        opps = pf.get_cross_exchange_spreads(tickers, min_volume_usd=0)
        assert len(opps) >= 1
        opp = opps[0]
        assert opp.type == "cross"
        assert opp.net_profit_pct > 0
        assert "binanceus" in opp.route
        assert "bybit" in opp.route

    def test_no_spread_when_fees_exceed(self):
        pf = PriceFetcher.__new__(PriceFetcher)
        pf.fees = {
            "binanceus": {"maker": 0.001, "taker": 0.001},
            "bybit": {"maker": 0.001, "taker": 0.001},
        }
        pf.slippage_pct = 0.0005
        tickers = {
            "binanceus": {"BTC/USDT": {"bid": 60000, "ask": 59990, "volume": 1000000, "timestamp": 1}},
            "bybit": {"BTC/USDT": {"bid": 60010, "ask": 60005, "volume": 2000000, "timestamp": 1}},
        }
        # Spread = (60010-59990)/59990 = 0.033% — less than fees
        opps = pf.get_cross_exchange_spreads(tickers, min_volume_usd=0)
        assert len(opps) == 0

    def test_volume_filter(self):
        pf = PriceFetcher.__new__(PriceFetcher)
        pf.fees = {
            "binanceus": {"maker": 0.001, "taker": 0.001},
            "bybit": {"maker": 0.001, "taker": 0.001},
        }
        pf.slippage_pct = 0.0005
        tickers = {
            "binanceus": {"BTC/USDT": {"bid": 60000, "ask": 59800, "volume": 500, "timestamp": 1}},
            "bybit": {"BTC/USDT": {"bid": 60300, "ask": 60100, "volume": 2000000, "timestamp": 1}},
        }
        opps = pf.get_cross_exchange_spreads(tickers, min_volume_usd=10000)
        assert len(opps) == 0  # binanceus volume too low
```

**Step 2: Run tests to verify they fail**

Run: `cd /home/yish/money-printer && python -m pytest tests/arbitrage/test_price_fetcher.py::TestCrossExchangeSpreads -v`
Expected: FAIL

**Step 3: Implement get_cross_exchange_spreads**

Add to `PriceFetcher` class:

```python
    def get_cross_exchange_spreads(
        self, tickers: dict, min_volume_usd: float = 10000
    ) -> list[ArbOpportunity]:
        """Find all profitable cross-exchange spreads from pre-fetched tickers."""
        opportunities = []
        exchange_names = list(tickers.keys())

        # Collect all pairs present on 2+ exchanges
        all_pairs: set[str] = set()
        for ex_tickers in tickers.values():
            all_pairs.update(ex_tickers.keys())

        for pair in all_pairs:
            # Get exchanges that have this pair
            pair_exchanges = [
                (name, tickers[name][pair])
                for name in exchange_names
                if pair in tickers.get(name, {})
            ]
            if len(pair_exchanges) < 2:
                continue

            # Check all exchange pairs — buy on one, sell on the other
            for i, (buy_ex, buy_t) in enumerate(pair_exchanges):
                for sell_ex, sell_t in pair_exchanges[i + 1:]:
                    for ex_buy, t_buy, ex_sell, t_sell in [
                        (buy_ex, buy_t, sell_ex, sell_t),
                        (sell_ex, sell_t, buy_ex, buy_t),
                    ]:
                        ask = t_buy["ask"]  # buy price
                        bid = t_sell["bid"]  # sell price
                        if bid <= ask:
                            continue

                        min_vol = min(t_buy["volume"], t_sell["volume"])
                        if min_vol < min_volume_usd:
                            continue

                        gross = (bid - ask) / ask
                        fee_cost = self.fees[ex_buy]["taker"] + self.fees[ex_sell]["taker"]
                        slippage_cost = self.slippage_pct * 2
                        net = gross - fee_cost - slippage_cost

                        if net > 0:
                            opportunities.append(ArbOpportunity(
                                timestamp=time.time(),
                                type="cross",
                                route=f"{pair}:{ex_buy}->{ex_sell}",
                                spread_pct=round(gross * 100, 4),
                                net_profit_pct=round(net * 100, 4),
                                volume_usd=min_vol,
                                exchange_a=ex_buy,
                                exchange_b=ex_sell,
                            ))

        opportunities.sort(key=lambda o: o.net_profit_pct, reverse=True)
        return opportunities
```

**Step 4: Run tests to verify they pass**

Run: `cd /home/yish/money-printer && python -m pytest tests/arbitrage/test_price_fetcher.py -v`
Expected: PASS

**Step 5: Commit**

```bash
git add arbitrage/price_fetcher.py tests/arbitrage/test_price_fetcher.py
git commit -m "feat(arbitrage): add cross-exchange spread calculation"
```

---

### Task 4: PriceFetcher — Triangular Arbitrage Detection

**Files:**
- Modify: `arbitrage/price_fetcher.py`
- Modify: `tests/arbitrage/test_price_fetcher.py`

**Step 1: Write failing tests for get_triangular_opportunities**

Append to `tests/arbitrage/test_price_fetcher.py`:

```python
class TestTriangularArbitrage:
    def test_finds_triangular_opportunity(self):
        pf = PriceFetcher.__new__(PriceFetcher)
        pf.fees = {"binanceus": {"maker": 0.001, "taker": 0.001}}
        pf.slippage_pct = 0.0005

        # USDT -> BTC -> ETH -> USDT
        # Buy BTC/USDT at ask=60000 (spend 60000 USDT, get 1 BTC)
        # Sell BTC for ETH: buy ETH/BTC at ask=0.05 (spend 1 BTC, get 20 ETH)
        # Sell ETH/USDT at bid=3100 (sell 20 ETH, get 62000 USDT)
        # Gross return = 62000/60000 = 1.0333
        # 3 trades * (0.1% fee + 0.05% slippage) = 0.45%
        # Net = 3.33% - 0.45% = 2.88%
        tickers = {
            "BTC/USDT": {"bid": 59990, "ask": 60000, "volume": 5000000, "timestamp": 1},
            "ETH/BTC": {"bid": 0.0499, "ask": 0.05, "volume": 100000, "timestamp": 1},
            "ETH/USDT": {"bid": 3100, "ask": 3105, "volume": 2000000, "timestamp": 1},
        }
        opps = pf.get_triangular_opportunities(tickers, "binanceus", min_volume_usd=0)
        assert len(opps) >= 1
        opp = opps[0]
        assert opp.type == "triangular"
        assert opp.net_profit_pct > 0
        assert "USDT" in opp.route

    def test_no_opportunity_when_unprofitable(self):
        pf = PriceFetcher.__new__(PriceFetcher)
        pf.fees = {"binanceus": {"maker": 0.001, "taker": 0.001}}
        pf.slippage_pct = 0.0005

        # Perfectly priced — no arb
        tickers = {
            "BTC/USDT": {"bid": 60000, "ask": 60000, "volume": 5000000, "timestamp": 1},
            "ETH/BTC": {"bid": 0.05, "ask": 0.05, "volume": 100000, "timestamp": 1},
            "ETH/USDT": {"bid": 3000, "ask": 3000, "volume": 2000000, "timestamp": 1},
        }
        opps = pf.get_triangular_opportunities(tickers, "binanceus", min_volume_usd=0)
        assert len(opps) == 0
```

**Step 2: Run tests to verify they fail**

Run: `cd /home/yish/money-printer && python -m pytest tests/arbitrage/test_price_fetcher.py::TestTriangularArbitrage -v`
Expected: FAIL

**Step 3: Implement get_triangular_opportunities**

Add to `PriceFetcher` class:

```python
    # Predefined triangular paths: (base_currency, [(pair, side), ...])
    TRIANGULAR_PATHS = [
        # USDT -> BTC -> ETH -> USDT
        ("USDT", [("BTC/USDT", "buy"), ("ETH/BTC", "buy"), ("ETH/USDT", "sell")]),
        # USDT -> BTC -> SOL -> USDT
        ("USDT", [("BTC/USDT", "buy"), ("SOL/BTC", "buy"), ("SOL/USDT", "sell")]),
        # USDT -> ETH -> LINK -> USDT
        ("USDT", [("ETH/USDT", "buy"), ("LINK/ETH", "buy"), ("LINK/USDT", "sell")]),
        # USDT -> BTC -> LINK -> USDT
        ("USDT", [("BTC/USDT", "buy"), ("LINK/BTC", "buy"), ("LINK/USDT", "sell")]),
    ]

    def get_triangular_opportunities(
        self,
        tickers: dict,
        exchange: str,
        min_volume_usd: float = 10000,
    ) -> list[ArbOpportunity]:
        """Scan predefined triangular paths on a single exchange's tickers."""
        opportunities = []
        fee_per_trade = self.fees[exchange]["taker"]
        slip_per_trade = self.slippage_pct

        for base, legs in self.TRIANGULAR_PATHS:
            # Check all pairs in path are available
            if not all(pair in tickers for pair, _ in legs):
                continue

            # Calculate product through the cycle
            product = 1.0
            min_vol = float("inf")
            route_parts = [base]

            for pair, side in legs:
                t = tickers[pair]
                if side == "buy":
                    # Spending base to buy quote — use ask price
                    product /= t["ask"]
                    route_parts.append(pair.split("/")[0])
                else:
                    # Selling quote for base — use bid price
                    product *= t["bid"]
                    route_parts.append(base)
                min_vol = min(min_vol, t["volume"])

            if min_vol < min_volume_usd:
                continue

            total_fees = (fee_per_trade + slip_per_trade) * len(legs)
            gross_pct = (product - 1.0)
            net_pct = gross_pct - total_fees

            if net_pct > 0:
                route_str = "->".join(route_parts) + f"@{exchange}"
                opportunities.append(ArbOpportunity(
                    timestamp=time.time(),
                    type="triangular",
                    route=route_str,
                    spread_pct=round(gross_pct * 100, 4),
                    net_profit_pct=round(net_pct * 100, 4),
                    volume_usd=min_vol,
                    exchange_a=exchange,
                    exchange_b=exchange,
                ))

        opportunities.sort(key=lambda o: o.net_profit_pct, reverse=True)
        return opportunities
```

**Step 4: Run tests to verify they pass**

Run: `cd /home/yish/money-printer && python -m pytest tests/arbitrage/test_price_fetcher.py -v`
Expected: PASS

**Step 5: Commit**

```bash
git add arbitrage/price_fetcher.py tests/arbitrage/test_price_fetcher.py
git commit -m "feat(arbitrage): add triangular arbitrage detection"
```

---

### Task 5: Opportunity Logger

**Files:**
- Create: `arbitrage/logger.py`
- Create: `tests/arbitrage/test_logger.py`

**Step 1: Write failing tests**

```python
# tests/arbitrage/test_logger.py
import os
import csv
import tempfile
import pytest
from arbitrage.price_fetcher import ArbOpportunity
from arbitrage.logger import OpportunityLogger


class TestOpportunityLogger:
    def _sample_opp(self):
        return ArbOpportunity(
            timestamp=1710000000.0,
            type="cross",
            route="BTC/USDT:binanceus->bybit",
            spread_pct=0.5,
            net_profit_pct=0.2,
            volume_usd=50000,
            exchange_a="binanceus",
            exchange_b="bybit",
        )

    def test_writes_csv_header_on_first_call(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            csv_path = os.path.join(tmpdir, "arb.csv")
            logger = OpportunityLogger(csv_path=csv_path)
            logger.log(self._sample_opp())

            with open(csv_path) as f:
                reader = csv.reader(f)
                header = next(reader)
                assert "timestamp" in header
                assert "net_profit_pct" in header

    def test_appends_rows(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            csv_path = os.path.join(tmpdir, "arb.csv")
            logger = OpportunityLogger(csv_path=csv_path)
            logger.log(self._sample_opp())
            logger.log(self._sample_opp())

            with open(csv_path) as f:
                lines = f.readlines()
                assert len(lines) == 3  # header + 2 rows
```

**Step 2: Run tests to verify they fail**

Run: `cd /home/yish/money-printer && python -m pytest tests/arbitrage/test_logger.py -v`
Expected: FAIL

**Step 3: Implement OpportunityLogger**

```python
# arbitrage/logger.py
import csv
import os
import logging
from dataclasses import asdict
from arbitrage.price_fetcher import ArbOpportunity

logger = logging.getLogger(__name__)

CSV_FIELDS = [
    "timestamp", "type", "route", "spread_pct",
    "net_profit_pct", "volume_usd", "exchange_a", "exchange_b",
]


class OpportunityLogger:
    def __init__(self, csv_path: str = "user_data/arb-opportunities.csv"):
        self.csv_path = csv_path
        self._header_written = os.path.exists(csv_path)

    def log(self, opp: ArbOpportunity) -> None:
        write_header = not self._header_written
        with open(self.csv_path, "a", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=CSV_FIELDS)
            if write_header:
                writer.writeheader()
                self._header_written = True
            writer.writerow(asdict(opp))

        logger.info(
            "ARB %s | %s | net=%.3f%% | vol=$%.0f",
            opp.type, opp.route, opp.net_profit_pct, opp.volume_usd,
        )
```

**Step 4: Run tests to verify they pass**

Run: `cd /home/yish/money-printer && python -m pytest tests/arbitrage/test_logger.py -v`
Expected: PASS

**Step 5: Commit**

```bash
git add arbitrage/logger.py tests/arbitrage/test_logger.py
git commit -m "feat(arbitrage): add CSV opportunity logger"
```

---

### Task 6: ArbitrageStrategy — Freqtrade IStrategy

**Files:**
- Create: `strategies/crypto/ArbitrageStrategy.py`
- Create: `tests/arbitrage/test_strategy.py`

**Step 1: Write failing test for strategy class**

```python
# tests/arbitrage/test_strategy.py
import pytest
import sys
import os

# Add strategies to path so Freqtrade can find it
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../../strategies/crypto"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))


class TestArbitrageStrategyUnit:
    """Unit tests that don't require Freqtrade runtime."""

    def test_strategy_imports(self):
        from ArbitrageStrategy import ArbitrageStrategy
        assert ArbitrageStrategy.timeframe == "1m"
        assert ArbitrageStrategy.INTERFACE_VERSION == 3

    def test_has_hyperopt_params(self):
        from ArbitrageStrategy import ArbitrageStrategy
        s = ArbitrageStrategy.__new__(ArbitrageStrategy)
        assert hasattr(s, "min_spread_pct")
        assert hasattr(s, "min_volume_usd")
        assert hasattr(s, "slippage_pct")
```

**Step 2: Run tests to verify they fail**

Run: `cd /home/yish/money-printer && python -m pytest tests/arbitrage/test_strategy.py -v`
Expected: FAIL

**Step 3: Implement ArbitrageStrategy**

```python
# strategies/crypto/ArbitrageStrategy.py
import logging
import sys
import os
from datetime import datetime, timezone
from pandas import DataFrame

from freqtrade.strategy import (
    IStrategy,
    DecimalParameter,
    IntParameter,
)

# Add project root to path for arbitrage module
_project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "../.."))
if _project_root not in sys.path:
    sys.path.insert(0, _project_root)

from arbitrage.price_fetcher import PriceFetcher
from arbitrage.logger import OpportunityLogger

logger = logging.getLogger(__name__)


class ArbitrageStrategy(IStrategy):
    """
    Cross-exchange and triangular arbitrage monitor.

    Runs on 1m candles. Each candle, fetches tickers from all configured exchanges
    via CCXT and scans for fee-adjusted profitable spreads.

    NOTE: This strategy is for MONITORING arbitrage opportunities only.
    It logs opportunities to CSV and signals entries for tracking purposes.
    See docs/plans/2026-03-18-arbitrage-tracker-design.md for full design.

    Approach B fallback: If 1m polling misses too many opportunities, migrate
    to a standalone daemon polling every 5-10s (arbitrage/daemon.py).
    """

    INTERFACE_VERSION = 3
    timeframe = "1m"
    can_short = False

    # Don't use ROI or stoploss for arb monitoring — exits are manual/time-based
    minimal_roi = {"0": 0.01, "60": 0}
    stoploss = -0.02
    trailing_stop = False

    process_only_new_candles = True
    use_exit_signal = True
    startup_candle_count = 0  # no historical indicators needed

    # Hyperopt parameters
    min_spread_pct = DecimalParameter(0.1, 1.0, default=0.3, decimals=2, space="buy")
    min_volume_usd = IntParameter(1000, 100000, default=10000, space="buy")
    slippage_pct = DecimalParameter(0.01, 0.2, default=0.05, decimals=2, space="buy")

    # Exchanges to monitor (all 3)
    MONITOR_EXCHANGES = ["binanceus", "bybit", "kraken"]

    def __init__(self, config: dict) -> None:
        super().__init__(config)
        self.price_fetcher = PriceFetcher(
            exchanges=self.MONITOR_EXCHANGES,
            slippage_pct=self.slippage_pct.value,
        )
        csv_path = os.path.join(
            config.get("user_data_dir", "user_data"),
            "arb-opportunities.csv",
        )
        self.opp_logger = OpportunityLogger(csv_path=csv_path)
        self._last_opportunities: list = []

    def informative_pairs(self):
        return []

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        # Fetch live tickers from all exchanges
        pairs = self.dp.current_whitelist() if self.dp else [metadata["pair"]]

        tickers = self.price_fetcher.fetch_all_tickers(pairs)

        # Cross-exchange opportunities
        cross_opps = self.price_fetcher.get_cross_exchange_spreads(
            tickers, min_volume_usd=self.min_volume_usd.value
        )

        # Triangular opportunities (on each exchange that has tickers)
        tri_opps = []
        for exchange_name, ex_tickers in tickers.items():
            tri = self.price_fetcher.get_triangular_opportunities(
                ex_tickers, exchange_name, min_volume_usd=self.min_volume_usd.value
            )
            tri_opps.extend(tri)

        # Log all opportunities
        all_opps = cross_opps + tri_opps
        for opp in all_opps:
            self.opp_logger.log(opp)

        # Store for populate_entry_trend
        self._last_opportunities = all_opps

        # Add a signal column (best net profit seen this candle)
        dataframe["arb_best_net_pct"] = 0.0
        if all_opps:
            best = max(o.net_profit_pct for o in all_opps)
            dataframe.loc[dataframe.index[-1], "arb_best_net_pct"] = best

        return dataframe

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        min_spread = self.min_spread_pct.value

        dataframe.loc[
            (dataframe["arb_best_net_pct"] >= min_spread) &
            (dataframe["volume"] > 0),
            ["enter_long", "enter_tag"],
        ] = (1, self._get_entry_tag())

        return dataframe

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        # No signal-based exits — rely on ROI timeout
        return dataframe

    def _get_entry_tag(self) -> str:
        if not self._last_opportunities:
            return "arb_unknown"
        best = self._last_opportunities[0]
        return f"arb_{best.type}_{best.route.replace('/', '_').replace(':', '_')}"
```

**Step 4: Run tests to verify they pass**

Run: `cd /home/yish/money-printer && python -m pytest tests/arbitrage/test_strategy.py -v`
Expected: PASS

**Step 5: Commit**

```bash
git add strategies/crypto/ArbitrageStrategy.py tests/arbitrage/test_strategy.py
git commit -m "feat(arbitrage): add ArbitrageStrategy Freqtrade IStrategy"
```

---

### Task 7: Arb Monitor Config and Launch Script

**Files:**
- Create: `config/pairlist/arb-monitor.json`
- Create: `scripts/run-arb-monitor.sh`

**Step 1: Create the arb-monitor pairlist config**

```json
{
    "stake_currency": "USDT",
    "exchange": {
        "pair_whitelist": [
            "BTC/USDT",
            "ETH/USDT",
            "SOL/USDT",
            "AVAX/USDT",
            "LINK/USDT",
            "DOT/USDT",
            "MATIC/USDT",
            "ADA/USDT",
            "ATOM/USDT",
            "NEAR/USDT"
        ],
        "pair_blacklist": []
    },
    "pairlists": [
        {"method": "StaticPairList"}
    ]
}
```

**Step 2: Create the launch script**

```bash
#!/bin/bash
# Launch the arbitrage monitor in paper trading mode.
# Usage: run-arb-monitor.sh [exchange] [tier]
# Example: run-arb-monitor.sh binanceus starter
#
# The ArbitrageStrategy fetches prices from ALL 3 exchanges regardless
# of which exchange Freqtrade runs on. The exchange parameter determines
# which exchange is used for paper trade entries.
set -euo pipefail
source /opt/finops/venv/bin/activate

EXCHANGE="${1:-binanceus}"
TIER="${2:-starter}"

BASE_DIR="$(cd "$(dirname "$0")/.." && pwd)"
STRATEGY_PATH="$BASE_DIR/strategies/crypto"
EXCHANGE_CFG="$BASE_DIR/config/exchanges/${EXCHANGE}.json"
TIER_CFG="$BASE_DIR/config/tiers/${TIER}.json"
PAIRLIST_CFG="$BASE_DIR/config/pairlist/arb-monitor.json"

for cfg in "$EXCHANGE_CFG" "$TIER_CFG" "$PAIRLIST_CFG"; do
    if [ ! -f "$cfg" ]; then
        echo "ERROR: Config not found: $cfg" >&2
        exit 1
    fi
done

echo "==> Arbitrage Monitor: ${EXCHANGE} (${TIER} tier)"
echo "    Strategy: ArbitrageStrategy"
echo "    Exchanges monitored: binanceus, bybit, kraken"
echo "    Pairlist: arb-monitor (same as spot-top10)"
echo "    Mode: DRY RUN (monitoring only)"
echo ""
echo "    CSV log: $BASE_DIR/user_data/arb-opportunities.csv"
echo ""

freqtrade trade \
    --config "$EXCHANGE_CFG" \
    --config "$TIER_CFG" \
    --config "$PAIRLIST_CFG" \
    --strategy ArbitrageStrategy \
    --strategy-path "$STRATEGY_PATH" \
    --db-url "sqlite:///$BASE_DIR/user_data/paper-ArbitrageStrategy-${EXCHANGE}.sqlite"
```

**Step 3: Make script executable and test it parses**

Run: `chmod +x /home/yish/money-printer/scripts/run-arb-monitor.sh`
Run: `bash -n /home/yish/money-printer/scripts/run-arb-monitor.sh` (syntax check only)
Expected: No errors

**Step 4: Commit**

```bash
git add config/pairlist/arb-monitor.json scripts/run-arb-monitor.sh
git commit -m "feat(arbitrage): add arb-monitor config and launch script"
```

---

### Task 8: Update CLAUDE.md and Run Integration Test

**Files:**
- Modify: `CLAUDE.md`
- Modify: `README.md` (if it has a strategies table)

**Step 1: Update CLAUDE.md**

Add ArbitrageStrategy to the Strategies table:

```markdown
| ArbitrageStrategy | 1m | Cross-exchange + triangular arb monitor |
```

Add to Commands section:

```markdown
# Arb monitor
bash scripts/run-arb-monitor.sh [exchange] [tier]
```

**Step 2: Run the full test suite**

Run: `cd /home/yish/money-printer && python -m pytest tests/ -v`
Expected: All tests PASS

**Step 3: Launch arb monitor briefly to validate**

Run: `cd /home/yish/money-printer && timeout 120 bash scripts/run-arb-monitor.sh binanceus starter 2>&1 | head -50`
Expected: Freqtrade starts, loads ArbitrageStrategy, begins fetching tickers. Check for errors in output.

**Step 4: Verify CSV output**

Run: `ls -la /home/yish/money-printer/user_data/arb-opportunities.csv`
Expected: File exists (may have 0 or more rows depending on current spreads)

**Step 5: Commit**

```bash
git add CLAUDE.md README.md
git commit -m "docs: add ArbitrageStrategy to project docs"
```

**Step 6: Push**

```bash
git push
```

---

## Notes

### Approach B Fallback

If after running the arb monitor for 24-48 hours, analysis of `arb-opportunities.csv` shows that most opportunities are already gone by the time we detect them, migrate to Approach B:

1. Extract `PriceFetcher` into a standalone async daemon (`arbitrage/daemon.py`)
2. Poll every 5-10 seconds using `ccxt.async_support`
3. Write to shared SQLite DB
4. Send Telegram alerts independently
5. Optionally trigger Freqtrade via webhook for execution

The `PriceFetcher` class is already decoupled from the strategy, so only the polling loop and alert mechanism need to be written.
