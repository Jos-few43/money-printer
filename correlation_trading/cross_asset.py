"""
Cross-Asset Correlation Trading Module

Provides correlation analysis and trading strategies across multiple
asset classes including crypto, equities, bonds, commodities, and forex.

Features:
- Multi-asset correlation matrix calculation
- Correlation-based pairs trading
- Dynamic hedging strategies
- Beta-neutral portfolio construction
- Divergence/convergence signal generation
"""

import numpy as np
import pandas as pd
from dataclasses import dataclass, field
from typing import Dict, List, Optional
from datetime import datetime
from collections import defaultdict
from scipy import stats
import logging

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


@dataclass
class CorrelationPair:
    """Correlation data for a pair of assets"""

    asset_a: str
    asset_b: str
    correlation: float
    beta: float  # Beta of asset_a vs asset_b
    p_value: float
    lookback_days: int
    timestamp: datetime = field(default_factory=datetime.now)

    @property
    def is_cointegrated(self) -> bool:
        """Check if pair passes basic cointegration test (p < 0.05)"""
        return self.p_value < 0.05


@dataclass
class CorrelationSignal:
    """Trading signal based on correlation divergence"""

    pair: str  # "A/B" format
    signal_type: str  # 'divergence', 'convergence', 'hedge'
    direction: str  # 'long_a_short_b', 'short_a_long_b'
    strength: float  # 0-1
    expected_return: float
    confidence: float
    rationale: str
    timestamp: datetime = field(default_factory=datetime.now)


@dataclass
class CrossAssetPosition:
    """A cross-asset hedged position"""

    primary_asset: str
    hedge_asset: str
    primary_weight: float
    hedge_weight: float
    beta: float
    correlation: float
    entry_date: datetime
    expected_hedge_ratio: float


class CorrelationAnalyzer:
    """Analyze correlations between assets"""

    def __init__(self, lookback_windows: List[int] = [30, 60, 90, 252]):
        self.lookback_windows = lookback_windows
        self.correlation_history: Dict[int, pd.DataFrame] = {}
        self.returns_data: pd.DataFrame = pd.DataFrame()

    def update_returns(self, returns_df: pd.DataFrame):
        """Update returns data"""
        self.returns_data = returns_df

    def calculate_correlation_matrix(
        self, window: int = 90, method: str = "pearson"
    ) -> pd.DataFrame:
        """Calculate correlation matrix for all assets"""
        if len(self.returns_data) < window:
            logger.warning(f"Insufficient data for {window}-day correlation")
            window = len(self.returns_data)

        recent_returns = self.returns_data.tail(window)

        if method == "pearson":
            corr_matrix = recent_returns.corr()
        elif method == "spearman":
            corr_matrix = recent_returns.corr(method="spearman")
        elif method == "kendall":
            corr_matrix = recent_returns.corr(method="kendall")
        else:
            raise ValueError(f"Unknown correlation method: {method}")

        self.correlation_history[window] = corr_matrix

        return corr_matrix

    def get_pair_correlation(
        self, asset_a: str, asset_b: str, window: int = 90
    ) -> CorrelationPair:
        """Get correlation data for a specific pair"""
        if window not in self.correlation_history:
            self.calculate_correlation_matrix(window)

        corr_matrix = self.correlation_history[window]

        if (
            asset_a not in corr_matrix.columns
            or asset_b not in corr_matrix.columns
        ):
            raise ValueError(
                f"Assets not in correlation matrix: {asset_a}, {asset_b}"
            )

        correlation = corr_matrix.loc[asset_a, asset_b]

        # Calculate beta (slope of regression)
        recent_returns = self.returns_data.tail(window)
        slope, _, r_value, p_value, _ = stats.linregress(
            recent_returns[asset_b].dropna(), recent_returns[asset_a].dropna()
        )

        return CorrelationPair(
            asset_a=asset_a,
            asset_b=asset_b,
            correlation=correlation,
            beta=slope,
            p_value=p_value,
            lookback_days=window,
        )

    def find_high_correlation_pairs(
        self, threshold: float = 0.7, window: int = 90
    ) -> List[CorrelationPair]:
        """Find all pairs with correlation above threshold"""
        corr_matrix = self.calculate_correlation_matrix(window)

        pairs = []
        assets = corr_matrix.columns

        for i, asset_a in enumerate(assets):
            for asset_b in assets[i + 1 :]:
                corr = corr_matrix.loc[asset_a, asset_b]

                if abs(corr) >= threshold:
                    pair_data = self.get_pair_correlation(
                        asset_a, asset_b, window
                    )
                    pairs.append(pair_data)

        # Sort by absolute correlation
        pairs.sort(key=lambda x: abs(x.correlation), reverse=True)

        return pairs

    def detect_correlation_regime_change(
        self,
        asset_a: str,
        asset_b: str,
        short_window: int = 30,
        long_window: int = 90,
    ) -> Dict:
        """Detect if correlation regime has changed"""
        short_corr = self.get_pair_correlation(asset_a, asset_b, short_window)
        long_corr = self.get_pair_correlation(asset_a, asset_b, long_window)

        corr_change = short_corr.correlation - long_corr.correlation

        # Determine regime
        if abs(corr_change) < 0.1:
            regime = "stable"
        elif corr_change > 0.2:
            regime = "strengthening"
        elif corr_change < -0.2:
            regime = "weakening"
        else:
            regime = "transitioning"

        return {
            "short_correlation": short_corr.correlation,
            "long_correlation": long_corr.correlation,
            "change": corr_change,
            "regime": regime,
            "signal": (
                "trade_divergence"
                if regime == "weakening"
                else (
                    "trade_convergence"
                    if regime == "strengthening"
                    else "hold"
                )
            ),
        }

    def calculate_rolling_correlation(
        self, asset_a: str, asset_b: str, window: int = 30
    ) -> pd.Series:
        """Calculate rolling correlation between two assets"""
        if (
            asset_a not in self.returns_data.columns
            or asset_b not in self.returns_data.columns
        ):
            raise ValueError(f"Assets not found: {asset_a}, {asset_b}")

        rolling_corr = (
            self.returns_data[asset_a]
            .rolling(window=window)
            .corr(self.returns_data[asset_b])
        )

        return rolling_corr


