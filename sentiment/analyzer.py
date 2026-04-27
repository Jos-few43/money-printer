"""
Sentiment Analysis Module

News aggregation and NLP-based sentiment scoring for trading signals.

Features:
- News aggregation from multiple sources (CryptoPanic, Reddit, Twitter)
- NLP sentiment scoring using keyword matching and basic polarity
- Fear & Greed index calculation
- Social volume tracking
- Sentiment divergence detection

Usage:
    from sentiment.analyzer import SentimentAnalyzer

    analyzer = SentimentAnalyzer()
    sentiment = analyzer.analyze_text("Bitcoin breaks $100k, bullish momentum continues")
    print(f"Sentiment score: {sentiment['score']}")
"""

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

import numpy as np
import requests

logger = logging.getLogger(__name__)


@dataclass
class SentimentScore:
    """Sentiment analysis result."""

    text: str
    score: float  # -1 (very negative) to +1 (very positive)
    magnitude: float  # 0 to 1, confidence level
    keywords: list[str]
    timestamp: datetime
    source: str


@dataclass
class FearGreedIndex:
    """Fear & Greed index components."""

    timestamp: datetime
    overall: int  # 0-100
    classification: str  # Extreme Fear, Fear, Neutral, Greed, Extreme Greed
    components: dict


@dataclass
class SocialVolume:
    """Social media volume metrics."""

    timestamp: datetime
    mentions: int
    unique_authors: int
    sentiment_weighted_volume: float
    trending_hashtags: list[str]


class SentimentAnalyzer:
    """Analyze sentiment from text and news sources."""

    # Sentiment keyword dictionaries
    BULLISH_KEYWORDS = [
        "bullish",
        "moon",
        "pump",
        "breakout",
        "rally",
        "surge",
        "skyrocket",
        " ATH",
        "all time high",
        "massive gains",
        "explode",
        "rocket",
        "buy signal",
        "long",
        "accumulate",
        "hodl",
        "diamond hands",
        "green candle",
        "to the moon",
        "lambo",
        "adoption",
        "institutional",
        "ETF approved",
        "partnership",
        "integration",
        "mainstream",
        "support",
        "bounce",
        "reversal",
        "recovery",
        "uptrend",
    ]

    BEARISH_KEYWORDS = [
        "bearish",
        "dump",
        "crash",
        "plunge",
        "tank",
        "collapse",
        "bear market",
        "sell",
        "short",
        "exit",
        "capitulate",
        "panic",
        "fear",
        "bloodbath",
        "red candle",
        "dead cat bounce",
        "rug pull",
        "scam",
        "hack",
        "SEC investigation",
        "lawsuit",
        "ban",
        "regulation",
        "fud",
        "resistance",
        "rejection",
        "breakdown",
        "downtrend",
        "death cross",
        "liquidation",
        "margin call",
        "insolvency",
        "bankruptcy",
    ]

    NEUTRAL_KEYWORDS = [
        "consolidation",
        "sideways",
        "range bound",
        "accumulation",
        "distribution",
        "correction",
        "pullback",
        "retracement",
        "waiting",
        "watching",
        "patience",
        "doji",
        "indecision",
    ]

    def __init__(self):
        """Initialize sentiment analyzer."""
        self.cache: dict[str, SentimentScore] = {}
        self.cache_ttl = timedelta(minutes=5)

    def analyze_text(self, text: str, source: str = "unknown") -> dict:
        """Analyze sentiment of text.

        Args:
            text: Text to analyze
            source: Source of text (twitter, reddit, news, etc.)

        Returns:
            Sentiment analysis dictionary
        """
        text_lower = text.lower()

        # Count keyword matches
        bullish_count = sum(
            1 for kw in self.BULLISH_KEYWORDS if kw in text_lower
        )
        bearish_count = sum(
            1 for kw in self.BEARISH_KEYWORDS if kw in text_lower
        )
        neutral_count = sum(
            1 for kw in self.NEUTRAL_KEYWORDS if kw in text_lower
        )

        # Extract matched keywords
        keywords = []
        keywords.extend(
            [kw for kw in self.BULLISH_KEYWORDS if kw in text_lower]
        )
        keywords.extend(
            [kw for kw in self.BEARISH_KEYWORDS if kw in text_lower]
        )

        # Calculate sentiment score
        total_signals = bullish_count + bearish_count + neutral_count
        if total_signals == 0:
            score = 0.0
            magnitude = 0.0
        else:
            # Normalize to -1 to +1
            raw_score = (bullish_count - bearish_count) / total_signals
            # Boost magnitude based on signal strength
            magnitude = min(
                1.0, total_signals / 3
            )  # 3+ signals = full magnitude
            score = raw_score * magnitude

        return {
            "text": text[:200] + "..." if len(text) > 200 else text,
            "score": score,
            "magnitude": magnitude,
            "keywords": keywords[:5],  # Top 5 keywords
            "bullish_signals": bullish_count,
            "bearish_signals": bearish_count,
            "source": source,
            "timestamp": datetime.utcnow().isoformat(),
        }

    def analyze_batch(self, texts: list[dict]) -> list[dict]:
        """Analyze sentiment for multiple texts.

        Args:
            texts: List of {"text": str, "source": str, "timestamp": datetime}

        Returns:
            List of sentiment results
        """
        results = []
        for item in texts:
            result = self.analyze_text(
                item["text"], item.get("source", "unknown")
            )
            results.append(result)
        return results

    def calculate_aggregate_sentiment(
        self,
        sentiments: list[dict],
        weight_by_recency: bool = True,
    ) -> dict:
        """Calculate aggregate sentiment from multiple sources.

        Args:
            sentiments: List of sentiment results
            weight_by_recency: Whether to weight recent sentiments higher

        Returns:
            Aggregate sentiment dictionary
        """
        if not sentiments:
            return {"score": 0, "magnitude": 0, "consensus": "neutral"}

        scores = []
        weights = []

        now = datetime.utcnow()

        for s in sentiments:
            score = s["score"]
            magnitude = s["magnitude"]

            # Base weight on magnitude (confidence)
            weight = magnitude

            # Apply recency weighting
            if weight_by_recency:
                ts = datetime.fromisoformat(
                    s["timestamp"].replace("Z", "+00:00")
                )
                hours_old = (now - ts).total_seconds() / 3600
                recency_factor = max(
                    0.1, 1 - (hours_old / 24)
                )  # Decay over 24h
                weight *= recency_factor

            scores.append(score)
            weights.append(weight)

        # Weighted average
        total_weight = sum(weights)
        if total_weight == 0:
            return {"score": 0, "magnitude": 0, "consensus": "neutral"}

        weighted_score = (
            sum(s * w for s, w in zip(scores, weights)) / total_weight
        )
        avg_magnitude = sum(weights) / len(weights)

        # Determine consensus
        if weighted_score > 0.5:
            consensus = "very_bullish"
        elif weighted_score > 0.2:
            consensus = "bullish"
        elif weighted_score < -0.5:
            consensus = "very_bearish"
        elif weighted_score < -0.2:
            consensus = "bearish"
        else:
            consensus = "neutral"

        return {
            "score": weighted_score,
            "magnitude": avg_magnitude,
            "consensus": consensus,
            "sample_size": len(sentiments),
            "weighted_score": weighted_score,
        }

    def detect_sentiment_divergence(
        self,
        price_change_pct: float,
        sentiment_score: float,
        threshold: float = 0.3,
    ) -> Optional[str]:
        """Detect divergence between price action and sentiment.

        Args:
            price_change_pct: Recent price change percentage
            sentiment_score: Current sentiment score
            threshold: Minimum divergence to report

        Returns:
            Divergence type or None
        """
        # Price up but sentiment bearish
        if price_change_pct > 2 and sentiment_score < -threshold:
            return "bearish_divergence"

        # Price down but sentiment bullish
        if price_change_pct < -2 and sentiment_score > threshold:
            return "bullish_divergence"

        return None


