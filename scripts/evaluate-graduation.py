#!/usr/bin/env python3
"""Evaluate if trading bots are ready to graduate from paper to live.

Reads the bot registry from trading-ctl.sh, evaluates all paper bots
(or a single bot with --bot), and writes results to graduation_status.json.

Usage:
    python scripts/evaluate-graduation.py              # evaluate all paper bots
    python scripts/evaluate-graduation.py --bot KEY    # evaluate one bot
    python scripts/evaluate-graduation.py --json       # JSON output
    python scripts/evaluate-graduation.py --notify     # send Telegram for READY bots
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import sqlite3
import statistics
import sys
from dataclasses import dataclass
from datetime import datetime, UTC
from pathlib import Path

PROJECT_ROOT = (
    Path(__file__).resolve().parents[1] if "__file__" in dir() else Path.cwd()
)
USER_DATA = PROJECT_ROOT / "user_data"

# ---------------------------------------------------------------------------
# Tier-aware graduation thresholds
# ---------------------------------------------------------------------------

TIER_THRESHOLDS = {
    "starter": {
        "min_trades": 50,
        "min_win_rate": 0.55,
        "min_sharpe": 1.0,
        "max_drawdown": 0.20,
        "min_consistency": 0.50,
        "min_days": 14,
        "max_daily_loss": -0.10,
    },
    "growth": {
        "min_trades": 100,
        "min_win_rate": 0.52,
        "min_sharpe": 1.2,
        "max_drawdown": 0.15,
        "min_consistency": 0.55,
        "min_days": 21,
        "max_daily_loss": -0.08,
    },
    "scale": {
        "min_trades": 200,
        "min_win_rate": 0.50,
        "min_sharpe": 1.5,
        "max_drawdown": 0.12,
        "min_consistency": 0.60,
        "min_days": 30,
        "max_daily_loss": -0.06,
    },
    "full": {
        "min_trades": 200,
        "min_win_rate": 0.50,
        "min_sharpe": 1.5,
        "max_drawdown": 0.10,
        "min_consistency": 0.65,
        "min_days": 30,
        "max_daily_loss": -0.05,
    },
}

DEFAULT_TIER = "starter"


# ---------------------------------------------------------------------------
# Bot registry parsing (same pattern as health_checker.py)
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


def resolve_tier(tier_cfg: str) -> str:
    """Extract base tier name from config name (e.g. 'bb-paper' -> 'starter')."""
    for tier in TIER_THRESHOLDS:
        if tier in tier_cfg:
            return tier
    return DEFAULT_TIER


# ---------------------------------------------------------------------------
# Data model
# ---------------------------------------------------------------------------


@dataclass
class CriterionResult:
    name: str
    passed: bool
    value: str
    threshold: str
    details: str
    skipped: bool = False


@dataclass
class GraduationResult:
    bot_key: str
    strategy: str
    exchange: str
    tier: str
    db_path: str
    criteria: list[CriterionResult]
    verdict: str  # READY, BORDERLINE, NOT READY
    passed_count: int
    total_count: int
    recommendations: list[str]
    exit_reasons: dict[str, int]
    total_trades: int
    total_pnl: float
    days_active: int


# ---------------------------------------------------------------------------
# Evaluation logic
# ---------------------------------------------------------------------------


def safe_pct(value: float) -> str:
    return f"{value * 100:.2f}%"


def evaluate_bot(bot: dict[str, str]) -> GraduationResult:
    """Evaluate a single bot against tier-specific graduation criteria."""
    tier = resolve_tier(bot["tier_cfg"])
    thresholds = TIER_THRESHOLDS[tier]

    db_path = (
        USER_DATA / f"{bot['mode']}-{bot['strategy']}-{bot['exchange']}.sqlite"
    )

    empty = GraduationResult(
        bot_key=bot["key"],
        strategy=bot["strategy"],
        exchange=bot["exchange"],
        tier=tier,
        db_path=str(db_path),
        criteria=[],
        verdict="NOT READY",
        passed_count=0,
        total_count=0,
        recommendations=[],
        exit_reasons={},
        total_trades=0,
        total_pnl=0.0,
        days_active=0,
    )

    if not db_path.exists():
        empty.recommendations = [
            "No trade database found — run the bot first."
        ]
        return empty

    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            "SELECT open_date, close_date, close_profit, close_profit_abs, exit_reason "
            "FROM trades WHERE close_date IS NOT NULL ORDER BY open_date ASC"
        ).fetchall()
    finally:
        conn.close()

    if not rows:
        empty.recommendations = ["No closed trades — keep paper trading."]
        return empty

    # Compute metrics
    total_closed = len(rows)
    profits = [float(row["close_profit"] or 0.0) for row in rows]
    profits_abs = [float(row["close_profit_abs"] or 0.0) for row in rows]

    win_count = sum(1 for p in profits if p > 0)
    win_rate = win_count / total_closed
    total_profit_abs = sum(profits_abs)

    daily_returns: dict[str, float] = {}
    weekly_profit_abs: dict[str, float] = {}
    exit_reasons: dict[str, int] = {}
    first_date = None
    last_date = None

    equity = 1.0
    peak = 1.0
    max_drawdown = 0.0

    for row in rows:
        open_str = str(row["open_date"] or "").replace("Z", "+00:00")
        try:
            open_dt = datetime.fromisoformat(open_str)
        except (ValueError, TypeError):
            continue

        if first_date is None:
            first_date = open_dt
        last_date = open_dt

        day_key = open_dt.date().isoformat()
        iso_year, iso_week, _ = open_dt.isocalendar()
        week_key = f"{iso_year}-W{iso_week:02d}"

        p = float(row["close_profit"] or 0.0)
        p_abs = float(row["close_profit_abs"] or 0.0)

        daily_returns[day_key] = daily_returns.get(day_key, 0.0) + p
        weekly_profit_abs[week_key] = (
            weekly_profit_abs.get(week_key, 0.0) + p_abs
        )

        reason = str(row["exit_reason"] or "unknown")
        exit_reasons[reason] = exit_reasons.get(reason, 0) + 1

        equity *= 1.0 + p
        if equity > peak:
            peak = equity
        dd = (peak - equity) / peak if peak > 0 else 0.0
        if dd > max_drawdown:
            max_drawdown = dd

    daily_vals = list(daily_returns.values())
    weekly_vals = list(weekly_profit_abs.values())

    # Sharpe ratio: mean / stdev * sqrt(365)
    sharpe_skipped = len(daily_vals) < 5
    sharpe = 0.0
    if not sharpe_skipped and daily_vals:
        mean_ret = statistics.mean(daily_vals)
        std_ret = statistics.pstdev(daily_vals)
        if std_ret == 0:
            sharpe = math.inf if mean_ret > 0 else 0.0
        else:
            sharpe = (mean_ret / std_ret) * math.sqrt(365)

    # Consistency: profitable weeks ratio
    profitable_weeks = sum(1 for v in weekly_vals if v > 0)
    week_ratio = profitable_weeks / len(weekly_vals) if weekly_vals else 0.0

    # Worst daily return
    worst_daily = min(daily_vals) if daily_vals else 0.0

    # Days active
    days_active = 0
    if first_date and last_date:
        days_active = max(1, (last_date - first_date).days)

    # Build criteria
    t = thresholds
    criteria = [
        CriterionResult(
            name="Minimum trades",
            passed=total_closed >= t["min_trades"],
            value=str(total_closed),
            threshold=f">= {t['min_trades']}",
            details=f"{total_closed} closed trades",
        ),
        CriterionResult(
            name="Win rate",
            passed=win_rate >= t["min_win_rate"],
            value=safe_pct(win_rate),
            threshold=f">= {safe_pct(t['min_win_rate'])}",
            details=f"{win_count}/{total_closed} winning",
        ),
        CriterionResult(
            name="Net profit",
            passed=total_profit_abs > 0,
            value=f"${total_profit_abs:.2f}",
            threshold="> $0",
            details="Net absolute P&L",
        ),
        CriterionResult(
            name="Sharpe ratio",
            passed=(
                (sharpe >= t["min_sharpe"]) if not sharpe_skipped else False
            ),
            value="insufficient data" if sharpe_skipped else f"{sharpe:.2f}",
            threshold=f">= {t['min_sharpe']:.1f}",
            details="Annualized mean/stdev of daily returns",
            skipped=sharpe_skipped,
        ),
        CriterionResult(
            name="Max drawdown",
            passed=max_drawdown <= t["max_drawdown"],
            value=safe_pct(max_drawdown),
            threshold=f"<= {safe_pct(t['max_drawdown'])}",
            details="Peak-to-trough on cumulative equity",
        ),
        CriterionResult(
            name="Consistency",
            passed=week_ratio >= t["min_consistency"],
            value=safe_pct(week_ratio),
            threshold=f">= {safe_pct(t['min_consistency'])}",
            details=f"{profitable_weeks}/{len(weekly_vals)} profitable weeks",
        ),
        CriterionResult(
            name="Min time in paper",
            passed=days_active >= t["min_days"],
            value=f"{days_active}d",
            threshold=f">= {t['min_days']}d",
            details="Days between first and last trade",
        ),
        CriterionResult(
            name="No catastrophic loss",
            passed=worst_daily >= t["max_daily_loss"],
            value=safe_pct(worst_daily),
            threshold=f">= {safe_pct(t['max_daily_loss'])}",
            details="Worst daily return",
        ),
    ]

    passed = [c for c in criteria if c.passed and not c.skipped]
    non_skipped = [c for c in criteria if not c.skipped]

    if len(passed) == len(non_skipped):
        verdict = "READY"
    elif len(passed) >= len(non_skipped) - 2:
        verdict = "BORDERLINE"
    else:
        verdict = "NOT READY"

    # Recommendations for failures
    recs = []
    for c in criteria:
        if c.passed or c.skipped:
            continue
        if c.name == "Minimum trades":
            recs.append(f"Need {t['min_trades'] - total_closed} more trades.")
        elif c.name == "Win rate":
            recs.append("Review entry filters and market conditions.")
        elif c.name == "Net profit":
            recs.append(
                "Strategy has negative expectancy — check fees, stoploss, sizing."
            )
        elif c.name == "Sharpe ratio":
            recs.append(
                "Reduce return variance — tighten stops or filter volatile conditions."
            )
        elif c.name == "Max drawdown":
            recs.append(
                "Tighten risk: smaller stake, stricter stoploss, stronger protections."
            )
        elif c.name == "Consistency":
            recs.append(
                "Aim for steadier weekly P&L — fewer all-or-nothing trades."
            )
        elif c.name == "Min time in paper":
            recs.append(
                f"Need {t['min_days'] - days_active} more days of paper trading."
            )
        elif c.name == "No catastrophic loss":
            recs.append(
                "Investigate large loss days — cap downside with protections."
            )

    return GraduationResult(
        bot_key=bot["key"],
        strategy=bot["strategy"],
        exchange=bot["exchange"],
        tier=tier,
        db_path=str(db_path),
        criteria=criteria,
        verdict=verdict,
        passed_count=len(passed),
        total_count=len(non_skipped),
        recommendations=recs,
        exit_reasons=dict(sorted(exit_reasons.items())),
        total_trades=total_closed,
        total_pnl=total_profit_abs,
        days_active=days_active,
    )


# ---------------------------------------------------------------------------
# Output formatting
# ---------------------------------------------------------------------------


def render_result(result: GraduationResult) -> str:
    lines = [
        f"\n{'='*60}",
        f"Bot: {result.bot_key}",
        f"Strategy: {result.strategy} | Exchange: {result.exchange} | Tier: {result.tier}",
        f"Trades: {result.total_trades} | P&L: ${result.total_pnl:.2f} | Days: {result.days_active}",
        f"{'='*60}",
        "",
        f"{'Criterion':<22} {'Value':<14} {'Threshold':<20} {'Result':<6}",
        f"{'-'*22} {'-'*14} {'-'*20} {'-'*6}",
    ]

    for c in result.criteria:
        res = "SKIP" if c.skipped else ("PASS" if c.passed else "FAIL")
        lines.append(f"{c.name:<22} {c.value:<14} {c.threshold:<20} {res:<6}")

    lines.append("")
    markers = {"READY": "✓", "BORDERLINE": "~", "NOT READY": "✗"}
    lines.append(
        f"Verdict: {markers.get(result.verdict, '?')} {result.verdict} ({result.passed_count}/{result.total_count})"
    )

    if result.recommendations:
        lines.append("")
        lines.append("Recommendations:")
        for rec in result.recommendations:
            lines.append(f"  - {rec}")

    if result.exit_reasons:
        lines.append("")
        lines.append("Exit reasons:")
        for reason, count in result.exit_reasons.items():
            lines.append(f"  {reason}: {count}")

    return "\n".join(lines)


def result_to_dict(result: GraduationResult) -> dict:
    return {
        "bot_key": result.bot_key,
        "strategy": result.strategy,
        "exchange": result.exchange,
        "tier": result.tier,
        "verdict": result.verdict,
        "passed": result.passed_count,
        "total": result.total_count,
        "total_trades": result.total_trades,
        "total_pnl": round(result.total_pnl, 2),
        "days_active": result.days_active,
        "criteria": [
            {
                "name": c.name,
                "passed": c.passed,
                "skipped": c.skipped,
                "value": c.value,
                "threshold": c.threshold,
                "details": c.details,
            }
            for c in result.criteria
        ],
        "recommendations": result.recommendations,
        "exit_reasons": result.exit_reasons,
    }


# ---------------------------------------------------------------------------
# Telegram notification
# ---------------------------------------------------------------------------


def notify_ready_bots(results: list[GraduationResult]) -> None:
    """Send Telegram alerts for bots that are READY to graduate."""
    ready = [r for r in results if r.verdict == "READY"]
    if not ready:
        return

    try:
        env_path = PROJECT_ROOT / ".env"
        if env_path.exists():
            for line in env_path.read_text().splitlines():
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, value = line.split("=", 1)
                os.environ.setdefault(key.strip(), value.strip())

        sys.path.insert(0, str(PROJECT_ROOT))
        from notifications.telegram_alerts import TelegramAlerter

        alerter = TelegramAlerter()

        lines = ["<b>🎓 Strategy Graduation Report</b>", ""]
        for r in ready:
            lines.append(
                f"<b>{r.bot_key}</b> — READY TO GRADUATE\n"
                f"  {r.strategy} on {r.exchange} ({r.tier} tier)\n"
                f"  {r.total_trades} trades, ${r.total_pnl:.2f} P&L, {r.days_active}d\n"
                f"  Passed: {r.passed_count}/{r.total_count}\n"
            )
        lines.append(
            "Run: <code>trading-ctl.sh promote &lt;bot-key&gt;</code>"
        )
        alerter._send_message("\n".join(lines))
    except Exception as exc:
        print(f"Warning: Telegram notification failed: {exc}", file=sys.stderr)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Evaluate bot graduation readiness"
    )
    parser.add_argument("--bot", help="Evaluate a specific bot by key")
    parser.add_argument("--json", action="store_true", help="JSON output")
    parser.add_argument(
        "--notify", action="store_true", help="Telegram alert for READY bots"
    )
    args = parser.parse_args()

    bots = parse_bot_registry()
    if not bots:
        msg = "No bots found in trading-ctl.sh registry."
        if args.json:
            print(json.dumps({"error": msg}, indent=2))
        else:
            print(msg)
        return 1

    # Filter to paper bots (or specific bot)
    if args.bot:
        targets = [b for b in bots if b["key"] == args.bot]
        if not targets:
            msg = f"Bot '{args.bot}' not found in registry."
            if args.json:
                print(json.dumps({"error": msg}, indent=2))
            else:
                print(msg)
            return 1
    else:
        targets = [b for b in bots if b["mode"] == "paper"]

    if not targets:
        msg = "No paper bots to evaluate."
        if args.json:
            print(json.dumps({"error": msg}, indent=2))
        else:
            print(msg)
        return 0

    # Evaluate
    results = [evaluate_bot(bot) for bot in targets]

    # Write graduation status JSON for TUI consumption
    status = {
        "timestamp": datetime.now(UTC).isoformat(),
        "bots": {r.bot_key: result_to_dict(r) for r in results},
    }
    status_path = USER_DATA / "graduation_status.json"
    status_path.parent.mkdir(parents=True, exist_ok=True)
    status_path.write_text(json.dumps(status, indent=2))

    # Output
    if args.json:
        print(json.dumps(status, indent=2))
    else:
        for result in results:
            print(render_result(result))
        print(f"\nGraduation status written to {status_path}")

    # Notify
    if args.notify:
        notify_ready_bots(results)

    return 0 if any(r.verdict == "READY" for r in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
