# tests/AGENTS.md

## Test Suite Guide

**Generated:** 2026-03-24  
**Purpose:** pytest test structure and patterns

---

## Overview

Test suite using pytest with a three-tier structure:

```
tests/
├── conftest.py              # Shared pytest fixtures
├── fixtures/
│   └── sample_data.py       # Data generator functions
├── unit/                    # Unit tests (isolated, fast)
├── integration/             # Integration tests (real components)
└── arbitrage/               # Arbitrage module tests
```

---

## Directory Structure

### Unit Tests (`tests/unit/`)
| File | Purpose |
|------|---------|
| `test_circuit_breakers.py` | Circuit breaker logic |
| `test_onchain_signals.py` | On-chain signals |
| `test_order_flow.py` | Order flow analysis |
| `test_position_sizing.py` | Position sizing (Kelly, volatility-based) |
| `test_sentiment.py` | Sentiment analysis |

### Integration Tests (`tests/integration/`)
| File | Purpose |
|------|---------|
| `test_exchanges.py` | Exchange API integration |
| `test_database.py` | Database integration |

### Arbitrage Tests (`tests/arbitrage/`)
| File | Purpose |
|------|---------|
| `test_price_fetcher.py` | CEX price fetching |
| `test_unified_fetcher.py` | Unified CEX+DEX |
| `test_dex_price_fetcher.py` | DEX orchestration |
| `test_uniswap.py` | Uniswap integration |
| `test_jupiter.py` | Jupiter integration |

---

## Test Naming Patterns

All test files follow `test_*.py`:

```bash
test_onchain_signals.py     # Tests for onchain/signal_provider.py
test_position_sizing.py      # Tests for risk_management/position_sizing.py
test_price_fetcher.py       # Tests for arbitrage/price_fetcher.py
```

Within each file, tests are organized into classes:

```python
class TestOnChainSignal:
    def test_signal_creation(self): ...

class TestFetchAllTickers:
    def test_returns_tickers_per_exchange(self): ...

@pytest.mark.parametrize("exchange_id", ["binanceus", "kraken"])
def test_multiple_exchanges(self, exchange_id): ...
```

---

## Shared Fixtures (conftest.py)

The root `conftest.py` provides shared fixtures:

| Fixture | Description |
|---------|-------------|
| `temp_db` | Temporary SQLite database |
| `sample_portfolio_value` | $10,000 portfolio value |
| `sample_order_book` | 5-level bids/asks |
| `sample_ohlcv_dataframe` | 100 1h candles |
| `sample_whale_transactions` | Whale transactions |
| `mock_exchange` | CCXT-style exchange mock |

---

## Data Generators (fixtures/sample_data.py)

```python
from tests.fixtures.sample_data import (
    generate_ohlcv_data,
    generate_order_book,
    generate_whale_transactions,
    generate_sentiment_texts,
)

# Generate 100 candles
ohlcv = generate_ohlcv_data(num_candles=100, start_price=50000.0)

# Generate order book
book = generate_order_book(mid_price=50000.0, num_levels=20)

# Generate whale transactions
txs = generate_whale_transactions(num_transactions=10)
```

---

## Arbitrage Test Mocking Pattern

Arbitrage tests use `_mock_fetcher` helper:

```python
# tests/arbitrage/test_price_fetcher.py

def _mock_fetcher(exchange_names=None):
    """Create PriceFetcher with mocked exchange instances."""
    if exchange_names is None:
        exchange_names = ["binanceus", "kraken"]
    
    pf = PriceFetcher.__new__(PriceFetcher)
    pf.exchanges = {}
    pf.fees = {}
    
    for name in exchange_names:
        mock_ex = MagicMock()
        pf.exchanges[name] = mock_ex
        pf.fees[name] = {"maker": 0.001, "taker": 0.001}
    
    return pf

class TestCrossExchangeSpreads:
    def test_finds_profitable_spread(self):
        pf = _mock_fetcher()
        tickers = {...}
        opps = pf.get_cross_exchange_spreads(tickers, min_volume_usd=0)
        assert len(opps) >= 1
```

---

## Running Tests

```bash
# All tests with coverage
pytest --cov=. --cov-report=term-missing -v

# Unit tests only
pytest tests/unit/ -v

# Integration tests only
pytest tests/integration/ -v -m integration

# Arbitrage tests
pytest tests/arbitrage/ -v

# Specific test file
pytest tests/unit/test_position_sizing.py -v

# With coverage for specific module
pytest tests/arbitrage/ --cov=arbitrage --cov-report=term-missing
```

---

## Coverage Requirements

From `.github/workflows/ci.yml`:

```bash
pytest --cov=. --cov-report=term-missing --cov-report=xml --cov-report=html
```

Coverage reports generated in `htmlcov/`.