class CrossAssetPairsStrategy:
    """Pairs trading strategy across asset classes"""

    def __init__(
        self,
        entry_zscore: float = 2.0,
        exit_zscore: float = 0.5,
        stop_loss_zscore: float = 3.5,
    ):
        self.entry_zscore = entry_zscore
        self.exit_zscore = exit_zscore
        self.stop_loss_zscore = stop_loss_zscore
        self.active_positions: Dict[str, CrossAssetPosition] = {}
        self.signals_history: List[CorrelationSignal] = []

    def calculate_spread(
        self, prices_a: pd.Series, prices_b: pd.Series, beta: float
    ) -> pd.Series:
        """Calculate the spread between two price series"""
        # Spread = A - beta * B
        spread = prices_a - beta * prices_b
        return spread

    def generate_signals(
        self,
        pair: CorrelationPair,
        prices_a: pd.Series,
        prices_b: pd.Series,
        lookback: int = 60,
    ) -> List[CorrelationSignal]:
        """Generate trading signals for a pair"""
        signals = []

        # Calculate spread
        spread = self.calculate_spread(prices_a, prices_b, pair.beta)

        # Calculate z-score
        recent_spread = spread.tail(lookback)
        mean = recent_spread.mean()
        std = recent_spread.std()

        if std == 0:
            return signals

        current_zscore = (spread.iloc[-1] - mean) / std

        # Generate signals
        if abs(current_zscore) > self.entry_zscore:
            if current_zscore > 0:
                # Spread too high, expect convergence
                signal = CorrelationSignal(
                    pair=f"{pair.asset_a}/{pair.asset_b}",
                    signal_type="divergence",
                    direction="short_a_long_b",
                    strength=min(
                        abs(current_zscore) / self.stop_loss_zscore, 1.0
                    ),
                    expected_return=abs(current_zscore)
                    * 0.01,  # 1% per z-score
                    confidence=abs(pair.correlation),
                    rationale=f"Spread z-score: {current_zscore:.2f}, correlation: {pair.correlation:.2f}",
                )
            else:
                # Spread too low
                signal = CorrelationSignal(
                    pair=f"{pair.asset_a}/{pair.asset_b}",
                    signal_type="divergence",
                    direction="long_a_short_b",
                    strength=min(
                        abs(current_zscore) / self.stop_loss_zscore, 1.0
                    ),
                    expected_return=abs(current_zscore) * 0.01,
                    confidence=abs(pair.correlation),
                    rationale=f"Spread z-score: {current_zscore:.2f}, correlation: {pair.correlation:.2f}",
                )

            signals.append(signal)
            self.signals_history.append(signal)

        return signals

    def create_hedge_position(
        self,
        primary_asset: str,
        hedge_asset: str,
        target_beta: float = 0.0,
        analyzer: Optional[CorrelationAnalyzer] = None,
    ) -> CrossAssetPosition:
        """
        Create a beta-hedged position

        Args:
            target_beta: Target portfolio beta (0 = market neutral)
        """
        if analyzer is None:
            raise ValueError("CorrelationAnalyzer required for hedge position")

        pair = analyzer.get_pair_correlation(primary_asset, hedge_asset)

        # Calculate hedge ratio
        # beta_portfolio = w1 * beta1 + w2 * beta2 = target_beta
        # Assuming primary has beta relative to hedge = pair.beta
        # w1 * pair.beta + w2 * 1 = target_beta
        # w1 + w2 = 1 (fully invested)
        # Solving: w2 = (target_beta - pair.beta) / (1 - pair.beta)

        if abs(1 - pair.beta) < 0.01:
            # Assets have similar beta, use simple inverse
            primary_weight = 0.5
            hedge_weight = -0.5
        else:
            primary_weight = 1.0
            hedge_weight = target_beta - pair.beta * primary_weight

        # Normalize
        total = abs(primary_weight) + abs(hedge_weight)
        if total > 0:
            primary_weight /= total
            hedge_weight /= total

        position = CrossAssetPosition(
            primary_asset=primary_asset,
            hedge_asset=hedge_asset,
            primary_weight=primary_weight,
            hedge_weight=hedge_weight,
            beta=pair.beta,
            correlation=pair.correlation,
            entry_date=datetime.now(),
            expected_hedge_ratio=(
                abs(hedge_weight / primary_weight)
                if primary_weight != 0
                else 0
            ),
        )

        self.active_positions[f"{primary_asset}/{hedge_asset}"] = position

        return position


