# Coinbase API Integration Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Add Coinbase API integration to the money-printer trading system for market data fetching, arbitrage opportunities, and fee optimization.

**Architecture:** Create a modular Coinbase integration layer that extends the existing ccxt-based arbitrage system. Three components: (1) CoinbaseDataFetcher for market data, (2) CoinbaseExchangeWrapper to integrate with existing arbitrage, (3) FeeTracker to monitor and optimize fees based on actual API data.

**Tech Stack:** Python, ccxt, Coinbase Advanced Trade API, SQLite for fee tracking

---

## Architecture Overview

```
arbitrage/
├── price_fetcher.py       # EXISTING - ccxt-based
├── coinbase_data.py       # NEW - Coinbase market data
├── coinbase_client.py     # NEW - Coinbase API client
├── fee_tracker.py         # NEW - Fee optimization
└── unified_fetcher.py     # MODIFY - Add Coinbase
```

---

### Task 1: Create Coinbase API Client Module

**Files:**
- Create: `/var/home/yish/money-printer/arbitrage/coinbase_client.py`

**Step 1: Write the failing test**

```python
# tests/arbitrage/test_coinbase_client.py
import pytest
from unittest.mock import Mock, patch

class TestCoinbaseClient:
    def test_fetch_spot_price(self):
        """Test fetching spot price returns correct format."""
        # Arrange
        from arbitrage.coinbase_client import CoinbaseClient
        
        # Act & Assert - will fail initially (module doesn't exist)
        assert hasattr(CoinbaseClient, 'get_spot_price')
```

**Step 2: Run test to verify it fails**

```bash
cd /var/home/yish/money-printer
python -m pytest tests/arbitrage/test_coinbase_client.py -v 2>&1 | head -20
```

Expected: FAIL - module not found

**Step 3: Write minimal implementation**

```python
# /var/home/yish/money-printer/arbitrage/coinbase_client.py
"""Coinbase Advanced Trade API client."""
import time
import hmac
import hashlib
import base64
import requests
from typing import Optional
from dataclasses import dataclass


@dataclass
class CoinbaseConfig:
    """Coinbase API configuration."""
    api_key: str = ""
    api_secret: str = ""
    sandbox: bool = True  # Default to sandbox for testing


class CoinbaseClient:
    """Client for Coinbase Advanced Trade API."""
    
    BASE_URL = "https://api.coinbase.com"
    SANDBOX_URL = "https://api-public.sandbox.coinbase.com"
    
    def __init__(self, config: Optional[CoinbaseConfig] = None):
        self.config = config or CoinbaseConfig()
        self.base_url = self.SANDBOX_URL if self.config.sandbox else self.BASE_URL
        self.session = requests.Session()
        self.session.headers.update({
            "Content-Type": "application/json",
            "Accept": "application/json",
        })
    
    def _generate_signature(self, method: str, path: str, timestamp: str, body: str = "") -> str:
        """Generate HMAC-SHA256 signature."""
        message = timestamp + method + path + body
        signature = hmac.new(
            base64.b64decode(self.config.api_secret),
            message.encode(),
            hashlib.sha256
        ).digest()
        return base64.b64encode(signature).decode()
    
    def _authenticate_request(self, method: str, path: str, body: str = "") -> dict:
        """Add authentication headers to request."""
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
        """Fetch spot price for a product (e.g., BTC-USD)."""
        url = f"{self.base_url}/api/v3/brokerage/products/{product_id}"
        
        headers = self._authenticate_request("GET", f"/api/v3/brokerage/products/{product_id}")
        if headers:
            self.session.headers.update(headers)
        
        response = self.session.get(url)
        
        if response.status_code == 200:
            data = response.json()
            return {
                "price": float(data.get("price", 0)),
                "product_id": product_id,
                "timestamp": time.time(),
            }
        return None
    
    def get_products(self) -> list:
        """List all available products."""
        url = f"{self.base_url}/api/v3/brokerage/products"
        response = self.session.get(url)
        
        if response.status_code == 200:
            return response.json().get("products", [])
        return []
    
    def get_candles(self, product_id: str, granularity: str = "ONE_MINUTE", 
                    start: Optional[str] = None, end: Optional[str] = None) -> list:
        """Fetch OHLCV candle data."""
        params = {"product_id": product_id, "granularity": granularity}
        if start:
            params["start"] = start
        if end:
            params["end"] = end
        
        url = f"{self.base_url}/api/v3/brokerage/products/{product_id}/candles"
        response = self.session.get(url, params=params)
        
        if response.status_code == 200:
            return response.json().get("candles", [])
        return []
    
    def get_fees(self) -> Optional[dict]:
        """Get current maker/taker fee rates."""
        url = f"{self.base_url}/api/v3/brokerage/fees"
        
        headers = self._authenticate_request("GET", "/api/v3/brokerage/fees")
        if not headers:
            return None
            
        self.session.headers.update(headers)
        response = self.session.get(url)
        
        if response.status_code == 200:
            return response.json()
        return None
```

