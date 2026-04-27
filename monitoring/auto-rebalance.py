from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List

import ccxt
import talib.abstract as ta
from technical import qtpylib
import numpy as np
import pandas as pd

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------


log = logging.getLogger("auto_rebalance")

# Performance tracking variables
_trades_history = []  # List to store trade details for performance metrics
_start_balance = None  # Starting balance for performance calculation
_current_balance = None  # Current balance for performance calculation
_consecutive_losses = 0  # Track consecutive losing trades for emergency stop
_max_drawdown = 0.0  # Track maximum drawdown for emergency stop
_peak_balance = None  # Track peak balance for drawdown calculation


def _setup_logging(verbose: bool) -> logging.Logger:
    log = logging.getLogger("auto_rebalance")
    log.setLevel(logging.DEBUG if verbose else logging.INFO)
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(logging.Formatter("[%(levelname)s] %(message)s"))
    log.addHandler(handler)
    return log


# ---------------------------------------------------------------------------
# Performance tracking
# ---------------------------------------------------------------------------


def _record_trade(
    action: str,
    pair: str,
    amount: float,
    price: float,
    fee_cost: float,
    fee_currency: str,
    timestamp: datetime = None,
) -> None:
    """Record a trade for performance metrics calculation"""
    if timestamp is None:
        timestamp = datetime.now(timezone.utc)

    trade_record = {
        "timestamp": timestamp,
        "action": action,
        "pair": pair,
        "amount": amount,
        "price": price,
        "fee_cost": fee_cost,
        "fee_currency": fee_currency,
        "value_usdt": amount * price,
    }
    _trades_history.append(trade_record)
    log.debug(
        f"Recorded trade: {action} {amount:.6f} {pair} @ {price:.4f} USDT"
    )


def _update_balances(client: ccxt.kraken) -> None:
    """Update starting and current balances for performance calculation"""
    global _start_balance, _current_balance
    log = logging.getLogger(__name__)
    try:
        balances = client.fetch_balance()
        usdt_balance = balances.get("total", {}).get("USDT", 0.0)
        if _start_balance is None:
            _start_balance = float(usdt_balance)
        _current_balance = float(usdt_balance)
        log.debug(
            f"Balance updated: start={_start_balance:.2f}, current={_current_balance:.2f} USDT"
        )
    except Exception as e:
        log.warning(f"Failed to update balances for performance tracking: {e}")


def _calculate_performance_metrics() -> dict:
    """Calculate win rate, profit factor, and Sharpe ratio from trade history"""
    if len(_trades_history) < 2:
        return {
            "win_rate": 0.0,
            "profit_factor": 0.0,
            "sharpe_ratio": 0.0,
            "total_trades": len(_trades_history),
            "net_profit_usdt": 0.0,
        }

    # Calculate profits from trades (simplified - looking at buy/sell pairs)
    profits = []
    buy_trades = [t for t in _trades_history if t["action"] == "BUY"]
    sell_trades = [t for t in _trades_history if t["action"] == "SELL"]

    # Simple pairing: assume buys and sells are in chronological order
    for i in range(min(len(buy_trades), len(sell_trades))):
        buy = buy_trades[i]
        sell = sell_trades[i] if i < len(sell_trades) else None
        if sell and sell["pair"] == buy["pair"]:
            # Profit = sell value - buy value - fees
            buy_value = buy["value_usdt"] + buy["fee_cost"]
            sell_value = sell["value_usdt"] - sell["fee_cost"]
            profit = sell_value - buy_value
            profits.append(profit)

    if not profits:
        return {
            "win_rate": 0.0,
            "profit_factor": 0.0,
            "sharpe_ratio": 0.0,
            "total_trades": len(_trades_history),
            "net_profit_usdt": 0.0,
        }

    # Win rate: percentage of profitable trades
    winning_trades = [p for p in profits if p > 0]
    win_rate = len(winning_trades) / len(profits) if profits else 0.0

    # Profit factor: gross profit / gross loss
    gross_profit = sum([p for p in profits if p > 0])
    gross_loss = abs(sum([p for p in profits if p < 0]))
    profit_factor = (
        gross_profit / gross_loss
        if gross_loss > 0
        else float("inf") if gross_profit > 0 else 0.0
    )

    # Sharpe ratio (simplified): mean return / std dev of returns
    if len(profits) > 1:
        mean_return = np.mean(profits)
        std_return = np.std(profits)
        sharpe_ratio = mean_return / std_return if std_return > 0 else 0.0
    else:
        sharpe_ratio = 0.0

    net_profit = sum(profits)

    return {
        "win_rate": win_rate,
        "profit_factor": profit_factor,
        "sharpe_ratio": sharpe_ratio,
        "total_trades": len(profits),
        "net_profit_usdt": net_profit,
    }