class DynamicHedger:
    """Dynamic hedging based on correlation changes"""

    def __init__(
        self,
        base_hedge_ratio: float = 1.0,
        max_adjustment: float = 0.5,
        correlation_threshold: float = 0.5,
    ):
        self.base_hedge_ratio = base_hedge_ratio
        self.max_adjustment = max_adjustment
        self.correlation_threshold = correlation_threshold
        self.hedge_history: List[Dict] = []

    def calculate_dynamic_hedge(
        self,
        primary_asset: str,
        hedge_asset: str,
        analyzer: CorrelationAnalyzer,
        current_position_size: float,
    ) -> Dict:
        """Calculate dynamic hedge ratio based on current conditions"""
        pair = analyzer.get_pair_correlation(primary_asset, hedge_asset)

        # Base hedge
        hedge_ratio = self.base_hedge_ratio

        # Adjust based on correlation strength
        if abs(pair.correlation) < self.correlation_threshold:
            # Weak correlation = less effective hedge
            hedge_ratio *= 0.7
            rationale = (
                f"Weak correlation ({pair.correlation:.2f}), reducing hedge"
            )
        elif abs(pair.correlation) > 0.85:
            # Strong correlation = more effective hedge
            hedge_ratio *= 1.2
            rationale = f"Strong correlation ({pair.correlation:.2f}), increasing hedge"
        else:
            rationale = (
                f"Normal correlation ({pair.correlation:.2f}), standard hedge"
            )

        # Adjust based on beta
        if pair.beta > 1.2:
            # Primary asset is more volatile, need larger hedge
            hedge_ratio *= min(pair.beta, 1.5)
            rationale += f", high beta ({pair.beta:.2f})"
        elif pair.beta < 0.8:
            hedge_ratio *= max(pair.beta, 0.5)
            rationale += f", low beta ({pair.beta:.2f})"

        # Limit adjustment
        hedge_ratio = max(0.5, min(2.0, hedge_ratio))

        hedge_size = current_position_size * hedge_ratio

        result = {
            "primary_asset": primary_asset,
            "hedge_asset": hedge_asset,
            "hedge_ratio": hedge_ratio,
            "hedge_size": hedge_size,
            "correlation": pair.correlation,
            "beta": pair.beta,
            "rationale": rationale,
        }

        self.hedge_history.append(result)

        return result

    def rebalance_hedge(
        self, position: CrossAssetPosition, analyzer: CorrelationAnalyzer
    ) -> Dict:
        """Check if hedge needs rebalancing"""
        current_pair = analyzer.get_pair_correlation(
            position.primary_asset, position.hedge_asset
        )

        # Check if correlation has changed significantly
        corr_change = abs(current_pair.correlation - position.correlation)
        beta_change = abs(current_pair.beta - position.beta)

        needs_rebalance = corr_change > 0.15 or beta_change > 0.2

        return {
            "needs_rebalance": needs_rebalance,
            "correlation_change": corr_change,
            "beta_change": beta_change,
            "new_correlation": current_pair.correlation,
            "new_beta": current_pair.beta,
        }


