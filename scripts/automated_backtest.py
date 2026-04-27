#!/usr/bin/env python3
"""Automated multi-strategy backtesting pipeline with report generation.

This script runs Freqtrade backtests across multiple strategies, timeframes,
and date ranges, then exports rich JSON and HTML reports.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import math
import os
import subprocess
import sys
import tempfile
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from threading import Lock
from typing import Any, Optional

import numpy as np
import pandas as pd

try:
    import matplotlib.pyplot as plt
except ImportError as exc:
    raise SystemExit(
        "matplotlib is required for report chart generation. "
        "Install it in your environment and retry."
    ) from exc


LOGGER = logging.getLogger(__name__)

SUPPORTED_TIMEFRAMES = {"1d", "4h", "1h", "15m", "5m"}
SUPPORTED_DATE_RANGES = {"3mo", "6mo", "1yr", "3yr", "5yr"}

DATE_RANGE_DAYS = {
    "3mo": 90,
    "6mo": 180,
    "1yr": 365,
    "3yr": 365 * 3,
    "5yr": 365 * 5,
}


@dataclass(frozen=True)
class BacktestJob:
    strategy: str
    timeframe: str
    date_range: str
    timerange: str

    def label(self) -> str:
        return f"{self.strategy} | {self.timeframe} | {self.date_range}"


@dataclass
class BacktestRunResult:
    strategy: str
    timeframe: str
    date_range: str
    timerange: str
    status: str
    source: str
    metrics: dict[str, Any]
    metadata: dict[str, Any]
    error: Optional[str] = None
    charts: Optional[dict[str, str]] = None


class ProgressBar:
    def __init__(self, total: int, enabled: bool = True):
        self.total = total
        self.count = 0
        self.enabled = enabled
        self.lock = Lock()
        self._bar = None

        if not enabled:
            return

        try:
            from tqdm import tqdm  # type: ignore

            self._bar = tqdm(total=total, desc="Backtests", unit="job")
        except Exception:
            self._bar = None
            print(f"Backtests: 0/{self.total}", flush=True)

    def update(self, message: Optional[str] = None) -> None:
        if not self.enabled:
            return

        with self.lock:
            self.count += 1
            if self._bar is not None:
                self._bar.update(1)
                if message:
                    self._bar.set_postfix_str(message)
            else:
                suffix = f" - {message}" if message else ""
                print(
                    f"Backtests: {self.count}/{self.total}{suffix}", flush=True
                )

    def close(self) -> None:
        if self._bar is not None:
            self._bar.close()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Automated backtesting pipeline with JSON/HTML reports.",
    )
    parser.add_argument(
        "--strategies",
        type=str,
        default="all",
        help="Comma-separated strategies or 'all' (default: all)",
    )
    parser.add_argument(
        "--timeframes",
        type=str,
        default="1d,4h,1h,15m,5m",
        help="Comma-separated timeframes (default: 1d,4h,1h,15m,5m)",
    )
    parser.add_argument(
        "--date-ranges",
        type=str,
        default="3mo,6mo,1yr,3yr,5yr",
        help="Comma-separated ranges (3mo,6mo,1yr,3yr,5yr)",
    )
    parser.add_argument("--exchange", type=str, default="binanceus")
    parser.add_argument("--tier", type=str, default="starter")
    parser.add_argument("--pairlist", type=str, default="spot-top10")
    parser.add_argument(
        "--backtest-config",
        type=str,
        default="full-6mo.json",
        help="Backtest config in config/backtest/ (default: full-6mo.json)",
    )
    parser.add_argument(
        "--output-dir",
        type=str,
        default="user_data/automated_backtest_reports",
        help="Directory for generated reports",
    )
    parser.add_argument(
        "--cache-dir",
        type=str,
        default="user_data/backtest_cache",
        help="Cache directory for completed job results",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=min(4, max(1, (os.cpu_count() or 1))),
        help="Parallel workers for strategy backtests",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=3600,
        help="Per-backtest timeout seconds (default: 3600)",
    )
    parser.add_argument(
        "--force-refresh", action="store_true", help="Ignore cache and rerun"
    )
    parser.add_argument(
        "--fail-fast",
        action="store_true",
        help="Stop on first execution failure",
    )
    parser.add_argument(
        "--strategy-path",
        type=str,
        default="strategies/crypto",
        help="Path containing strategy python files",
    )
    parser.add_argument(
        "--progress",
        action="store_true",
        help="Enable progress bar output",
    )
    parser.add_argument(
        "--log-level",
        type=str,
        default="INFO",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
    )
    return parser.parse_args()


def setup_logging(level: str) -> None:
    logging.basicConfig(
        level=getattr(logging, level.upper()),
        format="%(asctime)s | %(levelname)s | %(message)s",
    )


def split_csv(value: str) -> list[str]:
    return [item.strip() for item in value.split(",") if item.strip()]


def validate_inputs(
    args: argparse.Namespace,
    project_root: Path,
) -> tuple[list[str], list[str], list[str]]:
    strategy_path = project_root / args.strategy_path
    if not strategy_path.exists():
        raise FileNotFoundError(f"Strategy path not found: {strategy_path}")

    strategies = resolve_strategies(args.strategies, strategy_path)
    timeframes = normalize_timeframes(split_csv(args.timeframes))
    date_ranges = normalize_date_ranges(split_csv(args.date_ranges))

    exchange_cfg = (
        project_root / "config" / "exchange" / f"{args.exchange}.json"
    )
    tier_cfg = project_root / "config" / "tiers" / f"{args.tier}.json"
    pairlist_cfg = (
        project_root / "config" / "pairlist" / f"{args.pairlist}.json"
    )
    backtest_cfg = project_root / "config" / "backtest" / args.backtest_config

    missing = [
        str(path)
        for path in (exchange_cfg, tier_cfg, pairlist_cfg, backtest_cfg)
        if not path.exists()
    ]
    if missing:
        raise FileNotFoundError(
            "Required config files are missing:\n" + "\n".join(missing),
        )

    if args.workers < 1:
        raise ValueError("--workers must be >= 1")
    if args.timeout < 1:
        raise ValueError("--timeout must be >= 1")

    return strategies, timeframes, date_ranges


def resolve_strategies(selector: str, strategy_path: Path) -> list[str]:
    available = sorted(
        item.stem
        for item in strategy_path.glob("*.py")
        if not item.name.startswith("_") and item.name != "__init__.py"
    )
    if not available:
        raise ValueError(f"No strategies found in {strategy_path}")

    requested = split_csv(selector)
    if not requested:
        raise ValueError("No strategies specified")

    if len(requested) == 1 and requested[0].lower() == "all":
        return available

    unknown = [item for item in requested if item not in available]
    if unknown:
        raise ValueError(
            f"Unknown strategies: {unknown}. Available: {available}",
        )
    return requested


def normalize_timeframes(values: list[str]) -> list[str]:
    if not values:
        raise ValueError("At least one timeframe is required")
    invalid = [value for value in values if value not in SUPPORTED_TIMEFRAMES]
    if invalid:
        raise ValueError(
            f"Unsupported timeframe(s): {invalid}. Supported: {sorted(SUPPORTED_TIMEFRAMES)}",
        )
    return values


def normalize_date_ranges(values: list[str]) -> list[str]:
    if not values:
        raise ValueError("At least one date range is required")
    invalid = [value for value in values if value not in SUPPORTED_DATE_RANGES]
    if invalid:
        raise ValueError(
            f"Unsupported date range(s): {invalid}. Supported: {sorted(SUPPORTED_DATE_RANGES)}",
        )
    return values


def make_timerange(range_label: str, end_dt: datetime) -> str:
    if range_label not in DATE_RANGE_DAYS:
        raise ValueError(f"Unsupported range label: {range_label}")
    start_dt = end_dt - timedelta(days=DATE_RANGE_DAYS[range_label])
    return f"{start_dt.strftime('%Y%m%d')}-{end_dt.strftime('%Y%m%d')}"


def build_jobs(
    strategies: list[str],
    timeframes: list[str],
    date_ranges: list[str],
    end_dt: datetime,
) -> list[BacktestJob]:
    jobs: list[BacktestJob] = []
    for strategy in strategies:
        for timeframe in timeframes:
            for date_range in date_ranges:
                jobs.append(
                    BacktestJob(
                        strategy=strategy,
                        timeframe=timeframe,
                        date_range=date_range,
                        timerange=make_timerange(date_range, end_dt),
                    )
                )
    return jobs


def file_fingerprint(path: Path) -> str:
    stat = path.stat()
    return f"{path.name}:{int(stat.st_mtime)}:{stat.st_size}"


def cache_key_for_job(
    job: BacktestJob,
    args: argparse.Namespace,
    project_root: Path,
) -> str:
    strategy_file = project_root / args.strategy_path / f"{job.strategy}.py"
    config_files = [
        project_root / "config" / "exchange" / f"{args.exchange}.json",
        project_root / "config" / "tiers" / f"{args.tier}.json",
        project_root / "config" / "pairlist" / f"{args.pairlist}.json",
        project_root / "config" / "backtest" / args.backtest_config,
    ]
    payload = {
        "job": asdict(job),
        "exchange": args.exchange,
        "tier": args.tier,
        "pairlist": args.pairlist,
        "backtest_config": args.backtest_config,
        "strategy_fingerprint": file_fingerprint(strategy_file),
        "config_fingerprints": [
            file_fingerprint(path) for path in config_files
        ],
        "cache_version": 1,
    }
    digest = hashlib.sha256(
        json.dumps(payload, sort_keys=True).encode("utf-8")
    ).hexdigest()
    return digest


def get_cache_path(cache_dir: Path, cache_key: str) -> Path:
    return cache_dir / f"{cache_key}.json"


def load_cached_result(cache_file: Path) -> Optional[BacktestRunResult]:
    if not cache_file.exists():
        return None
    try:
        raw = json.loads(cache_file.read_text())
        result = BacktestRunResult(**raw)
        result.source = "cache"
        return result
    except Exception as exc:
        LOGGER.warning(
            "Ignoring unreadable cache file %s: %s", cache_file, exc
        )
        return None


def save_cached_result(cache_file: Path, result: BacktestRunResult) -> None:
    cache_file.parent.mkdir(parents=True, exist_ok=True)
    cache_file.write_text(json.dumps(asdict(result), indent=2))


def parse_backtest_zip(zip_path: Path, strategy: str) -> dict[str, Any]:
    with zipfile.ZipFile(zip_path, "r") as archive:
        json_members = [
            name
            for name in archive.namelist()
            if name.endswith(".json") and not name.endswith("_config.json")
        ]
        if not json_members:
            raise ValueError(f"No result JSON found in archive: {zip_path}")
        payload = json.loads(archive.read(json_members[0]).decode("utf-8"))

    strategy_map = payload.get("strategy", {})
    if strategy in strategy_map:
        return strategy_map[strategy]
    if strategy_map:
        first_key = next(iter(strategy_map.keys()))
        LOGGER.warning(
            "Requested strategy %s not found in payload, using %s",
            strategy,
            first_key,
        )
        return strategy_map[first_key]

    raise ValueError(f"No strategy data found in payload: {zip_path}")


def ratio_or_zero(value: Any) -> float:
    if value is None:
        return 0.0
    try:
        ratio = float(value)
    except (TypeError, ValueError):
        return 0.0

    if math.isinf(ratio) or math.isnan(ratio):
        return 0.0
    if ratio <= -99.0:
        return 0.0
    return ratio


def to_datetime(value: Any) -> Optional[datetime]:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value / 1000.0, tz=timezone.utc)
    if isinstance(value, str):
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%d/%m/%Y"):
            try:
                dt = datetime.strptime(value, fmt)
                return dt.replace(tzinfo=timezone.utc)
            except ValueError:
                continue
    return None


def build_monthly_returns(
    strategy_data: dict[str, Any],
    trades: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    starting_balance = float(strategy_data.get("starting_balance") or 1.0)

    periodic = strategy_data.get("periodic_breakdown") or {}
    monthly_periodic = periodic.get("month") or []
    if monthly_periodic:
        rows = []
        for item in monthly_periodic:
            dt = to_datetime(item.get("date_ts")) or to_datetime(
                item.get("date")
            )
            if dt is None:
                continue
            profit_abs = float(item.get("profit_abs") or 0.0)
            rows.append(
                {
                    "year": int(dt.year),
                    "month": int(dt.month),
                    "month_name": dt.strftime("%b"),
                    "profit_abs": profit_abs,
                    "return_pct": (
                        (profit_abs / starting_balance * 100.0)
                        if starting_balance
                        else 0.0
                    ),
                }
            )
        return rows

    if not trades:
        return []

    frame = pd.DataFrame(trades)
    if frame.empty or "close_date" not in frame.columns:
        return []

    frame["close_dt"] = pd.to_datetime(
        frame["close_date"], errors="coerce", utc=True
    )
    frame = frame.dropna(subset=["close_dt"])
    if frame.empty:
        return []

    profit_series = (
        frame["profit_abs"]
        if "profit_abs" in frame.columns
        else pd.Series(0.0, index=frame.index)
    )
    profit_numeric = pd.to_numeric(profit_series, errors="coerce")
    if isinstance(profit_numeric, pd.Series):
        frame["profit_abs"] = profit_numeric.fillna(0.0)
    else:
        frame["profit_abs"] = pd.Series(
            profit_numeric, index=frame.index
        ).fillna(0.0)
    grouped = (
        frame.assign(
            year=frame["close_dt"].dt.year, month=frame["close_dt"].dt.month
        )
        .groupby(["year", "month"], as_index=False)["profit_abs"]
        .sum()
    )

    rows = []
    for _, grouped_row in grouped.iterrows():
        year = int(grouped_row["year"])
        month = int(grouped_row["month"])
        profit_abs = float(grouped_row["profit_abs"])
        month_dt = datetime(year, month, 1, tzinfo=timezone.utc)
        rows.append(
            {
                "year": year,
                "month": month,
                "month_name": month_dt.strftime("%b"),
                "profit_abs": profit_abs,
                "return_pct": (
                    (profit_abs / starting_balance * 100.0)
                    if starting_balance
                    else 0.0
                ),
            }
        )
    return sorted(rows, key=lambda item: (item["year"], item["month"]))


def build_equity_curve(
    strategy_data: dict[str, Any],
    trades: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    start_balance = float(strategy_data.get("starting_balance") or 0.0)
    if not trades:
        return []

    frame = pd.DataFrame(trades)
    if frame.empty:
        return []

    close_series = (
        frame["close_date"]
        if "close_date" in frame.columns
        else pd.Series(None, index=frame.index)
    )
    frame["close_dt"] = pd.to_datetime(close_series, errors="coerce", utc=True)
    profit_series = (
        frame["profit_abs"]
        if "profit_abs" in frame.columns
        else pd.Series(0.0, index=frame.index)
    )
    profit_numeric = pd.to_numeric(profit_series, errors="coerce")
    if isinstance(profit_numeric, pd.Series):
        frame["profit_abs"] = profit_numeric.fillna(0.0)
    else:
        frame["profit_abs"] = pd.Series(
            profit_numeric, index=frame.index
        ).fillna(0.0)
    frame = frame.dropna(subset=["close_dt"]).sort_values("close_dt")
    if frame.empty:
        return []

    equity = start_balance
    peak = start_balance
    rows: list[dict[str, Any]] = []
    for _, row in frame.iterrows():
        equity += float(row["profit_abs"])
        peak = max(peak, equity)
        drawdown_pct = ((equity - peak) / peak * 100.0) if peak > 0 else 0.0
        rows.append(
            {
                "timestamp": str(row["close_dt"]),
                "equity": equity,
                "drawdown_pct": drawdown_pct,
            }
        )
    return rows


def extract_metrics(
    strategy_data: dict[str, Any], job: BacktestJob
) -> dict[str, Any]:
    trades = strategy_data.get("trades") or []
    total_trades = int(strategy_data.get("total_trades") or 0)
    wins = int(strategy_data.get("wins") or 0)
    losses = int(strategy_data.get("losses") or 0)

    starting_balance = float(strategy_data.get("starting_balance") or 0.0)
    final_balance = float(
        strategy_data.get("final_balance") or starting_balance
    )

    total_return_pct = float(strategy_data.get("profit_total") or 0.0) * 100.0
    if total_return_pct == 0.0 and starting_balance > 0:
        total_return_pct = (final_balance / starting_balance - 1.0) * 100.0

    monthly_returns = build_monthly_returns(strategy_data, trades)
    equity_curve = build_equity_curve(strategy_data, trades)

    trade_distribution = [
        float(item.get("profit_ratio") or 0.0) * 100.0
        for item in trades
        if isinstance(item, dict)
    ]

    average_trade_pct = 0.0
    if total_trades > 0:
        average_trade_pct = total_return_pct / total_trades

    win_rate_pct = float(strategy_data.get("winrate") or 0.0)
    if win_rate_pct <= 1.0:
        win_rate_pct *= 100.0

    metrics = {
        "total_return_pct": total_return_pct,
        "cagr_pct": float(strategy_data.get("cagr") or 0.0) * 100.0,
        "max_drawdown_pct": float(
            strategy_data.get("max_drawdown_account") or 0.0
        )
        * 100.0,
        "sharpe_ratio": ratio_or_zero(strategy_data.get("sharpe")),
        "sortino_ratio": ratio_or_zero(strategy_data.get("sortino")),
        "calmar_ratio": ratio_or_zero(strategy_data.get("calmar")),
        "win_rate_pct": win_rate_pct,
        "profit_factor": ratio_or_zero(strategy_data.get("profit_factor")),
        "average_trade_pct": average_trade_pct,
        "total_trades": total_trades,
        "wins": wins,
        "losses": losses,
        "draws": int(strategy_data.get("draws") or 0),
        "starting_balance": starting_balance,
        "final_balance": final_balance,
        "monthly_returns": monthly_returns,
        "equity_curve": equity_curve,
        "trade_distribution": trade_distribution,
        "backtest_days": int(strategy_data.get("backtest_days") or 0),
        "timerange": job.timerange,
    }
    return metrics


def find_latest_zip(directory: Path) -> Optional[Path]:
    zips = sorted(
        directory.glob("*.zip"), key=lambda path: path.stat().st_mtime
    )
    return zips[-1] if zips else None


def execute_job(
    job: BacktestJob,
    args: argparse.Namespace,
    project_root: Path,
    cache_dir: Path,
) -> BacktestRunResult:
    cache_key = cache_key_for_job(job, args, project_root)
    cache_file = get_cache_path(cache_dir, cache_key)

    if not args.force_refresh:
        cached = load_cached_result(cache_file)
        if cached is not None:
            return cached

    exchange_cfg = (
        project_root / "config" / "exchange" / f"{args.exchange}.json"
    )
    tier_cfg = project_root / "config" / "tiers" / f"{args.tier}.json"
    pairlist_cfg = (
        project_root / "config" / "pairlist" / f"{args.pairlist}.json"
    )
    backtest_cfg = project_root / "config" / "backtest" / args.backtest_config
    strategy_path = project_root / args.strategy_path

    with tempfile.TemporaryDirectory(prefix="automated_bt_") as temp_dir:
        temp_path = Path(temp_dir)
        export_name = f"{job.strategy}_{job.timeframe}_{job.date_range}.json"

        cmd = [
            "freqtrade",
            "backtesting",
            "--config",
            str(exchange_cfg),
            "--config",
            str(pairlist_cfg),
            "--config",
            str(backtest_cfg),
            "--config",
            str(tier_cfg),
            "--strategy",
            job.strategy,
            "--strategy-path",
            str(strategy_path),
            "--timeframe",
            job.timeframe,
            "--timerange",
            job.timerange,
            "--export",
            "trades",
            "--backtest-directory",
            str(temp_path),
            "--backtest-filename",
            export_name,
        ]

        try:
            process = subprocess.run(
                cmd,
                cwd=str(project_root),
                capture_output=True,
                text=True,
                timeout=args.timeout,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            return BacktestRunResult(
                strategy=job.strategy,
                timeframe=job.timeframe,
                date_range=job.date_range,
                timerange=job.timerange,
                status="failed",
                source="runtime",
                metrics={},
                metadata={"command": cmd},
                error=f"Timeout after {args.timeout}s: {exc}",
            )
        except FileNotFoundError:
            return BacktestRunResult(
                strategy=job.strategy,
                timeframe=job.timeframe,
                date_range=job.date_range,
                timerange=job.timerange,
                status="failed",
                source="runtime",
                metrics={},
                metadata={"command": cmd},
                error="freqtrade binary not found in PATH",
            )
        except Exception as exc:
            return BacktestRunResult(
                strategy=job.strategy,
                timeframe=job.timeframe,
                date_range=job.date_range,
                timerange=job.timerange,
                status="failed",
                source="runtime",
                metrics={},
                metadata={"command": cmd},
                error=f"Unexpected runtime error: {exc}",
            )

        if process.returncode != 0:
            stderr_excerpt = process.stderr[-2000:]
            return BacktestRunResult(
                strategy=job.strategy,
                timeframe=job.timeframe,
                date_range=job.date_range,
                timerange=job.timerange,
                status="failed",
                source="runtime",
                metrics={},
                metadata={"command": cmd, "returncode": process.returncode},
                error=f"Backtest failed (exit {process.returncode}): {stderr_excerpt}",
            )

        zip_path = find_latest_zip(temp_path)
        if zip_path is None:
            return BacktestRunResult(
                strategy=job.strategy,
                timeframe=job.timeframe,
                date_range=job.date_range,
                timerange=job.timerange,
                status="failed",
                source="runtime",
                metrics={},
                metadata={"command": cmd},
                error="Freqtrade completed but did not produce a zip result artifact",
            )

        try:
            strategy_data = parse_backtest_zip(zip_path, job.strategy)
            metrics = extract_metrics(strategy_data, job)
        except Exception as exc:
            return BacktestRunResult(
                strategy=job.strategy,
                timeframe=job.timeframe,
                date_range=job.date_range,
                timerange=job.timerange,
                status="failed",
                source="runtime",
                metrics={},
                metadata={"command": cmd, "result_zip": str(zip_path)},
                error=f"Could not parse backtest artifact: {exc}",
            )

        result = BacktestRunResult(
            strategy=job.strategy,
            timeframe=job.timeframe,
            date_range=job.date_range,
            timerange=job.timerange,
            status="success",
            source="computed",
            metrics=metrics,
            metadata={"command": cmd, "result_zip": str(zip_path)},
        )

        save_cached_result(cache_file, result)
        return result


def chart_heatmap(
    monthly_returns: list[dict[str, Any]], output_path: Path, title: str
) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    fig, ax = plt.subplots(figsize=(9, 4))

    if not monthly_returns:
        ax.text(
            0.5,
            0.5,
            "No monthly return data",
            ha="center",
            va="center",
            fontsize=12,
        )
        ax.axis("off")
        fig.suptitle(f"Monthly Returns Heatmap - {title}")
        fig.tight_layout()
        fig.savefig(output_path, dpi=150)
        plt.close(fig)
        return

    frame = pd.DataFrame(monthly_returns)
    pivot = frame.pivot_table(
        index="year", columns="month", values="return_pct", aggfunc="sum"
    ).fillna(0.0)

    heatmap = ax.imshow(pivot.values, cmap="RdYlGn", aspect="auto")
    ax.set_yticks(np.arange(len(pivot.index)))
    ax.set_yticklabels(pivot.index.astype(str).tolist())
    ax.set_xticks(np.arange(len(pivot.columns)))
    ax.set_xticklabels(
        [
            datetime(2000, int(month), 1).strftime("%b")
            for month in pivot.columns
        ]
    )
    ax.set_title(f"Monthly Returns Heatmap - {title}")

    for i in range(len(pivot.index)):
        for j in range(len(pivot.columns)):
            ax.text(
                j,
                i,
                f"{pivot.values[i, j]:.1f}%",
                ha="center",
                va="center",
                fontsize=8,
            )

    fig.colorbar(heatmap, ax=ax, label="Return %")
    fig.tight_layout()
    fig.savefig(output_path, dpi=150)
    plt.close(fig)


def chart_drawdown(
    equity_curve: list[dict[str, Any]], output_path: Path, title: str
) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(10, 6), sharex=True)

    if not equity_curve:
        ax1.text(
            0.5, 0.5, "No equity data", ha="center", va="center", fontsize=12
        )
        ax1.axis("off")
        ax2.axis("off")
        fig.suptitle(f"Equity & Drawdown - {title}")
        fig.tight_layout()
        fig.savefig(output_path, dpi=150)
        plt.close(fig)
        return

    frame = pd.DataFrame(equity_curve)
    frame["timestamp"] = pd.to_datetime(
        frame["timestamp"], errors="coerce", utc=True
    )
    frame = frame.dropna(subset=["timestamp"])

    ax1.plot(
        frame["timestamp"], frame["equity"], color="#1f77b4", linewidth=1.8
    )
    ax1.set_ylabel("Equity")
    ax1.set_title(f"Equity Curve - {title}")
    ax1.grid(alpha=0.25)

    ax2.plot(
        frame["timestamp"],
        frame["drawdown_pct"],
        color="#d62728",
        linewidth=1.3,
    )
    ax2.fill_between(
        frame["timestamp"],
        frame["drawdown_pct"],
        0,
        color="#ff9896",
        alpha=0.4,
    )
    ax2.set_ylabel("Drawdown %")
    ax2.set_xlabel("Time")
    ax2.grid(alpha=0.25)

    fig.tight_layout()
    fig.savefig(output_path, dpi=150)
    plt.close(fig)


def chart_trade_distribution(
    trade_distribution: list[float], output_path: Path, title: str
) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    fig, ax = plt.subplots(figsize=(8, 4))

    if not trade_distribution:
        ax.text(
            0.5,
            0.5,
            "No trade distribution data",
            ha="center",
            va="center",
            fontsize=12,
        )
        ax.axis("off")
        fig.suptitle(f"Trade Return Distribution - {title}")
        fig.tight_layout()
        fig.savefig(output_path, dpi=150)
        plt.close(fig)
        return

    ax.hist(
        trade_distribution,
        bins=min(30, max(5, len(trade_distribution) // 2)),
        color="#17becf",
    )
    ax.axvline(0, color="black", linestyle="--", linewidth=1)
    ax.set_title(f"Trade Return Distribution - {title}")
    ax.set_xlabel("Return % per trade")
    ax.set_ylabel("Count")
    ax.grid(alpha=0.25)
    fig.tight_layout()
    fig.savefig(output_path, dpi=150)
    plt.close(fig)


def generate_charts_for_result(
    result: BacktestRunResult, charts_dir: Path
) -> dict[str, str]:
    safe_name = (
        f"{result.strategy}_{result.timeframe}_{result.date_range}".replace(
            "/", "_"
        )
    )
    title = f"{result.strategy} [{result.timeframe} / {result.date_range}]"

    heatmap_path = charts_dir / f"{safe_name}_monthly_heatmap.png"
    drawdown_path = charts_dir / f"{safe_name}_drawdown.png"
    distribution_path = charts_dir / f"{safe_name}_trade_distribution.png"

    chart_heatmap(
        result.metrics.get("monthly_returns", []), heatmap_path, title
    )
    chart_drawdown(
        result.metrics.get("equity_curve", []), drawdown_path, title
    )
    chart_trade_distribution(
        result.metrics.get("trade_distribution", []), distribution_path, title
    )

    return {
        "monthly_returns_heatmap": str(heatmap_path.name),
        "drawdown_chart": str(drawdown_path.name),
        "trade_distribution": str(distribution_path.name),
    }


def aggregate_summary(results: list[BacktestRunResult]) -> dict[str, Any]:
    successful = [item for item in results if item.status == "success"]
    failed = [item for item in results if item.status != "success"]

    if successful:
        returns = [
            item.metrics.get("total_return_pct", 0.0) for item in successful
        ]
        drawdowns = [
            item.metrics.get("max_drawdown_pct", 0.0) for item in successful
        ]
        sharpe = [item.metrics.get("sharpe_ratio", 0.0) for item in successful]
        best = max(
            successful,
            key=lambda item: item.metrics.get("total_return_pct", -999999.0),
        )
        worst = min(
            successful,
            key=lambda item: item.metrics.get("total_return_pct", 999999.0),
        )
    else:
        returns = []
        drawdowns = []
        sharpe = []
        best = None
        worst = None

    return {
        "total_jobs": len(results),
        "successful_jobs": len(successful),
        "failed_jobs": len(failed),
        "average_total_return_pct": (
            float(np.mean(returns)) if returns else 0.0
        ),
        "average_max_drawdown_pct": (
            float(np.mean(drawdowns)) if drawdowns else 0.0
        ),
        "average_sharpe_ratio": float(np.mean(sharpe)) if sharpe else 0.0,
        "best_run": (
            {
                "strategy": best.strategy,
                "timeframe": best.timeframe,
                "date_range": best.date_range,
                "total_return_pct": best.metrics.get("total_return_pct", 0.0),
            }
            if best
            else None
        ),
        "worst_run": (
            {
                "strategy": worst.strategy,
                "timeframe": worst.timeframe,
                "date_range": worst.date_range,
                "total_return_pct": worst.metrics.get("total_return_pct", 0.0),
            }
            if worst
            else None
        ),
    }


def to_html(
    results: list[BacktestRunResult],
    summary: dict[str, Any],
    generated_at: str,
) -> str:
    rows = []
    detail_sections = []

    for item in results:
        if item.status == "success":
            metrics = item.metrics
            charts = item.charts or {}
            row = (
                f"<tr>"
                f"<td>{item.strategy}</td><td>{item.timeframe}</td><td>{item.date_range}</td>"
                f"<td>{metrics.get('total_return_pct', 0.0):+.2f}%</td>"
                f"<td>{metrics.get('cagr_pct', 0.0):+.2f}%</td>"
                f"<td>{metrics.get('max_drawdown_pct', 0.0):.2f}%</td>"
                f"<td>{metrics.get('sharpe_ratio', 0.0):.2f}</td>"
                f"<td>{metrics.get('sortino_ratio', 0.0):.2f}</td>"
                f"<td>{metrics.get('calmar_ratio', 0.0):.2f}</td>"
                f"<td>{metrics.get('win_rate_pct', 0.0):.1f}%</td>"
                f"<td>{metrics.get('profit_factor', 0.0):.2f}</td>"
                f"<td>{metrics.get('average_trade_pct', 0.0):+.2f}%</td>"
                f"</tr>"
            )
            detail_sections.append(f"""
                <div class=\"card\">
                  <h3>{item.strategy} — {item.timeframe} / {item.date_range}</h3>
                  <p><strong>Timerange:</strong> {item.timerange}</p>
                  <div class=\"charts\">
                    <figure><img src=\"charts/{charts.get("monthly_returns_heatmap", "")}\" alt=\"Monthly heatmap\"></figure>
                    <figure><img src=\"charts/{charts.get("drawdown_chart", "")}\" alt=\"Drawdown chart\"></figure>
                    <figure><img src=\"charts/{charts.get("trade_distribution", "")}\" alt=\"Trade distribution\"></figure>
                  </div>
                </div>
                """)
        else:
            row = (
                f"<tr class='error'>"
                f"<td>{item.strategy}</td><td>{item.timeframe}</td><td>{item.date_range}</td>"
                f"<td colspan='9'>FAILED: {item.error or 'unknown error'}</td>"
                f"</tr>"
            )
        rows.append(row)

    best_text = "N/A"
    if summary.get("best_run"):
        best = summary["best_run"]
        best_text = (
            f"{best['strategy']} ({best['timeframe']}, {best['date_range']}) "
            f"{best['total_return_pct']:+.2f}%"
        )

    html = f"""