def _log_performance_metrics() -> None:
    """Log current performance metrics"""
    metrics = _calculate_performance_metrics()
    log.info(
        f"PERFORMANCE METRICS: "
        f"Win Rate={metrics['win_rate']:.1%}, "
        f"Profit Factor={metrics['profit_factor']:.2f}, "
        f"Sharpe Ratio={metrics['sharpe_ratio']:.2f}, "
        f"Total Trades={metrics['total_trades']}, "
        f"Net Profit={metrics['net_profit_usdt']:.2f} USDT"
    )


def _check_emergency_stop() -> bool:
    """Check if emergency stop conditions are met"""
    global _consecutive_losses, _max_drawdown, _peak_balance, _current_balance

    # Check for excessive consecutive losses
    max_consecutive_losses = 5  # Configurable threshold
    if _consecutive_losses >= max_consecutive_losses:
        log.warning(
            f"Emergency stop triggered: {_consecutive_losses} consecutive losing trades"
        )
        return True

    # Check for excessive drawdown
    if (
        _peak_balance is not None
        and _current_balance is not None
        and _peak_balance > 0
    ):
        drawdown = (_peak_balance - _current_balance) / _peak_balance
        max_drawdown = 0.20  # 20% max drawdown threshold
        if drawdown > max_drawdown:
            log.warning(
                f"Emergency stop triggered: {drawdown:.1%} drawdown exceeds {max_drawdown:.1%} threshold"
            )
            return True

    return False


# ---------------------------------------------------------------------------
# Kraken client
# ---------------------------------------------------------------------------


def _kraken_client() -> ccxt.kraken:
    api_key = os.environ.get("KRAKEN_API_KEY", "")
    secret = os.environ.get("KRAKEN_API_SECRET", "")
    return ccxt.kraken(
        {
            "apiKey": api_key,
            "secret": secret,
            "enableRateLimit": True,
            "options": {"defaultType": "spot"},
        }
    )


# ---------------------------------------------------------------------------
# Audit log
# ---------------------------------------------------------------------------


def _audit_log(log_path: Path, entry: dict) -> None:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with open(log_path, "a") as fh:
        fh.write(json.dumps(entry, default=str) + "\n")


# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------


def _load_config(base_dir: Path) -> dict:
    config_path = base_dir / "config" / "auto-rebalance.json"
    with open(config_path) as fh:
        return json.load(fh)


# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------


@dataclass
class MarketData:
    """Container for market data and indicators"""

    pair: str
    timestamp: datetime
    close: float
    rsi: float
    bb_percent: float  # %B: (close - lower) / (upper - lower)
    volume: float


@dataclass
class TradeSignal:
    """Container for trading signals"""

    action: str  # "BUY", "SELL", "HOLD"
    confidence: float  # 0.0 to 1.0
    reason: str
    suggested_amount_usdt: float = 0.0


# ---------------------------------------------------------------------------
# Market data fetching
# ---------------------------------------------------------------------------


def fetch_ohlcv(
    client: ccxt.kraken, pair: str, timeframe: str = "15m", limit: int = 100
) -> List[List]:
    """Fetch OHLCV data from Kraken"""
    try:
        ohlcv = client.fetch_ohlcv(pair, timeframe=timeframe, limit=limit)
        return ohlcv
    except Exception as e:
        raise Exception(f"Failed to fetch OHLCV for {pair}: {e}")