**Step 4: Run test to verify it passes**

```bash
cd /var/home/yish/money-printer
python -m pytest tests/arbitrage/test_coinbase_client.py::TestCoinbaseClient::test_fetch_spot_price -v
```

Expected: PASS

**Step 5: Commit**

```bash
cd /var/home/yish/money-printer
git add arbitrage/coinbase_client.py tests/arbitrage/test_coinbase_client.py
git commit -m "feat(arbitrage): add Coinbase API client module"
```

---

### Task 2: Create Coinbase Data Fetcher (CCXT-style wrapper)

**Files:**
- Create: `/var/home/yish/money-printer/arbitrage/coinbase_data.py`

**Step 1: Write the failing test**

```python
# tests/arbitrage/test_coinbase_data.py
def test_coinbase_fetcher_interface():
    """Test CoinbaseDataFetcher has required interface."""
    from arbitrage.coinbase_data import CoinbaseDataFetcher
    
    fetcher = CoinbaseDataFetcher()
    assert hasattr(fetcher, 'fetch_ticker')
    assert hasattr(fetcher, 'fetch_tickers')
    assert hasattr(fetcher, 'fetch_order_book')
```

**Step 2: Run test to verify it fails**

```bash
cd /var/home/yish/money-printer
python -m pytest tests/arbitrage/test_coinbase_data.py -v 2>&1 | head -15
```

Expected: FAIL - module doesn't exist

**Step 3: Write minimal implementation**

```python
# /var/home/yish/money-printer/arbitrage/coinbase_data.py
"""Coinbase data fetcher - CCXT-compatible interface."""
import logging
from typing import Optional
from .coinbase_client import CoinbaseClient, CoinbaseConfig


logger = logging.getLogger(__name__)


class CoinbaseDataFetcher:
    """Fetches market data from Coinbase with CCXT-compatible output."""
    
    # Map ccxt-style pair to Coinbase product ID
    PAIR_MAP = {
        "BTC/USDT": "BTC-USD",
        "ETH/USDT": "ETH-USD",
        "SOL/USDT": "SOL-USD",
        "ETH/BTC": "ETH-BTC",
        "SOL/BTC": "SOL-BTC",
        "LINK/ETH": "LINK-ETH",
        "LINK/BTC": "LINK-BTC",
        "LINK/USDT": "LINK-USD",
    }
    
    def __init__(self, config: Optional[CoinbaseConfig] = None):
        self.client = CoinbaseClient(config)
    
    def fetch_ticker(self, pair: str) -> Optional[dict]:
        """Fetch single ticker in CCXT format."""
        product_id = self.PAIR_MAP.get(pair, pair.replace("/", "-"))
        result = self.client.get_spot_price(product_id)
        
        if not result:
            return None
        
        return {
            "symbol": pair,
            "bid": float(result["price"]) * 0.999,  # Estimate bid
            "ask": float(result["price"]) * 1.001,  # Estimate ask
            "last": float(result["price"]),
            "timestamp": int(result["timestamp"] * 1000),
            "quoteVolume": 0,  # Would need separate call
        }
    
    def fetch_tickers(self, pairs: list[str]) -> dict:
        """Fetch multiple tickers."""
        result = {}
        for pair in pairs:
            ticker = self.fetch_ticker(pair)
            if ticker:
                result[pair] = ticker
        return result
    
    def fetch_order_book(self, pair: str, limit: int = 100) -> Optional[dict]:
        """Fetch order book (placeholder - requires authenticated API)."""
        # Order book requires authenticated API for full data
        # This is a simplified version
        product_id = self.PAIR_MAP.get(pair, pair.replace("/", "-"))
        result = self.client.get_spot_price(product_id)
        
        if not result:
            return None
        
        price = float(result["price"])
        return {
            "symbol": pair,
            "bids": [[price * 0.999, 0.1]] * limit,
            "asks": [[price * 1.001, 0.1]] * limit,
            "timestamp": int(result["timestamp"] * 1000),
        }
```

