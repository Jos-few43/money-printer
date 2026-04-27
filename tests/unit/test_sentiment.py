"""
Unit tests for sentiment/analyzer.py

Tests for:
- SentimentAnalyzer text analysis
- FearGreedCalculator
- NewsAggregator
- SentimentSignalProvider
- Sentiment divergence detection
"""

import pytest
from datetime import datetime, timedelta
from unittest.mock import MagicMock, patch

from sentiment.analyzer import (
    SentimentAnalyzer,
    SentimentScore,
    FearGreedCalculator,
    FearGreedIndex,
    NewsAggregator,
    SentimentSignalProvider,
)


class TestSentimentScore:
    def test_score_creation(self):
        score = SentimentScore(
            text="Bitcoin bullish momentum",
            score=0.8,
            magnitude=0.9,
            keywords=["bullish", "momentum"],
            timestamp=datetime.utcnow(),
            source="twitter",
        )
        assert score.text == "Bitcoin bullish momentum"
        assert score.score == 0.8
        assert score.magnitude == 0.9
        assert "bullish" in score.keywords


class TestFearGreedIndex:
    def test_index_creation(self):
        index = FearGreedIndex(
            timestamp=datetime.utcnow(),
            overall=75,
            classification="Greed",
            components={
                "volatility": 70,
                "momentum": 80,
                "social": 75,
                "dominance": 65,
                "trends": 85,
            },
        )
        assert index.overall == 75
        assert index.classification == "Greed"

    @pytest.mark.parametrize(
        "overall,expected_class",
        [
            (10, "Extreme Fear"),
            (30, "Fear"),
            (50, "Neutral"),
            (70, "Greed"),
            (90, "Extreme Greed"),
        ],
    )
    def test_classification_ranges(self, overall, expected_class):
        index = FearGreedIndex(
            timestamp=datetime.utcnow(),
            overall=overall,
            classification=expected_class,
            components={},
        )
        assert index.classification == expected_class


class TestSentimentAnalyzerInit:
    def test_default_initialization(self):
        analyzer = SentimentAnalyzer()
        assert analyzer.cache == {}
        assert analyzer.cache_ttl == timedelta(minutes=5)

    def test_bullish_keywords_exist(self):
        analyzer = SentimentAnalyzer()
        assert len(analyzer.BULLISH_KEYWORDS) > 0
        assert "bullish" in analyzer.BULLISH_KEYWORDS
        assert "moon" in analyzer.BULLISH_KEYWORDS

    def test_bearish_keywords_exist(self):
        analyzer = SentimentAnalyzer()
        assert len(analyzer.BEARISH_KEYWORDS) > 0
        assert "bearish" in analyzer.BEARISH_KEYWORDS
        assert "dump" in analyzer.BEARISH_KEYWORDS


class TestAnalyzeText:
    def test_bullish_text(self):
        analyzer = SentimentAnalyzer()
        result = analyzer.analyze_text(
            "Bitcoin bullish breakout to the moon!", source="twitter"
        )
        assert result["score"] > 0
        assert "bullish" in result["keywords"] or "moon" in result["keywords"]

    def test_bearish_text(self):
        analyzer = SentimentAnalyzer()
        result = analyzer.analyze_text(
            "Bitcoin crash imminent, sell now!", source="reddit"
        )
        assert result["score"] < 0
        assert "crash" in result["keywords"] or "sell" in result["keywords"]

    def test_neutral_text(self):
        analyzer = SentimentAnalyzer()
        result = analyzer.analyze_text(
            "Bitcoin consolidation in range", source="news"
        )
        assert -0.3 < result["score"] < 0.3

    def test_mixed_signals(self):
        analyzer = SentimentAnalyzer()
        result = analyzer.analyze_text(
            "Bitcoin bullish but potential crash risk, consolidation expected",
            source="analysis",
        )
        assert result["magnitude"] > 0

    def test_empty_text(self):
        analyzer = SentimentAnalyzer()
        result = analyzer.analyze_text("", source="test")
        assert result["score"] == 0.0
        assert result["magnitude"] == 0.0

    def test_text_truncation(self):
        analyzer = SentimentAnalyzer()
        long_text = "Bitcoin " * 100
        result = analyzer.analyze_text(long_text, source="test")
        assert len(result["text"]) <= 203

    @pytest.mark.parametrize(
        "text,expected_score_range",
        [
            ("Bitcoin ATH all time high massive gains rocket!", (0.5, 1.0)),
            ("Bitcoin crash dump bloodbath sell!", (-1.0, -0.5)),
            ("Bitcoin sideways consolidation range bound.", (-0.3, 0.3)),
            ("Bitcoin ETF approved institutional adoption!", (0.3, 1.0)),
            ("Bitcoin SEC investigation lawsuit ban!", (-1.0, -0.3)),
        ],
    )
    def test_various_texts(self, text, expected_score_range):
        analyzer = SentimentAnalyzer()
        result = analyzer.analyze_text(text, source="test")
        assert (
            expected_score_range[0]
            <= result["score"]
            <= expected_score_range[1]
        )