def calculate_indicators(ohlcv: List[List]) -> pd.DataFrame:
    """Calculate technical indicators from OHLCV data"""
    df = pd.DataFrame(
        ohlcv, columns=["timestamp", "open", "high", "low", "close", "volume"]
    )
    df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms")
    df.set_index("timestamp", inplace=True)

    # Calculate RSI
    df["rsi"] = ta.RSI(df["close"], timeperiod=14)

    # Calculate Bollinger Bands
    bb = qtpylib.bollinger_bands(qtpylib.typical_price(df), window=20, stds=2)
    df["bb_lower"] = bb["lower"]
    df["bb_middle"] = bb["mid"]
    df["bb_upper"] = bb["upper"]
    df["bb_percent"] = (df["close"] - df["bb_lower"]) / (
        df["bb_upper"] - df["bb_lower"]
    )

    return df


def get_latest_market_data(client: ccxt.kraken, pair: str) -> MarketData:
    """Get latest market data with indicators"""
    ohlcv = fetch_ohlcv(client, pair, limit=50)
    df = calculate_indicators(ohlcv)

    latest = df.iloc[-1]
    return MarketData(
        pair=pair,
        timestamp=latest.name.to_pydatetime(),
        close=float(latest["close"]),
        rsi=float(latest["rsi"]),
        bb_percent=float(latest["bb_percent"]),
        volume=float(latest["volume"]),
    )


# ---------------------------------------------------------------------------
# Balance and position management
# ---------------------------------------------------------------------------


def get_balances(client: ccxt.kraken, log: logging.Logger) -> Dict[str, float]:
    """Get free balances for all assets"""
    try:
        balance = client.fetch_balance()
        free = balance.get("free", {})
        # Filter out zero balances and convert to float
        result = {
            asset: float(amt)
            for asset, amt in free.items()
            if float(amt or 0) > 0
        }
        log.debug(f"Non-zero free balances: {list(result.keys())}")
        return result
    except Exception as e:
        log.error(f"Failed to fetch balances: {e}")
        return {}


def get_current_price(client: ccxt.kraken, pair: str) -> float:
    """Get current ticker price"""
    try:
        ticker = client.fetch_ticker(pair)
        return float(ticker.get("last") or 0)
    except Exception as e:
        log.error(f"Failed to fetch price for {pair}: {e}")
        return 0.0


# ---------------------------------------------------------------------------
# Signal generation
# ---------------------------------------------------------------------------


def detect_dip_signal(market_data: MarketData, config: dict) -> TradeSignal:
    """Detect if we're in a dip condition suitable for buying"""
    log = logging.getLogger(__name__)
    rsi_threshold = config.get("dip_rsi_threshold", 30)
    bb_threshold = config.get("dip_bb_percent_threshold", 0.1)

    log.debug(
        f"Checking dip conditions for {market_data.pair}: "
        f"RSI={market_data.rsi:.2f} (threshold: {rsi_threshold}), "
        f"BB%={market_data.bb_percent:.4f} (threshold: {bb_threshold})"
    )

    # Dip conditions: RSI oversold AND price near/below lower BB
    is_dip = (market_data.rsi < rsi_threshold) and (
        market_data.bb_percent < bb_threshold
    )

    if is_dip:
        confidence = (
            min(
                1.0,
                (rsi_threshold - market_data.rsi) / rsi_threshold
                + (bb_threshold - market_data.bb_percent) / bb_threshold,
            )
            / 2
        )
        log.debug(
            f"DIP SIGNAL generated for {market_data.pair}: "
            f"RSI={market_data.rsi:.2f} < {rsi_threshold}, "
            f"BB%={market_data.bb_percent:.4f} < {bb_threshold}, "
            f"confidence={confidence:.2f}"
        )
        return TradeSignal(
            action="BUY",
            confidence=confidence,
            reason=f"RSI={market_data.rsi:.1f} < {rsi_threshold}, BB%={market_data.bb_percent:.2f} < {bb_threshold}",
        )
    else:
        log.debug(
            f"No dip signal for {market_data.pair}: "
            f"RSI={market_data.rsi:.2f} (threshold: {rsi_threshold}), "
            f"BB%={market_data.bb_percent:.4f} (threshold: {bb_threshold})"
        )
        return TradeSignal(
            action="HOLD",
            confidence=0.0,
            reason=f"Not in dip: RSI={market_data.rsi:.1f}, BB%={market_data.bb_percent:.2f}",
        )


