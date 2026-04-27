"""
Unit tests for onchain/signal_provider.py

Tests for:
- OnChainSignalProvider
- Signal calculation and caching
- Whale tracking integration
- Exchange flow analysis
- Funding rate signals
"""

import pytest
from unittest.mock import MagicMock, patch
import time

from onchain.signal_provider import OnChainSignal, OnChainSignalProvider


class TestOnChainSignal:
    def test_signal_creation(self):
        signal = OnChainSignal(
            symbol="BTC",
            whale_signal="buy",
            flow_signal="accumulation",
            funding_signal="negative",
            combined_score=0.8,
            confidence="high",
            timestamp=int(time.time()),
        )
        assert signal.symbol == "BTC"
        assert signal.whale_signal == "buy"
        assert signal.flow_signal == "accumulation"
        assert signal.funding_signal == "negative"
        assert signal.combined_score == 0.8
        assert signal.confidence == "high"

    @pytest.mark.parametrize(
        "score,expected_confidence",
        [
            (0.8, "high"),
            (0.5, "medium"),
            (0.2, "low"),
            (-0.8, "high"),
            (-0.5, "medium"),
            (-0.2, "low"),
        ],
    )
    def test_confidence_levels(self, score, expected_confidence):
        signal = OnChainSignal(
            symbol="BTC",
            whale_signal="neutral",
            flow_signal="neutral",
            funding_signal="neutral",
            combined_score=score,
            confidence=expected_confidence,
            timestamp=int(time.time()),
        )
        assert signal.confidence == expected_confidence


class TestOnChainSignalProviderInit:
    def test_default_initialization(self):
        provider = OnChainSignalProvider()
        assert provider._cache_ttl == 300
        assert provider._cache == {}

    def test_custom_initialization(self):
        provider = OnChainSignalProvider(
            whale_api_key="test_key",
            glassnode_api_key="glassnode_key",
            min_whale_usd=500000,
        )
        assert provider.whale_tracker is not None
        assert provider.flow_tracker is not None


class TestSymbolExtraction:
    def test_extract_symbol_from_pair(self):
        provider = OnChainSignalProvider()
        assert provider._get_symbol_from_pair("BTC/EUR") == "BTC"
        assert provider._get_symbol_from_pair("ETH/USDT") == "ETH"
        assert provider._get_symbol_from_pair("SOL/USD") == "SOL"

    def test_extract_symbol_with_complex_pair(self):
        provider = OnChainSignalProvider()
        assert provider._get_symbol_from_pair("BTC.USDT") == "BTC.USDT"


class TestCombinedScoreCalculation:
    def test_all_bullish_signals(self):
        provider = OnChainSignalProvider()
        score = provider._calculate_combined_score(
            whale="buy",
            flow="accumulation",
            funding="negative",
        )
        assert score > 0.5

    def test_all_bearish_signals(self):
        provider = OnChainSignalProvider()
        score = provider._calculate_combined_score(
            whale="sell",
            flow="distribution",
            funding="positive",
        )
        assert score < -0.5

    def test_mixed_signals(self):
        provider = OnChainSignalProvider()
        score = provider._calculate_combined_score(
            whale="buy",
            flow="distribution",
            funding="neutral",
        )
        assert -0.5 < score < 0.5

    def test_neutral_signals(self):
        provider = OnChainSignalProvider()
        score = provider._calculate_combined_score(
            whale="neutral",
            flow="neutral",
            funding="neutral",
        )
        assert score == 0.0

    @pytest.mark.parametrize(
        "whale,flow,funding,expected_range",
        [
            ("buy", "accumulation", "negative", (0.5, 1.0)),
            ("sell", "distribution", "positive", (-1.0, -0.5)),
            ("buy", "distribution", "neutral", (0.0, 0.5)),
            ("neutral", "neutral", "neutral", (-0.1, 0.1)),
        ],
    )
    def test_various_signal_combinations(
        self, whale, flow, funding, expected_range
    ):
        provider = OnChainSignalProvider()
        score = provider._calculate_combined_score(whale, flow, funding)
        assert expected_range[0] <= score <= expected_range[1]


class TestConfidenceDetermination:
    def test_high_confidence(self):
        provider = OnChainSignalProvider()
        assert provider._determine_confidence(0.8) == "high"
        assert provider._determine_confidence(-0.8) == "high"

    def test_medium_confidence(self):
        provider = OnChainSignalProvider()
        assert provider._determine_confidence(0.5) == "medium"
        assert provider._determine_confidence(-0.5) == "medium"

    def test_low_confidence(self):
        provider = OnChainSignalProvider()
        assert provider._determine_confidence(0.2) == "low"
        assert provider._determine_confidence(-0.2) == "low"