**Step 4: Run test to verify it passes**

```bash
cd /var/home/yish/money-printer
python -m pytest tests/arbitrage/test_coinbase_data.py::test_coinbase_fetcher_interface -v
```

Expected: PASS

**Step 5: Commit**

```bash
cd /var/home/yish/money-printer
git add arbitrage/coinbase_data.py tests/arbitrage/test_coinbase_data.py
git commit -m "feat(arbitrage): add Coinbase data fetcher with CCXT interface"
```

---

### Task 3: Integrate Coinbase into Existing PriceFetcher

**Files:**
- Modify: `/var/home/yish/money-printer/arbitrage/price_fetcher.py:1-15`
- Modify: `/var/home/yish/money-printer/arbitrage/price_fetcher.py:27-38`

**Step 1: Add Coinbase to EXCHANGE_FEEDS**

```python
# Add to price_fetcher.py - EXCHANGE_FEEDS dict
EXCHANGE_FEEDS = {
    "binanceus": {"maker": 0.001, "taker": 0.001},
    "bybit": {"maker": 0.001, "taker": 0.001},
    "kraken": {"maker": 0.0016, "taker": 0.0026},
    "coinbase": {"maker": 0.005, "taker": 0.006},  # ADD THIS
}
```

**Step 2: Add Coinbase to PriceFetcher init**

```python
# In PriceFetcher.__init__ - add coinbase to exchange list
def __init__(self, exchanges: list[str], slippage_pct: float = 0.05):
    # ... existing code ...
    
    # Add coinbase fetcher if requested
    if "coinbase" in exchanges:
        from .coinbase_data import CoinbaseDataFetcher
        self.exchanges["coinbase"] = CoinbaseDataFetcher()
```

**Step 3: Test the integration**

```bash
cd /var/home/yish/money-printer
python -c "
from arbitrage.price_fetcher import PriceFetcher
pf = PriceFetcher(['coinbase'])
print('Coinbase added successfully')
print('Exchanges:', list(pf.exchanges.keys()))
"
```

Expected: Output shows coinbase in exchanges list

**Step 4: Commit**

```bash
cd /var/home/yish/money-printer
git add arbitrage/price_fetcher.py
git commit -m "feat(arbitrage): integrate Coinbase into PriceFetcher"
```

---

### Task 4: Create Fee Tracker Module

**Files:**
- Create: `/var/home/yish/money-printer/arbitrage/fee_tracker.py`
- Modify: `/var/home/yish/money-printer/config/exchanges/coinbase.json` (create)

**Step 1: Write the failing test**

```python
# tests/arbitrage/test_fee_tracker.py
def test_fee_tracker_records_fees():
    from arbitrage.fee_tracker import FeeTracker
    tracker = FeeTracker(":memory:")
    tracker.record_fees("coinbase", 0.006, 0.005, 50000)
    fees = tracker.get_current_fees("coinbase")
    assert fees is not None
    assert fees['taker_fee_rate'] == 0.006
```

**Step 2: Run test to verify it fails**

```bash
cd /var/home/yish/money-printer
python -m pytest tests/arbitrage/test_fee_tracker.py -v 2>&1 | head -10
```

Expected: FAIL - module doesn't exist

**Step 3: Write minimal implementation**