def detect_rebound_signal(
    market_data: MarketData, config: dict
) -> TradeSignal:
    """Detect if we're in a rebound condition suitable for taking profit"""
    log = logging.getLogger(__name__)
    rsi_threshold = config.get("rebound_rsi_threshold", 70)
    bb_threshold = config.get("rebound_bb_percent_threshold", 0.8)

    log.debug(
        f"Checking rebound conditions for {market_data.pair}: "
        f"RSI={market_data.rsi:.2f} (threshold: {rsi_threshold}), "
        f"BB%={market_data.bb_percent:.4f} (threshold: {bb_threshold})"
    )

    # Rebound conditions: RSI overbought AND price near/above upper BB
    is_rebound = (market_data.rsi > rsi_threshold) and (
        market_data.bb_percent > bb_threshold
    )

    if is_rebound:
        confidence = (
            min(
                1.0,
                (market_data.rsi - rsi_threshold) / (100 - rsi_threshold)
                + (market_data.bb_percent - bb_threshold) / (1 - bb_threshold),
            )
            / 2
        )
        log.debug(
            f"REBOUND SIGNAL generated for {market_data.pair}: "
            f"RSI={market_data.rsi:.2f} > {rsi_threshold}, "
            f"BB%={market_data.bb_percent:.4f} > {bb_threshold}, "
            f"confidence={confidence:.2f}"
        )
        return TradeSignal(
            action="SELL",
            confidence=confidence,
            reason=f"RSI={market_data.rsi:.1f} > {rsi_threshold}, BB%={market_data.bb_percent:.2f} > {bb_threshold}",
        )
    else:
        log.debug(
            f"No rebound signal for {market_data.pair}: "
            f"RSI={market_data.rsi:.2f} (threshold: {rsi_threshold}), "
            f"BB%={market_data.bb_percent:.4f} (threshold: {bb_threshold})"
        )
        return TradeSignal(
            action="HOLD",
            confidence=0.0,
            reason=f"Not in rebound: RSI={market_data.rsi:.1f}, BB%={market_data.bb_percent:.2f}",
        )


# ---------------------------------------------------------------------------
# Staking integration
# ---------------------------------------------------------------------------


def stake_asset(
    client: ccxt.kraken,
    asset: str,
    amount: float,
    config: dict,
    log: logging.Logger,
    live: bool = False,
) -> bool:
    """Stake an asset using the staking manager logic"""
    try:
        # Import staking manager functions (we'll reuse them)
        sys.path.append(str(Path(__file__).parent))
        from staking_manager import (
            _best_strategy,
            query_strategies,
            _audit_log,
        )

        # Get strategies and find best flex strategy for this asset
        strategies = query_strategies(client, log)
        flex_strat = _best_strategy(strategies, asset, "flex")

        if not flex_strat:
            log.debug(f"No flex strategy available for {asset}")
            return False

        strategy_id = flex_strat.get("id", "")
        apr = float(flex_strat.get("apr_estimate", {}).get("high", "0") or "0")

        # Create audit entry
        audit_path = (
            Path(__file__).parent.parent
            / "user_data"
            / "logs"
            / "auto-rebalance.log"
        )
        audit_entry = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "command": "stake_via_auto_rebalance",
            "dry_run": not live,
            "asset": asset,
            "amount": amount,
            "strategy_id": strategy_id,
            "apr_high": apr,
        }

        if live:
            try:
                # Convert asset to pair for Kraken
                if asset == "USDT":
                    # For USDT, we need to stake directly
                    amount_to_stake = amount
                else:
                    # For other assets, we stake the asset amount
                    amount_to_stake = amount

                client.privatePostEarnAllocate(
                    {
                        "strategy_id": strategy_id,
                        "amount": str(amount_to_stake),
                    }
                )
                log.info(
                    f"STAKED {asset}: {amount_to_stake:.6f} ({apr:.2f}% APR flex, strategy {strategy_id})"
                )
                audit_entry["status"] = "executed"
            except Exception as exc:
                log.error(f"ERROR staking {asset}: {exc}")
                audit_entry["status"] = "error"
                audit_entry["error"] = str(exc)
        else:
            log.info(
                f"[DRY RUN] Would stake {asset}: {amount:.6f} (~{apr:.2f}% APR flex, strategy {strategy_id})"
            )
            audit_entry["status"] = "dry_run"

        _audit_log(audit_path, audit_entry)
        return True

    except Exception as e:
        log.error(f"Failed to stake {asset}: {e}")
        return False


