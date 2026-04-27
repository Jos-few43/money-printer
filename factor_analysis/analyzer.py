"""
Factor Analysis Module for Market-Neutral Strategies

Provides factor extraction, regression analysis, and market-neutral
portfolio construction using statistical factor models.

Features:
- Statistical factor extraction (PCA, ICA)
- Factor regression and exposure analysis
- Market-neutral portfolio construction
- Factor-neutral strategy implementation
- Risk attribution by factor
"""

import numpy as np
import pandas as pd
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple
from datetime import datetime
from collections import defaultdict
import logging
from sklearn.decomposition import PCA, FastICA
from sklearn.preprocessing import StandardScaler
from scipy import stats

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


@dataclass
class FactorExposure:
    """Factor exposure for a single asset"""

    asset: str
    factor_name: str
    beta: float
    t_stat: float
    p_value: float
    r_squared: float
    timestamp: datetime = field(default_factory=datetime.now)


@dataclass
class FactorReturn:
    """Factor return over a period"""

    factor_name: str
    period_return: float
    volatility: float
    sharpe_ratio: float
    max_drawdown: float
    start_date: datetime
    end_date: datetime


@dataclass
class NeutralPortfolio:
    """Market-neutral portfolio weights"""

    long_weights: Dict[str, float]
    short_weights: Dict[str, float]
    net_exposure: float
    gross_exposure: float
    factor_neutrality: Dict[str, float]
    expected_return: float
    expected_volatility: float


class FactorExtractor:
    """Extract statistical factors from returns data"""

    def __init__(self, n_factors: int = 5, method: str = "pca"):
        self.n_factors = n_factors
        self.method = method
        self.model = None
        self.scaler = StandardScaler()
        self.factor_names: List[str] = []
        self.explained_variance_ratio: List[float] = []

    def fit(self, returns_df: pd.DataFrame) -> pd.DataFrame:
        """
        Fit factor model on returns data

        Args:
            returns_df: DataFrame with assets as columns, dates as index

        Returns:
            DataFrame with factor returns (factors as columns)
        """
        # Clean data
        clean_returns = returns_df.dropna(axis=1, thresh=len(returns_df) * 0.8)
        clean_returns = clean_returns.fillna(method="ffill").fillna(0)

        # Standardize
        scaled_returns = self.scaler.fit_transform(clean_returns)

        # Extract factors
        if self.method == "pca":
            self.model = PCA(n_components=self.n_factors)
            factors = self.model.fit_transform(scaled_returns)
            self.explained_variance_ratio = (
                self.model.explained_variance_ratio_
            )

            # Name factors by explained variance
            total_var = sum(self.explained_variance_ratio)
            self.factor_names = [
                f"PC{i + 1}_{int(ratio / total_var * 100)}%"
                for i, ratio in enumerate(self.explained_variance_ratio)
            ]

        elif self.method == "ica":
            self.model = FastICA(n_components=self.n_factors, random_state=42)
            factors = self.model.fit_transform(scaled_returns)
            self.factor_names = [f"IC{i + 1}" for i in range(self.n_factors)]

        else:
            raise ValueError(f"Unknown method: {self.method}")

        # Create factor returns DataFrame
        factor_df = pd.DataFrame(
            factors, index=clean_returns.index, columns=self.factor_names
        )

        logger.info(f"Extracted {self.n_factors} factors using {self.method}")
        if self.explained_variance_ratio:
            logger.info(
                f"Total variance explained: {sum(self.explained_variance_ratio):.2%}"
            )

        return factor_df

    def transform(self, returns_df: pd.DataFrame) -> pd.DataFrame:
        """Transform new returns data using fitted model"""
        if self.model is None:
            raise ValueError("Model not fitted yet")

        scaled_returns = self.scaler.transform(returns_df)
        factors = self.model.transform(scaled_returns)

        return pd.DataFrame(
            factors, index=returns_df.index, columns=self.factor_names
        )

    def get_factor_loadings(self, returns_df: pd.DataFrame) -> pd.DataFrame:
        """
        Get factor loadings (betas) for each asset

        Returns DataFrame with assets as rows, factors as columns
        """
        if self.model is None:
            raise ValueError("Model not fitted yet")

        if self.method == "pca":
            loadings = self.model.components_.T
        else:
            # For ICA, compute loadings via regression
            factors = self.transform(returns_df)
            loadings = np.zeros((returns_df.shape[1], self.n_factors))

            for i, asset in enumerate(returns_df.columns):
                for j, factor in enumerate(factors.columns):
                    slope, _, _, _, _ = stats.linregress(
                        factors[factor], returns_df[asset]
                    )
                    loadings[i, j] = slope

        return pd.DataFrame(
            loadings, index=returns_df.columns, columns=self.factor_names
        )


