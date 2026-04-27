from __future__ import annotations

import importlib
import json
import logging
import sqlite3
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any
from typing import Optional

import numpy as np
import pandas as pd

from regime.detector import RegimeDetector

logger = logging.getLogger(__name__)


@dataclass
class AttributionMetrics:
    alpha: float
    beta: float
    information_ratio: float
    strategy_total_return: float
    benchmark_total_return: float
    excess_return: float
    tracking_error: float


class AttributionAnalyzer:
    _ANNUALIZATION = {
        "D": 365,
        "W": 52,
        "M": 12,
        "H": 24 * 365,
    }

    def __init__(
        self,
        db_path: str = "trades.sqlite",
        initial_capital: float = 1000.0,
        risk_free_rate: float = 0.0,
        regime_detector: Optional[RegimeDetector] = None,
    ):
        self.db_path = Path(db_path)
        self.initial_capital = initial_capital
        self.risk_free_rate = risk_free_rate
        self.regime_detector = regime_detector or RegimeDetector()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        return conn

    def _table_columns(self, conn: sqlite3.Connection, table: str) -> set[str]:
        rows = conn.execute(f"PRAGMA table_info({table})").fetchall()
        return {row[1] for row in rows}

    def load_trades(
        self,
        strategy: Optional[str] = None,
        start_time: Optional[datetime] = None,
        end_time: Optional[datetime] = None,
    ) -> pd.DataFrame:
        conn = self._connect()
        try:
            cols = self._table_columns(conn, "trades")
            if not cols:
                return pd.DataFrame()

            pnl_expr = (
                "COALESCE(pnl, profit) AS pnl"
                if "pnl" in cols and "profit" in cols
                else ("pnl AS pnl" if "pnl" in cols else "profit AS pnl")
            )
            pnl_pct_expr = (
                "pnl_pct AS pnl_pct"
                if "pnl_pct" in cols
                else "NULL AS pnl_pct"
            )
            amount_expr = (
                "COALESCE(size, amount, 0) AS amount"
                if ({"size", "amount"} & cols)
                else "0 AS amount"
            )
            entry_expr = (
                "COALESCE(entry_price, open_rate, price) AS entry_price"
            )
            exit_expr = "COALESCE(exit_price, close_rate, price) AS exit_price"
            entry_time_expr = "COALESCE(entry_time, timestamp) AS entry_time"
            exit_time_expr = "COALESCE(exit_time, timestamp) AS exit_time"
            strategy_expr = (
                "strategy" if "strategy" in cols else "'unknown' AS strategy"
            )

            where_parts = ["1=1"]
            params: list[Any] = []

            if strategy and "strategy" in cols:
                where_parts.append("strategy = ?")
                params.append(strategy)
            if start_time:
                where_parts.append(f"{exit_time_expr.split(' AS ')[0]} >= ?")
                params.append(start_time.isoformat())
            if end_time:
                where_parts.append(f"{exit_time_expr.split(' AS ')[0]} <= ?")
                params.append(end_time.isoformat())

            query = f"""
                SELECT
                    COALESCE(pair, '') AS pair,
                    COALESCE(exchange, '') AS exchange,
                    COALESCE(side, 'long') AS side,
                    {amount_expr},
                    {entry_expr},
                    {exit_expr},
                    {entry_time_expr},
                    {exit_time_expr},
                    {pnl_expr},
                    {pnl_pct_expr},
                    {strategy_expr}
                FROM trades
                WHERE {" AND ".join(where_parts)}
            """

            frame = pd.read_sql_query(query, conn, params=params)
            if frame.empty:
                return frame

            frame["entry_time"] = pd.to_datetime(
                frame["entry_time"], errors="coerce", utc=True
            )
            frame["exit_time"] = pd.to_datetime(
                frame["exit_time"], errors="coerce", utc=True
            )
            frame["timestamp"] = frame["exit_time"].fillna(frame["entry_time"])

            for col in [
                "amount",
                "entry_price",
                "exit_price",
                "pnl",
                "pnl_pct",
            ]:
                frame[col] = pd.to_numeric(frame[col], errors="coerce")

            frame["side"] = (
                frame["side"].fillna("long").astype(str).str.lower()
            )
            frame["direction"] = frame["side"].map(self._normalize_direction)
            frame["asset_type"] = frame["pair"].map(self._infer_asset_type)
            frame = frame.dropna(subset=["timestamp"]).sort_values("timestamp")

            return frame.reset_index(drop=True)
        finally:
            conn.close()

    def analyze_attribution(
        self,
        trades: Optional[pd.DataFrame] = None,
        benchmark_prices: Optional[pd.DataFrame | pd.Series] = None,
        regime_price_data: Optional[dict[str, pd.DataFrame]] = None,
        strategy: Optional[str] = None,
        freq: str = "D",
    ) -> dict[str, Any]:
        if trades is None:
            trades = self.load_trades(strategy=strategy)

        if trades is None or trades.empty:
            return self._empty_result()

        returns_df = self._build_period_returns(
            trades, benchmark_prices=benchmark_prices, freq=freq
        )
        if returns_df.empty:
            return self._empty_result()

        decomposition = self._market_selection_timing(returns_df)
        metrics = self._compute_metrics(returns_df, freq=freq)

        enriched = self._annotate_regimes(trades.copy(), regime_price_data)
        breakdowns = {
            "direction": self._breakdown_by_direction(enriched),
            "market_regime": self._breakdown_by_regime(enriched),
            "time_of_day": self._breakdown_time_of_day(enriched),
            "day_of_week": self._breakdown_day_of_week(enriched),
            "asset_type": self._breakdown_by_asset(enriched),
        }

        contribution_totals = {
            "market": float(decomposition["market_effect"].sum()),
            "selection": float(decomposition["selection_effect"].sum()),
            "timing": float(decomposition["timing_effect"].sum()),
        }

        return {
            "generated_at": datetime.utcnow().isoformat(),
            "metrics": metrics.__dict__,
            "decomposition": decomposition,
            "contribution_totals": contribution_totals,
            "breakdowns": breakdowns,
            "aligned_returns": returns_df,
            "trade_count": int(len(trades)),
        }

    def track_performance_drift(
        self,
        aligned_returns: pd.DataFrame,
        window: int = 30,
        baseline_window: int = 90,
        threshold_zscore: float = 2.0,
        freq: str = "D",
    ) -> pd.DataFrame:
        required = {"strategy_return", "benchmark_return"}
        if (
            aligned_returns is None
            or aligned_returns.empty
            or not required.issubset(aligned_returns.columns)
        ):
            return pd.DataFrame()

        frame = aligned_returns.copy().sort_index()
        ann = self._annualization_factor(freq)
        min_window = max(5, int(window / 3))

        rolling = pd.DataFrame(index=frame.index)
        rolling["active_return"] = (
            frame["strategy_return"] - frame["benchmark_return"]
        )
        rolling["rolling_alpha"] = (
            rolling["active_return"]
            .rolling(window=window, min_periods=min_window)
            .mean()
            * ann
        )

        strategy_series = pd.Series(
            frame["strategy_return"], index=frame.index, dtype="float64"
        )
        benchmark_series = pd.Series(
            frame["benchmark_return"], index=frame.index, dtype="float64"
        )
        cov = strategy_series.rolling(window, min_periods=min_window).cov(
            benchmark_series
        )
        var = pd.Series(
            benchmark_series.rolling(window, min_periods=min_window).var(),
            index=frame.index,
            dtype="float64",
        )
        rolling["rolling_beta"] = (cov / var.replace(0.0, np.nan)).fillna(0.0)

        active_std = (
            rolling["active_return"]
            .rolling(window, min_periods=min_window)
            .std()
        )
        active_mean = (
            rolling["active_return"]
            .rolling(window, min_periods=min_window)
            .mean()
        )
        rolling["rolling_info_ratio"] = (
            (active_mean / active_std.replace(0, np.nan)) * np.sqrt(ann)
        ).fillna(0.0)
        rolling["rolling_win_rate"] = (
            (frame["strategy_return"] > 0)
            .astype(float)
            .rolling(window, min_periods=min_window)
            .mean()
        )

        for metric in [
            "rolling_alpha",
            "rolling_beta",
            "rolling_info_ratio",
            "rolling_win_rate",
        ]:
            baseline_mean = (
                rolling[metric]
                .rolling(baseline_window, min_periods=min_window)
                .mean()
            )
            baseline_std = (
                rolling[metric]
                .rolling(baseline_window, min_periods=min_window)
                .std()
                .replace(0, np.nan)
            )
            rolling[f"{metric}_z"] = (
                (rolling[metric] - baseline_mean) / baseline_std
            ).fillna(0.0)

        z_cols = [c for c in rolling.columns if c.endswith("_z")]
        rolling["drift_score"] = rolling[z_cols].abs().mean(axis=1)
        rolling["drift_flag"] = (
            rolling[z_cols].abs().max(axis=1) >= threshold_zscore
        )

        return rolling

    def generate_visualizations(
        self,
        attribution_result: dict[str, Any],
        output_dir: Optional[str] = None,
    ) -> dict[str, dict[str, Any]]:
        output_path = Path(output_dir) if output_dir else None
        if output_path is not None:
            output_path.mkdir(parents=True, exist_ok=True)

        figures = {
            "matplotlib": self._build_matplotlib_figures(attribution_result),
            "plotly": self._build_plotly_figures(attribution_result),
        }

        if output_path is not None:
            self._persist_figures(figures, output_path)

        return figures

    def generate_attribution_report(
        self,
        trades: Optional[pd.DataFrame] = None,
        benchmark_prices: Optional[pd.DataFrame | pd.Series] = None,
        regime_price_data: Optional[dict[str, pd.DataFrame]] = None,
        strategy: Optional[str] = None,
        freq: str = "D",
        output_dir: Optional[str] = None,
    ) -> dict[str, Any]:
        result = self.analyze_attribution(
            trades=trades,
            benchmark_prices=benchmark_prices,
            regime_price_data=regime_price_data,
            strategy=strategy,
            freq=freq,
        )

        if result["aligned_returns"].empty:
            return result

        drift = self.track_performance_drift(
            result["aligned_returns"], freq=freq
        )
        result["performance_drift"] = drift
        result["visualizations"] = self.generate_visualizations(
            result, output_dir=output_dir
        )

        if output_dir:
            self._persist_report(result, Path(output_dir))

        return result

    def _build_period_returns(
        self,
        trades: pd.DataFrame,
        benchmark_prices: Optional[pd.DataFrame | pd.Series],
        freq: str,
    ) -> pd.DataFrame:
        frame = trades.copy()
        frame = frame.dropna(subset=["timestamp"]).sort_values("timestamp")
        if frame.empty:
            return pd.DataFrame()

        frame["period"] = frame["timestamp"].dt.floor(freq)

        period_pnl = (
            frame.groupby("period", as_index=True)["pnl"]
            .sum(min_count=1)
            .fillna(0.0)
        )
        period_pnl = period_pnl.sort_index()

        prev_equity = self.initial_capital + period_pnl.cumsum().shift(
            1
        ).fillna(0.0)
        prev_equity = prev_equity.replace(0, np.nan)
        strategy_return = (
            (period_pnl / prev_equity)
            .replace([np.inf, -np.inf], np.nan)
            .fillna(0.0)
        )

        exposure = self._estimate_period_exposure(frame, freq).reindex(
            strategy_return.index
        )
        exposure = exposure.ffill().fillna(1.0).clip(-1.0, 1.0)

        benchmark_return = self._benchmark_returns(
            benchmark_prices, strategy_return.index, freq
        )

        aligned = pd.DataFrame(
            {
                "strategy_return": strategy_return,
                "benchmark_return": benchmark_return,
                "exposure": exposure,
            }
        ).fillna(0.0)

        return aligned.sort_index()

    def _estimate_period_exposure(
        self, trades: pd.DataFrame, freq: str
    ) -> pd.Series:
        frame = trades.copy()
        frame["period"] = frame["timestamp"].dt.floor(freq)
        frame["direction_sign"] = (
            frame["direction"]
            .replace({"long": 1.0, "short": -1.0})
            .astype(float)
        )

        notional = frame["amount"].fillna(0.0) * frame["entry_price"].fillna(
            frame["exit_price"]
        ).fillna(0.0)
        frame["notional"] = np.where(
            notional > 0, notional, frame["amount"].abs().fillna(1.0)
        )

        gross = frame.groupby("period")["notional"].sum().replace(0.0, np.nan)
        net = (
            (frame["direction_sign"] * frame["notional"])
            .groupby(frame["period"])
            .sum()
        )
        exposure = (net / gross).replace([np.inf, -np.inf], np.nan).fillna(0.0)

        return exposure

    def _benchmark_returns(
        self,
        benchmark_prices: Optional[pd.DataFrame | pd.Series],
        target_index: pd.DatetimeIndex,
        freq: str,
    ) -> pd.Series:
        if benchmark_prices is None:
            return pd.Series(0.0, index=target_index)

        if isinstance(benchmark_prices, pd.Series):
            close = benchmark_prices.copy()
        elif "close" in benchmark_prices.columns:
            close = benchmark_prices["close"].copy()
        else:
            first_col = benchmark_prices.columns[0]
            close = benchmark_prices[first_col].copy()

        close.index = pd.to_datetime(close.index, utc=True)
        close = close.sort_index().resample(freq).last().ffill()
        returns = (
            close.pct_change().replace([np.inf, -np.inf], np.nan).fillna(0.0)
        )

        return returns.reindex(target_index).ffill().fillna(0.0)

    def _market_selection_timing(
        self, returns_df: pd.DataFrame
    ) -> pd.DataFrame:
        frame = returns_df.copy()
        avg_exposure = (
            float(frame["exposure"].mean()) if not frame.empty else 1.0
        )

        frame["market_effect"] = avg_exposure * frame["benchmark_return"]
        frame["timing_effect"] = (frame["exposure"] - avg_exposure) * frame[
            "benchmark_return"
        ]
        frame["selection_effect"] = frame["strategy_return"] - (
            frame["market_effect"] + frame["timing_effect"]
        )

        selected = frame[
            [
                "strategy_return",
                "benchmark_return",
                "exposure",
                "market_effect",
                "selection_effect",
                "timing_effect",
            ]
        ]
        return pd.DataFrame(selected)

    def _compute_metrics(
        self, returns_df: pd.DataFrame, freq: str
    ) -> AttributionMetrics:
        strategy = pd.Series(
            returns_df["strategy_return"],
            index=returns_df.index,
            dtype="float64",
        )
        benchmark = pd.Series(
            returns_df["benchmark_return"],
            index=returns_df.index,
            dtype="float64",
        )
        active = strategy - benchmark

        ann = self._annualization_factor(freq)
        rf_period = self.risk_free_rate / ann

        benchmark_var = benchmark.var()
        beta = (
            float(strategy.cov(benchmark) / benchmark_var)
            if benchmark_var > 0
            else 0.0
        )

        alpha_series = strategy - (rf_period + beta * (benchmark - rf_period))
        alpha = float(alpha_series.mean() * ann)

        tracking_error = (
            float(active.std() * np.sqrt(ann)) if len(active) > 1 else 0.0
        )
        information_ratio = (
            float((active.mean() / active.std()) * np.sqrt(ann))
            if active.std() > 0
            else 0.0
        )

        strategy_total = float((1.0 + strategy).prod() - 1.0)
        benchmark_total = float((1.0 + benchmark).prod() - 1.0)

        return AttributionMetrics(
            alpha=alpha,
            beta=beta,
            information_ratio=information_ratio,
            strategy_total_return=strategy_total,
            benchmark_total_return=benchmark_total,
            excess_return=strategy_total - benchmark_total,
            tracking_error=tracking_error,
        )

    def _annotate_regimes(
        self,
        trades: pd.DataFrame,
        regime_price_data: Optional[dict[str, pd.DataFrame]],
    ) -> pd.DataFrame:
        trades["market_regime"] = "unknown"
        if trades.empty or not regime_price_data:
            return trades

        detector = RegimeDetector(
            lookback_periods=self.regime_detector.lookback,
            volatility_window=self.regime_detector.vol_window,
            adx_threshold=self.regime_detector.adx_threshold,
            vol_percentile_low=self.regime_detector.vol_low,
            vol_percentile_high=self.regime_detector.vol_high,
        )

        for pair, pair_trades in trades.groupby("pair"):
            market = regime_price_data.get(str(pair))
            if market is None or market.empty:
                continue

            market = market.copy()
            market.index = pd.to_datetime(market.index, utc=True)
            market = market.sort_index()

            if "close" not in market.columns:
                continue

            for idx, trade in pair_trades.iterrows():
                ts = trade["timestamp"]
                history = market.loc[market.index <= ts].tail(
                    max(detector.lookback + 5, 30)
                )
                if len(history) < detector.lookback:
                    continue

                result = detector.detect_regime(
                    closes=history["close"].to_numpy(dtype=float),
                    highs=(
                        history["high"].to_numpy(dtype=float)
                        if "high" in history.columns
                        else None
                    ),
                    lows=(
                        history["low"].to_numpy(dtype=float)
                        if "low" in history.columns
                        else None
                    ),
                    volumes=(
                        history["volume"].to_numpy(dtype=float)
                        if "volume" in history.columns
                        else None
                    ),
                )
                regime = result.get("type")
                trades.at[idx, "market_regime"] = getattr(
                    regime, "value", str(regime)
                )

        return trades

    def _breakdown_by_direction(self, trades: pd.DataFrame) -> pd.DataFrame:
        return self._summarize_trade_groups(trades, "direction")

    def _breakdown_by_regime(self, trades: pd.DataFrame) -> pd.DataFrame:
        return self._summarize_trade_groups(trades, "market_regime")

    def _breakdown_time_of_day(self, trades: pd.DataFrame) -> pd.DataFrame:
        frame = trades.copy()
        frame["hour"] = frame["timestamp"].dt.hour.astype("Int64")
        return self._summarize_trade_groups(frame, "hour")

    def _breakdown_day_of_week(self, trades: pd.DataFrame) -> pd.DataFrame:
        frame = trades.copy()
        frame["day_of_week"] = frame["timestamp"].dt.day_name()
        return self._summarize_trade_groups(frame, "day_of_week")

    def _breakdown_by_asset(self, trades: pd.DataFrame) -> pd.DataFrame:
        return self._summarize_trade_groups(trades, "asset_type")

    def _summarize_trade_groups(
        self, trades: pd.DataFrame, group_col: str
    ) -> pd.DataFrame:
        frame = trades.copy()
        if frame.empty or group_col not in frame.columns:
            return pd.DataFrame()

        pnl_series = pd.Series(
            pd.to_numeric(frame["pnl"], errors="coerce"),
            index=frame.index,
            dtype="float64",
        ).fillna(0.0)
        frame["pnl"] = pnl_series
        if "pnl_pct" in frame.columns:
            frame["pnl_pct"] = self._normalize_pnl_pct(
                pd.Series(frame["pnl_pct"], index=frame.index)
            )
        else:
            frame["pnl_pct"] = pd.Series(
                np.nan, index=frame.index, dtype="float64"
            )
        frame["return_estimate"] = np.where(
            frame["pnl_pct"].notna(),
            frame["pnl_pct"],
            frame["pnl"] / self.initial_capital,
        )

        summary = frame.groupby(group_col).agg(
            trades=("pnl", "count"),
            total_pnl=("pnl", "sum"),
            avg_pnl=("pnl", "mean"),
            win_rate=(
                "pnl",
                lambda s: float((s > 0).mean() if len(s) else 0.0),
            ),
            total_return=("return_estimate", "sum"),
            avg_return=("return_estimate", "mean"),
        )
        pnl_values = np.asarray(summary["total_pnl"], dtype=float)
        order = np.argsort(pnl_values)[::-1]
        summary = summary.iloc[order]

        total_abs = summary["total_pnl"].abs().sum()
        summary["pnl_contribution_pct"] = (
            summary["total_pnl"] / total_abs if total_abs > 0 else 0.0
        )

        return summary.reset_index()

    def _build_matplotlib_figures(
        self, result: dict[str, Any]
    ) -> dict[str, Any]:
        try:
            import matplotlib.pyplot as plt
        except Exception as exc:
            logger.warning("matplotlib not available: %s", exc)
            return {}

        figures: dict[str, Any] = {}

        decomp: pd.DataFrame = result.get("decomposition", pd.DataFrame())
        if not decomp.empty:
            fig, ax = plt.subplots(figsize=(12, 5))
            cum = decomp[
                ["market_effect", "selection_effect", "timing_effect"]
            ].cumsum()
            cum.plot(ax=ax)
            ax.set_title("Cumulative Attribution Effects")
            ax.set_ylabel("Return")
            ax.grid(alpha=0.2)
            figures["cumulative_effects"] = fig

        direction = result.get("breakdowns", {}).get(
            "direction", pd.DataFrame()
        )
        if isinstance(direction, pd.DataFrame) and not direction.empty:
            fig, ax = plt.subplots(figsize=(8, 4))
            ax.bar(direction["direction"].astype(str), direction["total_pnl"])
            ax.set_title("P&L by Trade Direction")
            ax.set_ylabel("Total P&L")
            figures["direction_pnl"] = fig

        regime = result.get("breakdowns", {}).get(
            "market_regime", pd.DataFrame()
        )
        if isinstance(regime, pd.DataFrame) and not regime.empty:
            fig, ax = plt.subplots(figsize=(10, 4))
            labels = regime["market_regime"].astype(str)
            ax.bar(labels, regime["total_return"])
            ax.set_title("Return by Market Regime")
            ax.set_ylabel("Total Return")
            ax.tick_params(axis="x", rotation=30)
            figures["regime_returns"] = fig

        return figures

    def _build_plotly_figures(self, result: dict[str, Any]) -> dict[str, Any]:
        try:
            px = importlib.import_module("plotly.express")
            go = importlib.import_module("plotly.graph_objects")
        except Exception as exc:
            logger.warning("plotly not available: %s", exc)
            return {}

        figures: dict[str, Any] = {}

        decomp: pd.DataFrame = result.get("decomposition", pd.DataFrame())
        if not decomp.empty:
            cum = (
                decomp[["market_effect", "selection_effect", "timing_effect"]]
                .cumsum()
                .reset_index()
            )
            fig = px.line(
                cum,
                x=cum.columns[0],
                y=["market_effect", "selection_effect", "timing_effect"],
                title="Cumulative Attribution Effects",
            )
            figures["cumulative_effects"] = fig

        day = result.get("breakdowns", {}).get("day_of_week", pd.DataFrame())
        if isinstance(day, pd.DataFrame) and not day.empty:
            fig = px.bar(
                day,
                x="day_of_week",
                y="total_pnl",
                color="win_rate",
                title="P&L by Day of Week",
            )
            figures["day_of_week_pnl"] = fig

        drift = result.get("performance_drift", pd.DataFrame())
        if (
            isinstance(drift, pd.DataFrame)
            and not drift.empty
            and "drift_score" in drift.columns
        ):
            fig = go.Figure()
            fig.add_trace(
                go.Scatter(
                    x=drift.index,
                    y=drift["drift_score"],
                    mode="lines",
                    name="Drift score",
                )
            )
            fig.add_trace(
                go.Scatter(
                    x=drift.index,
                    y=drift["drift_flag"].astype(int),
                    mode="markers",
                    name="Drift flag",
                    yaxis="y2",
                )
            )
            fig.update_layout(
                title="Performance Drift Over Time",
                yaxis_title="Drift score",
                yaxis2={"overlaying": "y", "side": "right", "title": "Flag"},
            )
            figures["performance_drift"] = fig

        return figures

    def _persist_figures(
        self, figures: dict[str, dict[str, Any]], output_dir: Path
    ) -> None:
        for name, fig in figures.get("matplotlib", {}).items():
            try:
                fig.savefig(output_dir / f"{name}.png", bbox_inches="tight")
            except Exception as exc:
                logger.warning(
                    "Failed to save matplotlib figure %s: %s", name, exc
                )

        for name, fig in figures.get("plotly", {}).items():
            try:
                fig.write_html(
                    str(output_dir / f"{name}.html"), include_plotlyjs="cdn"
                )
            except Exception as exc:
                logger.warning(
                    "Failed to save plotly figure %s: %s", name, exc
                )

    def _persist_report(
        self, result: dict[str, Any], output_dir: Path
    ) -> None:
        output_dir.mkdir(parents=True, exist_ok=True)

        aligned = result.get("aligned_returns", pd.DataFrame())
        if isinstance(aligned, pd.DataFrame) and not aligned.empty:
            aligned.to_csv(output_dir / "aligned_returns.csv", index=True)

        decomp = result.get("decomposition", pd.DataFrame())
        if isinstance(decomp, pd.DataFrame) and not decomp.empty:
            decomp.to_csv(output_dir / "decomposition.csv", index=True)

        drift = result.get("performance_drift", pd.DataFrame())
        if isinstance(drift, pd.DataFrame) and not drift.empty:
            drift.to_csv(output_dir / "performance_drift.csv", index=True)

        for name, table in result.get("breakdowns", {}).items():
            if isinstance(table, pd.DataFrame) and not table.empty:
                table.to_csv(output_dir / f"breakdown_{name}.csv", index=False)

        payload = {
            "generated_at": result.get("generated_at"),
            "metrics": result.get("metrics", {}),
            "contribution_totals": result.get("contribution_totals", {}),
            "trade_count": result.get("trade_count", 0),
        }
        (output_dir / "summary.json").write_text(
            json.dumps(payload, indent=2), encoding="utf-8"
        )

    def _normalize_direction(self, raw_side: str) -> str:
        side = (raw_side or "").lower().strip()
        if side in {"sell", "short"}:
            return "short"
        return "long"

    def _infer_asset_type(self, pair: str) -> str:
        symbol = (pair or "").upper()
        if not symbol:
            return "unknown"
        if "PERP" in symbol or "FUT" in symbol:
            return "derivative"

        base = symbol.split("/")[0].split(":")[0]
        quote = symbol.split("/")[1] if "/" in symbol else ""

        stable = {"USDT", "USDC", "DAI", "BUSD", "USD"}
        majors = {"BTC", "ETH", "BNB", "SOL", "XMR"}

        if base in stable:
            return "stablecoin"
        if base in majors:
            return "major_crypto"
        if quote in stable:
            return "altcoin"
        return "other"

    def _normalize_pnl_pct(self, pnl_pct: Any) -> pd.Series:
        raw = pd.Series(pnl_pct)
        s = pd.Series(
            pd.to_numeric(raw, errors="coerce"),
            index=raw.index,
            dtype="float64",
        )
        clean = s.dropna()
        if clean.empty:
            return s
        scale = 100.0 if float(clean.abs().median()) > 1.0 else 1.0
        return s / scale

    def _annualization_factor(self, freq: str) -> float:
        key = (freq or "D").upper()
        return float(self._ANNUALIZATION.get(key, 365))

    def _empty_result(self) -> dict[str, Any]:
        return {
            "generated_at": datetime.utcnow().isoformat(),
            "metrics": AttributionMetrics(0, 0, 0, 0, 0, 0, 0).__dict__,
            "decomposition": pd.DataFrame(),
            "contribution_totals": {
                "market": 0.0,
                "selection": 0.0,
                "timing": 0.0,
            },
            "breakdowns": {
                "direction": pd.DataFrame(),
                "market_regime": pd.DataFrame(),
                "time_of_day": pd.DataFrame(),
                "day_of_week": pd.DataFrame(),
                "asset_type": pd.DataFrame(),
            },
            "aligned_returns": pd.DataFrame(),
            "trade_count": 0,
        }
