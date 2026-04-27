import csv
import os
import logging
from dataclasses import asdict
from arbitrage.price_fetcher import ArbOpportunity

logger = logging.getLogger(__name__)

CSV_FIELDS = [
    "timestamp",
    "type",
    "route",
    "spread_pct",
    "net_profit_pct",
    "volume_usd",
    "exchange_a",
    "exchange_b",
    "llm_commentary",
]


class OpportunityLogger:
    def __init__(
        self,
        csv_path: str = "user_data/arb-opportunities.csv",
        enable_llm: bool = False,
    ):
        self.csv_path = csv_path
        self._header_written = os.path.exists(csv_path)
        self._llm_client = None
        self._enable_llm = enable_llm

        if enable_llm:
            try:
                from arbitrage.llm_client import (
                    generate_commentary,
                    health_check,
                )

                if health_check():
                    self._llm_client = generate_commentary
                    logger.info("LLM commentary enabled")
                else:
                    logger.warning(
                        "LLM server unavailable, disabling commentary"
                    )
            except ImportError:
                logger.warning(
                    "llm_client not available, disabling LLM commentary"
                )

    def log(self, opp: ArbOpportunity) -> None:
        # Generate LLM commentary if enabled and available
        commentary = ""
        if (
            self._llm_client and opp.net_profit_pct > 0.1
        ):  # Only for significant opportunities
            try:
                result = self._llm_client(opp)
                if result.success and result.content:
                    commentary = result.content
            except Exception as e:
                logger.debug("LLM commentary failed: %s", e)

        write_header = not self._header_written
        row_data = asdict(opp)
        row_data["llm_commentary"] = commentary

        with open(self.csv_path, "a", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=CSV_FIELDS)
            if write_header:
                writer.writeheader()
                self._header_written = True
            writer.writerow(row_data)

        logger.info(
            "ARB %s | %s | net=%.3f%% | vol=$%.0f",
            opp.type,
            opp.route,
            opp.net_profit_pct,
            opp.volume_usd,
        )

        if commentary:
            logger.info("  📝 LLM: %s", commentary[:100])
