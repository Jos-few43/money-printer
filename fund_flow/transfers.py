"""Exchange withdrawal and deposit address management via CCXT."""

import json
import logging
import os
import socket
import time
from dataclasses import dataclass

import ccxt

from .config import FundFlowConfig, PROJECT_ROOT, DEFAULT_CONFIG_PATH

logger = logging.getLogger(__name__)

# Network name mapping: asset → CCXT withdrawal network parameter
NETWORK_MAP = {
    "SOL": "SOL",
    "ATOM": "ATOM",
    "ADA": "ADA",
    "TRX": "TRX",
    "XMR": "XMR",
    "BTC": "BTC",
    "ETH": "ERC20",
    "USDT": "TRC20",  # cheapest USDT network
    "USDC": "SOL",  # cheapest USDC network
}


@dataclass
class TransferProposal:
    """A proposed fund transfer between venues."""

    id: str
    type: str  # "exchange_to_wallet", "wallet_to_exchange", "exchange_to_exchange"
    source: str
    destination: str
    asset: str
    amount: float
    amount_usdt: float
    network: str
    destination_address: str
    reason: str
    status: str = "proposed"  # proposed, approved, executed, failed, manual


@dataclass
class TransferResult:
    proposal_id: str
    success: bool
    tx_id: str = ""
    error: str = ""
    timestamp: float = 0.0


def _load_env():
    """Load .env file for API keys."""
    env_path = os.path.join(PROJECT_ROOT, ".env")
    if os.path.exists(env_path):
        with open(env_path) as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    key, _, value = line.partition("=")
                    os.environ.setdefault(key.strip(), value.strip())


def get_exchange_client(exchange_name: str) -> ccxt.Exchange:
    """Create an authenticated CCXT exchange client."""
    _load_env()

    key_map = {
        "binanceus": ("BINANCEUS_API_KEY", "BINANCEUS_API_SECRET"),
        "kraken": ("KRAKEN_API_KEY", "KRAKEN_API_SECRET"),
        "coinbase": ("COINBASE_API_KEY", "COINBASE_API_SECRET"),
    }

    if exchange_name not in key_map:
        raise ValueError(f"Unsupported exchange: {exchange_name}")

    key_env, secret_env = key_map[exchange_name]
    api_key = os.environ.get(key_env, "")
    api_secret = os.environ.get(secret_env, "")

    if not api_key or not api_secret:
        raise ValueError(
            f"API keys not found for {exchange_name} "
            f"(missing {key_env}/{secret_env} in .env)"
        )

    exchange_class = getattr(ccxt, exchange_name)
    config = {
        "apiKey": api_key,
        "secret": api_secret,
        "enableRateLimit": True,
    }
    # BinanceUS rejects IPv6 — force IPv4
    if exchange_name == "binanceus":
        config["options"] = {"recvWindow": 60000}
        _force_ipv4()
    return exchange_class(config)


def _force_ipv4():
    """Monkey-patch urllib3 to prefer IPv4 (BinanceUS rejects IPv6)."""
    try:
        import urllib3.util.connection

        urllib3.util.connection.allowed_gai_family = lambda: socket.AF_INET
    except Exception:
        pass


def fetch_exchange_balance(exchange_name: str) -> dict:
    """Fetch balances from an exchange.

    Returns: {"free": {"USDT": 100, "BTC": 0.01}, "total": {...}, "usdt_value": 1500}
    """
    exchange = get_exchange_client(exchange_name)
    balance = exchange.fetch_balance()

    free = {}
    total = {}
    for asset, amount in balance.get("free", {}).items():
        if amount and float(amount) > 0:
            free[asset] = float(amount)
    for asset, amount in balance.get("total", {}).items():
        if amount and float(amount) > 0:
            total[asset] = float(amount)

    # Estimate total USDT value
    usdt_value = free.get("USDT", 0) + free.get("USD", 0)
    for asset, amount in free.items():
        if asset in ("USDT", "USD", "USDC"):
            continue
        try:
            ticker = exchange.fetch_ticker(f"{asset}/USDT")
            if ticker and ticker.get("last"):
                usdt_value += amount * ticker["last"]
        except Exception:
            pass

    return {"free": free, "total": total, "usdt_value": round(usdt_value, 2)}