class CrossAssetPortfolio:
    """Manage a portfolio with cross-asset hedging"""

    def __init__(self, analyzer: CorrelationAnalyzer):
        self.analyzer = analyzer
        self.positions: Dict[str, CrossAssetPosition] = {}
        self.net_exposure: Dict[str, float] = defaultdict(float)

    def add_position(
        self,
        asset: str,
        weight: float,
        auto_hedge: bool = True,
        hedge_candidates: Optional[List[str]] = None,
    ):
        """Add a position with optional auto-hedging"""
        if auto_hedge and hedge_candidates:
            # Find best hedge
            best_hedge = None
            best_corr = 0

            for candidate in hedge_candidates:
                if candidate == asset:
                    continue

                try:
                    pair = self.analyzer.get_pair_correlation(asset, candidate)
                    if abs(pair.correlation) > best_corr:
                        best_corr = abs(pair.correlation)
                        best_hedge = candidate
                except:
                    continue

            if best_hedge and best_corr > 0.6:
                # Create hedged position
                hedger = DynamicHedger()
                hedge_info = hedger.calculate_dynamic_hedge(
                    asset, best_hedge, self.analyzer, abs(weight)
                )

                position = CrossAssetPosition(
                    primary_asset=asset,
                    hedge_asset=best_hedge,
                    primary_weight=weight,
                    hedge_weight=-np.sign(weight) * hedge_info["hedge_size"],
                    beta=hedge_info["beta"],
                    correlation=hedge_info["correlation"],
                    entry_date=datetime.now(),
                    expected_hedge_ratio=hedge_info["hedge_ratio"],
                )

                self.positions[asset] = position
                self.net_exposure[asset] += weight
                self.net_exposure[best_hedge] += position.hedge_weight

                logger.info(
                    f"Added hedged position: {asset} hedged with {best_hedge}"
                )
            else:
                # No suitable hedge found
                self.net_exposure[asset] += weight
                logger.info(f"Added unhedged position: {asset}")
        else:
            self.net_exposure[asset] += weight

    def get_portfolio_beta(self, benchmark: str = "SPY") -> float:
        """Calculate portfolio beta relative to benchmark"""
        total_beta = 0

        for asset, exposure in self.net_exposure.items():
            if asset == benchmark:
                total_beta += exposure
            else:
                try:
                    pair = self.analyzer.get_pair_correlation(asset, benchmark)
                    total_beta += exposure * pair.beta
                except:
                    continue

        return total_beta

    def get_exposure_report(self) -> Dict:
        """Get detailed exposure report"""
        return {
            "net_exposures": dict(self.net_exposure),
            "gross_exposure": sum(abs(e) for e in self.net_exposure.values()),
            "portfolio_beta": self.get_portfolio_beta(),
            "num_positions": len(self.positions),
            "hedged_positions": sum(
                1 for p in self.positions.values() if p.hedge_weight != 0
            ),
        }