class FearGreedCalculator:
    """Calculate Fear & Greed index from multiple inputs."""

    def __init__(self):
        """Initialize F&G calculator."""
        self.history: list[FearGreedIndex] = []

    def calculate(
        self,
        volatility: float,
        market_momentum: float,
        social_sentiment: float,
        dominance: float,
        trends: float,
    ) -> FearGreedIndex:
        """Calculate Fear & Greed index.

        Args:
            volatility: Volatility metric (0 = extreme fear, 1 = extreme greed)
            market_momentum: Price momentum (0 = fear, 1 = greed)
            social_sentiment: Social media sentiment (0 = fear, 1 = greed)
            dominance: BTC dominance trend (0 = fear, 1 = greed)
            trends: Google trends/search interest (0 = fear, 1 = greed)

        Returns:
            FearGreedIndex with overall score and classification
        """
        # Weighted average (standard F&G formula)
        weights = {
            "volatility": 0.25,
            "momentum": 0.25,
            "social": 0.15,
            "dominance": 0.10,
            "trends": 0.25,
        }

        overall = (
            volatility * weights["volatility"]
            + market_momentum * weights["momentum"]
            + social_sentiment * weights["social"]
            + dominance * weights["dominance"]
            + trends * weights["trends"]
        ) * 100  # Scale to 0-100

        overall = int(round(overall))

        # Classification
        if overall <= 20:
            classification = "Extreme Fear"
        elif overall <= 40:
            classification = "Fear"
        elif overall <= 60:
            classification = "Neutral"
        elif overall <= 80:
            classification = "Greed"
        else:
            classification = "Extreme Greed"

        index = FearGreedIndex(
            timestamp=datetime.utcnow(),
            overall=overall,
            classification=classification,
            components={
                "volatility": int(volatility * 100),
                "momentum": int(market_momentum * 100),
                "social": int(social_sentiment * 100),
                "dominance": int(dominance * 100),
                "trends": int(trends * 100),
            },
        )

        self.history.append(index)
        if len(self.history) > 30:
            self.history.pop(0)

        return index

    def get_trend(self, days: int = 7) -> str:
        """Get F&G trend over recent period."""
        if len(self.history) < days:
            return "insufficient_data"

        recent = [h.overall for h in self.history[-days:]]
        avg_recent = np.mean(recent)
        avg_previous = np.mean(
            [h.overall for h in self.history[-days * 2 : -days]]
        )

        diff = avg_recent - avg_previous
        if diff > 10:
            return "increasing_greed"
        elif diff < -10:
            return "increasing_fear"
        else:
            return "stable"