class FactorRegression:
    """Regression analysis for factor exposures"""

    def __init__(self, factors_df: pd.DataFrame):
        self.factors_df = factors_df
        self.exposures: Dict[str, List[FactorExposure]] = defaultdict(list)

    def regress_asset(
        self, asset_returns: pd.Series, window: Optional[int] = None
    ) -> Dict[str, FactorExposure]:
        """
        Run factor regression for a single asset

        Args:
            asset_returns: Series of asset returns
            window: Rolling window size (None for full period)

        Returns:
            Dictionary of factor exposures
        """
        results = {}

        # Align data
        aligned_data = pd.concat(
            [asset_returns, self.factors_df], axis=1
        ).dropna()

        if len(aligned_data) < self.factors_df.shape[1] + 2:
            logger.warning(f"Insufficient data for {asset_returns.name}")
            return results

        y = aligned_data[asset_returns.name]
        X = aligned_data[self.factors_df.columns]

        # Add constant for intercept
        X_with_const = np.column_stack([np.ones(len(X)), X])

        # OLS regression
        beta = np.linalg.lstsq(X_with_const, y, rcond=None)[0]

        # Calculate statistics
        y_pred = X_with_const @ beta
        residuals = y - y_pred
        ss_res = np.sum(residuals**2)
        ss_tot = np.sum((y - np.mean(y)) ** 2)
        r_squared = 1 - (ss_res / ss_tot) if ss_tot > 0 else 0

        n = len(y)
        k = X.shape[1]
        mse = ss_res / (n - k - 1) if (n - k - 1) > 0 else ss_res

        # Standard errors and t-stats
        try:
            var_beta = (
                mse * np.linalg.inv(X_with_const.T @ X_with_const).diagonal()
            )
            se_beta = np.sqrt(var_beta)
            t_stats = beta / se_beta
            p_values = 2 * (1 - stats.t.cdf(np.abs(t_stats), n - k - 1))
        except:
            t_stats = np.zeros_like(beta)
            p_values = np.ones_like(beta)

        # Store results (skip intercept at index 0)
        for i, factor in enumerate(self.factors_df.columns):
            exposure = FactorExposure(
                asset=asset_returns.name,
                factor_name=factor,
                beta=beta[i + 1],
                t_stat=t_stats[i + 1],
                p_value=p_values[i + 1],
                r_squared=r_squared,
            )
            results[factor] = exposure
            self.exposures[asset_returns.name].append(exposure)

        return results

    def regress_all_assets(self, returns_df: pd.DataFrame) -> pd.DataFrame:
        """
        Run factor regression for all assets

        Returns DataFrame with (asset, factor) as index, statistics as columns
        """
        all_results = []

        for asset in returns_df.columns:
            exposures = self.regress_asset(returns_df[asset])
            for factor, exposure in exposures.items():
                all_results.append(
                    {
                        "asset": asset,
                        "factor": factor,
                        "beta": exposure.beta,
                        "t_stat": exposure.t_stat,
                        "p_value": exposure.p_value,
                        "r_squared": exposure.r_squared,
                    }
                )

        return pd.DataFrame(all_results)

    def get_factor_portfolio(
        self,
        factor: str,
        returns_df: pd.DataFrame,
        long_threshold: float = 0.8,
        short_threshold: float = 0.2,
    ) -> Tuple[List[str], List[str]]:
        """
        Construct long/short portfolio based on factor exposure

        Returns:
            (long_assets, short_assets)
        """
        exposures = self.regress_all_assets(returns_df)
        factor_data = exposures[exposures["factor"] == factor]

        # Sort by beta
        sorted_data = factor_data.sort_values("beta", ascending=False)

        n_assets = len(sorted_data)
        long_count = int(n_assets * long_threshold)
        short_count = int(n_assets * short_threshold)

        long_assets = sorted_data.head(long_count)["asset"].tolist()
        short_assets = sorted_data.tail(short_count)["asset"].tolist()

        return long_assets, short_assets


