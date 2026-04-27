"""Fund flow configuration loading and threshold rule definitions."""

import json
import os
import logging
from dataclasses import dataclass, field

logger = logging.getLogger(__name__)

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
DEFAULT_CONFIG_PATH = os.path.join(PROJECT_ROOT, "config", "fund-flow.json")
DEFAULT_LOG_PATH = os.path.join(
    PROJECT_ROOT, "user_data", "fund-flow-log.json"
)
WALLET_ADDRESSES_PATH = os.path.join(
    PROJECT_ROOT, "config", "trust_wallet_addresses.json"
)


@dataclass
class CapitalAllocation:
    reinvest_pct: float = 70.0
    xmr_reserve_pct: float = 20.0
    withdraw_pct: float = 10.0


@dataclass
class Thresholds:
    min_profit_to_withdraw: float = 50.0
    max_exchange_balance_usdt: float = 5000.0
    min_exchange_balance_usdt: float = 500.0
    rebalance_trigger_pct: float = 20.0


@dataclass
class SafetyConfig:
    max_single_withdrawal_usdt: float = 500.0
    max_single_xmr_send: float = 1.0  # XMR amount cap for wallet sends
    require_confirmation: bool = True
    whitelist_only: bool = True
    cooldown_hours: int = 24


@dataclass
class WithdrawalDest:
    address: str
    network: str
    note: str = ""


@dataclass
class FundFlowConfig:
    enabled: bool = False
    mode: str = "suggest"  # "suggest" or "execute"
    capital_allocation: CapitalAllocation = field(
        default_factory=CapitalAllocation
    )
    thresholds: Thresholds = field(default_factory=Thresholds)
    withdrawal_destinations: dict[str, WithdrawalDest] = field(
        default_factory=dict
    )
    exchange_deposit_addresses: dict[str, dict] = field(default_factory=dict)
    safety: SafetyConfig = field(default_factory=SafetyConfig)
    log_path: str = DEFAULT_LOG_PATH


def load_config(path: str = DEFAULT_CONFIG_PATH) -> FundFlowConfig:
    """Load fund flow config from JSON file."""
    if not os.path.exists(path):
        logger.warning("No fund-flow config at %s — using defaults", path)
        return FundFlowConfig()

    with open(path) as f:
        raw = json.load(f)

    cfg = FundFlowConfig(
        enabled=raw.get("enabled", False),
        mode=raw.get("mode", "suggest"),
        log_path=raw.get("log_path", DEFAULT_LOG_PATH),
    )

    if "capital_allocation" in raw:
        ca = raw["capital_allocation"]
        cfg.capital_allocation = CapitalAllocation(
            reinvest_pct=ca.get("reinvest_pct", 70),
            xmr_reserve_pct=ca.get("xmr_reserve_pct", 20),
            withdraw_pct=ca.get("withdraw_pct", 10),
        )

    if "thresholds" in raw:
        t = raw["thresholds"]
        cfg.thresholds = Thresholds(
            min_profit_to_withdraw=t.get("min_profit_to_withdraw", 50),
            max_exchange_balance_usdt=t.get("max_exchange_balance_usdt", 5000),
            min_exchange_balance_usdt=t.get("min_exchange_balance_usdt", 500),
            rebalance_trigger_pct=t.get("rebalance_trigger_pct", 20),
        )

    if "withdrawal_destinations" in raw:
        for asset, dest in raw["withdrawal_destinations"].items():
            cfg.withdrawal_destinations[asset] = WithdrawalDest(
                address=dest.get("address", ""),
                network=dest.get("network", ""),
                note=dest.get("note", ""),
            )

    if "exchange_deposit_addresses" in raw:
        cfg.exchange_deposit_addresses = raw["exchange_deposit_addresses"]

    if "safety" in raw:
        s = raw["safety"]
        cfg.safety = SafetyConfig(
            max_single_withdrawal_usdt=s.get(
                "max_single_withdrawal_usdt", 500
            ),
            max_single_xmr_send=s.get("max_single_xmr_send", 1.0),
            require_confirmation=s.get("require_confirmation", True),
            whitelist_only=s.get("whitelist_only", True),
            cooldown_hours=s.get("cooldown_hours", 24),
        )

    return cfg


def save_config(config_data: dict, path: str = DEFAULT_CONFIG_PATH):
    """Write fund-flow config back to JSON (for deposit address caching)."""
    with open(path) as f:
        raw = json.load(f)
    raw.update(config_data)
    with open(path, "w") as f:
        json.dump(raw, f, indent=4)


def load_wallet_addresses() -> dict[str, str]:
    """Load Trust Wallet addresses from config file."""
    if not os.path.exists(WALLET_ADDRESSES_PATH):
        return {}
    with open(WALLET_ADDRESSES_PATH) as f:
        data = json.load(f)
    return data.get("addresses", {})
