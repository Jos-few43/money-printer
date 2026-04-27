"""
Unit tests for order_flow/analyzer.py

Tests for:
- Order book imbalance calculation
- Delta volume analysis
- Footprint bar creation
- Liquidity profile analysis
- Absorption detection
- Delta divergence detection
"""

import pytest
from datetime import datetime
import math

from order_flow.analyzer import (
    OrderFlowAnalyzer,
    OrderBookLevel,
    OrderBookSnapshot,
    DeltaVolume,
    FootprintBar,
    LiquidityProfile,
    OrderFlowSignalProvider,
)


class TestOrderBookLevel:
    def test_level_creation(self):
        level = OrderBookLevel(price=50000.0, volume=10.5, count=5)
        assert level.price == 50000.0
        assert level.volume == 10.5
        assert level.count == 5

    def test_level_default_count(self):
        level = OrderBookLevel(price=50000.0, volume=10.5)
        assert level.count == 1


class TestOrderBookSnapshot:
    def test_snapshot_creation(self):
        bids = [OrderBookLevel(50000.0, 10.0), OrderBookLevel(49999.0, 15.0)]
        asks = [OrderBookLevel(50001.0, 8.0), OrderBookLevel(50002.0, 12.0)]
        snapshot = OrderBookSnapshot(
            timestamp=datetime.utcnow(),
            bids=bids,
            asks=asks,
        )
        assert snapshot.spread == 1.0
        assert snapshot.mid_price == 50000.5

    def test_empty_snapshot(self):
        snapshot = OrderBookSnapshot(
            timestamp=datetime.utcnow(),
            bids=[],
            asks=[],
        )
        assert snapshot.spread == 0.0
        assert snapshot.mid_price == 0.0


class TestDeltaVolume:
    def test_delta_creation(self):
        delta = DeltaVolume(
            timestamp=datetime.utcnow(),
            buy_volume=100.0,
            sell_volume=50.0,
            delta=50.0,
            cumulative_delta=150.0,
            buy_imbalance=0.667,
        )
        assert delta.buy_volume == 100.0
        assert delta.sell_volume == 50.0
        assert delta.delta == 50.0


class TestFootprintBar:
    def test_footprint_creation(self):
        volume_by_price = {
            50000.0: {
                "buy_volume": 10.0,
                "sell_volume": 5.0,
                "total": 15.0,
                "delta": 5.0,
            },
            50001.0: {
                "buy_volume": 8.0,
                "sell_volume": 12.0,
                "total": 20.0,
                "delta": -4.0,
            },
        }
        footprint = FootprintBar(
            timestamp=datetime.utcnow(),
            open=50000.0,
            high=50002.0,
            low=49999.0,
            close=50001.0,
            volume_by_price=volume_by_price,
            delta=1.0,
            imbalance=0.5,
        )
        assert footprint.open == 50000.0
        assert len(footprint.volume_by_price) == 2


class TestLiquidityProfile:
    def test_liquidity_creation(self):
        profile = LiquidityProfile(
            timestamp=datetime.utcnow(),
            bid_depth_1pct=100.0,
            ask_depth_1pct=80.0,
            bid_depth_5pct=500.0,
            ask_depth_5pct=400.0,
            total_depth_ratio=1.25,
            slippage_estimate=0.05,
        )
        assert profile.bid_depth_1pct == 100.0
        assert profile.total_depth_ratio == 1.25


class TestOrderFlowAnalyzerInit:
    def test_default_initialization(self):
        analyzer = OrderFlowAnalyzer()
        assert analyzer.depth_levels == 10
        assert analyzer.delta_lookback == 20
        assert analyzer.delta_history == []

    def test_custom_initialization(self):
        analyzer = OrderFlowAnalyzer(depth_levels=5, delta_lookback=50)
        assert analyzer.depth_levels == 5
        assert analyzer.delta_lookback == 50


