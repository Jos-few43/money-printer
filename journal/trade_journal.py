from __future__ import annotations

import json
import sqlite3
from html import escape
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Optional, cast

import pandas as pd


@dataclass
class TradeRecord:
    pair: str
    strategy: str
    entry_price: float
    size: float
    entry_time: str
    exchange: str = ""
    side: str = "long"
    market_regime: str = "unknown"
    exit_price: Optional[float] = None
    exit_time: Optional[str] = None
    entry_fee: float = 0.0
    exit_fee: float = 0.0
    total_fees: Optional[float] = None
    gross_pnl: Optional[float] = None
    net_pnl: Optional[float] = None
    pnl_pct: Optional[float] = None
    entry_reason: str = ""
    exit_reason: str = ""
    signal_context: Optional[dict[str, Any]] = None
    notes: str = ""
    source_db: Optional[str] = None
    source_trade_id: Optional[int] = None


class TradeJournal:
    def __init__(
        self, db_path: str = "user_data/trade_journal.sqlite"
    ) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    def _initialize_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS trades (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    source_db TEXT,
                    source_trade_id INTEGER,
                    pair TEXT NOT NULL,
                    exchange TEXT,
                    side TEXT NOT NULL,
                    strategy TEXT NOT NULL,
                    market_regime TEXT NOT NULL DEFAULT 'unknown',
                    entry_price REAL NOT NULL,
                    exit_price REAL,
                    size REAL NOT NULL,
                    entry_time TEXT NOT NULL,
                    exit_time TEXT,
                    entry_fee REAL NOT NULL DEFAULT 0,
                    exit_fee REAL NOT NULL DEFAULT 0,
                    total_fees REAL NOT NULL DEFAULT 0,
                    gross_pnl REAL,
                    net_pnl REAL,
                    pnl_pct REAL,
                    is_win INTEGER,
                    entry_reason TEXT,
                    exit_reason TEXT,
                    signal_context TEXT,
                    notes TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    UNIQUE(source_db, source_trade_id)
                );

                CREATE INDEX IF NOT EXISTS idx_trades_strategy ON trades(strategy);
                CREATE INDEX IF NOT EXISTS idx_trades_exit_time ON trades(exit_time);
                CREATE INDEX IF NOT EXISTS idx_trades_entry_time ON trades(entry_time);

                CREATE TABLE IF NOT EXISTS trade_annotations (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    trade_id INTEGER NOT NULL,
                    annotation TEXT NOT NULL,
                    tag TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY (trade_id) REFERENCES trades(id) ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS idx_annotations_trade_id
                ON trade_annotations(trade_id);
                """)

    @staticmethod
    def _now_iso() -> str:
        return datetime.now(UTC).isoformat()

    @staticmethod
    def _infer_market_regime(entry_reason: str) -> str:
        reason = entry_reason.lower()
        if any(token in reason for token in ("bull", "uptrend", "risk-on")):
            return "bull"
        if any(token in reason for token in ("bear", "downtrend", "risk-off")):
            return "bear"
        if any(token in reason for token in ("range", "chop", "sideways")):
            return "range"
        if any(
            token in reason for token in ("volatile", "high-vol", "squeeze")
        ):
            return "volatile"
        return "unknown"

    @staticmethod
    def _safe_float(value: Any, default: float = 0.0) -> float:
        try:
            if value is None:
                return default
            return float(value)
        except (TypeError, ValueError):
            return default

    @staticmethod
    def _safe_int(value: Any, default: int = 0) -> int:
        try:
            if value is None:
                return default
            return int(value)
        except (TypeError, ValueError):
            return default

    @staticmethod
    def _calculate_pnl_fields(record: TradeRecord) -> TradeRecord:
        total_fees = (
            record.total_fees
            if record.total_fees is not None
            else float(record.entry_fee) + float(record.exit_fee)
        )

        if record.gross_pnl is None and record.exit_price is not None:
            directional_mult = -1.0 if record.side.lower() == "short" else 1.0
            record.gross_pnl = (
                (float(record.exit_price) - float(record.entry_price))
                * float(record.size)
                * directional_mult
            )

        if record.net_pnl is None and record.gross_pnl is not None:
            record.net_pnl = float(record.gross_pnl) - total_fees

        if record.pnl_pct is None and record.net_pnl is not None:
            notional = float(record.entry_price) * float(record.size)
            if notional:
                record.pnl_pct = (float(record.net_pnl) / notional) * 100.0

        record.total_fees = total_fees
        return record

    def log_trade(self, trade: TradeRecord | dict[str, Any]) -> int:
        payload = (
            trade if isinstance(trade, TradeRecord) else TradeRecord(**trade)
        )

        if payload.total_fees is None:
            payload.total_fees = float(payload.entry_fee) + float(
                payload.exit_fee
            )
        if payload.market_regime == "unknown" and payload.entry_reason:
            payload.market_regime = self._infer_market_regime(
                payload.entry_reason
            )

        payload = self._calculate_pnl_fields(payload)
        now = self._now_iso()
        payload_dict = asdict(payload)
        payload_dict["signal_context"] = json.dumps(
            payload.signal_context or {}
        )

        with self._connect() as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                INSERT INTO trades (
                    source_db, source_trade_id, pair, exchange, side, strategy,
                    market_regime, entry_price, exit_price, size, entry_time,
                    exit_time, entry_fee, exit_fee, total_fees, gross_pnl,
                    net_pnl, pnl_pct, is_win, entry_reason, exit_reason,
                    signal_context, notes, created_at, updated_at
                )
                VALUES (
                    :source_db, :source_trade_id, :pair, :exchange, :side, :strategy,
                    :market_regime, :entry_price, :exit_price, :size, :entry_time,
                    :exit_time, :entry_fee, :exit_fee, :total_fees, :gross_pnl,
                    :net_pnl, :pnl_pct,
                    CASE
                        WHEN :net_pnl IS NULL THEN NULL
                        WHEN :net_pnl > 0 THEN 1
                        ELSE 0
                    END,
                    :entry_reason, :exit_reason,
                    :signal_context, :notes, :created_at, :updated_at
                )
                ON CONFLICT(source_db, source_trade_id) DO UPDATE SET
                    pair=excluded.pair,
                    exchange=excluded.exchange,
                    side=excluded.side,
                    strategy=excluded.strategy,
                    market_regime=excluded.market_regime,
                    entry_price=excluded.entry_price,
                    exit_price=excluded.exit_price,
                    size=excluded.size,
                    entry_time=excluded.entry_time,
                    exit_time=excluded.exit_time,
                    entry_fee=excluded.entry_fee,
                    exit_fee=excluded.exit_fee,
                    total_fees=excluded.total_fees,
                    gross_pnl=excluded.gross_pnl,
                    net_pnl=excluded.net_pnl,
                    pnl_pct=excluded.pnl_pct,
                    is_win=excluded.is_win,
                    entry_reason=excluded.entry_reason,
                    exit_reason=excluded.exit_reason,
                    signal_context=excluded.signal_context,
                    notes=excluded.notes,
                    updated_at=excluded.updated_at
                """,
                {
                    **payload_dict,
                    "created_at": now,
                    "updated_at": now,
                },
            )

            if (
                payload.source_trade_id is not None
                and payload.source_db is not None
            ):
                cursor.execute(
                    "SELECT id FROM trades WHERE source_db = ? AND source_trade_id = ?",
                    (payload.source_db, payload.source_trade_id),
                )
                row = cursor.fetchone()
                return int(row["id"]) if row is not None else 0

            last_row_id = cursor.lastrowid
            if last_row_id is None:
                raise RuntimeError("Failed to retrieve inserted trade id")
            return int(last_row_id)

    def sync_from_freqtrade_db(
        self,
        source_db_path: str,
        strategy_fallback: str = "unknown",
    ) -> int:
        source_path = Path(source_db_path)
        if not source_path.exists():
            raise FileNotFoundError(
                f"Freqtrade DB not found: {source_db_path}"
            )

        source_conn = sqlite3.connect(str(source_path))
        source_conn.row_factory = sqlite3.Row

        inserted = 0
        try:
            rows = source_conn.execute("""
                SELECT id, pair, exchange, strategy, is_short,
                       open_rate, close_rate, amount,
                       open_date, close_date,
                       fee_open_cost, fee_close_cost,
                       close_profit_abs, close_profit,
                       enter_tag, exit_reason
                FROM trades
                ORDER BY open_date ASC
                """).fetchall()

            for row in rows:
                strategy = row["strategy"] or strategy_fallback
                side = "short" if bool(row["is_short"]) else "long"
                entry_reason = row["enter_tag"] or ""
                entry_fee = float(row["fee_open_cost"] or 0.0)
                exit_fee = float(row["fee_close_cost"] or 0.0)

                record = TradeRecord(
                    source_db=str(source_path.resolve()),
                    source_trade_id=int(row["id"]),
                    pair=row["pair"],
                    exchange=row["exchange"] or "",
                    side=side,
                    strategy=strategy,
                    market_regime=self._infer_market_regime(entry_reason),
                    entry_price=float(row["open_rate"]),
                    exit_price=(
                        float(row["close_rate"]) if row["close_rate"] else None
                    ),
                    size=float(row["amount"]),
                    entry_time=str(row["open_date"]),
                    exit_time=(
                        str(row["close_date"]) if row["close_date"] else None
                    ),
                    entry_fee=entry_fee,
                    exit_fee=exit_fee,
                    total_fees=entry_fee + exit_fee,
                    net_pnl=(
                        float(row["close_profit_abs"])
                        if row["close_profit_abs"] is not None
                        else None
                    ),
                    pnl_pct=(
                        float(row["close_profit"] * 100.0)
                        if row["close_profit"] is not None
                        else None
                    ),
                    entry_reason=entry_reason,
                    exit_reason=row["exit_reason"] or "",
                    signal_context={"source": "freqtrade_sync"},
                )
                self.log_trade(record)
                inserted += 1
        finally:
            source_conn.close()

        return inserted

    def add_annotation(
        self, trade_id: int, annotation: str, tag: str = ""
    ) -> int:
        now = self._now_iso()
        with self._connect() as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                INSERT INTO trade_annotations (trade_id, annotation, tag, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (trade_id, annotation, tag, now, now),
            )
            last_row_id = cursor.lastrowid
            if last_row_id is None:
                raise RuntimeError("Failed to retrieve inserted annotation id")
            return int(last_row_id)

    def list_annotations(self, trade_id: int) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, trade_id, annotation, tag, created_at, updated_at
                FROM trade_annotations
                WHERE trade_id = ?
                ORDER BY created_at ASC
                """,
                (trade_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def fetch_trades(
        self,
        strategy: Optional[str] = None,
        start_time: Optional[str] = None,
        end_time: Optional[str] = None,
        closed_only: bool = False,
    ) -> pd.DataFrame:
        clauses: list[str] = []
        params: list[Any] = []

        if strategy:
            clauses.append("strategy = ?")
            params.append(strategy)
        if start_time:
            clauses.append("entry_time >= ?")
            params.append(start_time)
        if end_time:
            clauses.append("entry_time <= ?")
            params.append(end_time)
        if closed_only:
            clauses.append("exit_time IS NOT NULL")

        where_clause = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        query = f"""
            SELECT *
            FROM trades
            {where_clause}
            ORDER BY entry_time ASC
        """

        with self._connect() as conn:
            dataframe = pd.read_sql_query(query, conn, params=params)

        if not dataframe.empty:
            dataframe["entry_time"] = pd.to_datetime(
                dataframe["entry_time"], errors="coerce"
            )
            dataframe["exit_time"] = pd.to_datetime(
                dataframe["exit_time"], errors="coerce"
            )
        return dataframe

    @staticmethod
    def _drawdown_from_equity(equity: pd.Series) -> dict[str, float | int]:
        if equity.empty:
            return {
                "max_drawdown_abs": 0.0,
                "max_drawdown_pct": 0.0,
                "max_drawdown_duration": 0,
            }

        running_peak = equity.cummax()
        drawdown = equity - running_peak
        drawdown_pct = drawdown / running_peak.replace(0, pd.NA)

        max_drawdown_abs = float(drawdown.min())
        max_drawdown_pct = (
            float(drawdown_pct.min() * 100) if not drawdown_pct.empty else 0.0
        )

        duration = 0
        max_duration = 0
        for value in drawdown:
            if value < 0:
                duration += 1
                max_duration = max(max_duration, duration)
            else:
                duration = 0

        return {
            "max_drawdown_abs": abs(max_drawdown_abs),
            "max_drawdown_pct": abs(max_drawdown_pct),
            "max_drawdown_duration": int(max_duration),
        }

    def strategy_metrics(self) -> list[dict[str, Any]]:
        trades = self.fetch_trades(closed_only=True)
        if trades.empty:
            return []

        metrics: list[dict[str, Any]] = []
        grouped = trades.groupby("strategy", dropna=False)

        for strategy, group in grouped:
            strategy_name = str(strategy or "unknown")
            group_df = cast(pd.DataFrame, group)
            pnl = cast(pd.Series, group_df["net_pnl"]).dropna()
            wins = cast(pd.Series, pnl[pnl > 0])
            losses = cast(pd.Series, pnl[pnl < 0])

            trade_count = int(len(pnl))
            win_count = int(len(wins))
            loss_count = int(len(losses))
            win_rate = (win_count / trade_count) * 100 if trade_count else 0.0
            avg_win = float(wins.mean()) if not wins.empty else 0.0
            avg_loss = float(losses.mean()) if not losses.empty else 0.0
            expectancy = (win_rate / 100.0 * avg_win) + (
                (1 - win_rate / 100.0) * avg_loss
            )

            gross_profit = float(wins.sum()) if not wins.empty else 0.0
            gross_loss = abs(float(losses.sum())) if not losses.empty else 0.0
            profit_factor = gross_profit / gross_loss if gross_loss else 0.0

            sorted_group = cast(
                pd.DataFrame, group_df.sort_values(by="exit_time")
            )
            equity = (
                cast(pd.Series, sorted_group["net_pnl"]).fillna(0.0).cumsum()
            )
            dd_stats = self._drawdown_from_equity(equity)

            best_idx = pnl.idxmax() if not pnl.empty else None
            worst_idx = pnl.idxmin() if not pnl.empty else None
            best_trade: dict[str, Any] = {}
            worst_trade: dict[str, Any] = {}
            if best_idx is not None:
                best_row = cast(pd.Series, sorted_group.loc[best_idx])
                best_trade = {
                    "id": self._safe_int(best_row.get("id", 0)),
                    "pair": str(best_row.get("pair", "")),
                    "net_pnl": self._safe_float(best_row.get("net_pnl", 0.0)),
                }
            if worst_idx is not None:
                worst_row = cast(pd.Series, sorted_group.loc[worst_idx])
                worst_trade = {
                    "id": self._safe_int(worst_row.get("id", 0)),
                    "pair": str(worst_row.get("pair", "")),
                    "net_pnl": self._safe_float(worst_row.get("net_pnl", 0.0)),
                }

            metrics.append(
                {
                    "strategy": strategy_name,
                    "trades": trade_count,
                    "wins": win_count,
                    "losses": loss_count,
                    "win_rate": win_rate,
                    "avg_win": avg_win,
                    "avg_loss": avg_loss,
                    "expectancy": expectancy,
                    "best_trade": best_trade,
                    "worst_trade": worst_trade,
                    "total_net_pnl": (
                        float(pnl.sum()) if not pnl.empty else 0.0
                    ),
                    "profit_factor": profit_factor,
                    **dd_stats,
                }
            )

        metrics.sort(key=lambda item: item["total_net_pnl"], reverse=True)
        return metrics

    def drawdown_analysis(
        self, strategy: Optional[str] = None
    ) -> dict[str, Any]:
        trades = self.fetch_trades(strategy=strategy, closed_only=True)
        if trades.empty:
            return {
                "strategy": strategy or "all",
                "max_drawdown_abs": 0.0,
                "max_drawdown_pct": 0.0,
                "max_drawdown_duration": 0,
                "equity_curve": [],
            }

        trades = cast(pd.DataFrame, trades.sort_values(by="exit_time"))
        trades["equity"] = (
            cast(pd.Series, trades["net_pnl"]).fillna(0.0).cumsum()
        )
        dd_stats = self._drawdown_from_equity(
            cast(pd.Series, trades["equity"])
        )
        equity_curve_df = cast(
            pd.DataFrame, trades[["exit_time", "equity"]]
        ).copy()
        equity_curve_df["exit_time"] = pd.to_datetime(
            equity_curve_df["exit_time"], errors="coerce"
        ).dt.strftime("%Y-%m-%dT%H:%M:%S%z")
        equity_curve = equity_curve_df.to_dict("records")

        return {
            "strategy": strategy or "all",
            **dd_stats,
            "equity_curve": equity_curve,
        }

    def export_trades(
        self, output_path: str, strategy: Optional[str] = None
    ) -> Path:
        output = Path(output_path)
        output.parent.mkdir(parents=True, exist_ok=True)
        dataframe = self.fetch_trades(strategy=strategy)

        if output.suffix.lower() == ".csv":
            dataframe.to_csv(output, index=False)
        elif output.suffix.lower() in {".xlsx", ".xls"}:
            try:
                dataframe.to_excel(output, index=False)
            except ModuleNotFoundError:
                self._write_excel_xml(dataframe, output)
        else:
            raise ValueError(
                "Unsupported export format. Use .csv, .xlsx, or .xls"
            )

        return output

    @staticmethod
    def _write_excel_xml(dataframe: pd.DataFrame, output: Path) -> None:
        columns = [str(column) for column in dataframe.columns]
        rows: list[str] = []

        header_cells = "".join(
            f'<Cell><Data ss:Type="String">{escape(column)}</Data></Cell>'
            for column in columns
        )
        rows.append(f"<Row>{header_cells}</Row>")

        for _, row in dataframe.iterrows():
            cell_xml: list[str] = []
            for column in columns:
                value = row[column]
                is_missing = value is None or (
                    isinstance(value, float) and pd.isna(value)
                )
                if is_missing:
                    cell_xml.append(
                        '<Cell><Data ss:Type="String"></Data></Cell>'
                    )
                    continue

                if isinstance(value, (int, float)):
                    cell_type = "Number"
                    text = str(value)
                else:
                    cell_type = "String"
                    text = escape(str(value))
                cell_xml.append(
                    f'<Cell><Data ss:Type="{cell_type}">{text}</Data></Cell>'
                )

            rows.append(f"<Row>{''.join(cell_xml)}</Row>")

        xml = (
            '<?xml version="1.0"?>\n'
            '<Workbook xmlns="urn:schemas-microsoft-com:office:spreadsheet" '
            'xmlns:ss="urn:schemas-microsoft-com:office:spreadsheet">\n'
            '<Worksheet ss:Name="Trades"><Table>\n'
            f"{''.join(rows)}\n"
            "</Table></Worksheet>\n"
            "</Workbook>\n"
        )
        output.write_text(xml, encoding="utf-8")
