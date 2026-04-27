"""Solana chain staking integration."""

import requests
from decimal import Decimal
from typing import List, Dict
from datetime import datetime
import logging

from wallet_integration.models import StakingPosition


class SolanaStaking:
    """Solana (SOL) staking via RPC and validator APIs."""

    RPC_URL = "https://api.mainnet-beta.solana.com"

    def __init__(self):
        self.logger = logging.getLogger(__name__)

    def get_staking_positions(self, address: str) -> List[StakingPosition]:
        """Get SOL stake accounts and spot balance."""
        positions = []

        try:
            # Get spot balance first
            spot_balance = self._get_spot_balance(address)
            sol_price = self._get_sol_price()

            if spot_balance > 0:
                positions.append(
                    StakingPosition(
                        asset="SOL",
                        chain="solana",
                        validator="spot_wallet",
                        amount=spot_balance,
                        rewards_apy=0.0,
                        rewards_accrued=Decimal("0"),
                        usd_value=float(spot_balance) * sol_price,
                        last_updated=datetime.utcnow(),
                    )
                )

            # Get stake accounts for wallet
            stake_accounts = self._get_stake_accounts(address)

            for account in stake_accounts:
                stake_pubkey = account.get("pubkey", "")
                account_data = account.get("account", {}).get("data", {})

                # Parse stake account data
                delegated = (
                    account_data.get("parsed", {})
                    .get("info", {})
                    .get("stake", {})
                    .get("delegation", {})
                )
                voter = delegated.get("voter", "")
                stake_amount = Decimal(
                    str(delegated.get("stake", 0))
                ) / Decimal(10**9)

                # Get validator APY
                validator_info = self._get_validator_info(voter)
                apy = validator_info.get("apy", 0)

                # Calculate rewards (would need historical data)
                rewards = 0

                # USD value
                sol_price = self._get_sol_price()
                usd_value = float(stake_amount) * sol_price

                positions.append(
                    StakingPosition(
                        asset="SOL",
                        chain="solana",
                        validator=voter,
                        amount=stake_amount,
                        rewards_apy=apy,
                        rewards_accrued=Decimal(str(rewards)),
                        usd_value=usd_value,
                        last_updated=datetime.utcnow(),
                    )
                )

        except Exception as e:
            self.logger.error(f"Error fetching Solana positions: {e}")

        return positions

    def _get_spot_balance(self, wallet_address: str) -> Decimal:
        payload = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "getBalance",
            "params": [wallet_address],
        }
        try:
            response = requests.post(self.RPC_URL, json=payload, timeout=30)
            response.raise_for_status()
            data = response.json()
            balance_lamports = data.get("result", {}).get("value", 0)
            return Decimal(str(balance_lamports)) / Decimal(10**9)
        except requests.exceptions.RequestException as e:
            self.logger.error(f"Failed to get SOL spot balance: {e}")
            return Decimal("0")

    def _get_stake_accounts(self, wallet_address: str) -> List[Dict]:
        """Get stake accounts for a wallet."""
        payload = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "getProgramAccounts",
            "params": [
                "Stake11111111111111111111111111111111111111",
                {
                    "encoding": "jsonParsed",
                    "filters": [
                        {"memcmp": {"offset": 12, "bytes": wallet_address}}
                    ],
                },
            ],
        }

        try:
            response = requests.post(self.RPC_URL, json=payload, timeout=30)
            response.raise_for_status()
            data = response.json()
            return data.get("result", [])
        except requests.exceptions.RequestException as e:
            self.logger.error(f"Solana RPC error: {e}")
            return []

    def _get_validator_info(self, vote_account: str) -> Dict:
        """Get validator information."""
        # Use Solana Beach or similar API for validator info
        url = f"https://api.solanabeach.io/v1/validator/{vote_account}"
        try:
            response = requests.get(url, timeout=30)
            response.raise_for_status()
            data = response.json()
            return {
                "apy": data.get("apy", 6.0),  # Default ~6% for Solana
                "commission": data.get("commission", 0),
                "name": data.get("name", "Unknown"),
            }
        except requests.exceptions.RequestException:
            # Return default if API fails
            return {"apy": 6.0, "commission": 0, "name": "Unknown"}

    def _get_sol_price(self) -> float:
        """Get SOL price in USD."""
        try:
            response = requests.get(
                "https://api.coingecko.com/api/v3/simple/price?ids=solana&vs_currencies=usd",
                timeout=10,
            )
            data = response.json()
            return data.get("solana", {}).get("usd", 0)
        except:
            return 0
