"""
Social Media Sentiment Collector

Collects and analyzes sentiment from Twitter/X and Reddit for crypto trading signals.

Features:
- Twitter/X API integration (via tweepy)
- Reddit API integration (via praw) for r/CryptoCurrency, r/Bitcoin, r/Ethereum
- VADER sentiment analysis for social media text
- Aggregate metrics: bullish/bearish ratio, volume trends, FOMO/FUD detection
- SQLite storage for historical data
- Rate limiting and caching
- get_sentiment_signal() for strategy integration

Usage:
    from sentiment.social_collector import SocialSentimentCollector

    collector = SocialSentimentCollector()
    signal = collector.get_sentiment_signal("BTC")
    print(f"Signal: {signal['signal']}, Confidence: {signal['confidence']}")
"""

import hashlib
import json
import logging
import sqlite3
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from threading import Lock
from typing import Optional

logger = logging.getLogger(__name__)

# VADER sentiment analyzer (fallback to basic if not installed)
try:
    from vaderSentiment.vaderSentiment import SentimentIntensityAnalyzer

    VADER_AVAILABLE = True
except ImportError:
    VADER_AVAILABLE = False
    logger.warning(
        "vaderSentiment not installed, using basic sentiment analysis"
    )


# Twitter/X API (optional)
try:
    import tweepy

    TWITTER_AVAILABLE = True
except ImportError:
    TWITTER_AVAILABLE = False
    logger.warning("tweepy not installed, Twitter collection disabled")

# Reddit API (optional)
try:
    import praw

    REDDIT_AVAILABLE = True
except ImportError:
    REDDIT_AVAILABLE = False
    logger.warning("praw not installed, Reddit collection disabled")


@dataclass
class SocialPost:
    """Social media post data."""

    platform: str  # twitter, reddit
    post_id: str
    text: str
    author: str
    timestamp: datetime
    engagement: dict = field(default_factory=dict)  # likes, retweets, comments
    metadata: dict = field(default_factory=dict)  # subreddit, hashtags, etc.


@dataclass
class SentimentResult:
    """Sentiment analysis result."""

    post_id: str
    platform: str
    text: str
    compound: float  # VADER compound score (-1 to +1)
    positive: float
    negative: float
    neutral: float
    classification: str  # bullish, bearish, neutral
    confidence: float
    keywords: list[str] = field(default_factory=list)
    timestamp: datetime = field(default_factory=datetime.utcnow)


@dataclass
class AggregateMetrics:
    """Aggregated sentiment metrics."""

    timestamp: datetime
    symbol: str
    bullish_ratio: float  # 0 to 1
    bearish_ratio: float  # 0 to 1
    neutral_ratio: float  # 0 to 1
    total_volume: int
    unique_authors: int
    avg_sentiment: float  # -1 to +1
    sentiment_momentum: float  # Delta from previous period
    fomo_score: float  # 0 to 1
    fud_score: float  # 0 to 1
    trending_keywords: list[str] = field(default_factory=list)
    source_breakdown: dict = field(default_factory=dict)


@dataclass
class SentimentSignal:
    """Trading signal derived from sentiment."""

    signal: str  # bullish, bearish, neutral
    confidence: float  # 0 to 1
    strength: float  # 0 to 1
    reasons: list[str] = field(default_factory=list)
    metrics: dict = field(default_factory=dict)
    timestamp: datetime = field(default_factory=datetime.utcnow)


class RateLimiter:
    """Rate limiter for API calls."""

    def __init__(self, calls_per_minute: int = 60, calls_per_hour: int = 500):
        self.calls_per_minute = calls_per_minute
        self.calls_per_hour = calls_per_hour
        self.minute_calls: list[float] = []
        self.hour_calls: list[float] = []
        self.lock = Lock()

    def acquire(self) -> bool:
        """Attempt to acquire rate limit slot."""
        with self.lock:
            now = time.time()

            # Clean old calls
            self.minute_calls = [t for t in self.minute_calls if now - t < 60]
            self.hour_calls = [t for t in self.hour_calls if now - t < 3600]

            # Check limits
            if len(self.minute_calls) >= self.calls_per_minute:
                return False
            if len(self.hour_calls) >= self.calls_per_hour:
                return False

            # Record call
            self.minute_calls.append(now)
            self.hour_calls.append(now)
            return True

    def wait_time(self) -> float:
        """Get time to wait before next call is allowed."""
        with self.lock:
            now = time.time()

            if len(self.minute_calls) < self.calls_per_minute:
                return 0.0

            # Time until oldest minute call expires
            oldest_minute = min(self.minute_calls)
            return max(0, 60 - (now - oldest_minute))


