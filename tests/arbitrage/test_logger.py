import os
import csv
import tempfile
from arbitrage.price_fetcher import ArbOpportunity
from arbitrage.logger import OpportunityLogger


class TestOpportunityLogger:
    def _sample_opp(self):
        return ArbOpportunity(
            timestamp=1710000000.0,
            type="cross",
            route="BTC/USDT:binanceus->bybit",
            spread_pct=0.5,
            net_profit_pct=0.2,
            volume_usd=50000,
            exchange_a="binanceus",
            exchange_b="bybit",
        )

    def test_writes_csv_header_on_first_call(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            csv_path = os.path.join(tmpdir, "arb.csv")
            opp_logger = OpportunityLogger(csv_path=csv_path)
            opp_logger.log(self._sample_opp())

            with open(csv_path) as f:
                reader = csv.reader(f)
                header = next(reader)
                assert "timestamp" in header
                assert "net_profit_pct" in header

    def test_appends_rows(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            csv_path = os.path.join(tmpdir, "arb.csv")
            opp_logger = OpportunityLogger(csv_path=csv_path)
            opp_logger.log(self._sample_opp())
            opp_logger.log(self._sample_opp())

            with open(csv_path) as f:
                lines = f.readlines()
                assert len(lines) == 3  # header + 2 rows