# Asset class definitions for cross-asset analysis
ASSET_CLASSES = {
    "crypto": ["BTC", "ETH", "ADA", "SOL", "DOT", "AVAX"],
    "equities": ["SPY", "QQQ", "IWM", "VTI"],
    "bonds": ["TLT", "IEF", "SHY", "LQD"],
    "commodities": ["GLD", "SLV", "USO", "DBC"],
    "fx": ["UUP", "FXE", "FXY", "FXB"],
}


def classify_asset(asset: str) -> str:
    """Classify an asset into its asset class"""
    for asset_class, assets in ASSET_CLASSES.items():
        if asset in assets:
            return asset_class
    return "unknown"


# Example usage
if __name__ == "__main__":
    print("=== Cross-Asset Correlation Trading ===\n")

    # Generate sample returns data
    np.random.seed(42)
    dates = pd.date_range(end=datetime.now(), periods=252, freq="D")

    # Create correlated returns
    base_returns = np.random.normal(0.001, 0.02, len(dates))

    returns_data = pd.DataFrame(
        {
            "BTC": base_returns + np.random.normal(0, 0.015, len(dates)),
            "ETH": base_returns * 0.8 + np.random.normal(0, 0.018, len(dates)),
            "SPY": base_returns * 0.5 + np.random.normal(0, 0.01, len(dates)),
            "GLD": np.random.normal(0.0003, 0.008, len(dates)),
            "TLT": np.random.normal(0.0002, 0.012, len(dates)),
        },
        index=dates,
    )

    # Initialize analyzer
    analyzer = CorrelationAnalyzer()
    analyzer.update_returns(returns_data)

    # Calculate correlations
    print("=== Correlation Matrix (90-day) ===")
    corr_matrix = analyzer.calculate_correlation_matrix(90)
    print(corr_matrix.round(2))

    # Find high correlation pairs
    print("\n=== High Correlation Pairs ===")
    pairs = analyzer.find_high_correlation_pairs(threshold=0.3)
    for pair in pairs[:5]:
        print(
            f"{pair.asset_a}/{pair.asset_b}: {pair.correlation:.3f} (beta: {pair.beta:.3f})"
        )

    # Get specific pair data
    print("\n=== BTC/ETH Correlation ===")
    btc_eth = analyzer.get_pair_correlation("BTC", "ETH")
    print(f"Correlation: {btc_eth.correlation:.3f}")
    print(f"Beta (BTC vs ETH): {btc_eth.beta:.3f}")
    print(f"P-value: {btc_eth.p_value:.4f}")

    # Detect regime change
    print("\n=== Regime Change Detection ===")
    regime = analyzer.detect_correlation_regime_change("BTC", "SPY")
    print(f"Short-term correlation: {regime['short_correlation']:.3f}")
    print(f"Long-term correlation: {regime['long_correlation']:.3f}")
    print(f"Change: {regime['change']:.3f}")
    print(f"Regime: {regime['regime']}")
    print(f"Signal: {regime['signal']}")

    # Pairs trading signals
    print("\n=== Pairs Trading Signals ===")

    # Generate synthetic price series
    prices_btc = 100 * (1 + returns_data["BTC"]).cumprod()
    prices_eth = 100 * (1 + returns_data["ETH"]).cumprod()

    strategy = CrossAssetPairsStrategy()
    signals = strategy.generate_signals(btc_eth, prices_btc, prices_eth)

    if signals:
        for signal in signals:
            print(f"Pair: {signal.pair}")
            print(f"Signal: {signal.direction}")
            print(f"Strength: {signal.strength:.2f}")
            print(f"Rationale: {signal.rationale}")
    else:
        print("No active signals")

    # Portfolio hedging
    print("\n=== Portfolio Hedging ===")
    portfolio = CrossAssetPortfolio(analyzer)

    portfolio.add_position(
        "BTC",
        weight=0.4,
        auto_hedge=True,
        hedge_candidates=["ETH", "SPY", "GLD"],
    )

    report = portfolio.get_exposure_report()
    print(f"Net exposures: {report['net_exposures']}")
    print(f"Gross exposure: {report['gross_exposure']:.2f}")
    print(f"Portfolio beta to SPY: {report['portfolio_beta']:.3f}")