# ---------------------------------------------------------------------------
# Main execution logic
# ---------------------------------------------------------------------------


def run_auto_rebalance(
    base_dir: Path,
    config: dict,
    log: logging.Logger,
    live: bool = False,
    test_pair: str = None,
) -> int:
    """Main auto-rebalancing logic"""
    try:
        kraken_client = _kraken_client()

        # Determine which pairs to monitor
        if test_pair:
            pairs_to_monitor = [test_pair]
            log.info(f"Running in test mode for pair: {test_pair}")
        else:
            # Get USDT pairs from config or defaults
            usdt_pairs = config.get(
                "usdt_pairs",
                [
                    "BTC/USDT",
                    "ETH/USDT",
                    "SOL/USDT",
                    "TRX/USDT",
                    "XMR/USDT",
                    "ADA/USDT",
                    "DOT/USDT",
                    "LINK/USDT",
                    "MATIC/USDT",
                    "AVAX/USDT",
                ],
            )
            pairs_to_monitor = usdt_pairs

        log.info(
            f"Monitoring {len(pairs_to_monitor)} pairs for dip/rebound signals"
        )

        # Track last signal time to avoid spamming
        last_signal_time = {}
        cooldown_hours = config.get("cooldown_hours", 4)
        cooldown_seconds = cooldown_hours * 3600

        actions_taken = 0

        for pair in pairs_to_monitor:
            try:
                # Check if we're in cooldown period
                now = datetime.now(timezone.utc)
                if pair in last_signal_time:
                    time_since_last = (
                        now - last_signal_time[pair]
                    ).total_seconds()
                    if time_since_last < cooldown_seconds:
                        remaining = cooldown_seconds - time_since_last
                        log.debug(
                            f"Skipping {pair}: {remaining / 3600:.1f}h cooldown remaining"
                        )
                        continue

                # Get market data
                market_data = get_latest_market_data(kraken_client, pair)
                log.debug(
                    f"{pair}: Price=${market_data.close:.4f}, RSI={market_data.rsi:.1f}, BB%={market_data.bb_percent:.2f}"
                )

                # Check for dip signal (buy signal)
                dip_signal = detect_dip_signal(market_data, config)

                # Check for rebound signal (sell/take profit signal)
                rebound_signal = detect_rebound_signal(market_data, config)

                # Process signals
                if dip_signal.action == "BUY" and dip_signal.confidence > 0.3:
                    log.info(
                        f"DIP DETECTED for {pair}: {dip_signal.reason} (confidence: {dip_signal.confidence:.2f})"
                    )

                    # Calculate buy amount based on configuration and available balance
                    min_trade = config.get("min_trade_usdt", 10.0)
                    max_trade = config.get("max_trade_usdt", 100.0)

                    # Get USDT balance
                    balances = get_balances(kraken_client, log)
                    usdt_balance = balances.get("USDT", 0.0)

                    # Determine trade size (percentage of available USDT, bounded by min/max)
                    trade_pct = min(
                        dip_signal.confidence, 0.5
                    )  # Max 50% of balance per signal
                    suggested_usdt = min(
                        max(usdt_balance * trade_pct, min_trade), max_trade
                    )

                    suggested_usdt = min(
                        suggested_usdt, usdt_balance * 0.9
                    )  # Keep 10% buffer

                    if suggested_usdt >= min_trade:
                        log.info(
                            f"Placing buy order for {pair}: ${suggested_usdt:.2f} USDT"
                        )

                        if live:
                            try:
                                # Execute market buy
                                amount = suggested_usdt / market_data.close
                                order = kraken_client.create_market_buy_order(
                                    pair, amount
                                )
                                filled_amount = float(
                                    order.get("filled") or amount
                                )

                                # Extract fee information from order
                                fee_info = order.get("fee", {})
                                fee_cost = (
                                    float(fee_info.get("cost", 0))
                                    if fee_info
                                    else 0
                                )
                                fee_currency = (
                                    fee_info.get("currency", "USDT")
                                    if fee_info
                                    else "USDT"
                                )

                                log.info(
                                    f"BOUGHT {pair}: {filled_amount:.6f} for ${suggested_usdt:.2f} USDT"
                                    f"{f' | Fee: {fee_cost:.6f} {fee_currency}' if fee_cost > 0 else ''}"
                                )

                                # Record trade for performance metrics
                                _record_trade(
                                    "BUY",
                                    pair,
                                    filled_amount,
                                    market_data.close,
                                    fee_cost,
                                    fee_currency,
                                )
                                _update_balances(kraken_client)

                                # Optionally stake immediately
                                if config.get("stake_after_buy", True):
                                    # Extract base asset (e.g., BTC from BTC/USDT)
                                    base_asset = pair.split("/")[0]
                                    stake_asset(
                                        kraken_client,
                                        base_asset,
                                        filled_amount,
                                        config,
                                        log,
                                        live=True,
                                    )

            except Exception as e:
                                log.error(
                                    f"Failed to execute buy order for {pair}: {e}"
                                )
                        else:
                            log.info(
                                f"[DRY RUN] Would buy {pair}: ${suggested_usdt:.2f} USDT (~{suggested_usdt / market_data.close:.6f} {pair.split('/')[0]})"
                            )

                            # Optionally stake immediately (dry run)
                            if config.get("stake_after_buy", True):
                                base_asset = pair.split("/")[0]
                                stake_asset(
                                    kraken_client,
                                    base_asset,
                                    suggested_usdt / market_data.close,
                                    config,
                                    log,
                                    live=False,
                                )

                    last_signal_time[pair] = now
                    actions_taken += 1

                elif (
                    rebound_signal.action == "SELL"
                    and rebound_signal.confidence > 0.3
                ):
                    log.info(
                        f"REBOUND DETECTED for {pair}: {rebound_signal.reason} (confidence: {rebound_signal.confidence:.2f})"
                    )

                    # For rebound, we check if we have a position to sell
                    base_asset = pair.split("/")[0]
                    balances = get_balances(kraken_client, log)
                    asset_balance = balances.get(base_asset, 0.0)

                    if asset_balance > 0:
                        # Calculate sell amount (percentage of holdings)
                        sell_pct = min(
                            rebound_signal.confidence, 0.5
                        )  # Max 50% of holdings
                        suggested_amount = asset_balance * sell_pct
                        suggested_usdt = suggested_amount * market_data.close

                        min_trade = config.get("min_trade_usdt", 10.0)
                        if suggested_usdt >= min_trade:
                            log.info(
                                f"Placing sell order for {pair}: {suggested_amount:.6f} ({suggested_usdt:.2f} USDT)"
                            )

                            if live:
                                try:
                                    # Execute market sell
                                    order = (
                                        kraken_client.create_market_sell_order(
                                            pair, suggested_amount
                                        )
                                    )
                                    filled_amount = float(
                                        order.get("filled") or suggested_amount
                                    )
                                    received_usdt = (
                                        filled_amount * market_data.close
                                    )

                                    # Extract fee information from order
                                    fee_info = order.get("fee", {})
                                    fee_cost = (
                                        float(fee_info.get("cost", 0))
                                        if fee_info
                                        else 0
                                    )
                                    fee_currency = (
                                        fee_info.get("currency", "USDT")
                                        if fee_info
                                        else "USDT"
                                    )

                                    log.info(
                                        f"SOLD {pair}: {filled_amount:.6f} for ${received_usdt:.2f} USDT"
                                        f"{f' | Fee: {fee_cost:.6f} {fee_currency}' if fee_cost > 0 else ''}"
                                    )

                                    # Optionally rebalance profits to high-yield assets
                                    if config.get(
                                        "take_profit_enabled", True
                                    ) and config.get(
                                        "rebalance_to_high_yield", True
                                    ):
                                        # This would involve more complex logic to find high-yield opportunities
                                        # For now, we'll just log the opportunity
                                        log.info(
                                            f"Profit-taking opportunity: ${received_usdt:.2f} USDT available for rebalancing"
                                        )

            except Exception as e:
                                    log.error(
                                        f"Failed to execute sell order for {pair}: {e}"
                                    )
                            else:
                                log.info(
                                    f"[DRY RUN] Would sell {pair}: {suggested_amount:.6f} ({suggested_usdt:.2f} USDT)"
                                )

                                # Optionally rebalance profits to high-yield assets (dry run)
                                if config.get(
                                    "take_profit_enabled", True
                                ) and config.get(
                                    "rebalance_to_high_yield", True
                                ):
                                    log.info(
                                        f"[DRY RUN] Would rebalance ${suggested_usdt:.2f} USDT profits to high-yield assets"
                                    )

                        last_signal_time[pair] = now
                        actions_taken += 1
                    else:
                        log.debug(
                            f"No {base_asset} balance to sell for rebound signal"
                        )

            except Exception as e:
                log.error(f"Error processing pair {pair}: {e}")
                continue

        if actions_taken == 0:
            log.info("No actionable signals detected in this cycle")
        else:
            log.info(f"Completed cycle with {actions_taken} action(s)")

        # Check for emergency stop conditions
        if _check_emergency_stop():
            log.warning(
                "Emergency stop conditions met - halting auto-rebalancing"
            )
            return 1  # Return error code to indicate emergency stop

        return 0
    except Exception as e:
        log.error(f"Auto-rebalance failed: {e}")
        return 1


