"""
Portfolio Analytics Dashboard

Real-time portfolio performance tracking with:
- P&L tracking and attribution
- Drawdown analysis
- Trade statistics
- Strategy comparison
- Risk metrics

Usage:
    from analytics.dashboard import PortfolioDashboard

    dashboard = PortfolioDashboard(db_path='trades.sqlite')
    summary = dashboard.get_portfolio_summary()
    print(f"Total P&L: {summary['total_pnl']:.2f}")
"""

import logging
import sqlite3
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Optional

import numpy as np

logger = logging.getLogger(__name__)


@dataclass
class Trade:
    """Trade record."""

    id: int
    pair: str
    side: str
    size: float
    entry_price: float
    exit_price: Optional[float]
    entry_time: datetime
    exit_time: Optional[datetime]
    pnl: Optional[float]
    pnl_pct: Optional[float]
    strategy: str
    exchange: str


@dataclass
class PortfolioSnapshot:
    """Portfolio state at a point in time."""

    timestamp: datetime
    total_value: float
    cash: float
    open_positions: int
    unrealized_pnl: float
    realized_pnl: float


class PortfolioDashboard:
    """Analytics dashboard for portfolio monitoring."""

    def __init__(
        self,
        db_path: str = "trades.sqlite",
        initial_capital: float = 1000.0,
    ):
        """Initialize dashboard.

        Args:
            db_path: Path to SQLite database with trades
            initial_capital: Starting portfolio value
        """
        self.db_path = Path(db_path)
        self.initial_capital = initial_capital

    def _connect(self) -> sqlite3.Connection:
        """Create database connection."""
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        return conn

    def get_portfolio_summary(self) -> dict:
        """Get high-level portfolio summary."""
        conn = self._connect()
        cursor = conn.cursor()

        try:
            # Closed trades P&L
            cursor.execute("""
                SELECT COUNT(*) as total_trades,
                       SUM(CASE WHEN pnl > 0 THEN 1 ELSE 0 END) as winning_trades,
                       SUM(CASE WHEN pnl < 0 THEN 1 ELSE 0 END) as losing_trades,
                       SUM(pnl) as total_pnl,
                       AVG(pnl) as avg_pnl,
                       MAX(pnl) as best_trade,
                       MIN(pnl) as worst_trade
                FROM trades
                WHERE exit_time IS NOT NULL
            """)
            closed_stats = dict(cursor.fetchone())

            # Open positions
            cursor.execute("""
                SELECT COUNT(*) as open_positions,
                       SUM(size * current_price) as exposure
                FROM trades
                WHERE exit_time IS NULL
            """)
            open_stats = dict(cursor.fetchone())

            return {
                "initial_capital": self.initial_capital,
                "current_value": self._calculate_current_value(),
                "total_return_pct": (
                    (
                        self._calculate_current_value() / self.initial_capital
                        - 1
                    )
                    * 100
                ),
                "total_trades": closed_stats.get("total_trades", 0),
                "winning_trades": closed_stats.get("winning_trades", 0),
                "losing_trades": closed_stats.get("losing_trades", 0),
                "win_rate": (
                    closed_stats.get("winning_trades", 0)
                    / closed_stats.get("total_trades", 1)
                    * 100
                    if closed_stats.get("total_trades", 0) > 0
                    else 0
                ),
                "total_pnl": closed_stats.get("total_pnl", 0) or 0,
                "avg_pnl": closed_stats.get("avg_pnl", 0) or 0,
                "best_trade": closed_stats.get("best_trade", 0) or 0,
                "worst_trade": closed_stats.get("worst_trade", 0) or 0,
                "open_positions": open_stats.get("open_positions", 0),
                "current_exposure": open_stats.get("exposure", 0) or 0,
            }
        finally:
            conn.close()

    def _calculate_current_value(self) -> float:
        """Calculate current portfolio value."""
        # Simplified - would need market data in practice
        return self.initial_capital  # Placeholder

    def get_drawdown_analysis(self) -> dict:
        """Calculate drawdown metrics."""
        conn = self._connect()
        cursor = conn.cursor()

        try:
            cursor.execute("""
                SELECT date(entry_time) as date,
                       SUM(pnl) as daily_pnl
                FROM trades
                WHERE exit_time IS NOT NULL
                GROUP BY date(entry_time)
                ORDER BY date
            """)
            rows = cursor.fetchall()

            if not rows:
                return {
                    "max_drawdown_pct": 0,
                    "max_drawdown_duration": 0,
                    "current_drawdown_pct": 0,
                }

            # Calculate equity curve
            equity = [self.initial_capital]
            for row in rows:
                equity.append(equity[-1] + (row["daily_pnl"] or 0))

            equity = np.array(equity)
            running_max = np.maximum.accumulate(equity)
            drawdowns = (equity - running_max) / running_max

            max_dd_idx = np.argmin(drawdowns)
            max_dd = drawdowns[max_dd_idx]

            # Find drawdown duration
            peak_idx = np.where(
                equity[:max_dd_idx] == running_max[max_dd_idx]
            )[0]
            if len(peak_idx) > 0:
                dd_duration = max_dd_idx - peak_idx[-1]
            else:
                dd_duration = 0

            return {
                "max_drawdown_pct": abs(max_dd) * 100,
                "max_drawdown_duration": dd_duration,
                "current_drawdown_pct": abs(drawdowns[-1]) * 100,
                "equity_curve": equity.tolist(),
            }
        finally:
            conn.close()

    def get_strategy_performance(self) -> list[dict]:
        """Get performance breakdown by strategy."""
        conn = self._connect()
        cursor = conn.cursor()

        try:
            cursor.execute("""
                SELECT strategy,
                       COUNT(*) as trades,
                       SUM(CASE WHEN pnl > 0 THEN 1 ELSE 0 END) as wins,
                       SUM(pnl) as total_pnl,
                       AVG(pnl) as avg_pnl,
                       AVG(pnl_pct) as avg_pnl_pct
                FROM trades
                WHERE exit_time IS NOT NULL
                GROUP BY strategy
                ORDER BY total_pnl DESC
            """)

            results = []
            for row in cursor.fetchall():
                results.append(
                    {
                        "strategy": row["strategy"],
                        "trades": row["trades"],
                        "wins": row["wins"],
                        "win_rate": (
                            row["wins"] / row["trades"] * 100
                            if row["trades"] > 0
                            else 0
                        ),
                        "total_pnl": row["total_pnl"] or 0,
                        "avg_pnl": row["avg_pnl"] or 0,
                        "avg_return_pct": row["avg_pnl_pct"] or 0,
                    }
                )

            return results
        finally:
            conn.close()

    def get_recent_trades(self, limit: int = 10) -> list[dict]:
        """Get most recent trades."""
        conn = self._connect()
        cursor = conn.cursor()

        try:
            cursor.execute(
                """
                SELECT pair, side, size, entry_price, exit_price,
                       entry_time, exit_time, pnl, pnl_pct, strategy
                FROM trades
                ORDER BY COALESCE(exit_time, entry_time) DESC
                LIMIT ?
            """,
                (limit,),
            )

            return [dict(row) for row in cursor.fetchall()]
        finally:
            conn.close()

    def get_risk_metrics(self) -> dict:
        """Calculate risk-adjusted metrics."""
        conn = self._connect()
        cursor = conn.cursor()

        try:
            cursor.execute("""
                SELECT pnl, pnl_pct
                FROM trades
                WHERE exit_time IS NOT NULL AND pnl IS NOT NULL
            """)
            rows = cursor.fetchall()

            if not rows:
                return {
                    "sharpe_ratio": 0,
                    "sortino_ratio": 0,
                    "profit_factor": 0,
                }

            pnls = np.array([r["pnl"] for r in rows])
            returns = np.array(
                [r["pnl_pct"] for r in rows if r["pnl_pct"] is not None]
            )

            # Sharpe ratio (assuming 0% risk-free rate)
            if len(returns) > 1 and returns.std() > 0:
                sharpe = (
                    returns.mean() / returns.std() * np.sqrt(252)
                )  # Annualized
            else:
                sharpe = 0

            # Sortino ratio (downside deviation)
            downside = returns[returns < 0]
            if len(downside) > 0 and downside.std() > 0:
                sortino = returns.mean() / downside.std() * np.sqrt(252)
            else:
                sortino = 0

            # Profit factor
            gross_profit = pnls[pnls > 0].sum()
            gross_loss = abs(pnls[pnls < 0].sum())
            profit_factor = gross_profit / gross_loss if gross_loss > 0 else 0

            return {
                "sharpe_ratio": sharpe,
                "sortino_ratio": sortino,
                "profit_factor": profit_factor,
                "avg_trade": pnls.mean(),
                "std_dev": pnls.std(),
            }
        finally:
            conn.close()

    def generate_html_report(self, output_path: str = "portfolio_report.html"):
        """Generate HTML dashboard report."""
        summary = self.get_portfolio_summary()
        drawdown = self.get_drawdown_analysis()
        strategies = self.get_strategy_performance()
        risk = self.get_risk_metrics()
        recent = self.get_recent_trades()

        html = f"""
<!DOCTYPE html>
<html>
<head>
    <title>Portfolio Dashboard</title>
    <style>
        body {{ font-family: Arial, sans-serif; margin: 20px; background: #f5f5f5; }}
        .container {{ max-width: 1200px; margin: 0 auto; }}
        .card {{ background: white; padding: 20px; margin: 10px 0; border-radius: 8px; box-shadow: 0 2px 4px rgba(0,0,0,0.1); }}
        .metric {{ display: inline-block; margin: 10px 20px; }}
        .metric-value {{ font-size: 24px; font-weight: bold; }}
        .metric-label {{ font-size: 12px; color: #666; }}
        .positive {{ color: #2ecc71; }}
        .negative {{ color: #e74c3c; }}
        table {{ width: 100%; border-collapse: collapse; margin-top: 10px; }}
        th, td {{ padding: 10px; text-align: left; border-bottom: 1px solid #ddd; }}
        th {{ background: #f8f8f8; }}
    </style>
</head>
<body>
    <div class="container">
        <h1>Portfolio Dashboard</h1>
        <p>Generated: {datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S UTC")}</p>
        
        <div class="card">
            <h2>Summary</h2>
            <div class="metric">
                <div class="metric-value {"positive" if summary["total_return_pct"] >= 0 else "negative"}">${summary["current_value"]:.2f}</div>
                <div class="metric-label">Portfolio Value</div>
            </div>
            <div class="metric">
                <div class="metric-value {"positive" if summary["total_return_pct"] >= 0 else "negative"}">{summary["total_return_pct"]:+.2f}%</div>
                <div class="metric-label">Total Return</div>
            </div>
            <div class="metric">
                <div class="metric-value">{summary["win_rate"]:.1f}%</div>
                <div class="metric-label">Win Rate</div>
            </div>
            <div class="metric">
                <div class="metric-value">{summary["total_trades"]}</div>
                <div class="metric-label">Total Trades</div>
            </div>
        </div>
        
        <div class="card">
            <h2>Risk Metrics</h2>
            <div class="metric">
                <div class="metric-value">{risk["sharpe_ratio"]:.2f}</div>
                <div class="metric-label">Sharpe Ratio</div>
            </div>
            <div class="metric">
                <div class="metric-value">{risk["sortino_ratio"]:.2f}</div>
                <div class="metric-label">Sortino Ratio</div>
            </div>
            <div class="metric">
                <div class="metric-value">{drawdown["max_drawdown_pct"]:.2f}%</div>
                <div class="metric-label">Max Drawdown</div>
            </div>
        </div>
        
        <div class="card">
            <h2>Strategy Performance</h2>
            <table>
                <tr><th>Strategy</th><th>Trades</th><th>Win Rate</th><th>Total P&L</th></tr>
                {"".join(f"<tr><td>{s['strategy']}</td><td>{s['trades']}</td><td>{s['win_rate']:.1f}%</td><td class='{'positive' if s['total_pnl'] >= 0 else 'negative'}'>${s['total_pnl']:.2f}</td></tr>" for s in strategies)}
            </table>
        </div>
    </div>
</body>
</html>
"""

        Path(output_path).write_text(html)
        logger.info("Dashboard report saved to %s", output_path)
        return output_path
