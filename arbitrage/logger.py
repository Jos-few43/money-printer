import csv
import os
import logging
from dataclasses import asdict
from arbitrage.price_fetcher import ArbOpportunity

logger = logging.getLogger(__name__)

CSV_FIELDS = [
    "timestamp", "type", "route", "spread_pct",
    "net_profit_pct", "volume_usd", "exchange_a", "exchange_b",
]


class OpportunityLogger:
    def __init__(self, csv_path: str = "user_data/arb-opportunities.csv"):
        self.csv_path = csv_path
        self._header_written = os.path.exists(csv_path)

    def log(self, opp: ArbOpportunity) -> None:
        write_header = not self._header_written
        with open(self.csv_path, "a", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=CSV_FIELDS)
            if write_header:
                writer.writeheader()
                self._header_written = True
            writer.writerow(asdict(opp))

        logger.info(
            "ARB %s | %s | net=%.3f%% | vol=$%.0f",
            opp.type, opp.route, opp.net_profit_pct, opp.volume_usd,
        )
