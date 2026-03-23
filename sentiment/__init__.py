"""
Sentiment Analysis Package

News aggregation and NLP-based sentiment scoring.

Modules:
    analyzer: Text sentiment, Fear & Greed index, news aggregation
    social_collector: Social media sentiment collection (Twitter, Reddit)

Usage:
    from sentiment import SentimentAnalyzer, SocialSentimentCollector

    analyzer = SentimentAnalyzer()
    sentiment = analyzer.analyze_text("Bitcoin to the moon!")

    collector = SocialSentimentCollector()
    signal = collector.get_sentiment_signal("BTC")
"""

from sentiment.analyzer import (
    SentimentAnalyzer,
    FearGreedCalculator,
    NewsAggregator,
    SentimentSignalProvider,
    SentimentScore,
    FearGreedIndex,
    SocialVolume,
)
from sentiment.social_collector import (
    SocialSentimentCollector,
    TwitterCollector,
    RedditCollector,
    VADERAnalyzer,
    SQLiteStorage,
    SocialPost,
    SentimentResult,
    AggregateMetrics,
    SentimentSignal,
    get_sentiment_signal,
)

__all__ = [
    # From analyzer
    "SentimentAnalyzer",
    "FearGreedCalculator",
    "NewsAggregator",
    "SentimentSignalProvider",
    "SentimentScore",
    "FearGreedIndex",
    "SocialVolume",
    # From social_collector
    "SocialSentimentCollector",
    "TwitterCollector",
    "RedditCollector",
    "VADERAnalyzer",
    "SQLiteStorage",
    "SocialPost",
    "SentimentResult",
    "AggregateMetrics",
    "SentimentSignal",
    "get_sentiment_signal",
]