class TestAnalyzeBatch:
    def test_batch_analysis(self):
        analyzer = SentimentAnalyzer()
        texts = [
            {"text": "Bitcoin bullish", "source": "twitter"},
            {"text": "Bitcoin bearish", "source": "reddit"},
            {"text": "Bitcoin neutral", "source": "news"},
        ]
        results = analyzer.analyze_batch(texts)
        assert len(results) == 3
        assert results[0]["score"] > 0
        assert results[1]["score"] < 0

    def test_empty_batch(self):
        analyzer = SentimentAnalyzer()
        results = analyzer.analyze_batch([])
        assert results == []


class TestAggregateSentiment:
    def test_aggregate_bullish_consensus(self):
        analyzer = SentimentAnalyzer()
        sentiments = [
            {
                "score": 0.8,
                "magnitude": 0.9,
                "timestamp": datetime.utcnow().isoformat(),
            },
            {
                "score": 0.7,
                "magnitude": 0.8,
                "timestamp": datetime.utcnow().isoformat(),
            },
            {
                "score": 0.6,
                "magnitude": 0.7,
                "timestamp": datetime.utcnow().isoformat(),
            },
        ]
        result = analyzer.calculate_aggregate_sentiment(sentiments)
        assert result["consensus"] in ["bullish", "very_bullish"]
        assert result["score"] > 0.5

    def test_aggregate_bearish_consensus(self):
        analyzer = SentimentAnalyzer()
        sentiments = [
            {
                "score": -0.8,
                "magnitude": 0.9,
                "timestamp": datetime.utcnow().isoformat(),
            },
            {
                "score": -0.7,
                "magnitude": 0.8,
                "timestamp": datetime.utcnow().isoformat(),
            },
            {
                "score": -0.6,
                "magnitude": 0.7,
                "timestamp": datetime.utcnow().isoformat(),
            },
        ]
        result = analyzer.calculate_aggregate_sentiment(sentiments)
        assert result["consensus"] in ["bearish", "very_bearish"]
        assert result["score"] < -0.5

    def test_aggregate_neutral_consensus(self):
        analyzer = SentimentAnalyzer()
        sentiments = [
            {
                "score": 0.1,
                "magnitude": 0.5,
                "timestamp": datetime.utcnow().isoformat(),
            },
            {
                "score": -0.1,
                "magnitude": 0.5,
                "timestamp": datetime.utcnow().isoformat(),
            },
            {
                "score": 0.0,
                "magnitude": 0.3,
                "timestamp": datetime.utcnow().isoformat(),
            },
        ]
        result = analyzer.calculate_aggregate_sentiment(sentiments)
        assert result["consensus"] == "neutral"

    def test_aggregate_empty(self):
        analyzer = SentimentAnalyzer()
        result = analyzer.calculate_aggregate_sentiment([])
        assert result["score"] == 0
        assert result["consensus"] == "neutral"

    def test_aggregate_with_recency_weighting(self):
        analyzer = SentimentAnalyzer()
        now = datetime.utcnow()
        sentiments = [
            {"score": 0.9, "magnitude": 0.9, "timestamp": now.isoformat()},
            {
                "score": 0.1,
                "magnitude": 0.9,
                "timestamp": (now - timedelta(hours=12)).isoformat(),
            },
        ]
        result = analyzer.calculate_aggregate_sentiment(
            sentiments, weight_by_recency=True
        )
        assert result["score"] > 0.5