from typing import Any


class CacheManager:
    """Simple in-memory cache with TTL."""

    def __init__(self, default_ttl: int = 300):
        self.cache: dict[str, tuple[Any, float]] = {}
        self.default_ttl = default_ttl
        self.lock = Lock()

    def get(self, key: str) -> Optional[Any]:
        """Get cached value if not expired."""
        with self.lock:
            if key not in self.cache:
                return None

            value, expiry = self.cache[key]
            if time.time() > expiry:
                del self.cache[key]
                return None

            return value

    def set(self, key: str, value: Any, ttl: Optional[int] = None) -> None:
        """Set cached value with TTL."""
        with self.lock:
            expiry = time.time() + (ttl or self.default_ttl)
            self.cache[key] = (value, expiry)

    def clear(self) -> None:
        """Clear all cached values."""
        with self.lock:
            self.cache.clear()


class VADERAnalyzer:
    """VADER-based sentiment analyzer for social media."""

    # Crypto-specific keywords for sentiment boosting
    BULLISH_KEYWORDS = [
        "moon",
        "bullish",
        "pump",
        "breakout",
        "rally",
        "surge",
        "ATH",
        "all time high",
        "rocket",
        "buy signal",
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
        "bull run",
        "gains",
        "profit",
        "long",
        "calls",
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
        "FUD",
        "resistance",
        "rejection",
        "breakdown",
        "downtrend",
        "death cross",
        "liquidation",
        "margin call",
        "insolvency",
        "bankruptcy",
        "rekt",
        "bagholder",
    ]

    FOMO_KEYWORDS = [
        "miss out",
        "FOMO",
        "getting left behind",
        "train leaving",
        "last chance",
        "don't miss",
        "buy now",
        "before it's too late",
        "limited time",
        "opportunity",
        "life changing",
        "generational wealth",
        "retire early",
        "escape 9-5",
    ]

    FUD_KEYWORDS = [
        "FUD",
        "scam",
        "ponzi",
        "fraud",
        "rug pull",
        "hack",
        "exploit",
        "vulnerable",
        "insolvency",
        "bankruptcy",
        "SEC",
        "regulation",
        "ban",
        "illegal",
        "investigation",
        "lawsuit",
        "criminal",
        "arrest",
    ]

    def __init__(self):
        """Initialize VADER analyzer."""
        if VADER_AVAILABLE:
            self.analyzer = SentimentIntensityAnalyzer()
        else:
            self.analyzer = None

    def analyze(self, text: str) -> SentimentResult:
        """Analyze sentiment of text using VADER.

        Args:
            text: Text to analyze

        Returns:
            SentimentResult with scores and classification
        """
        # Generate post ID from text hash
        post_id = hashlib.md5(text.encode()).hexdigest()[:12]

        if self.analyzer:
            scores = self.analyzer.polarity_scores(text)
            compound = scores["compound"]
            positive = scores["pos"]
            negative = scores["neg"]
            neutral = scores["neu"]
        else:
            # Fallback to basic keyword analysis
            compound, positive, negative, neutral = self._basic_analysis(text)

        # Extract keywords
        keywords = self._extract_keywords(text)

        # Determine classification
        classification, confidence = self._classify(compound, text)

        return SentimentResult(
            post_id=post_id,
            platform="unknown",
            text=text[:200] + "..." if len(text) > 200 else text,
            compound=compound,
            positive=positive,
            negative=negative,
            neutral=neutral,
            classification=classification,
            confidence=confidence,
            keywords=keywords,
        )

    def _basic_analysis(self, text: str) -> tuple[float, float, float, float]:
        """Fallback basic sentiment analysis."""
        text_lower = text.lower()

        bullish_count = sum(
            1 for kw in self.BULLISH_KEYWORDS if kw.lower() in text_lower
        )
        bearish_count = sum(
            1 for kw in self.BEARISH_KEYWORDS if kw.lower() in text_lower
        )

        total = bullish_count + bearish_count
        if total == 0:
            return (0.0, 0.33, 0.33, 0.34)

        compound = (bullish_count - bearish_count) / max(total, 1)
        compound = max(-1, min(1, compound))

        positive = bullish_count / max(total, 1)
        negative = bearish_count / max(total, 1)
        neutral = 1 - positive - negative

        return (compound, positive, negative, neutral)

    def _extract_keywords(self, text: str) -> list[str]:
        """Extract sentiment keywords from text."""
        text_lower = text.lower()
        keywords = []

        for kw in self.BULLISH_KEYWORDS[:10]:
            if kw.lower() in text_lower:
                keywords.append(f"+{kw}")

        for kw in self.BEARISH_KEYWORDS[:10]:
            if kw.lower() in text_lower:
                keywords.append(f"-{kw}")

        return keywords[:5]

    def _classify(self, compound: float, text: str) -> tuple[str, float]:
        """Classify sentiment and calculate confidence."""
        text_lower = text.lower()

        # Check for FOMO/FUD keywords
        fomo_count = sum(
            1 for kw in self.FOMO_KEYWORDS if kw.lower() in text_lower
        )
        fud_count = sum(
            1 for kw in self.FUD_KEYWORDS if kw.lower() in text_lower
        )

        # Base classification on compound score
        if compound >= 0.5:
            classification = "bullish"
            confidence = min(1.0, 0.6 + fomo_count * 0.1)
        elif compound >= 0.1:
            classification = "slightly_bullish"
            confidence = 0.5 + compound * 0.5
        elif compound <= -0.5:
            classification = "bearish"
            confidence = min(1.0, 0.6 + fud_count * 0.1)
        elif compound <= -0.1:
            classification = "slightly_bearish"
            confidence = 0.5 + abs(compound) * 0.5
        else:
            classification = "neutral"
            confidence = 0.3 + (1 - abs(compound)) * 0.3

        return classification, confidence