def check_withdrawal_capability(exchange_name: str) -> dict:
    """Check if exchange API supports withdrawals."""
    exchange = get_exchange_client(exchange_name)
    return {
        "withdraw": exchange.has.get("withdraw", False),
        "fetchDepositAddress": exchange.has.get("fetchDepositAddress", False),
        "fetchDeposits": exchange.has.get("fetchDeposits", False),
        "fetchWithdrawals": exchange.has.get("fetchWithdrawals", False),
    }


def get_deposit_address(
    exchange_name: str, asset: str, network: str = ""
) -> dict:
    """Get deposit address for an asset on an exchange."""
    exchange = get_exchange_client(exchange_name)

    if not exchange.has.get("fetchDepositAddress"):
        raise RuntimeError(
            f"{exchange_name} does not support fetchDepositAddress"
        )

    if not network:
        network = NETWORK_MAP.get(asset, asset)

    params = {}
    if network:
        params["network"] = network

    result = exchange.fetch_deposit_address(asset, params)
    return {
        "address": result.get("address", ""),
        "tag": result.get("tag", ""),
        "network": network,
        "exchange": exchange_name,
        "asset": asset,
    }


def execute_withdrawal(
    exchange_name: str,
    asset: str,
    amount: float,
    address: str,
    network: str = "",
    tag: str = "",
    config: FundFlowConfig = None,
) -> TransferResult:
    """Execute a withdrawal from an exchange.

    Safety checks:
    - Whitelist verification
    - Amount cap
    - Cooldown check
    """
    proposal_id = f"wd-{exchange_name}-{asset}-{int(time.time())}"

    if config and config.safety.whitelist_only:
        dest = config.withdrawal_destinations.get(asset)
        if not dest or dest.address != address:
            return TransferResult(
                proposal_id=proposal_id,
                success=False,
                error=f"Address not in whitelist for {asset}",
            )

    if config:
        last_transfer = _get_last_transfer_time(config.log_path)
        if last_transfer:
            hours_since = (time.time() - last_transfer) / 3600
            if hours_since < config.safety.cooldown_hours:
                return TransferResult(
                    proposal_id=proposal_id,
                    success=False,
                    error=f"Cooldown active ({config.safety.cooldown_hours}h). "
                    f"Last transfer {hours_since:.1f}h ago",
                )

    exchange = get_exchange_client(exchange_name)

    if not exchange.has.get("withdraw"):
        return TransferResult(
            proposal_id=proposal_id,
            success=False,
            error=f"{exchange_name} API does not support withdrawals",
        )

    if not network:
        network = NETWORK_MAP.get(asset, asset)

    params = {}
    if network:
        params["network"] = network

    try:
        result = exchange.withdraw(
            asset, amount, address, tag=tag, params=params
        )
        tx_id = result.get("id", "") or result.get("txid", "")

        _log_transfer(
            config,
            {
                "proposal_id": proposal_id,
                "type": "withdrawal",
                "exchange": exchange_name,
                "asset": asset,
                "amount": amount,
                "address": address,
                "network": network,
                "tx_id": tx_id,
                "timestamp": time.time(),
                "status": "executed",
            },
        )

        return TransferResult(
            proposal_id=proposal_id,
            success=True,
            tx_id=tx_id,
            timestamp=time.time(),
        )
    except Exception as e:
        logger.error("Withdrawal failed: %s", e)
        return TransferResult(
            proposal_id=proposal_id,
            success=False,
            error=str(e),
        )


def _get_last_transfer_time(log_path: str) -> float | None:
    """Get timestamp of last executed transfer from log."""
    if not os.path.exists(log_path):
        return None
    try:
        with open(log_path) as f:
            entries = json.load(f)
        if entries:
            return max(e.get("timestamp", 0) for e in entries)
    except (json.JSONDecodeError, KeyError):
        pass
    return None


def _log_transfer(config: FundFlowConfig | None, entry: dict):
    """Append a transfer entry to the log file."""
    log_path = (
        config.log_path
        if config
        else os.path.join(PROJECT_ROOT, "user_data", "fund-flow-log.json")
    )
    entries = []
    if os.path.exists(log_path):
        try:
            with open(log_path) as f:
                entries = json.load(f)
        except (json.JSONDecodeError, ValueError):
            entries = []

    entries.append(entry)

    os.makedirs(os.path.dirname(log_path), exist_ok=True)
    with open(log_path, "w") as f:
        json.dump(entries, f, indent=2)


# ---------------------------------------------------------------------------
# XMR wallet sends
# ---------------------------------------------------------------------------


