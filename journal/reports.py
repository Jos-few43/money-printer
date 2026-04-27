from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Optional, cast

import pandas as pd

try:
    import matplotlib.pyplot as plt
except ImportError as exc:
    raise ImportError(
        "matplotlib is required for journal report generation"
    ) from exc

from journal.trade_journal import TradeJournal


class ReportGenerator:
    def __init__(
        self,
        journal_db_path: str = "user_data/trade_journal.sqlite",
        output_dir: str = "journal/reports",
    ) -> None:
        self.journal = TradeJournal(journal_db_path)
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)

    def _timestamp(self) -> str:
        return datetime.now(UTC).strftime("%Y%m%d-%H%M%S")

    @staticmethod
    def _closed_trades(trades: pd.DataFrame) -> pd.DataFrame:
        if trades.empty:
            return trades
        closed = cast(pd.DataFrame, trades[trades["exit_time"].notna()].copy())
        return cast(pd.DataFrame, closed.sort_values(by="exit_time"))

    @staticmethod
    def _write_empty_plot(path: Path, title: str) -> None:
        fig, axis = plt.subplots(figsize=(10, 4))
        axis.set_title(title)
        axis.text(0.5, 0.5, "No data", ha="center", va="center", fontsize=12)
        axis.set_xticks([])
        axis.set_yticks([])
        fig.tight_layout()
        fig.savefig(path)
        plt.close(fig)

    def _plot_equity_curve(self, trades: pd.DataFrame, path: Path) -> None:
        if trades.empty:
            self._write_empty_plot(path, "Equity Curve")
            return

        cumulative = trades["net_pnl"].fillna(0.0).cumsum()
        fig, axis = plt.subplots(figsize=(12, 5))
        axis.plot(
            trades["exit_time"], cumulative, color="#2E86DE", linewidth=2
        )
        axis.set_title("Equity Curve")
        axis.set_xlabel("Exit Time")
        axis.set_ylabel("Cumulative Net PnL")
        axis.grid(alpha=0.25)
        fig.tight_layout()
        fig.savefig(path)
        plt.close(fig)

    def _plot_drawdown_curve(self, trades: pd.DataFrame, path: Path) -> None:
        if trades.empty:
            self._write_empty_plot(path, "Drawdown")
            return

        equity = trades["net_pnl"].fillna(0.0).cumsum()
        running_peak = equity.cummax()
        drawdown = equity - running_peak

        fig, axis = plt.subplots(figsize=(12, 5))
        axis.fill_between(
            trades["exit_time"], drawdown, 0.0, color="#E74C3C", alpha=0.35
        )
        axis.set_title("Drawdown (Absolute)")
        axis.set_xlabel("Exit Time")
        axis.set_ylabel("Drawdown")
        axis.grid(alpha=0.25)
        fig.tight_layout()
        fig.savefig(path)
        plt.close(fig)

    def _plot_pnl_distribution(self, trades: pd.DataFrame, path: Path) -> None:
        if trades.empty or trades["net_pnl"].dropna().empty:
            self._write_empty_plot(path, "Net PnL Distribution")
            return

        fig, axis = plt.subplots(figsize=(10, 5))
        axis.hist(
            trades["net_pnl"].dropna(), bins=30, color="#16A085", alpha=0.85
        )
        axis.axvline(0.0, color="#2C3E50", linestyle="--", linewidth=1)
        axis.set_title("Net PnL Distribution")
        axis.set_xlabel("Net PnL")
        axis.set_ylabel("Count")
        axis.grid(alpha=0.2)
        fig.tight_layout()
        fig.savefig(path)
        plt.close(fig)

    def _plot_strategy_breakdown(
        self, metrics: pd.DataFrame, path: Path
    ) -> None:
        if metrics.empty:
            self._write_empty_plot(path, "Strategy Net PnL")
            return

        fig, axis = plt.subplots(figsize=(12, 5))
        axis.bar(
            metrics["strategy"],
            metrics["total_net_pnl"],
            color="#8E44AD",
            alpha=0.85,
        )
        axis.set_title("Strategy Net PnL")
        axis.set_xlabel("Strategy")
        axis.set_ylabel("Total Net PnL")
        axis.tick_params(axis="x", rotation=35)
        axis.grid(alpha=0.2)
        fig.tight_layout()
        fig.savefig(path)
        plt.close(fig)

    @staticmethod
    def _summary(trades: pd.DataFrame, closed: pd.DataFrame) -> dict[str, Any]:
        total_trades = int(len(trades))
        closed_trades = int(len(closed))
        open_trades = int(total_trades - closed_trades)

        pnl = closed["net_pnl"].dropna()
        pnl = cast(pd.Series, pnl)
        wins = cast(pd.Series, pnl[pnl > 0])
        losses = cast(pd.Series, pnl[pnl < 0])

        win_rate = (len(wins) / len(pnl) * 100) if len(pnl) else 0.0
        avg_win = float(wins.mean()) if not wins.empty else 0.0
        avg_loss = float(losses.mean()) if not losses.empty else 0.0

        return {
            "total_trades": total_trades,
            "closed_trades": closed_trades,
            "open_trades": open_trades,
            "total_net_pnl": float(pnl.sum()) if not pnl.empty else 0.0,
            "win_rate": win_rate,
            "avg_win": avg_win,
            "avg_loss": avg_loss,
            "best_trade": float(pnl.max()) if not pnl.empty else 0.0,
            "worst_trade": float(pnl.min()) if not pnl.empty else 0.0,
        }

    def _write_markdown_report(
        self,
        report_dir: Path,
        summary: dict[str, Any],
        drawdown: dict[str, Any],
        charts: dict[str, str],
        strategy: Optional[str],
    ) -> Path:
        report_path = report_dir / "report.md"
        lines = [
            "# Trade Journal Report",
            "",
            f"- Generated: {datetime.now(UTC).isoformat()}",
            f"- Scope: {strategy or 'all strategies'}",
            f"- Total Trades: {summary['total_trades']}",
            f"- Closed Trades: {summary['closed_trades']}",
            f"- Open Trades: {summary['open_trades']}",
            f"- Win Rate: {summary['win_rate']:.2f}%",
            f"- Total Net PnL: {summary['total_net_pnl']:.4f}",
            f"- Avg Win / Avg Loss: {summary['avg_win']:.4f} / {summary['avg_loss']:.4f}",
            f"- Best / Worst Trade: {summary['best_trade']:.4f} / {summary['worst_trade']:.4f}",
            f"- Max Drawdown: {drawdown['max_drawdown_abs']:.4f} ({drawdown['max_drawdown_pct']:.2f}%)",
            f"- Max Drawdown Duration: {drawdown['max_drawdown_duration']}",
            "",
            "## Charts",
            "",
            f"![Equity Curve]({charts['equity_curve']})",
            "",
            f"![Drawdown]({charts['drawdown_curve']})",
            "",
            f"![PnL Distribution]({charts['pnl_distribution']})",
            "",
            f"![Strategy Breakdown]({charts['strategy_breakdown']})",
        ]
        report_path.write_text("\n".join(lines), encoding="utf-8")
        return report_path

    def generate_report(
        self,
        strategy: Optional[str] = None,
        start_time: Optional[str] = None,
        end_time: Optional[str] = None,
    ) -> dict[str, str]:
        report_dir = self.output_dir / self._timestamp()
        report_dir.mkdir(parents=True, exist_ok=True)

        trades = self.journal.fetch_trades(
            strategy=strategy,
            start_time=start_time,
            end_time=end_time,
            closed_only=False,
        )
        closed = self._closed_trades(trades)
        strategy_metrics = pd.DataFrame(self.journal.strategy_metrics())
        if (
            strategy
            and not strategy_metrics.empty
            and "strategy" in strategy_metrics.columns
        ):
            strategy_metrics = cast(
                pd.DataFrame,
                strategy_metrics[strategy_metrics["strategy"] == strategy],
            )
        strategy_metrics_df = cast(pd.DataFrame, strategy_metrics)

        summary = self._summary(trades, closed)
        drawdown = self.journal.drawdown_analysis(strategy=strategy)

        equity_curve_path = report_dir / "equity_curve.png"
        drawdown_curve_path = report_dir / "drawdown_curve.png"
        pnl_distribution_path = report_dir / "pnl_distribution.png"
        strategy_breakdown_path = report_dir / "strategy_breakdown.png"

        self._plot_equity_curve(closed, equity_curve_path)
        self._plot_drawdown_curve(closed, drawdown_curve_path)
        self._plot_pnl_distribution(closed, pnl_distribution_path)
        self._plot_strategy_breakdown(
            strategy_metrics_df, strategy_breakdown_path
        )

        summary_path = report_dir / "summary.json"
        summary_path.write_text(
            json.dumps(
                {
                    "summary": summary,
                    "drawdown": drawdown,
                    "strategy_metrics": strategy_metrics_df.to_dict(
                        orient="records"
                    ),
                },
                indent=2,
            ),
            encoding="utf-8",
        )

        charts = {
            "equity_curve": equity_curve_path.name,
            "drawdown_curve": drawdown_curve_path.name,
            "pnl_distribution": pnl_distribution_path.name,
            "strategy_breakdown": strategy_breakdown_path.name,
        }
        markdown_path = self._write_markdown_report(
            report_dir=report_dir,
            summary=summary,
            drawdown=drawdown,
            charts=charts,
            strategy=strategy,
        )

        return {
            "report_dir": str(report_dir),
            "summary_json": str(summary_path),
            "markdown_report": str(markdown_path),
            "equity_curve": str(equity_curve_path),
            "drawdown_curve": str(drawdown_curve_path),
            "pnl_distribution": str(pnl_distribution_path),
            "strategy_breakdown": str(strategy_breakdown_path),
        }

    def export_csv(
        self, output_path: str, strategy: Optional[str] = None
    ) -> Path:
        if not output_path.endswith(".csv"):
            raise ValueError("CSV export path must end with .csv")
        return self.journal.export_trades(
            output_path=output_path, strategy=strategy
        )

    def export_excel(
        self, output_path: str, strategy: Optional[str] = None
    ) -> Path:
        if not output_path.endswith((".xlsx", ".xls")):
            raise ValueError("Excel export path must end with .xlsx or .xls")
        return self.journal.export_trades(
            output_path=output_path, strategy=strategy
        )


TradeReportGenerator = ReportGenerator