class SQLiteStorage:
    """SQLite storage for sentiment data."""

    def __init__(self, db_path: str = "sentiment.db"):
        """Initialize SQLite storage.

        Args:
            db_path: Path to SQLite database
        """
        self.db_path = Path(db_path)
        self.lock = Lock()
        self._init_db()

    def _init_db(self) -> None:
        """Initialize database schema."""
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS posts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    post_id TEXT UNIQUE,
                    platform TEXT,
                    text TEXT,
                    author TEXT,
                    timestamp DATETIME,
                    engagement_json TEXT,
                    metadata_json TEXT,
                    created_at DATETIME DEFAULT CURRENT_TIMESTAMP
                )
            """)

            conn.execute("""
                CREATE TABLE IF NOT EXISTS sentiment_results (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    post_id TEXT,
                    platform TEXT,
                    text TEXT,
                    compound REAL,
                    positive REAL,
                    negative REAL,
                    neutral REAL,
                    classification TEXT,
                    confidence REAL,
                    keywords_json TEXT,
                    timestamp DATETIME,
                    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (post_id) REFERENCES posts(post_id)
                )
            """)

            conn.execute("""
                CREATE TABLE IF NOT EXISTS aggregate_metrics (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp DATETIME,
                    symbol TEXT,
                    bullish_ratio REAL,
                    bearish_ratio REAL,
                    neutral_ratio REAL,
                    total_volume INTEGER,
                    unique_authors INTEGER,
                    avg_sentiment REAL,
                    sentiment_momentum REAL,
                    fomo_score REAL,
                    fud_score REAL,
                    trending_keywords_json TEXT,
                    source_breakdown_json TEXT,
                    created_at DATETIME DEFAULT CURRENT_TIMESTAMP
                )
            """)

            # Create indexes
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_posts_timestamp ON posts(timestamp)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_posts_platform ON posts(platform)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_sentiment_timestamp ON sentiment_results(timestamp)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_metrics_symbol ON aggregate_metrics(symbol)"
            )

            conn.commit()

    def store_post(self, post: SocialPost) -> bool:
        """Store a social media post."""
        with self.lock:
            try:
                with sqlite3.connect(self.db_path) as conn:
                    conn.execute(
                        """
                        INSERT OR IGNORE INTO posts
                        (post_id, platform, text, author, timestamp, engagement_json, metadata_json)
                        VALUES (?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            post.post_id,
                            post.platform,
                            post.text,
                            post.author,
                            post.timestamp.isoformat(),
                            json.dumps(post.engagement),
                            json.dumps(post.metadata),
                        ),
                    )
                    conn.commit()
                return True
            except Exception as e:
                logger.error("Failed to store post: %s", e)
                return False

    def store_sentiment(self, result: SentimentResult) -> bool:
        """Store sentiment analysis result."""
        with self.lock:
            try:
                with sqlite3.connect(self.db_path) as conn:
                    conn.execute(
                        """
                        INSERT INTO sentiment_results
                        (post_id, platform, text, compound, positive, negative, neutral,
                         classification, confidence, keywords_json, timestamp)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            result.post_id,
                            result.platform,
                            result.text,
                            result.compound,
                            result.positive,
                            result.negative,
                            result.neutral,
                            result.classification,
                            result.confidence,
                            json.dumps(result.keywords),
                            result.timestamp.isoformat(),
                        ),
                    )
                    conn.commit()
                return True
            except Exception as e:
                logger.error("Failed to store sentiment: %s", e)
                return False

    def store_metrics(self, metrics: AggregateMetrics) -> bool:
        """Store aggregate metrics."""
        with self.lock:
            try:
                with sqlite3.connect(self.db_path) as conn:
                    conn.execute(
                        """
                        INSERT INTO aggregate_metrics
                        (timestamp, symbol, bullish_ratio, bearish_ratio, neutral_ratio,
                         total_volume, unique_authors, avg_sentiment, sentiment_momentum,
                         fomo_score, fud_score, trending_keywords_json, source_breakdown_json)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            metrics.timestamp.isoformat(),
                            metrics.symbol,
                            metrics.bullish_ratio,
                            metrics.bearish_ratio,
                            metrics.neutral_ratio,
                            metrics.total_volume,
                            metrics.unique_authors,
                            metrics.avg_sentiment,
                            metrics.sentiment_momentum,
                            metrics.fomo_score,
                            metrics.fud_score,
                            json.dumps(metrics.trending_keywords),
                            json.dumps(metrics.source_breakdown),
                        ),
                    )
                    conn.commit()
                return True
            except Exception as e:
                logger.error("Failed to store metrics: %s", e)
                return False

    def get_recent_sentiment(
        self, symbol: str, hours: int = 24, limit: int = 1000
    ) -> list[dict]:
        """Get recent sentiment data for a symbol."""
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            cutoff = (datetime.utcnow() - timedelta(hours=hours)).isoformat()

            # Join posts and sentiment_results
            rows = conn.execute(
                """
                SELECT sr.*, p.text as post_text, p.author, p.timestamp as post_timestamp
                FROM sentiment_results sr
                JOIN posts p ON sr.post_id = p.post_id
                WHERE sr.timestamp >= ?
                ORDER BY sr.timestamp DESC
                LIMIT ?
                """,
                (cutoff, limit),
            ).fetchall()

            return [dict(row) for row in rows]

    def get_metrics_history(
        self, symbol: str, days: int = 7, limit: int = 100
    ) -> list[dict]:
        """Get historical aggregate metrics."""
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            cutoff = (datetime.utcnow() - timedelta(days=days)).isoformat()

            rows = conn.execute(
                """
                SELECT * FROM aggregate_metrics
                WHERE symbol = ? AND timestamp >= ?
                ORDER BY timestamp DESC
                LIMIT ?
                """,
                (symbol, cutoff, limit),
            ).fetchall()

            return [dict(row) for row in rows]