class TestSentimentDivergence:
    def test_bullish_divergence(self):
        analyzer = SentimentAnalyzer()
        divergence = analyzer.detect_sentiment_divergence(
            price_change_pct=-5.0,
            sentiment_score=0.6,
            threshold=0.3,
        )
        assert divergence == "bullish_divergence"

    def test_bearish_divergence(self):
        analyzer = SentimentAnalyzer()
        divergence = analyzer.detect_sentiment_divergence(
            price_change_pct=5.0,
            sentiment_score=-0.6,
            threshold=0.3,
        )
        assert divergence == "bearish_divergence"

    def test_no_divergence(self):
        analyzer = SentimentAnalyzer()
        divergence = analyzer.detect_sentiment_divergence(
            price_change_pct=2.0,
            sentiment_score=0.1,
            threshold=0.3,
        )
        assert divergence is None

    def test_divergence_threshold(self):
        analyzer = SentimentAnalyzer()
        divergence = analyzer.detect_sentiment_divergence(
            price_change_pct=-5.0,
            sentiment_score=0.2,
            threshold=0.3,
        )
        assert divergence is None


class TestFearGreedCalculator:
    def test_calculate_fear_greed(self):
        calculator = FearGreedCalculator()
        index = calculator.calculate(
            volatility=0.5,
            market_momentum=0.6,
            social_sentiment=0.4,
            dominance=0.5,
            trends=0.7,
        )
        assert 0 <= index.overall <= 100
        assert index.classification in [
            "Extreme Fear",
            "Fear",
            "Neutral",
            "Greed",
            "Extreme Greed",
        ]

    def test_extreme_fear(self):
        calculator = FearGreedCalculator()
        index = calculator.calculate(
            volatility=0.1,
            market_momentum=0.1,
            social_sentiment=0.1,
            dominance=0.1,
            trends=0.1,
        )
        assert index.overall <= 20
        assert index.classification == "Extreme Fear"

    def test_extreme_greed(self):
        calculator = FearGreedCalculator()
        index = calculator.calculate(
            volatility=0.9,
            market_momentum=0.9,
            social_sentiment=0.9,
            dominance=0.9,
            trends=0.9,
        )
        assert index.overall >= 80
        assert index.classification == "Extreme Greed"

    def test_history_tracking(self):
        calculator = FearGreedCalculator()
        for i in range(35):
            calculator.calculate(
                volatility=0.5,
                market_momentum=0.5,
                social_sentiment=0.5,
                dominance=0.5,
                trends=0.5,
            )
        assert len(calculator.history) == 30

    def test_get_trend(self):
        calculator = FearGreedCalculator()
        for i in range(14):
            calculator.calculate(
                volatility=0.3 + i * 0.05,
                market_momentum=0.5,
                social_sentiment=0.5,
                dominance=0.5,
                trends=0.5,
            )
        trend = calculator.get_trend(days=7)
        assert trend in [
            "increasing_greed",
            "increasing_fear",
            "stable",
            "insufficient_data",
        ]

    def test_get_trend_insufficient_data(self):
        calculator = FearGreedCalculator()
        calculator.calculate(0.5, 0.5, 0.5, 0.5, 0.5)
        trend = calculator.get_trend(days=7)
        assert trend == "insufficient_data"


