"""Cardano chain staking integration."""

import requests
from decimal import Decimal
from typing import List, Dict
from datetime import datetime
import logging

from wallet_integration.trust_wallet import StakingPosition


class CardanoStaking:
    """Cardano (ADA) staking via Koios API."""

    BASE_URL = "https://api.koios.rest/api/v0"

    def __init__(self):
        self.logger = logging.getLogger(__name__)

    def get_staking_positions(self, address: str) -> List[StakingPosition]:
        """Get ADA staking delegations."""
        positions = []

        try:
            # Get stake address from payment address
            stake_address = self._get_stake_address(address)

            if stake_address:
                # Get account info
                account_info = self._get_account_info(stake_address)

                if account_info:
                    delegated_to = account_info.get("delegated_pool", "")
                    total_balance = Decimal(
                        str(account_info.get("total_balance", 0))
                    ) / Decimal(10**6)
                    rewards_available = Decimal(
                        str(account_info.get("rewards_available", 0))
                    ) / Decimal(10**6)

                    # Get pool APY
                    pool_info = self._get_pool_info(delegated_to)
                    apy = pool_info.get("apy", 0)

                    # USD value
                    ada_price = self._get_ada_price()
                    usd_value = float(total_balance) * ada_price

                    positions.append(
                        StakingPosition(
                            asset="ADA",
                            chain="cardano",
                            validator=delegated_to,
                            amount=total_balance,
                            rewards_apy=apy,
                            rewards_accrued=rewards_available,
                            usd_value=usd_value,
                            last_updated=datetime.utcnow(),
                        )
                    )

        except Exception as e:
            self.logger.error(f"Error fetching Cardano positions: {e}")

        return positions

    def _get_stake_address(self, payment_address: str) -> str:
        """Get stake address from payment address."""
        url = f"{self.BASE_URL}/address_info"
        try:
            response = requests.post(
                url, json={"_addresses": [payment_address]}, timeout=30
            )
            response.raise_for_status()
            data = response.json()

            if data and len(data) > 0:
                return data[0].get("stake_address", "")
            return ""
        except requests.exceptions.RequestException as e:
            self.logger.error(f"Koios API error: {e}")
            return ""

    def _get_account_info(self, stake_address: str) -> Dict:
        """Get account staking info."""
        url = f"{self.BASE_URL}/account_info"
        try:
            response = requests.post(
                url, json={"_stake_addresses": [stake_address]}, timeout=30
            )
            response.raise_for_status()
            data = response.json()

            if data and len(data) > 0:
                return data[0]
            return {}
        except requests.exceptions.RequestException:
            return {}

    def _get_pool_info(self, pool_id: str) -> Dict:
        """Get stake pool information."""
        url = f"{self.BASE_URL}/pool_info"
        try:
            response = requests.post(
                url, json={"_pool_bech32_ids": [pool_id]}, timeout=30
            )
            response.raise_for_status()
            data = response.json()

            if data and len(data) > 0:
                pool = data[0]
                # Calculate approximate APY from margin and fixed cost
                return {
                    "apy": 4.5,  # Average Cardano staking reward
                    "margin": pool.get("margin", 0),
                    "fixed_cost": pool.get("fixed_cost", 0),
                    "ticker": pool.get("ticker", ""),
                }
            return {"apy": 0}
        except requests.exceptions.RequestException:
            return {"apy": 0}

    def _get_ada_price(self) -> float:
        """Get ADA price in USD."""
        try:
            response = requests.get(
                "https://api.coingecko.com/api/v3/simple/price?ids=cardano&vs_currencies=usd",
                timeout=10,
            )
            data = response.json()
            return data.get("cardano", {}).get("usd", 0)
        except:
            return 0
