from dataclasses import dataclass
import ccxt
import time
import logging

logger = logging.getLogger(__name__)

EXCHANGE_FEES = {
    "binanceus": {"maker": 0.001, "taker": 0.001},
    "bybit": {"maker": 0.001, "taker": 0.001},
    "kraken": {"maker": 0.0016, "taker": 0.0026},
    "coinbase": {"maker": 0.005, "taker": 0.006},
}


@dataclass
class ArbOpportunity:
    timestamp: float
    type: str
    route: str
    spread_pct: float
    net_profit_pct: float
    volume_usd: float
    exchange_a: str
    exchange_b: str


class PriceFetcher:
    def __init__(self, exchanges: list[str], slippage_pct: float = 0.05):
        self.exchanges: dict = {}
        self.fees = {}
        self.slippage_pct = slippage_pct / 100

        for name in exchanges:
            if name == "coinbase":
                from .coinbase_data import CoinbaseDataFetcher

                self.exchanges[name] = CoinbaseDataFetcher()
                self.fees[name] = EXCHANGE_FEES.get(
                    name, {"maker": 0.005, "taker": 0.006}
                )
            else:
                exchange_class = getattr(ccxt, name)
                self.exchanges[name] = exchange_class(
                    {"enableRateLimit": True}
                )
                self.fees[name] = EXCHANGE_FEES.get(
                    name, {"maker": 0.002, "taker": 0.002}
                )

    def fetch_all_tickers(
        self, pairs: list[str], max_age_seconds: float = 30.0
    ) -> dict:
        result = {}
        now_ms = time.time() * 1000

        for name, exchange in self.exchanges.items():
            try:
                if name == "coinbase":
                    raw = exchange.fetch_tickers(pairs)
                else:
                    raw = exchange.fetch_tickers(pairs)
            except Exception:
                raw = {}
                for pair in pairs:
                    try:
                        if name == "coinbase":
                            raw[pair] = exchange.fetch_ticker(pair)
                        else:
                            raw[pair] = exchange.fetch_ticker(pair)
                    except Exception:
                        pass
                if not raw:
                    logger.warning("Failed to fetch any tickers from %s", name)
                    continue

            filtered = {}
            for pair, ticker in raw.items():
                if pair not in pairs:
                    continue
                ts = ticker.get("timestamp", 0) or 0
                if (now_ms - ts) > max_age_seconds * 1000:
                    logger.debug(
                        "Stale ticker for %s on %s (age %.1fs)",
                        pair,
                        name,
                        (now_ms - ts) / 1000,
                    )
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

    def get_cross_exchange_spreads(
        self, tickers: dict, min_volume_usd: float = 10000
    ) -> list[ArbOpportunity]:
        opportunities = []
        exchange_names = list(tickers.keys())

        all_pairs: set[str] = set()
        for ex_tickers in tickers.values():
            all_pairs.update(ex_tickers.keys())

        for pair in all_pairs:
            pair_exchanges = [
                (name, tickers[name][pair])
                for name in exchange_names
                if pair in tickers.get(name, {})
            ]
            if len(pair_exchanges) < 2:
                continue

            for i, (buy_ex, buy_t) in enumerate(pair_exchanges):
                for sell_ex, sell_t in pair_exchanges[i + 1 :]:
                    for ex_buy, t_buy, ex_sell, t_sell in [
                        (buy_ex, buy_t, sell_ex, sell_t),
                        (sell_ex, sell_t, buy_ex, buy_t),
                    ]:
                        ask = t_buy["ask"]
                        bid = t_sell["bid"]
                        if bid <= ask:
                            continue

                        min_vol = min(t_buy["volume"], t_sell["volume"])
                        if min_vol < min_volume_usd:
                            continue

                        gross = (bid - ask) / ask
                        fee_cost = (
                            self.fees[ex_buy]["taker"]
                            + self.fees[ex_sell]["taker"]
                        )
                        slippage_cost = self.slippage_pct * 2
                        net = gross - fee_cost - slippage_cost

                        if net > 0:
                            opportunities.append(
                                ArbOpportunity(
                                    timestamp=time.time(),
                                    type="cross",
                                    route=f"{pair}:{ex_buy}->{ex_sell}",
                                    spread_pct=round(gross * 100, 4),
                                    net_profit_pct=round(net * 100, 4),
                                    volume_usd=min_vol,
                                    exchange_a=ex_buy,
                                    exchange_b=ex_sell,
                                )
                            )

        opportunities.sort(key=lambda o: o.net_profit_pct, reverse=True)
        return opportunities

    TRIANGULAR_PATHS = [
        (
            "USDT",
            [("BTC/USDT", "buy"), ("ETH/BTC", "buy"), ("ETH/USDT", "sell")],
        ),
        (
            "USDT",
            [("BTC/USDT", "buy"), ("SOL/BTC", "buy"), ("SOL/USDT", "sell")],
        ),
        (
            "USDT",
            [("ETH/USDT", "buy"), ("LINK/ETH", "buy"), ("LINK/USDT", "sell")],
        ),
        (
            "USDT",
            [("BTC/USDT", "buy"), ("LINK/BTC", "buy"), ("LINK/USDT", "sell")],
        ),
    ]

    def get_triangular_opportunities(
        self,
        tickers: dict,
        exchange: str,
        min_volume_usd: float = 10000,
    ) -> list[ArbOpportunity]:
        opportunities = []
        fee_per_trade = self.fees[exchange]["taker"]
        slip_per_trade = self.slippage_pct

        for base, legs in self.TRIANGULAR_PATHS:
            if not all(pair in tickers for pair, _ in legs):
                continue

            product = 1.0
            min_vol = float("inf")
            route_parts = [base]

            for pair, side in legs:
                t = tickers[pair]
                if side == "buy":
                    product /= t["ask"]
                    route_parts.append(pair.split("/")[0])
                else:
                    product *= t["bid"]
                    route_parts.append(base)
                min_vol = min(min_vol, t["volume"])

            if min_vol < min_volume_usd:
                continue

            total_fees = (fee_per_trade + slip_per_trade) * len(legs)
            gross_pct = product - 1.0
            net_pct = gross_pct - total_fees

            if net_pct > 0:
                route_str = "->".join(route_parts) + f"@{exchange}"
                opportunities.append(
                    ArbOpportunity(
                        timestamp=time.time(),
                        type="triangular",
                        route=route_str,
                        spread_pct=round(gross_pct * 100, 4),
                        net_profit_pct=round(net_pct * 100, 4),
                        volume_usd=min_vol,
                        exchange_a=exchange,
                        exchange_b=exchange,
                    )
                )

        opportunities.sort(key=lambda o: o.net_profit_pct, reverse=True)
        return opportunities
