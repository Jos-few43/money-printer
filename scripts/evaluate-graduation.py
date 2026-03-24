#!/usr/bin/env python3
"""Evaluate if the trading bot is ready to graduate from paper to live trading."""

from __future__ import annotations

import argparse
import json
import math
import sqlite3
import statistics
import sys
import argparse
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any


@dataclass
class CriterionResult:
    name: str
    passed: bool
    value: str
    threshold: str
    details: str
    skipped: bool = False


def find_db_path() -> Path | None:
    project_root = Path(__file__).resolve().parents[1]
    home = Path.home()

    candidates = [
        project_root / "user_data" / "tradesbot.sqlite",
        project_root / "user_data" / "freqtrade.sqlite",
        home / ".freqtrade" / "tradesbot.sqlite",
        home / ".freqtrade" / "freqtrade.sqlite",
        home / "freqtrade" / "tradesbot.sqlite",
        home / "freqtrade" / "freqtrade.sqlite",
    ]

    for path in candidates:
        if path.exists() and path.is_file():
            return path

    search_roots = [project_root / "user_data", home / ".freqtrade", home / "freqtrade"]
    for root in search_roots:
        if root.exists() and root.is_dir():
            for db_file in sorted(root.glob("*.sqlite")):
                if db_file.is_file():
                    return db_file

    return None


def get_trades_columns(conn: sqlite3.Connection) -> set[str]:
    rows = conn.execute("PRAGMA table_info(trades)").fetchall()
    return {str(row[1]) for row in rows}


def resolve_column(columns: set[str], preferred: list[str]) -> str | None:
    for name in preferred:
        if name in columns:
            return name
    return None


def safe_pct(value: float) -> str:
    return f"{value * 100:.2f}%"


def fmt_pass(result: CriterionResult) -> str:
    if result.skipped:
        return "SKIP"
    return "PASS" if result.passed else "FAIL"


