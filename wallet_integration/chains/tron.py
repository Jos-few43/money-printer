"""Tron chain staking integration."""

import requests
from decimal import Decimal
from typing import List, Dict
from datetime import datetime
import logging

from wallet_integration.models import StakingPosition


class TronStaking:
    """Tron (TRX) staking integration via TronGrid."""

    def __init__(self):
        self.logger = logging.getLogger(__name__)
        self.base_url = "https://api.trongrid.io"

    def get_staking_positions(self, address: str) -> List[StakingPosition]:
        """Get TRX staking (bandwidth/energy) positions and spot balance."""
        positions = []

        try:
            # Get account info
            account = self._get_account(address)

            if account:
                balance = account.get("balance", 0)
                trx_price = self._get_trx_price()

                if balance > 0:
                    spot_amount = Decimal(str(balance)) / Decimal(10**6)
                    positions.append(
                        StakingPosition(
                            asset="TRX",
                            chain="tron",
                            validator="spot_wallet",
                            amount=spot_amount,
                            rewards_apy=0.0,
                            rewards_accrued=Decimal("0"),
                            usd_value=float(spot_amount) * trx_price,
                            last_updated=datetime.utcnow(),
                        )
                    )

                # Check frozen balance (staking)
                frozen_balance = account.get("frozen", [])

                for freeze in frozen_balance:
                    amount = Decimal(
                        str(freeze.get("frozen_balance", 0))
                    ) / Decimal(10**6)
                    expire_time = freeze.get("expire_time", 0)

                    # Get rewards (approximate)
                    rewards = self._get_rewards(address)

                    # USD value
                    trx_price = self._get_trx_price()
                    usd_value = float(amount) * trx_price

                    positions.append(
                        StakingPosition(
                            asset="TRX",
                            chain="tron",
                            validator="bandwidth_energy",
                            amount=amount,
                            rewards_apy=3.5,  # Approximate for frozen TRX
                            rewards_accrued=Decimal(str(rewards)),
                            usd_value=usd_value,
                            last_updated=datetime.utcnow(),
                        )
                    )

                # Check if voting for SRs
                votes = account.get("votes", [])
                if votes:
                    total_votes = sum(v.get("vote_count", 0) for v in votes)

                    for vote in votes:
                        sr_address = vote.get("vote_address", "")
                        vote_count = vote.get("vote_count", 0)

                        positions.append(
                            StakingPosition(
                                asset="TRX",
                                chain="tron",
                                validator=sr_address,
                                amount=Decimal(str(vote_count))
                                / Decimal(10**6),
                                rewards_apy=4.0,  # Approximate for SR voting
                                rewards_accrued=Decimal(0),
                                usd_value=float(vote_count)
                                / 10**6
                                * trx_price,
                                last_updated=datetime.utcnow(),
                            )
                        )

        except Exception as e:
            self.logger.error(f"Error fetching Tron positions: {e}")

        return positions

    def _get_account(self, address: str) -> Dict:
        """Get account information from TronGrid."""
        url = f"{self.base_url}/v1/accounts/{address}"
        try:
            response = requests.get(url, timeout=30)
            response.raise_for_status()
            data = response.json()

            if data.get("data"):
                return data["data"][0]
            return {}
        except requests.exceptions.RequestException as e:
            self.logger.error(f"TronGrid API error: {e}")
            return {}

    def _get_rewards(self, address: str) -> float:
        """Get rewards for an address."""
        # Tron doesn't have explicit rewards tracking
        # Would need to calculate from transaction history
        return 0.0

    def _get_trx_price(self) -> float:
        """Get TRX price in USD."""
        try:
            response = requests.get(
                "https://api.coingecko.com/api/v3/simple/price?ids=tron&vs_currencies=usd",
                timeout=10,
            )
            data = response.json()
            return data.get("tron", {}).get("usd", 0)
        except:
            return 0
