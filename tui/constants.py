"""Constants and registry parsing for the Money Printer TUI."""

from __future__ import annotations

import re
from pathlib import Path

PROJECT_ROOT = Path(__file__).parent.parent.resolve()

# ---------------------------------------------------------------------------
# Strategy descriptions — shown when a bot is highlighted
# ---------------------------------------------------------------------------

STRATEGY_INFO: dict[str, dict[str, str]] = {
    "BollingerBounceStrategy": {
        "desc": "Bollinger Bands mean reversion. Buys lower band touches, sells upper band.",
        "timeframe": "15m",
        "type": "Mean Reversion",
    },
    "RSIBBStrategy": {
        "desc": "RSI + Bollinger Bands combo. RSI confirms oversold/overbought at BB extremes.",
        "timeframe": "15m",
        "type": "Mean Reversion",
    },
    "MTFStrategy": {
        "desc": "Multi-timeframe regime detection. 4h trend + 15m entries.",
        "timeframe": "15m+4h",
        "type": "Multi-TF",
    },
    "SupertrendMomentumStrategy": {
        "desc": "Supertrend indicator momentum following. Rides strong directional moves.",
        "timeframe": "1h",
        "type": "Momentum",
    },
    "MACDCrossStrategy": {
        "desc": "MACD crossover momentum. Signal line crosses trigger entries.",
        "timeframe": "1h",
        "type": "Momentum",
    },
    "DonchianBreakoutStrategy": {
        "desc": "Donchian channel breakout. Enters on new highs/lows of N-period range.",
        "timeframe": "4h",
        "type": "Breakout",
    },
    "TTMSqueezeStrategy": {
        "desc": "TTM Squeeze volatility expansion. Enters when BB squeezes inside KC.",
        "timeframe": "1h",
        "type": "Volatility",
    },
    "SqueezeRevStrategy": {
        "desc": "Volatility squeeze mean reversion. Fades squeeze breakout failures.",
        "timeframe": "1h",
        "type": "Mean Reversion",
    },
    "RegimeAdaptiveStrategy": {
        "desc": "Adapts entry logic based on detected market regime (trend/range/spike).",
        "timeframe": "1h",
        "type": "Adaptive",
    },
    "ArbitrageStrategy": {
        "desc": "Cross-exchange arb monitor. Detects CEX+DEX price spreads (monitor only).",
        "timeframe": "1m",
        "type": "Arbitrage",
    },
    "OnChainMomentumStrategy": {
        "desc": "On-chain signals (volume, whale activity) combined with momentum.",
        "timeframe": "15m",
        "type": "On-Chain",
    },
    "SentimentMeanReversionStrategy": {
        "desc": "Sentiment-driven mean reversion. Fades extreme fear/greed readings.",
        "timeframe": "1h",
        "type": "Sentiment",
    },
    "CrossAssetHedgeStrategy": {
        "desc": "Cross-asset correlation hedging. Pairs correlated assets for delta-neutral.",
        "timeframe": "1h",
        "type": "Hedge",
    },
    "BrrStrategy": {
        "desc": "RSI scalping. Quick in-and-out on RSI extremes with tight stops.",
        "timeframe": "5m",
        "type": "Scalping",
    },
    "CTIScalpStrategy": {
        "desc": "CTI-based scalping. Uses Correlation Trend Indicator for short-term entries.",
        "timeframe": "5m",
        "type": "Scalping",
    },
    "VATSMStrategy": {
        "desc": "Volume-Adjusted Trend Strength Model. Volume-weighted trend following.",
        "timeframe": "4h",
        "type": "Trend",
    },
}


# ---------------------------------------------------------------------------
# Bot registry — parsed from trading-ctl.sh (same as health_checker.py)
# ---------------------------------------------------------------------------


def parse_bot_registry() -> list[dict[str, str]]:
    ctl_path = PROJECT_ROOT / "scripts" / "trading-ctl.sh"
    if not ctl_path.exists():
        return []
    text = ctl_path.read_text()
    bots = []
    pattern = re.compile(r'\[([^\]]+)\]="([^"]+)"')
    for match in pattern.finditer(text):
        key = match.group(1)
        fields = match.group(2).split(":")
        if len(fields) < 7:
            continue
        bots.append(
            {
                "key": key,
                "strategy": fields[0],
                "exchange": fields[1],
                "mode": fields[2],
                "exchange_cfg": fields[3],
                "tier_cfg": fields[4],
                "pairlist_cfg": fields[5],
                "needs_keys": fields[6],
            }
        )
    return bots


def discover_strategies() -> list[tuple[str, str]]:
    """Find strategy classes in strategies/crypto/."""
    strat_dir = PROJECT_ROOT / "strategies" / "crypto"
    strategies = []
    if strat_dir.exists():
        for f in sorted(strat_dir.glob("*.py")):
            if f.name.startswith("_"):
                continue
            text = f.read_text()
            for match in re.finditer(r"class (\w+Strategy)\(", text):
                name = match.group(1)
                strategies.append((name, name))
    return strategies or [
        ("BollingerBounceStrategy", "BollingerBounceStrategy")
    ]


def discover_options(
    subdir: str, exclude_patterns: list[str] | None = None
) -> list[tuple[str, str]]:
    """Discover config options from a config subdirectory."""
    config_dir = PROJECT_ROOT / "config" / subdir
    options = []
    if config_dir.exists():
        for f in sorted(config_dir.glob("*.json")):
            name = f.stem
            if exclude_patterns and any(p in name for p in exclude_patterns):
                continue
            options.append((name, name))
    return options or [("default", "default")]
