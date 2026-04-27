import json
import logging
import sys
import os
from pandas import DataFrame

from freqtrade.strategy import (
    IStrategy,
    DecimalParameter,
    IntParameter,
)

# Add project root to path for arbitrage module
_project_root = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "../..")
)
if _project_root not in sys.path:
    sys.path.insert(0, _project_root)

from arbitrage.price_fetcher import PriceFetcher
from arbitrage.logger import OpportunityLogger

logger = logging.getLogger(__name__)


class ArbitrageStrategy(IStrategy):
    """
    Cross-exchange and cross-venue arbitrage monitor.

    Runs on 1m candles. Each candle, fetches tickers from all configured
    CEX and DEX venues, then scans for fee-adjusted profitable spreads.

    CEX venues: binanceus, bybit, kraken (via CCXT)
    DEX venues: jupiter_sol, uniswap_eth, uniswap_base (via direct SDK)

    DEX venues are enabled when config/dex/rpc-endpoints.json exists and
    has non-empty RPC URLs. Otherwise, falls back to CEX-only mode.

    NOTE: This strategy is for MONITORING arbitrage opportunities only.
    See docs/plans/2026-03-19-dex-arbitrage-design.md for full design.
    """

    INTERFACE_VERSION = 3
    timeframe = "5m"
    can_short = False

    minimal_roi = {"0": 0.01, "60": 0}
    stoploss = -0.02
    trailing_stop = False

    process_only_new_candles = True
    use_exit_signal = True
    startup_candle_count = 0

    # Hyperopt parameters
    min_spread_pct = DecimalParameter(
        0.1, 1.0, default=0.3, decimals=2, space="buy"
    )
    min_volume_usd = IntParameter(1000, 100000, default=10000, space="buy")
    slippage_pct = DecimalParameter(
        0.01, 0.2, default=0.05, decimals=2, space="buy"
    )
    trade_size_usd = IntParameter(500, 50000, default=1000, space="buy")

    MONITOR_EXCHANGES = ["binanceus", "kraken", "coinbase"]
    DEX_CHAINS = ["solana", "ethereum", "base"]

    def __init__(self, config: dict) -> None:
        super().__init__(config)

        cex_fetcher = PriceFetcher(
            exchanges=self.MONITOR_EXCHANGES,
            slippage_pct=self.slippage_pct.value,
        )

        csv_path = os.path.join(
            config.get("user_data_dir", "user_data"),
            "arb-opportunities.csv",
        )
        self.opp_logger = OpportunityLogger(csv_path=csv_path)
        self._last_opportunities: list = []

        # Try to load DEX config for unified monitoring
        dex_config_path = os.path.join(
            _project_root, "config", "dex", "rpc-endpoints.json"
        )
        self._use_unified = False

        if os.path.exists(dex_config_path):
            try:
                with open(dex_config_path) as f:
                    rpc_config = json.load(f)

                from arbitrage.dex_price_fetcher import DexPriceFetcher
                from arbitrage.unified_fetcher import UnifiedPriceFetcher

                enabled_chains = []
                for chain in self.DEX_CHAINS:
                    if chain == "solana":
                        enabled_chains.append(chain)
                    elif rpc_config.get(chain, {}).get("rpc_url"):
                        enabled_chains.append(chain)

                if enabled_chains:
                    dex_fetcher = DexPriceFetcher(
                        chains=enabled_chains, rpc_config=rpc_config
                    )
                    self.unified_fetcher = UnifiedPriceFetcher(
                        cex_fetcher=cex_fetcher,
                        dex_fetcher=dex_fetcher,
                        slippage_pct=self.slippage_pct.value,
                    )
                    self._use_unified = True
                    logger.info(
                        "DEX monitoring enabled for chains: %s", enabled_chains
                    )
                else:
                    self.price_fetcher = cex_fetcher
                    logger.info("No DEX chains configured — CEX-only mode")
            except Exception as e:
                logger.warning(
                    "Failed to initialize DEX fetchers: %s — CEX-only mode", e
                )
                self.price_fetcher = cex_fetcher
        else:
            self.price_fetcher = cex_fetcher
            logger.info("No DEX config found — CEX-only mode")

    def informative_pairs(self):
        return []

    def populate_indicators(
        self, dataframe: DataFrame, metadata: dict
    ) -> DataFrame:
        pairs = self.dp.current_whitelist() if self.dp else [metadata["pair"]]

        if self._use_unified:
            tickers = self.unified_fetcher.fetch_all_tickers(pairs)
            all_opps = self.unified_fetcher.get_all_spreads(
                tickers,
                min_volume_usd=self.min_volume_usd.value,
                trade_size_usd=self.trade_size_usd.value,
            )
        else:
            tickers = self.price_fetcher.fetch_all_tickers(pairs)

            all_opps = self.price_fetcher.get_cross_exchange_spreads(
                tickers, min_volume_usd=self.min_volume_usd.value
            )

            for exchange_name, ex_tickers in tickers.items():
                tri = self.price_fetcher.get_triangular_opportunities(
                    ex_tickers,
                    exchange_name,
                    min_volume_usd=self.min_volume_usd.value,
                )
                all_opps.extend(tri)

        for opp in all_opps:
            self.opp_logger.log(opp)

        self._last_opportunities = all_opps

        dataframe["arb_best_net_pct"] = 0.0
        if all_opps:
            best = max(o.net_profit_pct for o in all_opps)
            dataframe.loc[dataframe.index[-1], "arb_best_net_pct"] = best

        return dataframe

    def populate_entry_trend(
        self, dataframe: DataFrame, metadata: dict
    ) -> DataFrame:
        min_spread = self.min_spread_pct.value

        dataframe.loc[
            (dataframe["arb_best_net_pct"] >= min_spread)
            & (dataframe["volume"] > 0),
            ["enter_long", "enter_tag"],
        ] = (1, self._get_entry_tag())

        return dataframe

    def populate_exit_trend(
        self, dataframe: DataFrame, metadata: dict
    ) -> DataFrame:
        return dataframe

    def _get_entry_tag(self) -> str:
        if not self._last_opportunities:
            return "arb_unknown"
        best = self._last_opportunities[0]
        return (
            f"arb_{best.type}_{best.route.replace('/', '_').replace(':', '_')}"
        )