class TestOrderBookImbalance:
    def test_balanced_order_book(self):
        analyzer = OrderFlowAnalyzer()
        bids = [(50000.0, 10.0), (49999.0, 10.0)]
        asks = [(50001.0, 10.0), (50002.0, 10.0)]
        result = analyzer.calculate_order_book_imbalance(bids, asks)
        assert 0.45 <= result["imbalance"] <= 0.55
        assert result["signal"] == "neutral"

    def test_bid_heavy_order_book(self):
        analyzer = OrderFlowAnalyzer()
        bids = [(50000.0, 30.0), (49999.0, 20.0)]
        asks = [(50001.0, 10.0), (50002.0, 5.0)]
        result = analyzer.calculate_order_book_imbalance(bids, asks)
        assert result["imbalance"] > 0.6
        assert result["signal"] in ["moderate_buy", "strong_buy"]

    def test_ask_heavy_order_book(self):
        analyzer = OrderFlowAnalyzer()
        bids = [(50000.0, 5.0), (49999.0, 5.0)]
        asks = [(50001.0, 30.0), (50002.0, 20.0)]
        result = analyzer.calculate_order_book_imbalance(bids, asks)
        assert result["imbalance"] < 0.4
        assert result["signal"] in ["moderate_sell", "strong_sell"]

    def test_empty_order_book(self):
        analyzer = OrderFlowAnalyzer()
        result = analyzer.calculate_order_book_imbalance([], [])
        assert result["imbalance"] == 0.5
        assert result["bid_volume"] == 0
        assert result["ask_volume"] == 0

    def test_depth_parameter(self):
        analyzer = OrderFlowAnalyzer()
        bids = [(50000.0 - i, 10.0) for i in range(10)]
        asks = [(50001.0 + i, 10.0) for i in range(10)]
        result_5 = analyzer.calculate_order_book_imbalance(bids, asks, depth=5)
        result_10 = analyzer.calculate_order_book_imbalance(
            bids, asks, depth=10
        )
        assert result_5["bid_volume"] == 50.0
        assert result_10["bid_volume"] == 100.0

    @pytest.mark.parametrize(
        "bid_vol,ask_vol,expected_signal",
        [
            (90, 10, "strong_buy"),
            (70, 30, "moderate_buy"),
            (50, 50, "neutral"),
            (30, 70, "moderate_sell"),
            (10, 90, "strong_sell"),
        ],
    )
    def test_imbalance_signals(self, bid_vol, ask_vol, expected_signal):
        analyzer = OrderFlowAnalyzer()
        bids = [(50000.0, bid_vol)]
        asks = [(50001.0, ask_vol)]
        result = analyzer.calculate_order_book_imbalance(bids, asks)
        assert result["signal"] == expected_signal


class TestDeltaVolume:
    def test_basic_delta_calculation(self):
        analyzer = OrderFlowAnalyzer()
        trades = [
            {"price": 50000.0, "volume": 10.0, "side": "buy"},
            {"price": 50001.0, "volume": 5.0, "side": "sell"},
            {"price": 50002.0, "volume": 15.0, "side": "buy"},
        ]
        delta = analyzer.calculate_delta_volume(trades)
        assert delta.buy_volume == 25.0
        assert delta.sell_volume == 5.0
        assert delta.delta == 20.0

    def test_cumulative_delta(self):
        analyzer = OrderFlowAnalyzer()
        trades_1 = [{"price": 50000.0, "volume": 10.0, "side": "buy"}]
        trades_2 = [{"price": 50001.0, "volume": 5.0, "side": "sell"}]
        analyzer.calculate_delta_volume(trades_1)
        delta_2 = analyzer.calculate_delta_volume(trades_2)
        assert delta_2.cumulative_delta == 5.0

    def test_delta_lookback_limit(self):
        analyzer = OrderFlowAnalyzer(delta_lookback=3)
        for i in range(5):
            trades = [{"price": 50000.0 + i, "volume": 1.0, "side": "buy"}]
            analyzer.calculate_delta_volume(trades)
        assert len(analyzer.delta_history) == 3

    def test_buy_imbalance_calculation(self):
        analyzer = OrderFlowAnalyzer()
        trades = [
            {"price": 50000.0, "volume": 75.0, "side": "buy"},
            {"price": 50001.0, "volume": 25.0, "side": "sell"},
        ]
        delta = analyzer.calculate_delta_volume(trades)
        assert math.isclose(delta.buy_imbalance, 0.75, rel_tol=0.01)

    def test_empty_trades(self):
        analyzer = OrderFlowAnalyzer()
        delta = analyzer.calculate_delta_volume([])
        assert delta.buy_volume == 0
        assert delta.sell_volume == 0