class TestNewsAggregator:
    def test_init_creates_cache_dir(self, tmp_path):
        aggregator = NewsAggregator(
            cache_dir=str(tmp_path / "sentiment_cache")
        )
        assert aggregator.cache_dir.exists()

    def test_fetch_cryptopanic_no_api_key(self):
        aggregator = NewsAggregator()
        results = aggregator.fetch_cryptopanic(api_key=None)
        assert results == []

    @patch("sentiment.analyzer.requests.get")
    def test_fetch_cryptopanic_success(self, mock_get):
        mock_response = MagicMock()
        mock_response.json.return_value = {
            "results": [
                {
                    "title": "Bitcoin hits new high",
                    "url": "https://example.com/1",
                    "source": {"title": "NewsSource"},
                },
                {
                    "title": "Market crash fears",
                    "url": "https://example.com/2",
                    "source": {"title": "NewsSource"},
                },
            ]
        }
        mock_response.raise_for_status = MagicMock()
        mock_get.return_value = mock_response

        aggregator = NewsAggregator()
        results = aggregator.fetch_cryptopanic(api_key="test_key", limit=10)

        assert len(results) == 2
        assert results[0]["sentiment"]["score"] != 0

    @patch("sentiment.analyzer.requests.get")
    def test_fetch_cryptopanic_error(self, mock_get):
        mock_get.side_effect = Exception("Network error")

        aggregator = NewsAggregator()
        results = aggregator.fetch_cryptopanic(api_key="test_key")

        assert results == []

    def test_aggregate_sentiment_from_news(self):
        aggregator = NewsAggregator()
        news_items = [
            {
                "sentiment": {
                    "score": 0.8,
                    "magnitude": 0.9,
                    "timestamp": datetime.utcnow().isoformat(),
                }
            },
            {
                "sentiment": {
                    "score": -0.3,
                    "magnitude": 0.6,
                    "timestamp": datetime.utcnow().isoformat(),
                }
            },
        ]
        result = aggregator.aggregate_sentiment_from_news(news_items)
        assert "score" in result
        assert "consensus" in result


class TestSentimentSignalProvider:
    def test_generate_bullish_signal(self):
        provider = SentimentSignalProvider()
        signal = provider.generate_signal(
            sentiment_score=0.8,
            fear_greed_index=15,
            price_momentum=0.05,
        )
        assert signal["signal"] == "bullish"
        assert "Extreme fear (contrarian)" in signal["reasons"]

    def test_generate_bearish_signal(self):
        provider = SentimentSignalProvider()
        signal = provider.generate_signal(
            sentiment_score=-0.8,
            fear_greed_index=85,
            price_momentum=-0.05,
        )
        assert signal["signal"] == "bearish"
        assert "Extreme greed (contrarian)" in signal["reasons"]

    def test_generate_neutral_signal(self):
        provider = SentimentSignalProvider()
        signal = provider.generate_signal(
            sentiment_score=0.1,
            fear_greed_index=50,
            price_momentum=0.0,
        )
        assert signal["signal"] == "neutral"

    def test_momentum_confirmation(self):
        provider = SentimentSignalProvider()
        signal = provider.generate_signal(
            sentiment_score=0.6,
            fear_greed_index=50,
            price_momentum=0.05,
        )
        assert "Momentum confirming" in signal["reasons"]

    def test_signal_strength_cap(self):
        provider = SentimentSignalProvider()
        signal = provider.generate_signal(
            sentiment_score=1.0,
            fear_greed_index=5,
            price_momentum=0.1,
        )
        assert signal["strength"] <= 1.0

    @pytest.mark.parametrize(
        "sentiment,fg_index,momentum,expected_signal",
        [
            (0.8, 15, 0.05, "bullish"),
            (-0.8, 85, -0.05, "bearish"),
            (0.1, 50, 0.0, "neutral"),
            (0.6, 50, 0.05, "bullish"),
            (-0.6, 50, -0.05, "bearish"),
        ],
    )
    def test_various_signal_combinations(
        self, sentiment, fg_index, momentum, expected_signal
    ):
        provider = SentimentSignalProvider()
        signal = provider.generate_signal(
            sentiment_score=sentiment,
            fear_greed_index=fg_index,
            price_momentum=momentum,
        )
        assert signal["signal"] == expected_signal