# ---------------------------------------------------------------------------
# CLI main
# ---------------------------------------------------------------------------


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Auto-rebalancing bot: buys dips, takes profits on rebounds, and stakes flex",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Commands:\n"
            "  run     Run one cycle of auto-rebalancing\n"
            "  test    Test signal generation for a specific pair\n\n"
            "Environment variables:\n"
            "  KRAKEN_API_KEY     Kraken API key\n"
            "  KRAKEN_API_SECRET  Kraken API secret\n"
        ),
    )
    parser.add_argument(
        "command",
        choices=["run", "test"],
        help="Command to run",
    )
    parser.add_argument(
        "--live",
        action="store_true",
        help="Execute real trades/stakes (default: dry-run)",
    )
    parser.add_argument(
        "--pair",
        type=str,
        help="Specific pair to test (for test command)",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Enable debug logging",
    )
    args = parser.parse_args()

    log = _setup_logging(args.verbose)
    base_dir = Path(__file__).resolve().parent.parent

    # Check required env vars
    api_key = os.environ.get("KRAKEN_API_KEY", "")
    api_secret = os.environ.get("KRAKEN_API_SECRET", "")
    if not api_key or not api_secret:
        log.error(
            "KRAKEN_API_KEY and KRAKEN_API_SECRET must be set in environment"
        )
        return 1

    try:
        config = _load_config(base_dir)
    except Exception as e:
        log.error(f"Failed to load config: {e}")
        return 1


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Auto-rebalancing bot: buys dips, takes profits on rebounds, and stakes flex",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Commands:
  run     Run one cycle of auto-rebalancing
  test    Test signal generation for a specific pair

