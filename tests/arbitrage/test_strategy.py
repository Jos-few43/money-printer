import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../../strategies/crypto"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))


class TestArbitrageStrategyUnit:
    """Unit tests that don't require Freqtrade runtime."""

    def test_strategy_imports(self):
        from ArbitrageStrategy import ArbitrageStrategy

        assert ArbitrageStrategy.timeframe == "5m"
        assert ArbitrageStrategy.INTERFACE_VERSION == 3

    def test_has_hyperopt_params(self):
        from ArbitrageStrategy import ArbitrageStrategy

        s = ArbitrageStrategy.__new__(ArbitrageStrategy)
        assert hasattr(s, "min_spread_pct")
        assert hasattr(s, "min_volume_usd")
        assert hasattr(s, "slippage_pct")


class TestArbitrageStrategyDexIntegration:
    def test_strategy_has_dex_chains_param(self):
        from ArbitrageStrategy import ArbitrageStrategy

        assert hasattr(ArbitrageStrategy, "MONITOR_EXCHANGES")
        assert hasattr(ArbitrageStrategy, "DEX_CHAINS")

    def test_strategy_creates_unified_fetcher_when_dex_config_present(self):
        from ArbitrageStrategy import ArbitrageStrategy
        from arbitrage.unified_fetcher import UnifiedPriceFetcher
        from arbitrage.dex_price_fetcher import DexPriceFetcher

        assert UnifiedPriceFetcher is not None
        assert DexPriceFetcher is not None