class TwitterCollector:
    """Collect posts from Twitter/X API."""

    def __init__(
        self,
        bearer_token: Optional[str] = None,
        api_key: Optional[str] = None,
        api_secret: Optional[str] = None,
        access_token: Optional[str] = None,
        access_token_secret: Optional[str] = None,
    ):
        """Initialize Twitter collector."""
        self.bearer_token = bearer_token
        self.api_key = api_key
        self.api_secret = api_secret
        self.access_token = access_token
        self.access_token_secret = access_token_secret
        self.client = None
        self.rate_limiter = RateLimiter(
            calls_per_minute=30, calls_per_hour=450
        )

        if TWITTER_AVAILABLE and bearer_token:
            self._init_client()

    def _init_client(self) -> None:
        """Initialize tweepy client."""
        try:
            self.client = tweepy.Client(bearer_token=self.bearer_token)
            logger.info("Twitter client initialized")
        except Exception as e:
            logger.error("Failed to initialize Twitter client: %s", e)
            self.client = None

    def collect(
        self,
        query: str,
        max_results: int = 100,
        since_id: Optional[str] = None,
    ) -> list[SocialPost]:
        """Collect tweets matching query.

        Args:
            query: Search query (e.g., "$BTC OR bitcoin")
            max_results: Maximum results to return
            since_id: Only collect tweets after this ID

        Returns:
            List of SocialPost objects
        """
        if not TWITTER_AVAILABLE or not self.client:
            logger.warning("Twitter collection not available")
            return []

        if not self.rate_limiter.acquire():
            logger.warning("Twitter rate limit exceeded")
            return []

        posts = []

        try:
            tweets = tweepy.Paginator(
                self.client.search_recent_tweets,
                query=query,
                max_results=min(max_results, 100),
                since_id=since_id,
                tweet_fields=[
                    "created_at",
                    "author_id",
                    "public_metrics",
                    "entities",
                ],
            ).flatten(limit=max_results)

            for tweet in tweets:
                post = SocialPost(
                    platform="twitter",
                    post_id=tweet.id,
                    text=tweet.text,
                    author=(
                        str(tweet.author_id) if tweet.author_id else "unknown"
                    ),
                    timestamp=tweet.created_at or datetime.utcnow(),
                    engagement={
                        "likes": (
                            tweet.public_metrics.get("like_count", 0)
                            if tweet.public_metrics
                            else 0
                        ),
                        "retweets": (
                            tweet.public_metrics.get("retweet_count", 0)
                            if tweet.public_metrics
                            else 0
                        ),
                        "replies": (
                            tweet.public_metrics.get("reply_count", 0)
                            if tweet.public_metrics
                            else 0
                        ),
                    },
                    metadata={
                        "hashtags": (
                            [
                                tag["tag"]
                                for tag in tweet.entities.get("hashtags", [])
                            ]
                            if tweet.entities
                            else []
                        ),
                    },
                )
                posts.append(post)

        except Exception as e:
            logger.error("Twitter collection error: %s", e)

        return posts