class NewsAggregator:
    """Aggregate news from multiple sources."""

    def __init__(self, cache_dir: str = ".sentiment_cache"):
        """Initialize news aggregator."""
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(exist_ok=True)
        self.analyzer = SentimentAnalyzer()

    def fetch_cryptopanic(
        self,
        api_key: Optional[str] = None,
        currencies: str = "BTC,ETH",
        limit: int = 50,
    ) -> list[dict]:
        """Fetch news from CryptoPanic API.

        Args:
            api_key: CryptoPanic API key
            currencies: Comma-separated list of currencies
            limit: Number of items to fetch

        Returns:
            List of news items with sentiment
        """
        if not api_key:
            logger.warning("No CryptoPanic API key provided")
            return []

        try:
            url = "https://cryptopanic.com/api/v1/posts/"
            params = {
                "auth_token": api_key,
                "currencies": currencies,
                "limit": limit,
                "public": "true",
            }

            response = requests.get(url, params=params, timeout=10)
            response.raise_for_status()
            data = response.json()

            results = []
            for item in data.get("results", []):
                title = item.get("title", "")
                sentiment = self.analyzer.analyze_text(
                    title, source="cryptopanic"
                )

                results.append(
                    {
                        "title": title,
                        "url": item.get("url"),
                        "published_at": item.get("published_at"),
                        "source": item.get("source", {}).get("title"),
                        "sentiment": sentiment,
                    }
                )

            return results

        except Exception as e:
            logger.error("Failed to fetch CryptoPanic: %s", e)
            return []

    def aggregate_sentiment_from_news(
        self,
        news_items: list[dict],
    ) -> dict:
        """Aggregate sentiment from news items."""
        sentiments = [
            item["sentiment"] for item in news_items if "sentiment" in item
        ]
        return self.analyzer.calculate_aggregate_sentiment(sentiments)


class SentimentSignalProvider:
    """Generate trading signals from sentiment analysis."""

    def __init__(self):
        """Initialize signal provider."""
        self.analyzer = SentimentAnalyzer()
        self.fg_calculator = FearGreedCalculator()

    def generate_signal(
        self,
        sentiment_score: float,
        fear_greed_index: int,
        price_momentum: float,
    ) -> dict:
        """Generate trading signal from sentiment.

        Args:
            sentiment_score: Overall sentiment score (-1 to +1)
            fear_greed_index: F&G index (0 to 100)
            price_momentum: Recent price momentum

        Returns:
            Trading signal dictionary
        """
        signal = "neutral"
        strength = 0.0
        reasons = []

        # Sentiment-based signal
        if sentiment_score > 0.5:
            signal = "bullish"
            strength += 0.3
            reasons.append("Strong positive sentiment")
        elif sentiment_score < -0.5:
            signal = "bearish"
            strength += 0.3
            reasons.append("Strong negative sentiment")

        # F&G extreme levels
        if fear_greed_index <= 20:
            signal = "bullish"  # Contrarian: extreme fear = buy
            strength += 0.4
            reasons.append("Extreme fear (contrarian)")
        elif fear_greed_index >= 80:
            signal = "bearish"  # Contrarian: extreme greed = sell
            strength += 0.4
            reasons.append("Extreme greed (contrarian)")

        # Momentum confirmation
        if signal == "bullish" and price_momentum > 0:
            strength += 0.2
            reasons.append("Momentum confirming")
        elif signal == "bearish" and price_momentum < 0:
            strength += 0.2
            reasons.append("Momentum confirming")

        return {
            "signal": signal,
            "strength": min(strength, 1.0),
            "reasons": reasons,
            "sentiment_score": sentiment_score,
            "fear_greed_index": fear_greed_index,
            "timestamp": datetime.utcnow().isoformat(),
        }