class TestFootprintBar:
    def test_footprint_bar_creation(self):
        analyzer = OrderFlowAnalyzer()
        ohlcv = {
            "open": 50000.0,
            "high": 50010.0,
            "low": 49990.0,
            "close": 50005.0,
            "timestamp": datetime.utcnow(),
        }
        bid_volumes = {50000.0: 10.0, 49995.0: 5.0}
        ask_volumes = {50005.0: 8.0, 50010.0: 12.0}
        footprint = analyzer.create_footprint_bar(
            ohlcv, bid_volumes, ask_volumes
        )
        assert footprint.open == 50000.0
        assert footprint.high == 50010.0
        assert len(footprint.volume_by_price) == 4

    def test_footprint_delta_calculation(self):
        analyzer = OrderFlowAnalyzer()
        ohlcv = {
            "open": 50000.0,
            "high": 50010.0,
            "low": 49990.0,
            "close": 50005.0,
        }
        bid_volumes = {50000.0: 10.0}
        ask_volumes = {50005.0: 15.0}
        footprint = analyzer.create_footprint_bar(
            ohlcv, bid_volumes, ask_volumes
        )
        assert footprint.delta == 5.0

    def test_footprint_imbalance(self):
        analyzer = OrderFlowAnalyzer()
        ohlcv = {
            "open": 50000.0,
            "high": 50010.0,
            "low": 49990.0,
            "close": 50005.0,
        }
        bid_volumes = {50000.0: 10.0}
        ask_volumes = {50005.0: 30.0}
        footprint = analyzer.create_footprint_bar(
            ohlcv, bid_volumes, ask_volumes
        )
        assert footprint.imbalance > 0.5


class TestLiquidityAnalysis:
    def test_liquidity_profile_creation(self):
        analyzer = OrderFlowAnalyzer()
        bids = [(50000.0 - i * 10, 10.0) for i in range(20)]
        asks = [(50001.0 + i * 10, 10.0) for i in range(20)]
        profile = analyzer.analyze_liquidity(bids, asks, 50000.5)
        assert profile.bid_depth_1pct > 0
        assert profile.ask_depth_1pct > 0

    def test_slippage_estimation(self):
        analyzer = OrderFlowAnalyzer()
        bids = [(50000.0 - i * 10, 10.0) for i in range(20)]
        asks = [(50001.0 + i * 10, 10.0) for i in range(20)]
        profile = analyzer.analyze_liquidity(
            bids, asks, 50000.5, order_size=50.0
        )
        assert profile.slippage_estimate >= 0

    def test_depth_ratio_calculation(self):
        analyzer = OrderFlowAnalyzer()
        bids = [(50000.0, 100.0)]
        asks = [(50001.0, 50.0)]
        profile = analyzer.analyze_liquidity(bids, asks, 50000.5)
        assert profile.total_depth_ratio == 2.0


class TestAbsorptionDetection:
    def test_detect_absorption_at_high(self):
        analyzer = OrderFlowAnalyzer()
        volume_by_price = {
            50010.0: {
                "buy_volume": 100.0,
                "sell_volume": 5.0,
                "total": 105.0,
                "delta": 95.0,
                "imbalance": 0.95,
            },
            50005.0: {
                "buy_volume": 10.0,
                "sell_volume": 10.0,
                "total": 20.0,
                "delta": 0.0,
                "imbalance": 0.5,
            },
            50000.0: {
                "buy_volume": 5.0,
                "sell_volume": 10.0,
                "total": 15.0,
                "delta": -5.0,
                "imbalance": 0.33,
            },
        }
        footprint = FootprintBar(
            timestamp=datetime.utcnow(),
            open=50000.0,
            high=50010.0,
            low=50000.0,
            close=50005.0,
            volume_by_price=volume_by_price,
            delta=90.0,
            imbalance=0.7,
        )
        absorptions = analyzer.detect_absorption(footprint, threshold=3.0)
        assert len(absorptions) > 0
        assert absorptions[0]["type"] == "ask_absorption"

    def test_detect_absorption_at_low(self):
        analyzer = OrderFlowAnalyzer()
        volume_by_price = {
            50010.0: {
                "buy_volume": 5.0,
                "sell_volume": 10.0,
                "total": 15.0,
                "delta": -5.0,
                "imbalance": 0.33,
            },
            50005.0: {
                "buy_volume": 10.0,
                "sell_volume": 10.0,
                "total": 20.0,
                "delta": 0.0,
                "imbalance": 0.5,
            },
            50000.0: {
                "buy_volume": 5.0,
                "sell_volume": 100.0,
                "total": 105.0,
                "delta": -95.0,
                "imbalance": 0.05,
            },
        }
        footprint = FootprintBar(
            timestamp=datetime.utcnow(),
            open=50005.0,
            high=50010.0,
            low=50000.0,
            close=50000.0,
            volume_by_price=volume_by_price,
            delta=-90.0,
            imbalance=0.3,
        )
        absorptions = analyzer.detect_absorption(footprint, threshold=3.0)
        assert len(absorptions) > 0
        assert absorptions[0]["type"] == "bid_absorption"

    def test_no_absorption(self):
        analyzer = OrderFlowAnalyzer()
        volume_by_price = {
            50005.0: {
                "buy_volume": 10.0,
                "sell_volume": 10.0,
                "total": 20.0,
                "delta": 0.0,
                "imbalance": 0.5,
            },
        }
        footprint = FootprintBar(
            timestamp=datetime.utcnow(),
            open=50000.0,
            high=50010.0,
            low=50000.0,
            close=50005.0,
            volume_by_price=volume_by_price,
            delta=0.0,
            imbalance=0.5,
        )
        absorptions = analyzer.detect_absorption(footprint, threshold=3.0)
        assert len(absorptions) == 0