class RedditCollector:
    """Collect posts from Reddit."""

    SUBREDDITS = ["CryptoCurrency", "Bitcoin", "Ethereum"]

    def __init__(
        self,
        client_id: Optional[str] = None,
        client_secret: Optional[str] = None,
        user_agent: str = "MoneyPrinter/1.0",
    ):
        """Initialize Reddit collector."""
        self.client_id = client_id
        self.client_secret = client_secret
        self.user_agent = user_agent
        self.reddit = None
        self.rate_limiter = RateLimiter(
            calls_per_minute=60, calls_per_hour=600
        )

        if REDDIT_AVAILABLE and client_id and client_secret:
            self._init_client()

    def _init_client(self) -> None:
        """Initialize praw client."""
        try:
            self.reddit = praw.Reddit(
                client_id=self.client_id,
                client_secret=self.client_secret,
                user_agent=self.user_agent,
            )
            logger.info("Reddit client initialized")
        except Exception as e:
            logger.error("Failed to initialize Reddit client: %s", e)
            self.reddit = None

    def collect(
        self,
        subreddits: Optional[list[str]] = None,
        symbol: Optional[str] = None,
        limit: int = 100,
        time_filter: str = "day",
    ) -> list[SocialPost]:
        """Collect posts from specified subreddits.

        Args:
            subreddits: List of subreddit names (default: CryptoCurrency, Bitcoin, Ethereum)
            symbol: Symbol to filter for (e.g., "BTC")
            limit: Maximum posts per subreddit
            time_filter: Time filter (hour, day, week, month, year, all)

        Returns:
            List of SocialPost objects
        """
        if not REDDIT_AVAILABLE or not self.reddit:
            logger.warning("Reddit collection not available")
            return []

        subreddits = subreddits or self.SUBREDDITS
        posts = []

        for subreddit_name in subreddits:
            if not self.rate_limiter.acquire():
                logger.warning("Reddit rate limit exceeded")
                break

            try:
                subreddit = self.reddit.subreddit(subreddit_name)

                for submission in subreddit.hot(limit=limit):
                    # Filter by symbol if specified
                    if symbol:
                        symbol_lower = symbol.lower()
                        if (
                            symbol_lower not in submission.title.lower()
                            and symbol_lower not in submission.selftext.lower()
                        ):
                            continue

                    post = SocialPost(
                        platform="reddit",
                        post_id=submission.id,
                        text=f"{submission.title}\n{submission.selftext}",
                        author=(
                            str(submission.author)
                            if submission.author
                            else "unknown"
                        ),
                        timestamp=datetime.fromtimestamp(
                            submission.created_utc
                        ),
                        engagement={
                            "upvotes": submission.score,
                            "comments": submission.num_comments,
                            "upvote_ratio": submission.upvote_ratio,
                        },
                        metadata={
                            "subreddit": subreddit_name,
                            "flair": submission.link_flair_text,
                            "url": submission.url,
                        },
                    )
                    posts.append(post)

            except Exception as e:
                logger.error(
                    "Reddit collection error for r/%s: %s", subreddit_name, e
                )

        return posts