def get_closed_trades(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    conn.row_factory = sqlite3.Row
    columns = get_trades_columns(conn)

    open_date_col = resolve_column(columns, ["open_date_utc", "open_date"])
    close_date_col = resolve_column(columns, ["close_date_utc", "close_date"])
    close_profit_col = resolve_column(columns, ["close_profit"])
    close_profit_abs_col = resolve_column(columns, ["close_profit_abs"])
    exit_reason_col = resolve_column(columns, ["exit_reason", "sell_reason"])
    is_open_col = resolve_column(columns, ["is_open"])

    if not open_date_col or not close_date_col or not close_profit_col:
        return []

    select_close_profit_abs = (
        close_profit_abs_col if close_profit_abs_col else f"({close_profit_col})"
    )
    select_exit_reason = exit_reason_col if exit_reason_col else "'unknown'"

    where_parts = [f"{close_date_col} IS NOT NULL"]
    if is_open_col:
        where_parts.append(f"{is_open_col} = 0")
    where_clause = " AND ".join(where_parts)

    query = (
        f"SELECT {open_date_col} AS open_date, {close_date_col} AS close_date, "
        f"{close_profit_col} AS close_profit, {select_close_profit_abs} AS close_profit_abs, "
        f"{select_exit_reason} AS exit_reason "
        f"FROM trades WHERE {where_clause} ORDER BY {open_date_col} ASC"
    )
    return list(conn.execute(query).fetchall())


def parse_date(raw_value: Any) -> datetime | None:
    if raw_value is None:
        return None
    value = str(raw_value).strip()
    if not value:
        return None
    normalized = value.replace("Z", "+00:00")
    try:
        return datetime.fromisoformat(normalized)
    except ValueError:
        for fmt in ["%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%d %H:%M:%S"]:
            try:
                return datetime.strptime(value, fmt)
            except ValueError:
                continue
    return None


def evaluate(db_path: Path) -> dict[str, Any]:
    conn = sqlite3.connect(str(db_path))
    try:
        rows = get_closed_trades(conn)
    finally:
        conn.close()

    if not rows:
        return {
            "db_path": str(db_path),
            "criteria": [],
            "verdict": "NOT READY",
            "summary": {"passed": 0, "failed": 0, "skipped": 0, "total": 0},
            "exit_reason_breakdown": {},
            "recommendations": [
                "No closed trades found. Run the paper bot and close trades first."
            ],
            "notes": ["No trading data found — run paper bot first"],
        }

    total_closed = len(rows)
    profits = [float(row["close_profit"] or 0.0) for row in rows]
    profits_abs = [float(row["close_profit_abs"] or 0.0) for row in rows]

    win_count = sum(1 for p in profits if p > 0)
    win_rate = win_count / total_closed if total_closed else 0.0
    total_profit_abs = sum(profits_abs)

    daily_returns: dict[str, float] = {}
    daily_profit_abs: dict[str, float] = {}
    weekly_profit_abs: dict[str, float] = {}
    exit_reason_breakdown: dict[str, int] = {}

    equity = 1.0
    peak = 1.0
    max_drawdown = 0.0

    for row in rows:
        open_dt = parse_date(row["open_date"])
        if open_dt is None:
            continue

        day_key = open_dt.date().isoformat()
        iso_year, iso_week, _ = open_dt.isocalendar()
        week_key = f"{iso_year}-W{iso_week:02d}"

        p = float(row["close_profit"] or 0.0)
        p_abs = float(row["close_profit_abs"] or 0.0)

        daily_returns[day_key] = daily_returns.get(day_key, 0.0) + p
        daily_profit_abs[day_key] = daily_profit_abs.get(day_key, 0.0) + p_abs
        weekly_profit_abs[week_key] = weekly_profit_abs.get(week_key, 0.0) + p_abs

        reason = str(row["exit_reason"] or "unknown")
        exit_reason_breakdown[reason] = exit_reason_breakdown.get(reason, 0) + 1

        equity *= 1.0 + p
        if equity > peak:
            peak = equity
        current_drawdown = (peak - equity) / peak if peak > 0 else 0.0
        if current_drawdown > max_drawdown:
            max_drawdown = current_drawdown

    daily_return_values = list(daily_returns.values())
    daily_profit_abs_values = list(daily_profit_abs.values())
    weekly_profit_abs_values = list(weekly_profit_abs.values())

    sharpe_like_skipped = len(daily_return_values) < 5
    sharpe_like = 0.0
    if not sharpe_like_skipped and daily_return_values:
        std_dev = statistics.pstdev(daily_return_values)
        best_daily_return = max(daily_return_values)
        if std_dev == 0:
            sharpe_like = math.inf if best_daily_return > 0 else 0.0
        else:
            sharpe_like = best_daily_return / std_dev

    profitable_weeks = sum(1 for value in weekly_profit_abs_values if value > 0)
    week_ratio = (
        profitable_weeks / len(weekly_profit_abs_values)
        if weekly_profit_abs_values
        else 0.0
    )

    worst_daily_return = min(daily_return_values) if daily_return_values else 0.0

    criteria: list[CriterionResult] = [
        CriterionResult(
            name="Minimum trades",
            passed=total_closed >= 50,
            value=str(total_closed),
            threshold=">= 50 closed trades",
            details="Closed trades in database",
        ),
        CriterionResult(
            name="Win rate",
            passed=win_rate >= 0.55,
            value=safe_pct(win_rate),
            threshold=">= 55%",
            details=f"{win_count}/{total_closed} winning trades",
        ),
        CriterionResult(
            name="Profitability",
            passed=total_profit_abs > 0,
            value=f"{total_profit_abs:.8f}",
            threshold="SUM(close_profit_abs) > 0",
            details="Net absolute profit across closed trades",
        ),
        CriterionResult(
            name="Sharpe-like metric",
            passed=(sharpe_like >= 1.5) if not sharpe_like_skipped else False,
            value=(
                "insufficient data" if sharpe_like_skipped else f"{sharpe_like:.4f}"
            ),
            threshold=">= 1.5 (best_daily_return / std_dev)",
            details="Based on daily returns grouped by open date",
            skipped=sharpe_like_skipped,
        ),
        CriterionResult(
            name="Max drawdown",
            passed=max_drawdown <= 0.20,
            value=safe_pct(max_drawdown),
            threshold="<= 20%",
            details="Worst peak-to-trough drawdown from cumulative returns",
        ),
        CriterionResult(
            name="Consistency",
            passed=week_ratio >= 0.50,
            value=safe_pct(week_ratio),
            threshold=">= 50% profitable weeks",
            details=f"{profitable_weeks}/{len(weekly_profit_abs_values)} profitable weeks",
        ),
        CriterionResult(
            name="No catastrophic losses",
            passed=worst_daily_return >= -0.10,
            value=safe_pct(worst_daily_return),
            threshold=">= -10% worst daily return",
            details="Minimum daily return grouped by open date",
        ),
    ]

    failed = [c for c in criteria if not c.passed and not c.skipped]
    skipped = [c for c in criteria if c.skipped]
    passed = [c for c in criteria if c.passed and not c.skipped]

    recommendations: list[str] = []
    for criterion in criteria:
        if criterion.passed or criterion.skipped:
            continue
        if criterion.name == "Minimum trades":
            recommendations.append(
                "Keep paper trading until at least 50 closed trades are recorded."
            )
        elif criterion.name == "Win rate":
            recommendations.append(
                "Review entry filters and avoid low-conviction market conditions."
            )
        elif criterion.name == "Profitability":
            recommendations.append(
                "Check fee impact, stoploss settings, and position sizing for negative expectancy."
            )
        elif criterion.name == "Sharpe-like metric":
            recommendations.append(
                "Stabilize daily returns by reducing variance and avoiding large outlier losses."
            )
        elif criterion.name == "Max drawdown":
            recommendations.append(
                "Tighten risk controls: smaller stake, stricter stoploss, or stronger protections."
            )
        elif criterion.name == "Consistency":
            recommendations.append(
                "Aim for steadier weekly performance with fewer all-or-nothing trades."
            )
        elif criterion.name == "No catastrophic losses":
            recommendations.append(
                "Investigate high-loss days and cap downside with protections or lower leverage."
            )

    pass_count = len(passed)
    if pass_count == len(criteria):
        verdict = "READY TO GRADUATE"
    elif pass_count >= 4:
        verdict = "BORDERLINE"
    else:
        verdict = "NOT READY"

    return {
        "db_path": str(db_path),
        "criteria": [
            {
                "name": c.name,
                "passed": c.passed,
                "skipped": c.skipped,
                "value": c.value,
                "threshold": c.threshold,
                "details": c.details,
            }
            for c in criteria
        ],
        "summary": {
            "passed": len(passed),
            "failed": len(failed),
            "skipped": len(skipped),
            "total": len(criteria),
        },
        "verdict": verdict,
        "exit_reason_breakdown": dict(
            sorted(exit_reason_breakdown.items(), key=lambda item: item[0])
        ),
        "recommendations": recommendations,
        "notes": [],
    }


def render_table(results: dict[str, Any]) -> str:
    lines = []
    lines.append(f"Database: {results['db_path']}")
    lines.append("")
    lines.append(
        "+------------------------+--------------+-------------------------------+------+"
    )
    lines.append(
        "| Criterion              | Value        | Threshold                     | Res  |"
    )
    lines.append(
        "+------------------------+--------------+-------------------------------+------+"
    )

    for criterion in results["criteria"]:
        name = criterion["name"][:22].ljust(22)
        value = str(criterion["value"])[:12].ljust(12)
        threshold = str(criterion["threshold"])[:29].ljust(29)
        res = (
            "SKIP"
            if criterion["skipped"]
            else ("PASS" if criterion["passed"] else "FAIL")
        ).ljust(4)
        lines.append(f"| {name} | {value} | {threshold} | {res} |")

    lines.append(
        "+------------------------+--------------+-------------------------------+------+"
    )
    lines.append("")
    lines.append(f"Final verdict: {results['verdict']}")
    lines.append("")
    lines.append("Exit reason breakdown:")
    if results["exit_reason_breakdown"]:
        for reason, count in results["exit_reason_breakdown"].items():
            lines.append(f"  - {reason}: {count}")
    else:
        lines.append("  - none")

    lines.append("")
    lines.append("Recommendations:")
    if results["recommendations"]:
        for rec in results["recommendations"]:
            lines.append(f"  - {rec}")
    else:
        lines.append("  - All graduation criteria passed.")

    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Evaluate if the trading bot is ready to graduate from paper to live trading."
    )
    parser.add_argument("--json", action="store_true", help="Output machine-readable JSON")
    parser.add_argument("--db-path", type=Path, help="Path to specific SQLite database")
    args = parser.parse_args()
    
    json_mode = args.json
    
    if args.db_path:
        db_path = args.db_path
        if not db_path.exists():
            message = f"Database not found: {db_path}"
            if json_mode:
                print(json.dumps({"error": message, "verdict": "NOT READY"}, indent=2))
            else:
                print(message)
            return 1
    else:
        db_path = find_db_path()

    if db_path is None:
        message = "No trading data found — run paper bot first"
        if json_mode:
            print(json.dumps({"error": message, "verdict": "NOT READY"}, indent=2))
        else:
            print(message)
        return 1

    results = evaluate(db_path)

    if json_mode:
        print(json.dumps(results, indent=2))
    else:
        print(render_table(results))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
