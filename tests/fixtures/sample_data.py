"""
Test data generators and sample fixtures for money-printer tests.

Provides:
- Sample OHLCV data generators
- Sample order book data generators
- Sample trade data generators
- Sample sentiment data generators
- Sample whale transaction data generators
"""

import random
from datetime import datetime, timedelta


def generate_ohlcv_data(
    num_candles: int = 100,
    start_price: float = 50000.0,
    volatility: float = 0.02,
    start_time: datetime = None,
    timeframe: str = "1h",
) -> list[list]:
    if start_time is None:
        start_time = datetime.utcnow() - timedelta(hours=num_candles)

    ohlcv = []
    price = start_price
    timeframe_hours = {
        "1m": 1 / 60,
        "5m": 5 / 60,
        "15m": 15 / 60,
        "1h": 1,
        "4h": 4,
        "1d": 24,
    }
    hours_per_candle = timeframe_hours.get(timeframe, 1)

    for i in range(num_candles):
        ts = int(
            (start_time + timedelta(hours=i * hours_per_candle)).timestamp()
            * 1000
        )
        change = random.gauss(0, volatility)
        high_mult = 1 + abs(random.gauss(0, volatility / 2))
        low_mult = 1 - abs(random.gauss(0, volatility / 2))

        o = price
        h = price * high_mult
        l = price * low_mult
        c = price * (1 + change)
        v = random.uniform(50, 200)

        ohlcv.append([ts, o, h, l, c, v])
        price = c

    return ohlcv


def generate_order_book(
    mid_price: float = 50000.0,
    num_levels: int = 20,
    spread: float = 0.0002,
    depth_imbalance: float = 0.0,
) -> dict:
    bids = []
    asks = []

    bid_price = mid_price * (1 - spread / 2)
    ask_price = mid_price * (1 + spread / 2)

    for i in range(num_levels):
        bid_volume = random.uniform(1, 10) * (
            1 + depth_imbalance if depth_imbalance > 0 else 1
        )
        ask_volume = random.uniform(1, 10) * (
            1 - depth_imbalance if depth_imbalance < 0 else 1
        )

        bids.append((bid_price - i * random.uniform(1, 5), bid_volume))
        asks.append((ask_price + i * random.uniform(1, 5), ask_volume))

    return {"bids": bids, "asks": asks}


def generate_trades(
    num_trades: int = 100,
    base_price: float = 50000.0,
    start_time: datetime = None,
) -> list[dict]:
    if start_time is None:
        start_time = datetime.utcnow() - timedelta(hours=1)

    trades = []
    price = base_price

    for i in range(num_trades):
        ts = start_time + timedelta(seconds=i * 36)
        side = random.choice(["buy", "sell"])
        volume = random.uniform(0.01, 5.0)
        price_change = random.gauss(0, 10)
        price = max(price + price_change, base_price * 0.9)

        trades.append(
            {
                "price": price,
                "volume": volume,
                "side": side,
                "timestamp": ts.isoformat(),
            }
        )

    return trades


def generate_whale_transactions(
    num_transactions: int = 10,
    symbols: list[str] = None,
    min_usd: float = 1000000.0,
) -> list[dict]:
    if symbols is None:
        symbols = ["BTC", "ETH", "SOL"]

    transactions = []

    for i in range(num_transactions):
        symbol = random.choice(symbols)
        amount = random.uniform(10, 1000)
        usd_value = (
            amount * random.uniform(30000, 60000)
            if symbol == "BTC"
            else amount * random.uniform(2000, 4000)
        )

        if usd_value < min_usd:
            usd_value = min_usd * random.uniform(1, 5)

        transactions.append(
            {
                "symbol": symbol,
                "amount": amount,
                "usd_value": usd_value,
                "from_address": f"0x{random.randint(100000, 999999):06x}...",
                "to_address": f"0x{random.randint(100000, 999999):06x}...",
                "timestamp": (
                    datetime.utcnow() - timedelta(minutes=i * 5)
                ).isoformat(),
                "direction": random.choice(["inflow", "outflow"]),
            }
        )

    return transactions


def generate_exchange_flows(
    symbols: list[str] = None,
) -> dict:
    if symbols is None:
        symbols = ["btc", "eth"]

    return {
        "symbol": random.choice(symbols),
        "exchange_netflow": random.gauss(0, 5000),
        "exchange_balance": random.uniform(2000000, 3000000),
        "timestamp": datetime.utcnow().isoformat(),
    }


