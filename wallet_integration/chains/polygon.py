"""Polygon chain staking integration."""

import requests
from decimal import Decimal
from typing import List, Dict
from datetime import datetime
import logging

from wallet_integration.models import StakingPosition


class PolygonStaking:
    """Polygon (MATIC) staking integration."""

    BASE_URL = "https://staking-api.polygon.technology/api/v1"

    def __init__(self):
        self.logger = logging.getLogger(__name__)

    def get_staking_positions(self, address: str) -> List[StakingPosition]:
        """Get MATIC staking positions."""
        positions = []

        try:
            # Get delegations
            delegations = self._get_delegations(address)

            for delegation in delegations:
                validator = delegation.get("validatorAddress", "")
                amount = Decimal(str(delegation.get("amount", 0))) / Decimal(
                    10**18
                )

                # Get validator APY
                validator_info = self._get_validator_info(validator)
                apy = validator_info.get("apy", 0)

                # Calculate rewards
                rewards = delegation.get("rewards", 0) / 10**18

                # USD value
                matic_price = self._get_matic_price()
                usd_value = float(amount) * matic_price

                positions.append(
                    StakingPosition(
                        asset="MATIC",
                        chain="polygon",
                        validator=validator,
                        amount=amount,
                        rewards_apy=apy,
                        rewards_accrued=Decimal(str(rewards)),
                        usd_value=usd_value,
                        last_updated=datetime.utcnow(),
                    )
                )

        except Exception as e:
            self.logger.error(f"Error fetching Polygon positions: {e}")

        return positions

    def _get_delegations(self, address: str) -> List[Dict]:
        """Get delegations for an address."""
        url = f"{self.BASE_URL}/delegations/{address}"
        try:
            response = requests.get(url, timeout=30)
            response.raise_for_status()
            return response.json().get("result", [])
        except requests.exceptions.RequestException as e:
            self.logger.error(f"Polygon API error: {e}")
            return []

    def _get_validator_info(self, validator_address: str) -> Dict:
        """Get validator details."""
        url = f"{self.BASE_URL}/validators/{validator_address}"
        try:
            response = requests.get(url, timeout=30)
            response.raise_for_status()
            data = response.json().get("result", {})
            return {
                "apy": data.get("apy", 0),
                "commission": data.get("commission", 0),
                "name": data.get("name", "Unknown"),
            }
        except requests.exceptions.RequestException:
            return {"apy": 0, "commission": 0, "name": "Unknown"}

    def _get_matic_price(self) -> float:
        """Get MATIC price in USD."""
        try:
            response = requests.get(
                "https://api.coingecko.com/api/v3/simple/price?ids=matic-network&vs_currencies=usd",
                timeout=10,
            )
            data = response.json()
            return data.get("matic-network", {}).get("usd", 0)
        except:
            return 0