```python
# /var/home/yish/money-printer/arbitrage/fee_tracker.py
"""Fee tracker - monitor and optimize trading fees."""
import sqlite3
import logging
from typing import Optional
from dataclasses import dataclass
from datetime import datetime


logger = logging.getLogger(__name__)


@dataclass
class FeeRecord:
    """Record of fee tier at a point in time."""
    exchange: str
    timestamp: float
    taker_fee_rate: float
    maker_fee_rate: float
    volume_30d_usd: float


class FeeTracker:
    """Track fees across exchanges and suggest optimization."""
    
    def __init__(self, db_path: str = "fees.db"):
        self.db_path = db_path
        self._init_db()
    
    def _init_db(self):
        """Initialize SQLite schema."""
        conn = sqlite3.connect(self.db_path)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS fee_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                exchange TEXT NOT NULL,
                timestamp REAL NOT NULL,
                taker_fee_rate REAL NOT NULL,
                maker_fee_rate REAL NOT NULL,
                volume_30d_usd REAL NOT NULL
            )
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_exchange_time 
            ON fee_history(exchange, timestamp)
        """)
        conn.close()
    
    def record_fees(self, exchange: str, taker_rate: float, 
                    maker_rate: float, volume_usd: float):
        """Record fee tier from exchange API."""
        conn = sqlite3.connect(self.db_path)
        conn.execute("""
            INSERT INTO fee_history 
            (exchange, timestamp, taker_fee_rate, maker_fee_rate, volume_30d_usd)
            VALUES (?, ?, ?, ?, ?)
        """, (exchange, datetime.now().timestamp(), taker_rate, maker_rate, volume_usd))
        conn.commit()
        conn.close()
        logger.info(f"Recorded fees for {exchange}: taker={taker_rate}, maker={maker_rate}")
    
    def get_current_fees(self, exchange: str) -> Optional[dict]:
        """Get most recent fee record for an exchange."""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.execute("""
            SELECT taker_fee_rate, maker_fee_rate, volume_30d_usd, timestamp
            FROM fee_history
            WHERE exchange = ?
            ORDER BY timestamp DESC
            LIMIT 1
        """, (exchange,))
        row = cursor.fetchone()
        conn.close()
        
        if row:
            return {
                "taker_fee_rate": row[0],
                "maker_fee_rate": row[1],
                "volume_30d_usd": row[2],
                "timestamp": row[3],
            }
        return None
    
    def get_fee_tier_progress(self, exchange: str) -> dict:
        """Calculate progress to next fee tier."""
        # Tier thresholds (approximate for Coinbase)
        tiers = [
            {"volume": 0, "taker": 0.006, "maker": 0.005},
            {"volume": 10000, "taker": 0.005, "maker": 0.004},
            {"volume": 50000, "taker": 0.004, "maker": 0.0035},
            {"volume": 100000, "taker": 0.0035, "maker": 0.003},
            {"volume": 500000, "taker": 0.003, "maker": 0.0025},
            {"volume": 1000000, "taker": 0.0025, "maker": 0.002},
        ]
        
        current = self.get_current_fees(exchange)
        if not current:
            return {"error": "No fee data", "tiers": tiers}
        
        current_vol = current["volume_30d_usd"]
        current_tier = 0
        
        for i, tier in enumerate(tiers):
            if current_vol < tier["volume"]:
                current_tier = max(0, i - 1)
                break
        
        next_tier = tiers[min(current_tier + 1, len(tiers) - 1)]
        progress = (current_vol - tiers[current_tier]["volume"]) / \
                   (next_tier["volume"] - tiers[current_tier]["volume"]) * 100
        
        return {
            "current_tier": current_tier,
            "current_taker": tiers[current_tier]["taker"],
            "next_tier_taker": next_tier["taker"],
            "volume_to_next": next_tier["volume"] - current_vol,
            "progress_pct": min(100, progress),
        }
```

**Step 4: Run test to verify it passes**

```bash
cd /var/home/yish/money-printer
python -m pytest tests/arbitrage/test_fee_tracker.py::test_fee_tracker_records_fees -v
```

Expected: PASS

**Step 5: Commit**

```bash
cd /var/home/yish/money-printer
git add arbitrage/fee_tracker.py tests/arbitrage/test_fee_tracker.py
git commit -m "feat(arbitrage): add fee tracker for fee optimization"
```

---

### Task 5: Create Coinbase Exchange Config for Freqtrade

**Files:**
- Create: `/var/home/yish/money-printer/config/exchanges/coinbase.json`

**Step 1: Create exchange config**

```json
{
    "exchange": "coinbase",
    "key": "",
    "secret": "",
    "password": "",
    "ccxt_config": {
        "enableRateLimit": true,
        "options": {
            "defaultType": "spot"
        }
    },
    "ccxt_handler_params": {},
    "pair_whitelist": [
        "BTC/USD",
        "ETH/USD",
        "SOL/USD",
        "LINK/USD"
    ],
    "pair_blacklist": []
}
```

**Step 2: Commit**

```bash
cd /var/home/yish/money-printer
git add config/exchanges/coinbase.json
git commit -m "feat(config): add Coinbase exchange config"
```

---

## Execution Notes

- API keys should be injected via `secrets inject` not stored in config
- Start with sandbox mode for testing
- Fee tracking is optional - only works with authenticated API calls

---

## Test All Tasks

After implementing all tasks, run full test suite:

```bash
cd /var/home/yish/money-printer
python -m pytest tests/arbitrage/ -v --tb=short
```

Expected: All tests pass