class TestGetSignal:
    def test_get_signal_caches_result(
        self, mock_whale_tracker, mock_flow_tracker, mock_funding_fetcher
    ):
        with patch.object(
            OnChainSignalProvider, "__init__", lambda self, **kwargs: None
        ):
            provider = OnChainSignalProvider.__new__(OnChainSignalProvider)
            provider.whale_tracker = mock_whale_tracker
            provider.flow_tracker = mock_flow_tracker
            provider.funding_fetcher = mock_funding_fetcher
            provider._cache = {}
            provider._cache_ttl = 300

            signal1 = provider.get_signal("BTC/USDT")
            assert "BTC/USDT" in provider._cache

    def test_get_signal_uses_cache(
        self, mock_whale_tracker, mock_flow_tracker, mock_funding_fetcher
    ):
        with patch.object(
            OnChainSignalProvider, "__init__", lambda self, **kwargs: None
        ):
            provider = OnChainSignalProvider.__new__(OnChainSignalProvider)
            provider.whale_tracker = mock_whale_tracker
            provider.flow_tracker = mock_flow_tracker
            provider.funding_fetcher = mock_funding_fetcher
            provider._cache = {}
            provider._cache_ttl = 300

            provider.get_signal("BTC/USDT")
            mock_whale_tracker.fetch_recent_transactions.assert_called_once()

            provider.get_signal("BTC/USDT")
            mock_whale_tracker.fetch_recent_transactions.assert_called_once()

    def test_get_signal_force_refresh(
        self, mock_whale_tracker, mock_flow_tracker, mock_funding_fetcher
    ):
        with patch.object(
            OnChainSignalProvider, "__init__", lambda self, **kwargs: None
        ):
            provider = OnChainSignalProvider.__new__(OnChainSignalProvider)
            provider.whale_tracker = mock_whale_tracker
            provider.flow_tracker = mock_flow_tracker
            provider.funding_fetcher = mock_funding_fetcher
            provider._cache = {}
            provider._cache_ttl = 300

            provider.get_signal("BTC/USDT")
            provider.get_signal("BTC/USDT", force_refresh=True)
            assert mock_whale_tracker.fetch_recent_transactions.call_count == 2

    def test_get_signal_handles_whale_error(
        self, mock_flow_tracker, mock_funding_fetcher
    ):
        failing_whale = MagicMock()
        failing_whale.fetch_recent_transactions.side_effect = Exception(
            "API error"
        )

        with patch.object(
            OnChainSignalProvider, "__init__", lambda self, **kwargs: None
        ):
            provider = OnChainSignalProvider.__new__(OnChainSignalProvider)
            provider.whale_tracker = failing_whale
            provider.flow_tracker = mock_flow_tracker
            provider.funding_fetcher = mock_funding_fetcher
            provider._cache = {}
            provider._cache_ttl = 300

            signal = provider.get_signal("BTC/USDT")
            assert signal.whale_signal == "neutral"

    def test_get_signal_handles_flow_error(
        self, mock_whale_tracker, mock_funding_fetcher
    ):
        failing_flow = MagicMock()
        failing_flow.fetch_glassnode_flows.side_effect = Exception("API error")

        with patch.object(
            OnChainSignalProvider, "__init__", lambda self, **kwargs: None
        ):
            provider = OnChainSignalProvider.__new__(OnChainSignalProvider)
            provider.whale_tracker = mock_whale_tracker
            provider.flow_tracker = failing_flow
            provider.funding_fetcher = mock_funding_fetcher
            provider._cache = {}
            provider._cache_ttl = 300

            signal = provider.get_signal("BTC/USDT")
            assert signal.flow_signal == "neutral"

    def test_get_signal_handles_funding_error(
        self, mock_whale_tracker, mock_flow_tracker
    ):
        failing_funding = MagicMock()
        failing_funding.fetch_all_funding.side_effect = Exception("API error")

        with patch.object(
            OnChainSignalProvider, "__init__", lambda self, **kwargs: None
        ):
            provider = OnChainSignalProvider.__new__(OnChainSignalProvider)
            provider.whale_tracker = mock_whale_tracker
            provider.flow_tracker = mock_flow_tracker
            provider.funding_fetcher = failing_funding
            provider._cache = {}
            provider._cache_ttl = 300

            signal = provider.get_signal("BTC/USDT")
            assert signal.funding_signal == "neutral"