class MarketNeutralStrategy:
    """Construct and manage market-neutral portfolios"""

    def __init__(
        self,
        target_exposure: float = 0.0,  # Dollar-neutral by default
        max_gross_exposure: float = 2.0,
        max_single_position: float = 0.1,
        factor_neutral: bool = True,
    ):
        self.target_exposure = target_exposure
        self.max_gross_exposure = max_gross_exposure
        self.max_single_position = max_single_position
        self.factor_neutral = factor_neutral
        self.portfolios: List[NeutralPortfolio] = []

    def construct_portfolio(
        self,
        returns_df: pd.DataFrame,
        expected_returns: Optional[Dict[str, float]] = None,
        factor_exposures: Optional[pd.DataFrame] = None,
        risk_model: Optional[np.ndarray] = None,
    ) -> NeutralPortfolio:
        """
        Construct market-neutral portfolio

        Args:
            returns_df: Historical returns for covariance estimation
            expected_returns: Expected returns for each asset (for optimization)
            factor_exposures: DataFrame with factor exposures for each asset
            risk_model: Covariance matrix (computed from returns if not provided)

        Returns:
            NeutralPortfolio with weights
        """
        assets = returns_df.columns.tolist()
        n = len(assets)

        if risk_model is None:
            risk_model = returns_df.cov().values * 252  # Annualized

        if expected_returns is None:
            expected_returns = {asset: 0 for asset in assets}

        mu = np.array([expected_returns.get(a, 0) for a in assets])

        # Simple approach: Rank by expected return, go long top/bottom
        if expected_returns and not all(
            v == 0 for v in expected_returns.values()
        ):
            sorted_assets = sorted(
                expected_returns.items(), key=lambda x: x[1], reverse=True
            )
            n_long = n // 2

            long_assets = [a for a, _ in sorted_assets[:n_long]]
            short_assets = [a for a, _ in sorted_assets[-n_long:]]
        else:
            # Use momentum as default signal
            momentum = returns_df.mean() * 252  # Annualized
            sorted_assets = momentum.sort_values(ascending=False)
            n_long = n // 2

            long_assets = sorted_assets.head(n_long).index.tolist()
            short_assets = sorted_assets.tail(n_long).index.tolist()

        # Equal weight within long/short
        long_weight = min(
            self.max_single_position,
            1.0 / len(long_assets) if long_assets else 0,
        )
        short_weight = min(
            self.max_single_position,
            1.0 / len(short_assets) if short_assets else 0,
        )

        long_weights = {a: long_weight for a in long_assets}
        short_weights = {a: -short_weight for a in short_assets}

        # Normalize to target exposure
        total_long = sum(long_weights.values())
        total_short = abs(sum(short_weights.values()))

        if total_long > 0 and total_short > 0:
            # Balance to be dollar-neutral
            avg_size = (total_long + total_short) / 2
            scale_long = avg_size / total_long
            scale_short = avg_size / total_short

            long_weights = {k: v * scale_long for k, v in long_weights.items()}
            short_weights = {
                k: v * scale_short for k, v in short_weights.items()
            }

        # Calculate portfolio metrics
        all_weights = {**long_weights, **short_weights}
        net_exposure = sum(all_weights.values())
        gross_exposure = sum(abs(w) for w in all_weights.values())

        # Calculate factor neutrality
        factor_neutrality = {}
        if factor_exposures is not None:
            for factor in factor_exposures.columns:
                factor_neutrality[factor] = sum(
                    all_weights.get(asset, 0)
                    * factor_exposures.loc[asset, factor]
                    for asset in assets
                    if asset in factor_exposures.index
                )

        # Calculate expected return and volatility
        expected_ret = sum(
            all_weights.get(a, 0) * mu[i] for i, a in enumerate(assets)
        )

        w = np.array([all_weights.get(a, 0) for a in assets])
        expected_vol = np.sqrt(w @ risk_model @ w)

        portfolio = NeutralPortfolio(
            long_weights=long_weights,
            short_weights=short_weights,
            net_exposure=net_exposure,
            gross_exposure=gross_exposure,
            factor_neutrality=factor_neutrality,
            expected_return=expected_ret,
            expected_volatility=expected_vol,
        )

        self.portfolios.append(portfolio)

        return portfolio

    def backtest_portfolio(
        self,
        portfolio: NeutralPortfolio,
        returns_df: pd.DataFrame,
        initial_capital: float = 10000,
    ) -> pd.DataFrame:
        """
        Backtest a market-neutral portfolio

        Returns DataFrame with daily P&L and returns
        """
        all_weights = {**portfolio.long_weights, **portfolio.short_weights}

        # Calculate portfolio returns
        portfolio_returns = pd.Series(0.0, index=returns_df.index)

        for asset, weight in all_weights.items():
            if asset in returns_df.columns:
                portfolio_returns += returns_df[asset] * weight

        # Calculate cumulative performance
        cumulative = (1 + portfolio_returns).cumprod()
        portfolio_value = initial_capital * cumulative

        results = pd.DataFrame(
            {
                "returns": portfolio_returns,
                "cumulative": cumulative,
                "portfolio_value": portfolio_value,
                "pnl": portfolio_value - initial_capital,
            }
        )

        return results