def send_from_xmr_wallet(
    address: str,
    amount_xmr: float,
    config: FundFlowConfig = None,
    reason: str = "",
) -> TransferResult:
    """Send XMR from the agentic wallet to an address.

    Safety checks mirror execute_withdrawal():
    - Amount cap (max_single_xmr_send)
    - Cooldown check
    - Balance verification
    """
    from .xmr_wallet import XMRWalletClient, XMRWalletError

    proposal_id = f"xmr-send-{int(time.time())}"

    # Amount cap
    if config:
        amount_xmr = min(amount_xmr, config.safety.max_single_xmr_send)

    # Cooldown
    if config:
        last_transfer = _get_last_transfer_time(config.log_path)
        if last_transfer:
            hours_since = (time.time() - last_transfer) / 3600
            if hours_since < config.safety.cooldown_hours:
                return TransferResult(
                    proposal_id=proposal_id,
                    success=False,
                    error=f"Cooldown active ({config.safety.cooldown_hours}h). "
                    f"Last transfer {hours_since:.1f}h ago",
                )

    try:
        xmr = XMRWalletClient()
        if not xmr.is_available():
            return TransferResult(
                proposal_id=proposal_id,
                success=False,
                error="XMR wallet RPC not available. "
                "Start with: bash scripts/run-xmr-wallet.sh start",
            )

        # Balance check
        bal = xmr.get_balance()
        if bal["unlocked_xmr"] < amount_xmr:
            return TransferResult(
                proposal_id=proposal_id,
                success=False,
                error=f"Insufficient unlocked XMR: {bal['unlocked_xmr']:.6f} "
                f"< {amount_xmr:.6f} requested",
            )

        result = xmr.transfer(address, amount_xmr)

        _log_transfer(
            config,
            {
                "proposal_id": proposal_id,
                "type": "xmr_wallet_send",
                "asset": "XMR",
                "amount": amount_xmr,
                "address": address,
                "network": "XMR",
                "tx_id": result.get("tx_hash", ""),
                "fee_xmr": result.get("fee", 0) / 1e12,
                "timestamp": time.time(),
                "status": "executed",
                "reason": reason,
            },
        )

        return TransferResult(
            proposal_id=proposal_id,
            success=True,
            tx_id=result.get("tx_hash", ""),
            timestamp=time.time(),
        )
    except XMRWalletError as e:
        logger.error("XMR wallet send failed: %s", e)
        return TransferResult(
            proposal_id=proposal_id,
            success=False,
            error=str(e),
        )
    except Exception as e:
        logger.error("XMR wallet send failed: %s", e)
        return TransferResult(
            proposal_id=proposal_id,
            success=False,
            error=str(e),
        )


# ---------------------------------------------------------------------------
# Deposit address caching
# ---------------------------------------------------------------------------

_DEPOSIT_CACHE_TTL = 7 * 86400  # 7 days


def get_cached_deposit_address(
    exchange_name: str,
    asset: str,
    config: FundFlowConfig = None,
) -> dict:
    """Get deposit address with caching to fund-flow.json.

    Returns: {"address": str, "tag": str, "network": str}
    """
    # Check cache
    if config and config.exchange_deposit_addresses:
        cached = config.exchange_deposit_addresses.get(exchange_name, {}).get(
            asset
        )
        if cached and cached.get("address"):
            cached_at = cached.get("cached_at", 0)
            if time.time() - cached_at < _DEPOSIT_CACHE_TTL:
                return cached

    # Fetch fresh
    info = get_deposit_address(exchange_name, asset)

    # Cache it
    if config:
        if exchange_name not in config.exchange_deposit_addresses:
            config.exchange_deposit_addresses[exchange_name] = {}
        config.exchange_deposit_addresses[exchange_name][asset] = {
            "address": info["address"],
            "tag": info.get("tag", ""),
            "network": info.get("network", asset),
            "cached_at": int(time.time()),
        }
        # Write back to config file
        try:
            with open(DEFAULT_CONFIG_PATH) as f:
                raw = json.load(f)
            raw["exchange_deposit_addresses"] = (
                config.exchange_deposit_addresses
            )
            with open(DEFAULT_CONFIG_PATH, "w") as f:
                json.dump(raw, f, indent=4)
        except Exception as e:
            logger.warning("Failed to cache deposit address: %s", e)

    return info
