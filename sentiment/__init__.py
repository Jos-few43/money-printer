"""
Sentiment Analysis Package

News aggregation and NLP-based sentiment scoring.

Modules:
    analyzer: Text sentiment, Fear & Greed index, news aggregation

Usage:
    from sentiment import SentimentAnalyzer, FearGreedCalculator, NewsAggregator

    analyzer = SentimentAnalyzer()
    sentiment = analyzer.analyze_text("Bitcoin to the moon!")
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

__all__ = [
    "SentimentAnalyzer",
    "FearGreedCalculator",
    "NewsAggregator",
    "SentimentSignalProvider",
    "SentimentScore",
    "FearGreedIndex",
    "SocialVolume",
]