class TestShouldEnter:
    def test_should_enter_bullish_signal(
        self, mock_whale_tracker, mock_flow_tracker, mock_funding_fetcher
    ):
        with patch.object(
            OnChainSignalProvider, "__init__", lambda self, **kwargs: None
        ):
            provider = OnChainSignalProvider.__new__(OnChainSignalProvider)
            provider.whale_tracker = mock_whale_tracker
            provider.flow_tracker = mock_flow_tracker
            provider.funding_fetcher = mock_funding_fetcher
            provider._cache = {}
            provider._cache_ttl = 300

            with patch.object(provider, "get_signal") as mock_signal:
                mock_signal.return_value = OnChainSignal(
                    symbol="BTC",
                    whale_signal="buy",
                    flow_signal="accumulation",
                    funding_signal="negative",
                    combined_score=0.8,
                    confidence="high",
                    timestamp=int(time.time()),
                )
                assert provider.should_enter("BTC/USDT") is True

    def test_should_enter_bearish_signal(
        self, mock_whale_tracker, mock_flow_tracker, mock_funding_fetcher
    ):
        with patch.object(
            OnChainSignalProvider, "__init__", lambda self, **kwargs: None
        ):
            provider = OnChainSignalProvider.__new__(OnChainSignalProvider)
            provider.whale_tracker = mock_whale_tracker
            provider.flow_tracker = mock_flow_tracker
            provider.funding_fetcher = mock_funding_fetcher
            provider._cache = {}
            provider._cache_ttl = 300

            with patch.object(provider, "get_signal") as mock_signal:
                mock_signal.return_value = OnChainSignal(
                    symbol="BTC",
                    whale_signal="sell",
                    flow_signal="distribution",
                    funding_signal="positive",
                    combined_score=-0.8,
                    confidence="high",
                    timestamp=int(time.time()),
                )
                assert provider.should_enter("BTC/USDT") is False

    def test_should_enter_low_confidence(
        self, mock_whale_tracker, mock_flow_tracker, mock_funding_fetcher
    ):
        with patch.object(
            OnChainSignalProvider, "__init__", lambda self, **kwargs: None
        ):
            provider = OnChainSignalProvider.__new__(OnChainSignalProvider)
            provider.whale_tracker = mock_whale_tracker
            provider.flow_tracker = mock_flow_tracker
            provider.funding_fetcher = mock_funding_fetcher
            provider._cache = {}
            provider._cache_ttl = 300

            with patch.object(provider, "get_signal") as mock_signal:
                mock_signal.return_value = OnChainSignal(
                    symbol="BTC",
                    whale_signal="buy",
                    flow_signal="accumulation",
                    funding_signal="negative",
                    combined_score=0.8,
                    confidence="low",
                    timestamp=int(time.time()),
                )
                assert (
                    provider.should_enter("BTC/USDT", min_confidence="medium")
                    is False
                )


class TestShouldExit:
    def test_should_exit_bearish_signal(
        self, mock_whale_tracker, mock_flow_tracker, mock_funding_fetcher
    ):
        with patch.object(
            OnChainSignalProvider, "__init__", lambda self, **kwargs: None
        ):
            provider = OnChainSignalProvider.__new__(OnChainSignalProvider)
            provider.whale_tracker = mock_whale_tracker
            provider.flow_tracker = mock_flow_tracker
            provider.funding_fetcher = mock_funding_fetcher
            provider._cache = {}
            provider._cache_ttl = 300

            with patch.object(provider, "get_signal") as mock_signal:
                mock_signal.return_value = OnChainSignal(
                    symbol="BTC",
                    whale_signal="sell",
                    flow_signal="distribution",
                    funding_signal="positive",
                    combined_score=-0.5,
                    confidence="medium",
                    timestamp=int(time.time()),
                )
                assert provider.should_exit("BTC/USDT") is True

    def test_should_exit_bullish_signal(
        self, mock_whale_tracker, mock_flow_tracker, mock_funding_fetcher
    ):
        with patch.object(
            OnChainSignalProvider, "__init__", lambda self, **kwargs: None
        ):
            provider = OnChainSignalProvider.__new__(OnChainSignalProvider)
            provider.whale_tracker = mock_whale_tracker
            provider.flow_tracker = mock_flow_tracker
            provider.funding_fetcher = mock_funding_fetcher
            provider._cache = {}
            provider._cache_ttl = 300

            with patch.object(provider, "get_signal") as mock_signal:
                mock_signal.return_value = OnChainSignal(
                    symbol="BTC",
                    whale_signal="buy",
                    flow_signal="accumulation",
                    funding_signal="negative",
                    combined_score=0.5,
                    confidence="medium",
                    timestamp=int(time.time()),
                )
                assert provider.should_exit("BTC/USDT") is False

    def test_should_exit_neutral_signal(
        self, mock_whale_tracker, mock_flow_tracker, mock_funding_fetcher
    ):
        with patch.object(
            OnChainSignalProvider, "__init__", lambda self, **kwargs: None
        ):
            provider = OnChainSignalProvider.__new__(OnChainSignalProvider)
            provider.whale_tracker = mock_whale_tracker
            provider.flow_tracker = mock_flow_tracker
            provider.funding_fetcher = mock_funding_fetcher
            provider._cache = {}
            provider._cache_ttl = 300

            with patch.object(provider, "get_signal") as mock_signal:
                mock_signal.return_value = OnChainSignal(
                    symbol="BTC",
                    whale_signal="neutral",
                    flow_signal="neutral",
                    funding_signal="neutral",
                    combined_score=0.0,
                    confidence="low",
                    timestamp=int(time.time()),
                )
                assert provider.should_exit("BTC/USDT") is False
