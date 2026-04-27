"""Cosmos chain staking integration."""

import requests
from decimal import Decimal
from typing import List, Dict
from datetime import datetime
import logging

from wallet_integration.models import StakingPosition


class CosmosStaking:
    """Cosmos (ATOM) staking via Cosmostation API."""

    BASE_URL = "https://api.cosmostation.io/v1"

    def __init__(self):
        self.logger = logging.getLogger(__name__)

    def get_staking_positions(self, address: str) -> List[StakingPosition]:
        """Get ATOM staking delegations."""
        positions = []

        try:
            # Get delegations
            delegations = self._get_delegations(address)

            for delegation in delegations:
                validator = delegation.get("validator_address", "")
                amount = Decimal(str(delegation.get("shares", 0))) / Decimal(
                    1000000
                )

                # Get validator info for APY
                validator_info = self._get_validator_info(validator)
                apy = validator_info.get("apr", 0) * 100

                # Calculate rewards
                rewards = self._get_rewards(address, validator)

                # Calculate USD value (approximate)
                atom_price = self._get_atom_price()
                usd_value = float(amount) * atom_price

                positions.append(
                    StakingPosition(
                        asset="ATOM",
                        chain="cosmos",
                        validator=validator,
                        amount=amount,
                        rewards_apy=apy,
                        rewards_accrued=Decimal(str(rewards)),
                        usd_value=usd_value,
                        last_updated=datetime.utcnow(),
                    )
                )

        except Exception as e:
            self.logger.error(f"Error fetching Cosmos positions: {e}")

        return positions

    def _get_delegations(self, address: str) -> List[Dict]:
        """Get delegation list from Cosmostation."""
        url = f"{self.BASE_URL}/account/delegations/{address}"
        try:
            response = requests.get(url, timeout=30)
            response.raise_for_status()
            return response.json()
        except requests.exceptions.RequestException as e:
            self.logger.error(f"Cosmos API error: {e}")
            return []

    def _get_validator_info(self, validator_address: str) -> Dict:
        """Get validator details including APR."""
        url = f"{self.BASE_URL}/staking/validator/{validator_address}"
        try:
            response = requests.get(url, timeout=30)
            response.raise_for_status()
            data = response.json()
            return {
                "apr": data.get("apr", 0),
                "commission": data.get("commission", 0),
                "moniker": data.get("moniker", "Unknown"),
            }
        except requests.exceptions.RequestException:
            return {"apr": 0, "commission": 0, "moniker": "Unknown"}

    def _get_rewards(self, address: str, validator: str) -> float:
        """Get accrued rewards for a validator."""
        url = f"{self.BASE_URL}/account/rewards/{address}"
        try:
            response = requests.get(url, timeout=30)
            response.raise_for_status()
            rewards = response.json()

            for reward in rewards:
                if reward.get("validator_address") == validator:
                    return float(reward.get("amount", 0)) / 1000000

            return 0.0
        except requests.exceptions.RequestException:
            return 0.0

    def _get_atom_price(self) -> float:
        """Get current ATOM price in USD."""
        try:
            response = requests.get(
                "https://api.coingecko.com/api/v3/simple/price?ids=cosmos&vs_currencies=usd",
                timeout=10,
            )
            data = response.json()
            return data.get("cosmos", {}).get("usd", 0)
        except:
            return 0

    def get_top_validators(self, limit: int = 10) -> List[Dict]:
        """Get top validators by APY."""
        url = f"{self.BASE_URL}/staking/validators"
        try:
            response = requests.get(url, timeout=30)
            validators = response.json()

            # Sort by APR
            sorted_validators = sorted(
                validators, key=lambda x: x.get("apr", 0), reverse=True
            )

            return [
                {
                    "address": v.get("operator_address"),
                    "moniker": v.get("moniker"),
                    "apr": v.get("apr", 0) * 100,
                    "commission": v.get("commission", 0) * 100,
                }
                for v in sorted_validators[:limit]
            ]
        except Exception as e:
            self.logger.error(f"Error fetching validators: {e}")
            return []