class TestDeltaDivergence:
    def test_bullish_divergence(self):
        analyzer = OrderFlowAnalyzer()
        for i in range(10):
            trades = [{"price": 50000.0, "volume": 1.0, "side": "buy"}]
            analyzer.calculate_delta_volume(trades)
        divergence = analyzer.get_delta_divergence(50000.0, 20.0, lookback=5)
        assert divergence == "bullish"

    def test_bearish_divergence(self):
        analyzer = OrderFlowAnalyzer()
        for i in range(10):
            trades = [{"price": 50000.0, "volume": 1.0, "side": "sell"}]
            analyzer.calculate_delta_volume(trades)
        divergence = analyzer.get_delta_divergence(50000.0, -20.0, lookback=5)
        assert divergence == "bearish"

    def test_no_divergence_insufficient_history(self):
        analyzer = OrderFlowAnalyzer()
        divergence = analyzer.get_delta_divergence(50000.0, 10.0, lookback=10)
        assert divergence is None


class TestOrderFlowSignalProvider:
    def test_generate_buy_signal(self):
        analyzer = OrderFlowAnalyzer()
        provider = OrderFlowSignalProvider(analyzer)
        order_book = {
            "bids": [(50000.0, 100.0), (49999.0, 50.0)],
            "asks": [(50001.0, 20.0), (50002.0, 10.0)],
        }
        trades = [
            {"price": 50000.0, "volume": 10.0, "side": "buy"} for _ in range(5)
        ]
        signal = provider.generate_signal(order_book, trades, threshold=0.65)
        assert signal["signal"] == "buy"
        assert signal["strength"] > 0

    def test_generate_sell_signal(self):
        analyzer = OrderFlowAnalyzer()
        provider = OrderFlowSignalProvider(analyzer)
        order_book = {
            "bids": [(50000.0, 20.0), (49999.0, 10.0)],
            "asks": [(50001.0, 100.0), (50002.0, 50.0)],
        }
        trades = [
            {"price": 50000.0, "volume": 10.0, "side": "sell"}
            for _ in range(5)
        ]
        signal = provider.generate_signal(order_book, trades, threshold=0.65)
        assert signal["signal"] == "sell"
        assert signal["strength"] > 0

    def test_generate_neutral_signal(self):
        analyzer = OrderFlowAnalyzer()
        provider = OrderFlowSignalProvider(analyzer)
        order_book = {
            "bids": [(50000.0, 50.0), (49999.0, 50.0)],
            "asks": [(50001.0, 50.0), (50002.0, 50.0)],
        }
        trades = [
            {"price": 50000.0, "volume": 10.0, "side": "buy"},
            {"price": 50001.0, "volume": 10.0, "side": "sell"},
        ]
        signal = provider.generate_signal(order_book, trades, threshold=0.65)
        assert signal["signal"] == "neutral"

    def test_signal_includes_metadata(self):
        analyzer = OrderFlowAnalyzer()
        provider = OrderFlowSignalProvider(analyzer)
        order_book = {
            "bids": [(50000.0, 100.0)],
            "asks": [(50001.0, 50.0)],
        }
        trades = [{"price": 50000.0, "volume": 10.0, "side": "buy"}]
        signal = provider.generate_signal(order_book, trades)
        assert "order_book_imbalance" in signal
        assert "delta_imbalance" in signal
        assert "combined_score" in signal
        assert "timestamp" in signal