class SocialSentimentCollector:
    """Main collector for social media sentiment."""

    def __init__(
        self,
        db_path: str = "sentiment.db",
        twitter_config: Optional[dict] = None,
        reddit_config: Optional[dict] = None,
        cache_ttl: int = 300,
    ):
        """Initialize social sentiment collector.

        Args:
            db_path: Path to SQLite database
            twitter_config: Twitter API configuration
            reddit_config: Reddit API configuration
            cache_ttl: Cache TTL in seconds
        """
        self.storage = SQLiteStorage(db_path)
        self.analyzer = VADERAnalyzer()
        self.cache = CacheManager(default_ttl=cache_ttl)
        self.twitter = None
        self.reddit = None

        # Initialize collectors if configs provided
        if twitter_config and TWITTER_AVAILABLE:
            self.twitter = TwitterCollector(**twitter_config)

        if reddit_config and REDDIT_AVAILABLE:
            self.reddit = RedditCollector(**reddit_config)

        # Track last collection times for momentum calculation
        self.last_metrics: dict[str, AggregateMetrics] = {}

    def collect_all(
        self,
        symbol: str,
        twitter_query: Optional[str] = None,
        reddit_subreddits: Optional[list[str]] = None,
        limit: int = 100,
    ) -> list[SocialPost]:
        """Collect posts from all configured sources.

        Args:
            symbol: Trading symbol (e.g., "BTC")
            twitter_query: Custom Twitter query
            reddit_subreddits: Custom Reddit subreddits
            limit: Maximum posts per source

        Returns:
            List of collected posts
        """
        posts = []

        # Collect from Twitter
        if self.twitter:
            query = twitter_query or f"${symbol} OR {symbol}"
            twitter_posts = self.twitter.collect(
                query=query, max_results=limit
            )
            posts.extend(twitter_posts)
            logger.info(
                "Collected %d tweets for %s", len(twitter_posts), symbol
            )

        # Collect from Reddit
        if self.reddit:
            reddit_posts = self.reddit.collect(
                subreddits=reddit_subreddits,
                symbol=symbol,
                limit=limit,
            )
            posts.extend(reddit_posts)
            logger.info(
                "Collected %d Reddit posts for %s", len(reddit_posts), symbol
            )

        # Store posts
        for post in posts:
            self.storage.store_post(post)

        return posts

    def analyze_posts(self, posts: list[SocialPost]) -> list[SentimentResult]:
        """Analyze sentiment for a list of posts.

        Args:
            posts: List of posts to analyze

        Returns:
            List of sentiment results
        """
        results = []

        for post in posts:
            # Check cache first
            cache_key = f"sentiment:{post.post_id}"
            cached = self.cache.get(cache_key)

            if cached:
                results.append(cached)
                continue

            # Analyze
            result = self.analyzer.analyze(post.text)
            result.post_id = post.post_id
            result.platform = post.platform

            # Cache and store
            self.cache.set(cache_key, result)
            self.storage.store_sentiment(result)

            results.append(result)

        return results

    def calculate_metrics(
        self,
        results: list[SentimentResult],
        symbol: str,
    ) -> AggregateMetrics:
        """Calculate aggregate metrics from sentiment results.

        Args:
            results: List of sentiment results
            symbol: Trading symbol

        Returns:
            AggregateMetrics with calculated values
        """
        if not results:
            return AggregateMetrics(
                timestamp=datetime.utcnow(),
                symbol=symbol,
                bullish_ratio=0.0,
                bearish_ratio=0.0,
                neutral_ratio=1.0,
                total_volume=0,
                unique_authors=0,
                avg_sentiment=0.0,
                sentiment_momentum=0.0,
                fomo_score=0.0,
                fud_score=0.0,
            )

        # Count classifications
        bullish = sum(
            1
            for r in results
            if r.classification in ("bullish", "slightly_bullish")
        )
        bearish = sum(
            1
            for r in results
            if r.classification in ("bearish", "slightly_bearish")
        )
        neutral = len(results) - bullish - bearish

        total = len(results)
        bullish_ratio = bullish / total
        bearish_ratio = bearish / total
        neutral_ratio = neutral / total

        # Average sentiment
        avg_sentiment = sum(r.compound for r in results) / total

        # Calculate momentum (change from previous)
        sentiment_momentum = 0.0
        if symbol in self.last_metrics:
            prev_avg = self.last_metrics[symbol].avg_sentiment
            sentiment_momentum = avg_sentiment - prev_avg

        # FOMO/FUD scores
        fomo_keywords = VADERAnalyzer.FOMO_KEYWORDS
        fud_keywords = VADERAnalyzer.FUD_KEYWORDS

        fomo_count = 0
        fud_count = 0

        for result in results:
            text_lower = result.text.lower()
            fomo_count += sum(
                1 for kw in fomo_keywords if kw.lower() in text_lower
            )
            fud_count += sum(
                1 for kw in fud_keywords if kw.lower() in text_lower
            )

        fomo_score = min(1.0, fomo_count / (total * 2))  # Normalize
        fud_score = min(1.0, fud_count / (total * 2))

        # Trending keywords
        keyword_counts: dict[str, int] = {}
        for result in results:
            for kw in result.keywords:
                keyword_counts[kw] = keyword_counts.get(kw, 0) + 1

        trending = sorted(
            keyword_counts.items(), key=lambda x: x[1], reverse=True
        )[:10]
        trending_keywords = [kw for kw, _ in trending]

        # Source breakdown
        source_breakdown: dict[str, int] = {}
        for result in results:
            source_breakdown[result.platform] = (
                source_breakdown.get(result.platform, 0) + 1
            )

        metrics = AggregateMetrics(
            timestamp=datetime.utcnow(),
            symbol=symbol,
            bullish_ratio=bullish_ratio,
            bearish_ratio=bearish_ratio,
            neutral_ratio=neutral_ratio,
            total_volume=total,
            unique_authors=total,  # Approximation without author tracking
            avg_sentiment=avg_sentiment,
            sentiment_momentum=sentiment_momentum,
            fomo_score=fomo_score,
            fud_score=fud_score,
            trending_keywords=trending_keywords,
            source_breakdown=source_breakdown,
        )

        # Store and track
        self.storage.store_metrics(metrics)
        self.last_metrics[symbol] = metrics

        return metrics

    def get_sentiment_signal(
        self,
        symbol: str,
        lookback_hours: int = 24,
        min_posts: int = 10,
    ) -> SentimentSignal:
        """Generate trading signal from sentiment analysis.

        This is the main method for strategy integration.

        Args:
            symbol: Trading symbol (e.g., "BTC")
            lookback_hours: Hours of data to analyze
            min_posts: Minimum posts required for valid signal

        Returns:
            SentimentSignal with trading recommendation
        """
        # Check cache first
        cache_key = f"signal:{symbol}:{lookback_hours}"
        cached = self.cache.get(cache_key)
        if cached:
            return cached

        # Get recent sentiment data
        recent = self.storage.get_recent_sentiment(
            symbol, hours=lookback_hours
        )

        if len(recent) < min_posts:
            return SentimentSignal(
                signal="neutral",
                confidence=0.0,
                strength=0.0,
                reasons=[
                    f"Insufficient data: {len(recent)} posts (need {min_posts})"
                ],
                metrics={"post_count": len(recent)},
            )

        # Convert to SentimentResults
        results = []
        for row in recent:
            result = SentimentResult(
                post_id=row["post_id"],
                platform=row["platform"],
                text=row["text"],
                compound=row["compound"],
                positive=row["positive"],
                negative=row["negative"],
                neutral=row["neutral"],
                classification=row["classification"],
                confidence=row["confidence"],
                keywords=(
                    json.loads(row["keywords_json"])
                    if row.get("keywords_json")
                    else []
                ),
                timestamp=datetime.fromisoformat(row["timestamp"]),
            )
            results.append(result)

        # Calculate metrics
        metrics = self.calculate_metrics(results, symbol)

        # Generate signal
        signal = "neutral"
        strength = 0.0
        reasons = []

        # Sentiment-based signal
        if metrics.avg_sentiment > 0.3:
            signal = "bullish"
            strength = min(1.0, metrics.avg_sentiment + 0.3)
            reasons.append(f"Positive sentiment ({metrics.avg_sentiment:.2f})")
        elif metrics.avg_sentiment < -0.3:
            signal = "bearish"
            strength = min(1.0, abs(metrics.avg_sentiment) + 0.3)
            reasons.append(f"Negative sentiment ({metrics.avg_sentiment:.2f})")

        # Bullish/bearish ratio
        if metrics.bullish_ratio > 0.6:
            if signal == "neutral":
                signal = "bullish"
            strength = max(strength, metrics.bullish_ratio)
            reasons.append(f"Bullish dominance ({metrics.bullish_ratio:.1%})")
        elif metrics.bearish_ratio > 0.6:
            if signal == "neutral":
                signal = "bearish"
            strength = max(strength, metrics.bearish_ratio)
            reasons.append(f"Bearish dominance ({metrics.bearish_ratio:.1%})")

        # Momentum
        if metrics.sentiment_momentum > 0.1:
            strength = min(1.0, strength + 0.2)
            reasons.append("Rising sentiment momentum")
        elif metrics.sentiment_momentum < -0.1:
            strength = min(1.0, strength + 0.2)
            reasons.append("Falling sentiment momentum")

        # FOMO/FUD signals
        if metrics.fomo_score > 0.5:
            reasons.append(f"High FOMO detected ({metrics.fomo_score:.2f})")
            # Contrarian: high FOMO can indicate top
            if signal == "bullish":
                strength *= 0.8  # Reduce confidence

        if metrics.fud_score > 0.5:
            reasons.append(f"High FUD detected ({metrics.fud_score:.2f})")
            # Contrarian: high FUD can indicate bottom
            if signal == "bearish":
                strength *= 0.8  # Reduce confidence

        # Calculate confidence
        confidence = min(1.0, metrics.total_volume / 100) * strength

        result = SentimentSignal(
            signal=signal,
            confidence=confidence,
            strength=strength,
            reasons=reasons,
            metrics={
                "avg_sentiment": metrics.avg_sentiment,
                "bullish_ratio": metrics.bullish_ratio,
                "bearish_ratio": metrics.bearish_ratio,
                "total_volume": metrics.total_volume,
                "fomo_score": metrics.fomo_score,
                "fud_score": metrics.fud_score,
                "sentiment_momentum": metrics.sentiment_momentum,
                "trending_keywords": metrics.trending_keywords[:5],
            },
        )

        # Cache result
        self.cache.set(cache_key, result, ttl=60)  # 1-minute cache for signals

        return result

    def get_volume_trend(self, symbol: str, days: int = 7) -> dict:
        """Get volume trend over time.

        Args:
            symbol: Trading symbol
            days: Number of days to analyze

        Returns:
            Dictionary with volume trend data
        """
        history = self.storage.get_metrics_history(symbol, days=days)

        if len(history) < 2:
            return {"trend": "unknown", "change_pct": 0, "data": []}

        # Sort by timestamp
        history.sort(key=lambda x: x["timestamp"])

        # Calculate trend
        volumes = [h["total_volume"] for h in history]
        if len(volumes) >= 2:
            recent_avg = sum(volumes[-3:]) / min(3, len(volumes))
            older_avg = sum(volumes[:-3]) / max(1, len(volumes) - 3)
            change_pct = ((recent_avg - older_avg) / max(older_avg, 1)) * 100
        else:
            change_pct = 0

        if change_pct > 20:
            trend = "increasing"
        elif change_pct < -20:
            trend = "decreasing"
        else:
            trend = "stable"

        return {
            "trend": trend,
            "change_pct": change_pct,
            "data": [
                {
                    "timestamp": h["timestamp"],
                    "volume": h["total_volume"],
                    "sentiment": h["avg_sentiment"],
                }
                for h in history
            ],
        }

    def get_bullish_bearish_ratio(self, symbol: str, hours: int = 24) -> dict:
        """Get bullish/bearish ratio for a symbol.

        Args:
            symbol: Trading symbol
            hours: Hours of data to analyze

        Returns:
            Dictionary with ratio data
        """
        recent = self.storage.get_recent_sentiment(symbol, hours=hours)

        if not recent:
            return {
                "bullish_ratio": 0,
                "bearish_ratio": 0,
                "neutral_ratio": 1,
                "total": 0,
            }

        bullish = sum(
            1
            for r in recent
            if r["classification"] in ("bullish", "slightly_bullish")
        )
        bearish = sum(
            1
            for r in recent
            if r["classification"] in ("bearish", "slightly_bearish")
        )
        neutral = len(recent) - bullish - bearish

        total = len(recent)

        return {
            "bullish_ratio": bullish / total,
            "bearish_ratio": bearish / total,
            "neutral_ratio": neutral / total,
            "total": total,
            "bullish_count": bullish,
            "bearish_count": bearish,
            "neutral_count": neutral,
        }


# Convenience function for strategy integration
def get_sentiment_signal(
    symbol: str, db_path: str = "sentiment.db"
) -> SentimentSignal:
    """Get sentiment signal for a symbol.

    Convenience function for strategy integration.

    Args:
        symbol: Trading symbol (e.g., "BTC")
        db_path: Path to SQLite database

    Returns:
        SentimentSignal with trading recommendation
    """
    collector = SocialSentimentCollector(db_path=db_path)
    return collector.get_sentiment_signal(symbol)