class RiskAttribution:
    """Attribute portfolio risk to factors"""

    def __init__(
        self, factor_exposures: pd.DataFrame, factor_covariance: pd.DataFrame
    ):
        self.factor_exposures = factor_exposures
        self.factor_covariance = factor_covariance

    def attribute_risk(
        self, portfolio_weights: Dict[str, float]
    ) -> Dict[str, float]:
        """
        Attribute portfolio risk to each factor

        Returns dictionary mapping factor name to percentage of total risk
        """
        # Get portfolio factor exposure
        assets = list(portfolio_weights.keys())
        weights = np.array([portfolio_weights.get(a, 0) for a in assets])

        # Filter to assets with factor data
        available_assets = [
            a for a in assets if a in self.factor_exposures.index
        ]
        if not available_assets:
            return {}

        exposures = self.factor_exposures.loc[available_assets]
        weights_filtered = np.array(
            [portfolio_weights.get(a, 0) for a in available_assets]
        )

        # Portfolio factor exposure
        portfolio_factor_exposure = weights_filtered @ exposures.values

        # Factor contribution to variance
        factor_contributions = portfolio_factor_exposure * (
            self.factor_covariance.values @ portfolio_factor_exposure
        )

        total_variance = np.sum(factor_contributions)

        if total_variance == 0:
            return {factor: 0 for factor in exposures.columns}

        return {
            factor: contribution / total_variance
            for factor, contribution in zip(
                exposures.columns, factor_contributions
            )
        }

    def get_risk_report(self, portfolio_weights: Dict[str, float]) -> Dict:
        """Generate comprehensive risk attribution report"""
        attribution = self.attribute_risk(portfolio_weights)

        # Sort by contribution
        sorted_attribution = dict(
            sorted(attribution.items(), key=lambda x: abs(x[1]), reverse=True)
        )

        # Concentration metrics
        values = np.array(list(attribution.values()))

        # Herfindahl index of risk concentration
        hhi = np.sum(values**2)

        # Number of effective factors
        n_eff = 1 / hhi if hhi > 0 else 0

        return {
            "factor_attribution": sorted_attribution,
            "risk_concentration_hhi": hhi,
            "effective_factors": n_eff,
            "dominant_factor": (
                max(attribution.items(), key=lambda x: abs(x[1]))
                if attribution
                else None
            ),
        }


# Predefined Factor Construction Functions


def construct_momentum_factor(
    returns_df: pd.DataFrame, lookback_days: int = 252, skip_days: int = 21
) -> pd.Series:
    """
    Construct momentum factor (past returns excluding most recent month)

    This is the classic '12-1 month' momentum factor
    """
    if len(returns_df) < lookback_days:
        lookback_days = len(returns_df)

    # Cumulative return over lookback period
    long_term = (1 + returns_df).rolling(lookback_days).prod() - 1

    # Subtract recent month
    if skip_days < len(returns_df):
        recent = (1 + returns_df).rolling(skip_days).prod() - 1
        momentum = (1 + long_term) / (1 + recent) - 1
    else:
        momentum = long_term

    return (
        momentum.iloc[-1]
        if len(momentum) > 0
        else pd.Series(0, index=returns_df.columns)
    )


def construct_value_factor(
    prices_df: pd.DataFrame, fundamentals: Optional[Dict[str, float]] = None
) -> pd.Series:
    """
    Construct value factor

    If fundamentals provided, use P/E or P/B ratios
    Otherwise use mean reversion signal (low recent returns = high value)
    """
    if fundamentals:
        # Use inverse of P/E (earnings yield)
        value_scores = pd.Series(
            {
                asset: 1 / pe if pe > 0 else 0
                for asset, pe in fundamentals.items()
            }
        )
    else:
        # Proxy: long-term underperformance
        recent_returns = prices_df.pct_change(63).iloc[-1]  # 3-month returns
        value_scores = -recent_returns  # Low returns = high value

    return value_scores