<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Automated Backtest Report</title>
  <style>
    body {{ font-family: Arial, sans-serif; margin: 20px; background: #f8f9fb; color: #1f2937; }}
    .container {{ max-width: 1400px; margin: 0 auto; }}
    .card {{ background: #fff; border-radius: 8px; padding: 16px; margin: 16px 0; box-shadow: 0 2px 6px rgba(0,0,0,0.08); }}
    .stats {{ display: grid; grid-template-columns: repeat(4, minmax(160px, 1fr)); gap: 12px; }}
    .stat {{ background: #f3f4f6; padding: 10px; border-radius: 6px; }}
    table {{ width: 100%; border-collapse: collapse; font-size: 13px; }}
    th, td {{ border-bottom: 1px solid #e5e7eb; padding: 8px; text-align: left; }}
    th {{ background: #f9fafb; position: sticky; top: 0; }}
    tr.error {{ background: #fef2f2; color: #991b1b; }}
    .charts {{ display: grid; grid-template-columns: repeat(3, minmax(280px, 1fr)); gap: 12px; }}
    .charts img {{ width: 100%; border: 1px solid #e5e7eb; border-radius: 6px; }}
  </style>
</head>
<body>
  <div class="container">
    <div class="card">
      <h1>Automated Backtest Report</h1>
      <p><strong>Generated:</strong> {generated_at}</p>
      <div class="stats">
        <div class="stat"><strong>Total Jobs</strong><br>{summary.get("total_jobs", 0)}</div>
        <div class="stat"><strong>Successful</strong><br>{summary.get("successful_jobs", 0)}</div>
        <div class="stat"><strong>Failed</strong><br>{summary.get("failed_jobs", 0)}</div>
        <div class="stat"><strong>Best Run</strong><br>{best_text}</div>
      </div>
    </div>

    <div class="card">
      <h2>Performance Table</h2>
      <table>
        <thead>
          <tr>
            <th>Strategy</th><th>Timeframe</th><th>Date Range</th>
            <th>Total Return</th><th>CAGR</th><th>Max DD</th>
            <th>Sharpe</th><th>Sortino</th><th>Calmar</th>
            <th>Win Rate</th><th>Profit Factor</th><th>Avg Trade</th>
          </tr>
        </thead>
        <tbody>
          {"".join(rows)}
        </tbody>
      </table>
    </div>

    {"".join(detail_sections)}
  </div>
</body>
</html>
"""
    return html


def run_jobs(
    jobs: list[BacktestJob],
    args: argparse.Namespace,
    project_root: Path,
    cache_dir: Path,
) -> list[BacktestRunResult]:
    if not jobs:
        return []

    results: list[BacktestRunResult] = []
    progress = ProgressBar(total=len(jobs), enabled=args.progress)

    if args.workers == 1 or len(jobs) == 1:
        for job in jobs:
            result = execute_job(job, args, project_root, cache_dir)
            results.append(result)
            progress.update(f"{job.label()} => {result.status}")
            if args.fail_fast and result.status != "success":
                break
        progress.close()
        return results

    with ThreadPoolExecutor(max_workers=args.workers) as executor:
        future_map = {
            executor.submit(
                execute_job, job, args, project_root, cache_dir
            ): job
            for job in jobs
        }
        for future in as_completed(future_map):
            job = future_map[future]
            try:
                result = future.result()
            except Exception as exc:
                result = BacktestRunResult(
                    strategy=job.strategy,
                    timeframe=job.timeframe,
                    date_range=job.date_range,
                    timerange=job.timerange,
                    status="failed",
                    source="runtime",
                    metrics={},
                    metadata={},
                    error=f"Unhandled worker exception: {exc}",
                )

            results.append(result)
            progress.update(f"{job.label()} => {result.status}")

            if args.fail_fast and result.status != "success":
                for pending in future_map:
                    pending.cancel()
                break

    progress.close()
    return sorted(
        results,
        key=lambda item: (item.strategy, item.timeframe, item.date_range),
    )


def write_reports(
    results: list[BacktestRunResult],
    args: argparse.Namespace,
    project_root: Path,
) -> tuple[Path, Path, Path]:
    output_dir = project_root / args.output_dir
    output_dir.mkdir(parents=True, exist_ok=True)

    run_id = datetime.now(tz=timezone.utc).strftime("%Y%m%d_%H%M%S")
    run_dir = output_dir / f"automated_backtest_{run_id}"
    charts_dir = run_dir / "charts"
    run_dir.mkdir(parents=True, exist_ok=True)
    charts_dir.mkdir(parents=True, exist_ok=True)

    for result in results:
        if result.status == "success":
            result.charts = generate_charts_for_result(result, charts_dir)

    summary = aggregate_summary(results)
    generated_at = datetime.now(tz=timezone.utc).isoformat()

    payload = {
        "generated_at": generated_at,
        "summary": summary,
        "results": [asdict(item) for item in results],
    }
    json_path = run_dir / "report.json"
    json_path.write_text(json.dumps(payload, indent=2))

    html = to_html(results, summary, generated_at)
    html_path = run_dir / "report.html"
    html_path.write_text(html)

    return run_dir, json_path, html_path


def main() -> int:
    args = parse_args()
    setup_logging(args.log_level)

    project_root = Path(__file__).resolve().parent.parent
    cache_dir = project_root / args.cache_dir
    cache_dir.mkdir(parents=True, exist_ok=True)

    try:
        strategies, timeframes, date_ranges = validate_inputs(
            args, project_root
        )
    except Exception as exc:
        LOGGER.error("Input validation failed: %s", exc)
        return 2

    end_dt = datetime.now(tz=timezone.utc)
    jobs = build_jobs(strategies, timeframes, date_ranges, end_dt)
    LOGGER.info(
        "Running %d backtests (%d strategies x %d timeframes x %d ranges) with %d worker(s)",
        len(jobs),
        len(strategies),
        len(timeframes),
        len(date_ranges),
        args.workers,
    )

    results = run_jobs(jobs, args, project_root, cache_dir)
    run_dir, json_path, html_path = write_reports(results, args, project_root)

    summary = aggregate_summary(results)
    LOGGER.info("Report directory: %s", run_dir)
    LOGGER.info("JSON report: %s", json_path)
    LOGGER.info("HTML report: %s", html_path)
    LOGGER.info(
        "Completed: %d success / %d failed",
        summary["successful_jobs"],
        summary["failed_jobs"],
    )

    return 1 if summary["failed_jobs"] > 0 else 0


if __name__ == "__main__":
    sys.exit(main())