def generate_funding_rates(
    exchanges: list[str] = None,
    pairs: list[str] = None,
) -> list[dict]:
    if exchanges is None:
        exchanges = ["binanceus", "bybit", "kraken"]
    if pairs is None:
        pairs = ["BTC/USDT", "ETH/USDT"]

    rates = []
    for exchange in exchanges:
        for pair in pairs:
            rates.append(
                {
                    "exchange": exchange,
                    "pair": pair,
                    "rate_8h": random.gauss(0, 0.0005),
                    "timestamp": datetime.utcnow().isoformat(),
                }
            )

    return rates


def generate_sentiment_texts(
    num_texts: int = 10,
    sentiment_bias: float = 0.0,
) -> list[dict]:
    bullish_phrases = [
        "Bitcoin bullish breakout imminent",
        "Massive gains incoming",
        "Institutional adoption accelerating",
        "ETF approval expected",
        "Support level holding strong",
        "Bounce confirmed",
        "Uptrend continuation",
        "Diamond hands",
        "To the moon",
        "Accumulation phase complete",
    ]

    bearish_phrases = [
        "Bitcoin crash warning",
        "Bear market continuation",
        "Resistance rejection",
        "SEC investigation",
        "Regulation concerns",
        "Dump incoming",
        "Capitulation phase",
        "Death cross forming",
        "Liquidation cascade",
        "Insolvency fears",
    ]

    neutral_phrases = [
        "Bitcoin consolidation continues",
        "Sideways movement expected",
        "Range bound trading",
        "Waiting for confirmation",
        "Indecision in the market",
        "Doji candle formed",
        "Volume declining",
        "Accumulation phase",
        "Distribution phase",
        "Correction in progress",
    ]

    texts = []
    sources = ["twitter", "reddit", "news", "telegram"]

    for i in range(num_texts):
        rand = random.random() + sentiment_bias

        if rand > 0.6:
            text = random.choice(bullish_phrases)
        elif rand < 0.4:
            text = random.choice(bearish_phrases)
        else:
            text = random.choice(neutral_phrases)

        texts.append(
            {
                "text": text,
                "source": random.choice(sources),
                "timestamp": (
                    datetime.utcnow() - timedelta(minutes=i * 10)
                ).isoformat(),
            }
        )

    return texts


def generate_position_sizes(
    num_positions: int = 5,
    portfolio_value: float = 10000.0,
) -> list[dict]:
    pairs = ["BTC/USDT", "ETH/USDT", "SOL/USDT", "XRP/USDT", "ADA/USDT"]
    positions = []

    for i in range(num_positions):
        size_pct = random.uniform(0.01, 0.10)
        positions.append(
            {
                "pair": pairs[i % len(pairs)],
                "size": portfolio_value * size_pct,
                "heat": size_pct,
                "entry_price": random.uniform(100, 60000),
                "stop_loss_pct": random.uniform(0.02, 0.05),
            }
        )

    return positions


def generate_kelly_stats() -> dict:
    return {
        "win_rate": random.uniform(0.45, 0.65),
        "avg_win": random.uniform(1.2, 2.5),
        "avg_loss": random.uniform(0.8, 1.5),
        "num_trades": random.randint(50, 200),
    }


def generate_fear_greed_components() -> dict:
    return {
        "volatility": random.uniform(0.2, 0.8),
        "market_momentum": random.uniform(0.2, 0.8),
        "social_sentiment": random.uniform(0.2, 0.8),
        "dominance": random.uniform(0.2, 0.8),
        "trends": random.uniform(0.2, 0.8),
    }


def generate_footprint_data(
    num_prices: int = 10,
    base_price: float = 50000.0,
) -> dict:
    volume_by_price = {}

    for i in range(num_prices):
        price = base_price + i * 10
        buy_vol = random.uniform(10, 100)
        sell_vol = random.uniform(10, 100)

        volume_by_price[price] = {
            "buy_volume": buy_vol,
            "sell_volume": sell_vol,
            "total": buy_vol + sell_vol,
            "delta": buy_vol - sell_vol,
            "imbalance": buy_vol / (buy_vol + sell_vol),
        }

    return {
        "open": base_price,
        "high": base_price + num_prices * 10,
        "low": base_price - 10,
        "close": base_price + random.uniform(0, num_prices * 10),
        "volume_by_price": volume_by_price,
        "delta": sum(v["delta"] for v in volume_by_price.values()),
        "imbalance": sum(v["imbalance"] for v in volume_by_price.values())
        / num_prices,
    }


def generate_liquidity_profile(
    mid_price: float = 50000.0,
) -> dict:
    return {
        "bid_depth_1pct": random.uniform(50, 200),
        "ask_depth_1pct": random.uniform(50, 200),
        "bid_depth_5pct": random.uniform(200, 800),
        "ask_depth_5pct": random.uniform(200, 800),
        "total_depth_ratio": random.uniform(0.8, 1.2),
        "slippage_estimate": random.uniform(0.01, 0.1),
    }
