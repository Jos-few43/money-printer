from __future__ import annotations

import json
import logging
import os
import sqlite3
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

import ccxt

from arbitrage.coinbase_data import CoinbaseDataFetcher
from notifications.telegram_alerts import TelegramAlerter

logger = logging.getLogger(__name__)

DEFAULT_EXCHANGES = ("kraken", "binanceus", "coinbase")
DEFAULT_MARKET_TYPES = ("spot", "margin")
DEFAULT_PAIRS = ("BTC/USDT", "ETH/USDT", "ETH/BTC", "BTC/USD", "ETH/USD")


@dataclass
class MarketSnapshot:
    exchange: str
    market_type: str
    pair: str
    bid: float
    ask: float
    timestamp: float
    fetch_latency_ms: float
    order_book: dict[str, Any]


@dataclass
class ArbitrageOpportunity:
    strategy: str
    market_type: str
    buy_exchange: str
    sell_exchange: str
    pair_or_path: str
    gross_profit_pct: float
    net_profit_pct: float
    total_fees_pct: float
    total_slippage_pct: float
    latency_ms: float
    trade_size_usd: float
    details: dict[str, Any]


class ArbitrageScanner:
    FEES = {
        "spot": {
            "kraken": {"maker": 0.0016, "taker": 0.0026},
            "binanceus": {"maker": 0.001, "taker": 0.001},
            "coinbase": {"maker": 0.005, "taker": 0.006},
        },
        "margin": {
            "kraken": {"maker": 0.0020, "taker": 0.0030},
            "binanceus": {"maker": 0.0015, "taker": 0.0015},
            "coinbase": {"maker": 0.0060, "taker": 0.0070},
        },
    }

    def __init__(
        self,
        db_path: str = "user_data/arbitrage_scanner.db",
        profit_threshold_pct: float = 0.5,
        trade_size_usd: float = 1000.0,
        paper_trading: bool = True,
        exchanges: tuple[str, ...] = DEFAULT_EXCHANGES,
        market_types: tuple[str, ...] = DEFAULT_MARKET_TYPES,
        pairs: tuple[str, ...] = DEFAULT_PAIRS,
        telegram_bot_token: Optional[str] = None,
        telegram_chat_id: Optional[str] = None,
    ):
        self.db_path = Path(db_path)
        self.profit_threshold_pct = profit_threshold_pct
        self.trade_size_usd = trade_size_usd
        self.paper_trading = paper_trading
        self.exchanges = exchanges
        self.market_types = market_types
        self.pairs = pairs

        self._ccxt_clients: dict[str, Any] = {}
        self._coinbase_fetcher = CoinbaseDataFetcher()
        self._alerter = TelegramAlerter(
            bot_token=telegram_bot_token
            or os.getenv("TELEGRAM_BOT_TOKEN", ""),
            chat_id=telegram_chat_id or os.getenv("TELEGRAM_CHAT_ID", ""),
        )

        self._init_clients()
        self._init_db()

    def _init_clients(self) -> None:
        for exchange_name in self.exchanges:
            if exchange_name == "coinbase":
                continue
            exchange_cls = getattr(ccxt, exchange_name)
            self._ccxt_clients[exchange_name] = exchange_cls(
                {"enableRateLimit": True}
            )

    def _init_db(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS arbitrage_opportunities (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp TEXT NOT NULL,
                    strategy TEXT NOT NULL,
                    market_type TEXT NOT NULL,
                    buy_exchange TEXT NOT NULL,
                    sell_exchange TEXT NOT NULL,
                    pair_or_path TEXT NOT NULL,
                    gross_profit_pct REAL NOT NULL,
                    net_profit_pct REAL NOT NULL,
                    fees_pct REAL NOT NULL,
                    slippage_pct REAL NOT NULL,
                    latency_ms REAL NOT NULL,
                    trade_size_usd REAL NOT NULL,
                    paper_trade INTEGER NOT NULL,
                    details_json TEXT NOT NULL
                )
                """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS paper_trades (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp TEXT NOT NULL,
                    strategy TEXT NOT NULL,
                    market_type TEXT NOT NULL,
                    route TEXT NOT NULL,
                    expected_profit_pct REAL NOT NULL,
                    expected_profit_usd REAL NOT NULL,
                    status TEXT NOT NULL
                )
                """)
            conn.commit()

    def _ticker_with_latency(
        self,
        exchange: str,
        pair: str,
        market_type: str,
    ) -> Optional[MarketSnapshot]:
        start = time.perf_counter()
        try:
            if exchange == "coinbase":
                ticker = self._coinbase_fetcher.fetch_ticker(pair)
                order_book = self._coinbase_fetcher.fetch_order_book(
                    pair, limit=20
                )
            else:
                client = self._ccxt_clients[exchange]
                params = (
                    {"type": market_type} if market_type == "margin" else {}
                )
                ticker = client.fetch_ticker(pair, params)
                order_book = client.fetch_order_book(
                    pair, limit=20, params=params
                )
        except Exception as exc:
            logger.debug(
                "Ticker fetch failed for %s %s %s: %s",
                exchange,
                market_type,
                pair,
                exc,
            )
            return None

        latency_ms = (time.perf_counter() - start) * 1000
        if not ticker or not ticker.get("bid") or not ticker.get("ask"):
            return None
        return MarketSnapshot(
            exchange=exchange,
            market_type=market_type,
            pair=pair,
            bid=float(ticker["bid"]),
            ask=float(ticker["ask"]),
            timestamp=time.time(),
            fetch_latency_ms=latency_ms,
            order_book=order_book or {"bids": [], "asks": []},
        )

    def _fetch_market(self) -> dict[str, dict[str, list[MarketSnapshot]]]:
        snapshots: dict[str, dict[str, list[MarketSnapshot]]] = {
            market_type: {pair: [] for pair in self.pairs}
            for market_type in self.market_types
        }
        for market_type in self.market_types:
            for exchange in self.exchanges:
                for pair in self.pairs:
                    snapshot = self._ticker_with_latency(
                        exchange, pair, market_type
                    )
                    if snapshot is None:
                        continue
                    snapshots[market_type][pair].append(snapshot)
        return snapshots

    def _estimate_slippage_pct(
        self,
        order_book: dict[str, Any],
        side: str,
        quantity: float,
    ) -> float:
        levels = order_book.get("asks" if side == "buy" else "bids", [])
        if not levels or quantity <= 0:
            return 0.0

        remaining = quantity
        notional = 0.0
        filled = 0.0
        for level in levels:
            price = float(level[0])
            amount = float(level[1])
            take = min(amount, remaining)
            notional += take * price
            filled += take
            remaining -= take
            if remaining <= 0:
                break

        if filled <= 0:
            return 0.0

        avg_fill = notional / filled
        best_price = float(levels[0][0])
        if side == "buy":
            return max((avg_fill - best_price) / best_price * 100, 0.0)
        return max((best_price - avg_fill) / best_price * 100, 0.0)

    def _fee_pct(self, exchange: str, market_type: str) -> float:
        return (
            self.FEES.get(market_type, {})
            .get(exchange, {})
            .get("taker", 0.002)
            * 100
        )

    def _scan_simple(
        self,
        snapshots: dict[str, dict[str, list[MarketSnapshot]]],
    ) -> list[ArbitrageOpportunity]:
        opportunities: list[ArbitrageOpportunity] = []

        for market_type, by_pair in snapshots.items():
            for pair, pair_snaps in by_pair.items():
                if len(pair_snaps) < 2:
                    continue

                for i, buy_snap in enumerate(pair_snaps):
                    for sell_snap in pair_snaps[i + 1 :]:
                        for buy_leg, sell_leg in (
                            (buy_snap, sell_snap),
                            (sell_snap, buy_snap),
                        ):
                            if sell_leg.bid <= buy_leg.ask:
                                continue

                            base_qty = self.trade_size_usd / buy_leg.ask
                            buy_slippage = self._estimate_slippage_pct(
                                buy_leg.order_book,
                                side="buy",
                                quantity=base_qty,
                            )
                            sell_slippage = self._estimate_slippage_pct(
                                sell_leg.order_book,
                                side="sell",
                                quantity=base_qty,
                            )

                            effective_buy = buy_leg.ask * (
                                1 + buy_slippage / 100
                            )
                            effective_sell = sell_leg.bid * (
                                1 - sell_slippage / 100
                            )
                            gross_pct = (
                                (effective_sell - effective_buy)
                                / effective_buy
                                * 100
                            )

                            buy_fee = self._fee_pct(
                                buy_leg.exchange, market_type
                            )
                            sell_fee = self._fee_pct(
                                sell_leg.exchange, market_type
                            )
                            net_pct = gross_pct - buy_fee - sell_fee
                            latency_gap = abs(
                                buy_leg.fetch_latency_ms
                                - sell_leg.fetch_latency_ms
                            )

                            opportunities.append(
                                ArbitrageOpportunity(
                                    strategy="simple",
                                    market_type=market_type,
                                    buy_exchange=buy_leg.exchange,
                                    sell_exchange=sell_leg.exchange,
                                    pair_or_path=pair,
                                    gross_profit_pct=gross_pct,
                                    net_profit_pct=net_pct,
                                    total_fees_pct=buy_fee + sell_fee,
                                    total_slippage_pct=buy_slippage
                                    + sell_slippage,
                                    latency_ms=latency_gap,
                                    trade_size_usd=self.trade_size_usd,
                                    details={
                                        "buy_price": buy_leg.ask,
                                        "sell_price": sell_leg.bid,
                                        "effective_buy": effective_buy,
                                        "effective_sell": effective_sell,
                                    },
                                )
                            )

        return opportunities

    def _asset_conversion_rate(
        self,
        assets: tuple[str, str],
        exchange_snapshots: dict[str, MarketSnapshot],
    ) -> Optional[float]:
        source, target = assets
        direct_pair = f"{source}/{target}"
        inverse_pair = f"{target}/{source}"

        if direct_pair in exchange_snapshots:
            return exchange_snapshots[direct_pair].bid
        if inverse_pair in exchange_snapshots:
            inverse_ask = exchange_snapshots[inverse_pair].ask
            if inverse_ask > 0:
                return 1 / inverse_ask
        return None

    def _scan_triangular(
        self,
        snapshots: dict[str, dict[str, list[MarketSnapshot]]],
    ) -> list[ArbitrageOpportunity]:
        opportunities: list[ArbitrageOpportunity] = []
        quote_candidates = ("USD", "USDT", "USDC")

        for market_type, by_pair in snapshots.items():
            exchange_map: dict[str, dict[str, MarketSnapshot]] = {}
            for pair_snaps in by_pair.values():
                for snap in pair_snaps:
                    exchange_map.setdefault(snap.exchange, {})[
                        snap.pair
                    ] = snap

            for exchange, pair_snaps in exchange_map.items():
                for quote in quote_candidates:
                    legs = [("BTC", "ETH"), ("ETH", quote), (quote, "BTC")]
                    rates: list[float] = []
                    for leg in legs:
                        rate = self._asset_conversion_rate(leg, pair_snaps)
                        if rate is None:
                            rates = []
                            break
                        rates.append(rate)

                    if len(rates) != 3:
                        continue

                    gross_multiplier = rates[0] * rates[1] * rates[2]
                    gross_pct = (gross_multiplier - 1) * 100
                    fee_total = self._fee_pct(exchange, market_type) * 3
                    net_pct = gross_pct - fee_total

                    if not all(
                        p in pair_snaps
                        for p in ("ETH/BTC", f"ETH/{quote}", f"BTC/{quote}")
                    ):
                        slippage = 0.0
                    else:
                        btc_eth_slippage = self._estimate_slippage_pct(
                            pair_snaps["ETH/BTC"].order_book,
                            side="buy",
                            quantity=self.trade_size_usd
                            / max(pair_snaps[f"BTC/{quote}"].ask, 1e-9),
                        )
                        eth_quote_slippage = self._estimate_slippage_pct(
                            pair_snaps[f"ETH/{quote}"].order_book,
                            side="sell",
                            quantity=1.0,
                        )
                        quote_btc_slippage = self._estimate_slippage_pct(
                            pair_snaps[f"BTC/{quote}"].order_book,
                            side="buy",
                            quantity=self.trade_size_usd
                            / max(pair_snaps[f"BTC/{quote}"].ask, 1e-9),
                        )
                        slippage = (
                            btc_eth_slippage
                            + eth_quote_slippage
                            + quote_btc_slippage
                        )
                        net_pct -= slippage

                    avg_latency = (
                        sum(
                            pair_snaps[p].fetch_latency_ms
                            for p in pair_snaps
                            if p in ("ETH/BTC", f"ETH/{quote}", f"BTC/{quote}")
                        )
                        / 3
                        if len(pair_snaps) >= 3
                        else 0.0
                    )

                    opportunities.append(
                        ArbitrageOpportunity(
                            strategy="triangular",
                            market_type=market_type,
                            buy_exchange=exchange,
                            sell_exchange=exchange,
                            pair_or_path="BTC->ETH->USD->BTC",
                            gross_profit_pct=gross_pct,
                            net_profit_pct=net_pct,
                            total_fees_pct=fee_total,
                            total_slippage_pct=slippage,
                            latency_ms=avg_latency,
                            trade_size_usd=self.trade_size_usd,
                            details={
                                "quote_leg": quote,
                                "rates": rates,
                                "multiplier": gross_multiplier,
                            },
                        )
                    )

        return opportunities

    def _persist_opportunity(self, opportunity: ArbitrageOpportunity) -> None:
        payload = (
            datetime.utcnow().isoformat(),
            opportunity.strategy,
            opportunity.market_type,
            opportunity.buy_exchange,
            opportunity.sell_exchange,
            opportunity.pair_or_path,
            opportunity.gross_profit_pct,
            opportunity.net_profit_pct,
            opportunity.total_fees_pct,
            opportunity.total_slippage_pct,
            opportunity.latency_ms,
            opportunity.trade_size_usd,
            1 if self.paper_trading else 0,
            json.dumps(opportunity.details),
        )
        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                """
                INSERT INTO arbitrage_opportunities (
                    timestamp, strategy, market_type, buy_exchange, sell_exchange,
                    pair_or_path, gross_profit_pct, net_profit_pct,
                    fees_pct, slippage_pct, latency_ms, trade_size_usd,
                    paper_trade, details_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                payload,
            )
            conn.commit()

    def _record_paper_trade(self, opportunity: ArbitrageOpportunity) -> None:
        expected_profit_usd = opportunity.trade_size_usd * (
            opportunity.net_profit_pct / 100
        )
        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                """
                INSERT INTO paper_trades (
                    timestamp, strategy, market_type, route,
                    expected_profit_pct, expected_profit_usd, status
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    datetime.utcnow().isoformat(),
                    opportunity.strategy,
                    opportunity.market_type,
                    f"{opportunity.buy_exchange}->{opportunity.sell_exchange}:{opportunity.pair_or_path}",
                    opportunity.net_profit_pct,
                    expected_profit_usd,
                    "simulated",
                ),
            )
            conn.commit()

    def _alert(self, opportunity: ArbitrageOpportunity) -> None:
        message = (
            f"🚨 Arbitrage Opportunity\n"
            f"Strategy: {opportunity.strategy}\n"
            f"Market: {opportunity.market_type}\n"
            f"Route: {opportunity.buy_exchange}->{opportunity.sell_exchange} {opportunity.pair_or_path}\n"
            f"Net: {opportunity.net_profit_pct:.3f}%\n"
            f"Fees: {opportunity.total_fees_pct:.3f}%\n"
            f"Slippage: {opportunity.total_slippage_pct:.3f}%\n"
            f"Latency gap: {opportunity.latency_ms:.1f}ms\n"
            f"Paper mode: {self.paper_trading}"
        )
        self._alerter.send_system_status(message, is_healthy=True)

    def scan_once(self) -> list[ArbitrageOpportunity]:
        snapshots = self._fetch_market()
        all_opportunities = self._scan_simple(
            snapshots
        ) + self._scan_triangular(snapshots)

        profitable = [
            opp
            for opp in all_opportunities
            if opp.net_profit_pct > self.profit_threshold_pct
        ]
        profitable.sort(key=lambda item: item.net_profit_pct, reverse=True)

        for opportunity in profitable:
            self._persist_opportunity(opportunity)
            if self.paper_trading:
                self._record_paper_trade(opportunity)
            self._alert(opportunity)

        return profitable

    def run_forever(self, interval_seconds: int = 20) -> None:
        logger.info(
            "Starting arbitrage scanner (paper_trading=%s, threshold=%.2f%%)",
            self.paper_trading,
            self.profit_threshold_pct,
        )
        while True:
            try:
                opportunities = self.scan_once()
                logger.info(
                    "Scan complete: %d opportunities above threshold",
                    len(opportunities),
                )
            except Exception as exc:
                logger.exception("Scan failed: %s", exc)
                self._alerter.send_error(
                    f"Arbitrage scanner error: {exc}",
                    strategy="arbitrage_scanner",
                )
            time.sleep(interval_seconds)


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s - %(message)s",
    )
    scanner = ArbitrageScanner(
        paper_trading=os.getenv("ARB_PAPER_TRADING", "true").lower()
        != "false",
        profit_threshold_pct=float(
            os.getenv("ARB_PROFIT_THRESHOLD_PCT", "0.5")
        ),
        trade_size_usd=float(os.getenv("ARB_TRADE_SIZE_USD", "1000")),
    )
    scanner.run_forever(
        interval_seconds=int(os.getenv("ARB_SCAN_INTERVAL_SECONDS", "20"))
    )
