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
_project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "../.."))
if _project_root not in sys.path:
    sys.path.insert(0, _project_root)

from arbitrage.price_fetcher import PriceFetcher
from arbitrage.logger import OpportunityLogger

logger = logging.getLogger(__name__)


class ArbitrageStrategy(IStrategy):
    """
    Cross-exchange and triangular arbitrage monitor.

    Runs on 1m candles. Each candle, fetches tickers from all configured exchanges
    via CCXT and scans for fee-adjusted profitable spreads.

    NOTE: This strategy is for MONITORING arbitrage opportunities only.
    It logs opportunities to CSV and signals entries for tracking purposes.
    See docs/plans/2026-03-18-arbitrage-tracker-design.md for full design.

    Approach B fallback: If 1m polling misses too many opportunities, migrate
    to a standalone daemon polling every 5-10s (arbitrage/daemon.py).
    """

    INTERFACE_VERSION = 3
    timeframe = "1m"
    can_short = False

    minimal_roi = {"0": 0.01, "60": 0}
    stoploss = -0.02
    trailing_stop = False

    process_only_new_candles = True
    use_exit_signal = True
    startup_candle_count = 0

    # Hyperopt parameters
    min_spread_pct = DecimalParameter(0.1, 1.0, default=0.3, decimals=2, space="buy")
    min_volume_usd = IntParameter(1000, 100000, default=10000, space="buy")
    slippage_pct = DecimalParameter(0.01, 0.2, default=0.05, decimals=2, space="buy")

    MONITOR_EXCHANGES = ["binanceus", "bybit", "kraken"]

    def __init__(self, config: dict) -> None:
        super().__init__(config)
        self.price_fetcher = PriceFetcher(
            exchanges=self.MONITOR_EXCHANGES,
            slippage_pct=self.slippage_pct.value,
        )
        csv_path = os.path.join(
            config.get("user_data_dir", "user_data"),
            "arb-opportunities.csv",
        )
        self.opp_logger = OpportunityLogger(csv_path=csv_path)
        self._last_opportunities: list = []

    def informative_pairs(self):
        return []

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        pairs = self.dp.current_whitelist() if self.dp else [metadata["pair"]]

        tickers = self.price_fetcher.fetch_all_tickers(pairs)

        # Cross-exchange opportunities
        cross_opps = self.price_fetcher.get_cross_exchange_spreads(
            tickers, min_volume_usd=self.min_volume_usd.value
        )

        # Triangular opportunities (on each exchange that has tickers)
        tri_opps = []
        for exchange_name, ex_tickers in tickers.items():
            tri = self.price_fetcher.get_triangular_opportunities(
                ex_tickers, exchange_name, min_volume_usd=self.min_volume_usd.value
            )
            tri_opps.extend(tri)

        all_opps = cross_opps + tri_opps
        for opp in all_opps:
            self.opp_logger.log(opp)

        self._last_opportunities = all_opps

        dataframe["arb_best_net_pct"] = 0.0
        if all_opps:
            best = max(o.net_profit_pct for o in all_opps)
            dataframe.loc[dataframe.index[-1], "arb_best_net_pct"] = best

        return dataframe

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        min_spread = self.min_spread_pct.value

        dataframe.loc[
            (dataframe["arb_best_net_pct"] >= min_spread) &
            (dataframe["volume"] > 0),
            ["enter_long", "enter_tag"],
        ] = (1, self._get_entry_tag())

        return dataframe

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        return dataframe

    def _get_entry_tag(self) -> str:
        if not self._last_opportunities:
            return "arb_unknown"
        best = self._last_opportunities[0]
        return f"arb_{best.type}_{best.route.replace('/', '_').replace(':', '_')}"