Environment variables:
  KRAKEN_API_KEY     Kraken API key
  KRAKEN_API_SECRET  Kraken API secret
        """,
    )
    parser.add_argument(
        "command",
        choices=["run", "test"],
        help="Command to run",
    )
    parser.add_argument(
        "--live",
        action="store_true",
        help="Execute real trades/stakes (default: dry-run)",
    )
    parser.add_argument(
        "--pair",
        type=str,
        help="Specific pair to test (for test command)",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Enable debug logging",
    )
    args = parser.parse_args()

    log = _setup_logging(args.verbose)
    base_dir = Path(__file__).resolve().parent.parent

    # Check required env vars
    api_key = os.environ.get("KRAKEN_API_KEY", "")
    api_secret = os.environ.get("KRAKEN_API_SECRET", "")
    if not api_key or not api_secret:
        log.error("KRAKEN_API_KEY and KRAKEN_API_SECRET must be set in environment")
        return 1

    try:
        config = _load_config(base_dir)
    except Exception as e:
        log.error(f"Failed to load config: {e}")
        return 1

    if args.command == "run":
        return run_auto_rebalance(base_dir, config, log, live=args.live)
    elif args.command == "test":
        if not args.pair:
            log.error("--pair required for test command")
            return 1
        log.info(f"Testing signal generation for {args.pair}")
        return run_auto_rebalance(
            base_dir, config, log, live=False, test_pair=args.pair
        )
    else:
        log.error(f"Unknown command: {args.command}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
