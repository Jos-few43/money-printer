# automation/AGENTS.md

## Automation Module Guide

**Generated:** 2026-03-24  
**Purpose:** GPU-accelerated data processing, macro regime adaptation, venue optimization

---

## Overview

| Component | Purpose | Key Class/Function |
|-----------|---------|-------------------|
| `gpu_data_loader.py` | GPU-accelerated indicator computation | `GPUIndicatorEngine` |
| `regime_selector.py` | Macro regime detection + strategy selection | `RegimeStrategySelector` |
| `venue_optimizer.py` | Cross-exchange smart order routing | `get_best_venue()` |

---

## 1. GPU Data Loader (`gpu_data_loader.py`)

### Purpose
Accelerate OHLCV indicator computation using CuPy/GPU with automatic CPU fallback.

### Supported Indicators
| Indicator | Output Columns |
|-----------|---------------|
| `ema_9`, `ema_21` | `ema_X` |
| `sma_20` | `sma_20` |
| `rsi` | `rsi` |
| `bollinger` | `bb_middle`, `bb_upper`, `bb_lower` |
| `macd` | `macd`, `macd_signal`, `macd_hist` |
| `atr` | `atr` |
| `adx` | `adx` |

### Strategy Integration
```python
from automation.gpu_data_loader import GPUIndicatorEngine, CUPY_AVAILABLE

GPU_ENGINE = GPUIndicatorEngine() if CUPY_AVAILABLE else None

def populate_indicators(self, dataframe, metadata):
    if GPU_ENGINE and GPU_ENGINE.is_available():
        dataframe = GPU_ENGINE.process_dataframe(
            dataframe, 
            ["ema_21", "rsi", "bollinger"]
        )
    else:
        dataframe["rsi"] = ta.RSI(dataframe["close"], timeperiod=14)
    return dataframe
```

---

## 2. Regime Selector (`regime_selector.py`)

### Purpose
Detect macro market conditions and dynamically select appropriate trading strategies.

### Regime Types
| Regime | Strategies Used |
|--------|-----------------|
| `trending_up` | `SupertrendMomentumStrategy`, `MACDCrossStrategy` |
| `trending_down` | (short strategies if enabled) |
| `mean_reverting` | `BollingerBounceStrategy`, `SentimentMeanReversionStrategy` |
| `ranging` | Mean reversion strategies |

### Usage
```python
from automation.regime_selector import RegimeStrategySelector

selector = RegimeStrategySelector(check_interval_hours=4)

state = selector.run_regime_check(
    closes=closes,
    highs=highs,
    lows=lows,
    volumes=volumes
)

print(state.strategy_bucket)  # "trending" or "ranging"
print(state.position_size_multiplier)  # Based on volatility
```

---

## 3. Venue Optimizer (`venue_optimizer.py`)

### Purpose
Cross-exchange smart order routing — find the cheapest all-in venue for entry.

### Exchange Fees
```python
EXCHANGES = {
    "binanceus": {"maker_fee": 0.001, "taker_fee": 0.001},
    "kraken": {"maker_fee": 0.0016, "taker_fee": 0.0026},
}
```

### Usage
```python
from automation.venue_optimizer import get_best_venue, sync_get_best_venue

# Async
decision = await get_best_venue("XMR/USDT")

# Sync (for Freqtrade hooks)
decision = sync_get_best_venue("XMR/USDT")

print(f"Best venue: {decision.best_venue}")
print(f"All-in cost: {decision.best_quote.all_in_cost_bps} bps")
```

### Strategy Integration
```python
def confirm_trade_entry(self, pair, **kwargs):
    if not VENUE_ROUTING_AVAILABLE:
        return True
    
    decision = sync_get_best_venue(pair)
    if decision.best_venue != self.exchange:
        return False  # Route to cheaper venue
    return True
```

---

## Quick Reference

**GPU Acceleration:**
```python
from automation.gpu_data_loader import GPUIndicatorEngine
engine = GPUIndicatorEngine()
df = engine.process_dataframe(df, ["ema_21", "rsi"])
```

**Regime Check:**
```python
from automation.regime_selector import RegimeStrategySelector
selector = RegimeStrategySelector(check_interval_hours=4)
state = selector.run_regime_check(closes, highs, lows, volumes)
```

**Venue Routing:**
```python
from automation.venue_optimizer import sync_get_best_venue
decision = sync_get_best_venue("XMR/USDT")
```