def construct_size_factor(market_caps: Dict[str, float]) -> pd.Series:
    """Construct size factor (log market cap)"""
    return pd.Series(
        {asset: np.log(cap) for asset, cap in market_caps.items()}
    )


def construct_volatility_factor(
    returns_df: pd.DataFrame, lookback_days: int = 63
) -> pd.Series:
    """Construct low-volatility factor (inverse of realized volatility)"""
    volatility = returns_df.rolling(lookback_days).std() * np.sqrt(252)
    low_vol = -volatility.iloc[-1]  # Negative volatility = low vol factor
    return low_vol


def construct_quality_factor(
    returns_df: pd.DataFrame, profitability: Optional[Dict[str, float]] = None
) -> pd.Series:
    """
    Construct quality factor

    Combines profitability, low leverage, and earnings stability
    """
    if profitability:
        quality = pd.Series(profitability)
    else:
        # Proxy: consistent positive returns
        positive_days = (returns_df > 0).rolling(252).mean()
        return_stability = 1 / (returns_df.rolling(252).std() + 1e-6)
        quality = positive_days.iloc[-1] * return_stability.iloc[-1]

    return quality


# Example usage
if __name__ == "__main__":
    # Generate sample data
    np.random.seed(42)
    dates = pd.date_range(start="2023-01-01", end="2023-12-31", freq="D")
    assets = ["BTC", "ETH", "ADA", "SOL", "DOT"]

    # Correlated returns
    correlation = 0.7
    returns = np.random.multivariate_normal(
        mean=[0.001] * 5,
        cov=np.eye(5) * 0.02**2
        + (np.ones((5, 5)) - np.eye(5)) * 0.01**2 * correlation,
        size=len(dates),
    )

    returns_df = pd.DataFrame(returns, index=dates, columns=assets)

    # Factor extraction
    print("=== Factor Extraction ===")
    extractor = FactorExtractor(n_factors=3, method="pca")
    factor_returns = extractor.fit(returns_df)
    print(f"\nFactor returns shape: {factor_returns.shape}")
    print(f"Explained variance: {extractor.explained_variance_ratio}")

    # Factor loadings
    loadings = extractor.get_factor_loadings(returns_df)
    print(f"\nFactor loadings:\n{loadings}")

    # Factor regression
    print("\n=== Factor Regression ===")
    regression = FactorRegression(factor_returns)
    exposures = regression.regress_all_assets(returns_df)
    print(
        f"\nSample exposures for BTC:\n{exposures[exposures['asset'] == 'BTC']}"
    )

    # Market-neutral portfolio
    print("\n=== Market-Neutral Portfolio ===")
    strategy = MarketNeutralStrategy(
        target_exposure=0.0, max_gross_exposure=2.0
    )

    portfolio = strategy.construct_portfolio(
        returns_df=returns_df, factor_exposures=loadings
    )

    print(f"Long positions: {portfolio.long_weights}")
    print(f"Short positions: {portfolio.short_weights}")
    print(f"Net exposure: {portfolio.net_exposure:.4f}")
    print(f"Gross exposure: {portfolio.gross_exposure:.4f}")
    print(f"Factor neutrality: {portfolio.factor_neutrality}")

    # Backtest
    backtest_results = strategy.backtest_portfolio(portfolio, returns_df)
    print("\nBacktest results:")
    print(f"Total return: {backtest_results['returns'].sum():.2%}")
    print(
        f"Sharpe ratio: {backtest_results['returns'].mean() / backtest_results['returns'].std() * np.sqrt(252):.2f}"
    )
    print(
        f"Max drawdown: {(backtest_results['cumulative'] / backtest_results['cumulative'].cummax() - 1).min():.2%}"
    )

    # Risk attribution
    print("\n=== Risk Attribution ===")
    factor_cov = factor_returns.cov() * 252
    attribution = RiskAttribution(loadings, factor_cov)

    all_weights = {**portfolio.long_weights, **portfolio.short_weights}
    risk_report = attribution.get_risk_report(all_weights)
    print(f"\nRisk attribution: {risk_report['factor_attribution']}")
    print(f"Effective factors: {risk_report['effective_factors']:.2f}")
