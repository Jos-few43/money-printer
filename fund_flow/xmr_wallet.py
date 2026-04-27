"""Monero wallet RPC client for the agentic XMR wallet."""

import logging
import os

import requests
from requests.auth import HTTPDigestAuth

from .config import PROJECT_ROOT

logger = logging.getLogger(__name__)

PICONERO = 10**12


class XMRWalletError(Exception):
    pass


class XMRWalletClient:
    """Thin wrapper around monero-wallet-rpc JSON-RPC API."""

    def __init__(
        self,
        host: str = "127.0.0.1",
        port: int = 18083,
        user: str = "",
        password: str = "",
    ):
        self.url = f"http://{host}:{port}/json_rpc"

        if not user or not password:
            self._load_env()
            user = user or os.environ.get("XMR_RPC_USER", "")
            password = password or os.environ.get("XMR_RPC_PASS", "")

        self.auth = HTTPDigestAuth(user, password) if user else None

    def _load_env(self):
        env_path = os.path.join(PROJECT_ROOT, ".env")
        if os.path.exists(env_path):
            with open(env_path) as f:
                for line in f:
                    line = line.strip()
                    if line and not line.startswith("#") and "=" in line:
                        key, _, value = line.partition("=")
                        os.environ.setdefault(key.strip(), value.strip())

    def _rpc(self, method: str, params: dict | None = None) -> dict:
        payload = {
            "jsonrpc": "2.0",
            "id": "0",
            "method": method,
        }
        if params:
            payload["params"] = params

        try:
            resp = requests.post(
                self.url, json=payload, auth=self.auth, timeout=30
            )
            resp.raise_for_status()
        except requests.ConnectionError:
            raise XMRWalletError(
                "Cannot connect to monero-wallet-rpc. "
                "Start it with: bash scripts/run-xmr-wallet.sh start"
            )
        except requests.RequestException as e:
            raise XMRWalletError(f"RPC request failed: {e}")

        data = resp.json()
        if "error" in data:
            err = data["error"]
            raise XMRWalletError(
                f"RPC error {err.get('code')}: {err.get('message')}"
            )
        return data.get("result", {})

    def get_balance(self) -> dict:
        """Get wallet balance.

        Returns: {
            "balance": int (piconero),
            "unlocked_balance": int (piconero),
            "balance_xmr": float,
            "unlocked_xmr": float,
        }
        """
        result = self._rpc("get_balance", {"account_index": 0})
        balance = result.get("balance", 0)
        unlocked = result.get("unlocked_balance", 0)
        return {
            "balance": balance,
            "unlocked_balance": unlocked,
            "balance_xmr": balance / PICONERO,
            "unlocked_xmr": unlocked / PICONERO,
        }

    def get_address(self) -> str:
        """Get primary wallet address."""
        result = self._rpc("get_address", {"account_index": 0})
        return result.get("address", "")

    def get_height(self) -> int:
        """Get current wallet sync height."""
        result = self._rpc("get_height")
        return result.get("height", 0)

    def transfer(
        self,
        address: str,
        amount_xmr: float,
        priority: int = 1,
    ) -> dict:
        """Send XMR to an address.

        Args:
            address: Destination Monero address
            amount_xmr: Amount in XMR (not piconero)
            priority: 0=default, 1=low, 2=medium, 3=high

        Returns: {"tx_hash": str, "fee": int (piconero), "amount": int (piconero)}
        """
        amount_pico = int(amount_xmr * PICONERO)
        result = self._rpc(
            "transfer",
            {
                "destinations": [{"amount": amount_pico, "address": address}],
                "priority": priority,
                "get_tx_key": True,
                "get_tx_hex": False,
            },
        )
        return {
            "tx_hash": result.get("tx_hash", ""),
            "tx_key": result.get("tx_key", ""),
            "fee": result.get("fee", 0),
            "amount": amount_pico,
        }

    def get_transfers(self, in_: bool = True, out: bool = True) -> list:
        """Get transfer history."""
        params = {"in": in_, "out": out}
        result = self._rpc("get_transfers", params)
        transfers = []
        for direction in ("in", "out"):
            for tx in result.get(direction, []):
                transfers.append(
                    {
                        "direction": direction,
                        "tx_hash": tx.get("txid", ""),
                        "amount_xmr": tx.get("amount", 0) / PICONERO,
                        "fee_xmr": tx.get("fee", 0) / PICONERO,
                        "height": tx.get("height", 0),
                        "timestamp": tx.get("timestamp", 0),
                        "confirmations": tx.get("confirmations", 0),
                    }
                )
        return sorted(transfers, key=lambda t: t["timestamp"], reverse=True)

    def is_available(self) -> bool:
        """Check if wallet RPC is reachable."""
        try:
            self.get_height()
            return True
        except XMRWalletError:
            return False
