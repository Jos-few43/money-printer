#!/usr/bin/env python3
"""Parameter optimization automation with Freqtrade hyperopt integration.

Supports:
- Bayesian optimization through ``freqtrade hyperopt``
- Grid search through ``freqtrade backtesting`` over generated parameter grids
- Multiple optimization objectives (Sharpe, profit with drawdown cap, win rate)
- Parallel optimization jobs
- JSON artifacts for best parameters
- Report generation with convergence plots
"""

from __future__ import annotations

import ast
import json
import logging
import math
import os
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from itertools import product
from pathlib import Path
from typing import Any, Optional

try:
    import matplotlib.pyplot as plt
except ImportError:
    plt = None


LOGGER = logging.getLogger(__name__)


class OptimizationObjective(str, Enum):
    SHARPE = "sharpe"
    PROFIT_WITH_DRAWDOWN = "profit_drawdown"
    WIN_RATE = "win_rate"


class OptimizationMethod(str, Enum):
    BAYESIAN = "bayesian"
    GRID = "grid"


@dataclass(frozen=True)
class ParameterSpec:
    name: str
    kind: str
    low: Any
    high: Any
    default: Any
    decimals: Optional[int] = None
    choices: Optional[list[Any]] = None


@dataclass(frozen=True)
class OptimizationJob:
    strategy: str
    exchange: str = "kraken"
    timeframe: str = "15m"
    timerange: Optional[str] = None
    spaces: tuple[str, ...] = ("buy", "sell")
    epochs: int = 100
    jobs: int = -1
    min_trades: int = 10
    enable_protections: bool = True


@dataclass
class OptimizationResult:
    strategy: str
    method: str
    objective: str
    started_at: str
    completed_at: str
    score: float
    metrics: dict[str, Any]
    params: dict[str, Any]
    iterations: list[dict[str, Any]]
    output_dir: str
    artifact_files: dict[str, str]


class ParameterOptimizer:
    def __init__(
        self,
        project_root: str | Path = "/var/home/yish/PROJECTz/money-printer",
        default_hyperopt_config: str | Path = "config/hyperopt/default.json",
        output_root: str | Path = "user_data/hyperopt_results/automated",
    ) -> None:
        self.project_root = Path(project_root).resolve()
        self.default_hyperopt_config = self._resolve_path(
            default_hyperopt_config
        )
        self.output_root = self._resolve_path(output_root)
        self.strategy_path = self._resolve_path("strategies/crypto")

    def optimize(
        self,
        job: OptimizationJob,
        objective: OptimizationObjective = OptimizationObjective.SHARPE,
        method: OptimizationMethod = OptimizationMethod.BAYESIAN,
        drawdown_limit_pct: float = 20.0,
        grid_points_per_numeric: int = 3,
    ) -> OptimizationResult:
        if method == OptimizationMethod.BAYESIAN:
            return self._run_bayesian(
                job=job,
                objective=objective,
                drawdown_limit_pct=drawdown_limit_pct,
            )

        return self._run_grid_search(
            job=job,
            objective=objective,
            drawdown_limit_pct=drawdown_limit_pct,
            grid_points_per_numeric=grid_points_per_numeric,
        )

    def optimize_parallel(
        self,
        jobs: list[OptimizationJob],
        objective: OptimizationObjective = OptimizationObjective.SHARPE,
        method: OptimizationMethod = OptimizationMethod.BAYESIAN,
        drawdown_limit_pct: float = 20.0,
        grid_points_per_numeric: int = 3,
        max_workers: Optional[int] = None,
    ) -> list[OptimizationResult]:
        if not jobs:
            return []

        worker_count = max_workers or min(
            len(jobs), max(1, os.cpu_count() or 1)
        )
        results: list[OptimizationResult] = []

        with ThreadPoolExecutor(max_workers=worker_count) as executor:
            future_map = {
                executor.submit(
                    self.optimize,
                    job,
                    objective,
                    method,
                    drawdown_limit_pct,
                    grid_points_per_numeric,
                ): job
                for job in jobs
            }

            for future in as_completed(future_map):
                job = future_map[future]
                try:
                    results.append(future.result())
                except Exception as exc:
                    LOGGER.exception(
                        "Optimization failed for %s: %s", job.strategy, exc
                    )

        return sorted(results, key=lambda item: item.strategy)

    def discover_strategy_parameters(
        self, strategy: str
    ) -> list[ParameterSpec]:
        strategy_file = self.strategy_path / f"{strategy}.py"
        if not strategy_file.exists():
            raise FileNotFoundError(
                f"Strategy file not found: {strategy_file}"
            )

        module = ast.parse(strategy_file.read_text(encoding="utf-8"))
        specs: list[ParameterSpec] = []

        for node in ast.walk(module):
            if not isinstance(node, ast.Assign):
                continue

            if not isinstance(node.value, ast.Call):
                continue

            if not node.targets:
                continue

            target = node.targets[0]
            if not isinstance(target, ast.Name):
                continue

            call = node.value
            fn_name = self._call_name(call.func)
            if fn_name not in {
                "IntParameter",
                "DecimalParameter",
                "CategoricalParameter",
                "BooleanParameter",
                "RealParameter",
            }:
                continue

            spec = self._parameter_spec_from_call(target.id, fn_name, call)
            if spec is not None:
                specs.append(spec)

        return specs

    def save_best_parameters(
        self,
        result: OptimizationResult,
        filename: str = "best_params.json",
    ) -> Path:
        output_dir = Path(result.output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)

        output_path = output_dir / filename
        output_payload = {
            "strategy": result.strategy,
            "method": result.method,
            "objective": result.objective,
            "score": result.score,
            "metrics": result.metrics,
            "params": result.params,
            "started_at": result.started_at,
            "completed_at": result.completed_at,
        }
        output_path.write_text(
            json.dumps(output_payload, indent=2), encoding="utf-8"
        )
        return output_path

    def generate_report(
        self,
        result: OptimizationResult,
        report_name: str = "optimization_report.md",
    ) -> Path:
        output_dir = Path(result.output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)

        convergence_path = output_dir / "convergence.png"
        self._plot_convergence(result.iterations, convergence_path)

        report_path = output_dir / report_name
        lines = [
            "# Optimization Report",
            "",
            f"- Strategy: `{result.strategy}`",
            f"- Method: `{result.method}`",
            f"- Objective: `{result.objective}`",
            f"- Started: `{result.started_at}`",
            f"- Completed: `{result.completed_at}`",
            f"- Best score: `{result.score:.6f}`",
            "",
            "## Best Metrics",
            "",
        ]

        for key, value in sorted(result.metrics.items()):
            if isinstance(value, float):
                lines.append(f"- {key}: `{value:.6f}`")
            else:
                lines.append(f"- {key}: `{value}`")

        lines.extend(["", "## Best Parameters", ""])
        for key, value in sorted(result.params.items()):
            lines.append(f"- {key}: `{value}`")

        lines.extend(["", "## Artifacts", ""])
        for key, value in sorted(result.artifact_files.items()):
            lines.append(f"- {key}: `{value}`")
        lines.append(f"- convergence_plot: `{convergence_path}`")

        report_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return report_path

    def _run_bayesian(
        self,
        job: OptimizationJob,
        objective: OptimizationObjective,
        drawdown_limit_pct: float,
    ) -> OptimizationResult:
        started_at = datetime.utcnow().isoformat()
        run_dir = self._build_run_dir(
            job.strategy, objective, OptimizationMethod.BAYESIAN
        )
        run_dir.mkdir(parents=True, exist_ok=True)

        hyperopt_cfg = self._load_hyperopt_config(job)
        hyperopt_loss = self._loss_for_objective(objective)

        cmd = [
            "freqtrade",
            "hyperopt",
            "--config",
            str(self.default_hyperopt_config),
            "--strategy",
            job.strategy,
            "--strategy-path",
            str(self.strategy_path),
            "--exchange",
            job.exchange,
            "--timeframe",
            job.timeframe,
            "--epochs",
            str(job.epochs),
            "--jobs",
            str(job.jobs),
            "--min-trades",
            str(job.min_trades),
            "--hyperopt-loss",
            hyperopt_loss,
            "--print-json",
        ]

        if job.timerange:
            cmd.extend(["--timerange", job.timerange])

        if job.spaces:
            cmd.extend(["--spaces", *job.spaces])

        if job.enable_protections:
            cmd.append("--enable-protections")

        if hyperopt_cfg.get("print_all"):
            cmd.append("--print-all")

        process = self._run_command(cmd)
        raw_output_path = run_dir / "hyperopt_output.log"
        raw_output_path.write_text(
            process.stdout + "\n" + process.stderr, encoding="utf-8"
        )

        if process.returncode != 0:
            raise RuntimeError(
                f"Hyperopt failed for {job.strategy} with code {process.returncode}: "
                f"{process.stderr[-1200:]}"
            )

        iterations = self._extract_json_objects(process.stdout)
        best_candidate = self._pick_best_candidate(
            candidates=iterations,
            objective=objective,
            drawdown_limit_pct=drawdown_limit_pct,
        )

        if best_candidate is None:
            raise RuntimeError(
                "Could not parse optimization candidates from hyperopt output. "
                "Use --print-json / --print-all and ensure freqtrade returns JSON payloads."
            )

        best_params = self._extract_params(best_candidate)
        best_metrics = self._extract_metrics(best_candidate)
        best_score = self._score_candidate(
            best_metrics, objective, drawdown_limit_pct
        )

        completed_at = datetime.utcnow().isoformat()
        result = OptimizationResult(
            strategy=job.strategy,
            method=OptimizationMethod.BAYESIAN.value,
            objective=objective.value,
            started_at=started_at,
            completed_at=completed_at,
            score=best_score,
            metrics=best_metrics,
            params=best_params,
            iterations=[
                {
                    "index": index,
                    "score": self._score_candidate(
                        self._extract_metrics(candidate),
                        objective,
                        drawdown_limit_pct,
                    ),
                    "metrics": self._extract_metrics(candidate),
                    "params": self._extract_params(candidate),
                }
                for index, candidate in enumerate(iterations, start=1)
            ],
            output_dir=str(run_dir),
            artifact_files={"raw_output": str(raw_output_path)},
        )

        best_path = self.save_best_parameters(result)
        report_path = self.generate_report(result)
        result.artifact_files.update(
            {
                "best_parameters_json": str(best_path),
                "report": str(report_path),
            }
        )
        return result

    def _run_grid_search(
        self,
        job: OptimizationJob,
        objective: OptimizationObjective,
        drawdown_limit_pct: float,
        grid_points_per_numeric: int,
    ) -> OptimizationResult:
        started_at = datetime.utcnow().isoformat()
        run_dir = self._build_run_dir(
            job.strategy, objective, OptimizationMethod.GRID
        )
        run_dir.mkdir(parents=True, exist_ok=True)

        specs = self.discover_strategy_parameters(job.strategy)
        if not specs:
            raise RuntimeError(
                f"No strategy parameter specs discovered for {job.strategy}. "
                "Grid search requires Int/Decimal/Categorical/Boolean parameters."
            )

        values_by_param = {
            spec.name: self._grid_values(spec, grid_points_per_numeric)
            for spec in specs
        }
        param_names = list(values_by_param.keys())
        grid_rows = list(
            product(*(values_by_param[name] for name in param_names))
        )

        iterations: list[dict[str, Any]] = []
        best_payload: Optional[dict[str, Any]] = None
        best_score = float("-inf")

        for index, row in enumerate(grid_rows, start=1):
            candidate_params = {
                param_name: row[param_idx]
                for param_idx, param_name in enumerate(param_names)
            }
            metrics = self._evaluate_backtest_candidate(
                job, run_dir, index, candidate_params
            )
            score = self._score_candidate(
                metrics, objective, drawdown_limit_pct
            )

            payload = {
                "index": index,
                "score": score,
                "metrics": metrics,
                "params": candidate_params,
            }
            iterations.append(payload)

            if score > best_score:
                best_score = score
                best_payload = payload

        if best_payload is None:
            raise RuntimeError(
                "Grid search produced no candidate evaluations."
            )

        completed_at = datetime.utcnow().isoformat()
        result = OptimizationResult(
            strategy=job.strategy,
            method=OptimizationMethod.GRID.value,
            objective=objective.value,
            started_at=started_at,
            completed_at=completed_at,
            score=best_payload["score"],
            metrics=best_payload["metrics"],
            params=best_payload["params"],
            iterations=iterations,
            output_dir=str(run_dir),
            artifact_files={
                "grid_candidates": str(run_dir / "grid_candidates.json"),
            },
        )

        (run_dir / "grid_candidates.json").write_text(
            json.dumps(iterations, indent=2),
            encoding="utf-8",
        )

        best_path = self.save_best_parameters(result)
        report_path = self.generate_report(result)
        result.artifact_files.update(
            {
                "best_parameters_json": str(best_path),
                "report": str(report_path),
            }
        )
        return result

    def _evaluate_backtest_candidate(
        self,
        job: OptimizationJob,
        run_dir: Path,
        index: int,
        candidate_params: dict[str, Any],
    ) -> dict[str, Any]:
        with tempfile.TemporaryDirectory(prefix="param_opt_cfg_") as temp_dir:
            temp_cfg_path = Path(temp_dir) / f"grid_candidate_{index:04d}.json"
            temp_cfg = {
                "strategy_parameters": {
                    job.strategy: candidate_params,
                }
            }
            temp_cfg_path.write_text(
                json.dumps(temp_cfg, indent=2), encoding="utf-8"
            )

            cmd = [
                "freqtrade",
                "backtesting",
                "--config",
                str(self.default_hyperopt_config),
                "--config",
                str(temp_cfg_path),
                "--strategy",
                job.strategy,
                "--strategy-path",
                str(self.strategy_path),
                "--timeframe",
                job.timeframe,
                "--export",
                "none",
            ]

            if job.timerange:
                cmd.extend(["--timerange", job.timerange])

            process = self._run_command(cmd)
            candidate_output = run_dir / f"grid_candidate_{index:04d}.log"
            candidate_output.write_text(
                process.stdout + "\n" + process.stderr,
                encoding="utf-8",
            )

            if process.returncode != 0:
                return {
                    "profit_total": float("-inf"),
                    "max_drawdown": 100.0,
                    "win_rate": 0.0,
                    "sharpe": float("-inf"),
                    "error": process.stderr[-500:],
                }

            parsed = self._extract_json_objects(process.stdout)
            best = parsed[-1] if parsed else {}
            return self._extract_metrics(best)

    def _load_hyperopt_config(self, job: OptimizationJob) -> dict[str, Any]:
        if not self.default_hyperopt_config.exists():
            return {
                "spaces": list(job.spaces),
                "epochs": job.epochs,
                "jobs": job.jobs,
                "min_trades": job.min_trades,
                "enable_protections": job.enable_protections,
            }

        payload = json.loads(
            self.default_hyperopt_config.read_text(encoding="utf-8")
        )
        payload.update(
            {
                "spaces": list(job.spaces),
                "epochs": job.epochs,
                "jobs": job.jobs,
                "min_trades": job.min_trades,
                "enable_protections": job.enable_protections,
            }
        )
        return payload

    def _loss_for_objective(self, objective: OptimizationObjective) -> str:
        mapping = {
            OptimizationObjective.SHARPE: "SharpeHyperOptLossDaily",
            OptimizationObjective.PROFIT_WITH_DRAWDOWN: "ProfitDrawDownHyperOptLoss",
            OptimizationObjective.WIN_RATE: "OnlyProfitHyperOptLoss",
        }
        return mapping[objective]

    def _score_candidate(
        self,
        metrics: dict[str, Any],
        objective: OptimizationObjective,
        drawdown_limit_pct: float,
    ) -> float:
        sharpe = self._safe_float(metrics.get("sharpe"))
        profit = self._safe_float(
            metrics.get("profit_total") or metrics.get("total_profit")
        )
        win_rate = self._normalize_win_rate(
            metrics.get("win_rate") or metrics.get("winrate")
        )
        drawdown = self._normalize_drawdown(metrics)

        if objective == OptimizationObjective.SHARPE:
            return sharpe

        if objective == OptimizationObjective.WIN_RATE:
            return win_rate

        penalty = 0.0
        if drawdown > drawdown_limit_pct:
            penalty = (drawdown - drawdown_limit_pct) * 10.0
        return profit - penalty

    def _pick_best_candidate(
        self,
        candidates: list[dict[str, Any]],
        objective: OptimizationObjective,
        drawdown_limit_pct: float,
    ) -> Optional[dict[str, Any]]:
        best_score = float("-inf")
        best_candidate: Optional[dict[str, Any]] = None
        for candidate in candidates:
            metrics = self._extract_metrics(candidate)
            score = self._score_candidate(
                metrics, objective, drawdown_limit_pct
            )
            if score > best_score:
                best_score = score
                best_candidate = candidate
        return best_candidate

    def _extract_metrics(self, candidate: dict[str, Any]) -> dict[str, Any]:
        metrics = candidate.get("results_metrics", {})
        if not isinstance(metrics, dict):
            metrics = {}

        keys = {
            "sharpe": metrics.get("sharpe") or candidate.get("sharpe"),
            "profit_total": metrics.get("profit_total")
            or metrics.get("total_profit")
            or candidate.get("total_profit"),
            "win_rate": metrics.get("winrate")
            or metrics.get("win_rate")
            or candidate.get("winrate")
            or candidate.get("win_rate"),
            "max_drawdown": metrics.get("max_drawdown_account")
            or metrics.get("max_drawdown")
            or candidate.get("max_drawdown_account")
            or candidate.get("max_drawdown"),
            "profit_factor": metrics.get("profit_factor")
            or candidate.get("profit_factor"),
            "total_trades": metrics.get("total_trades")
            or candidate.get("total_trades"),
        }
        return keys

    def _extract_params(self, candidate: dict[str, Any]) -> dict[str, Any]:
        params = candidate.get("params")
        if isinstance(params, dict):
            flat_params: dict[str, Any] = {}
            for key, value in params.items():
                if isinstance(value, dict):
                    for inner_key, inner_value in value.items():
                        flat_params[f"{key}_{inner_key}"] = inner_value
                else:
                    flat_params[key] = value
            return flat_params
        return {}

    def _extract_json_objects(self, output: str) -> list[dict[str, Any]]:
        objects: list[dict[str, Any]] = []
        for line in output.splitlines():
            stripped = line.strip()
            if not stripped.startswith("{"):
                continue

            try:
                payload = json.loads(stripped)
            except json.JSONDecodeError:
                continue

            if isinstance(payload, dict):
                objects.append(payload)
        return objects

    def _plot_convergence(
        self, iterations: list[dict[str, Any]], output_path: Path
    ) -> None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        if plt is None:
            output_path.write_text(
                "matplotlib not installed - convergence plot unavailable.\n",
                encoding="utf-8",
            )
            return

        if not iterations:
            output_path.write_text(
                "No iterations available for convergence plot.\n",
                encoding="utf-8",
            )
            return

        scores = [self._safe_float(item.get("score")) for item in iterations]
        best_so_far: list[float] = []
        running = float("-inf")
        for score in scores:
            running = max(running, score)
            best_so_far.append(running)

        fig, ax = plt.subplots(figsize=(9, 4))
        xs = list(range(1, len(scores) + 1))
        ax.plot(xs, scores, label="score", color="#7aa2f7", alpha=0.55)
        ax.plot(
            xs, best_so_far, label="best-so-far", color="#e0af68", linewidth=2
        )
        ax.set_title("Optimization Convergence")
        ax.set_xlabel("Iteration")
        ax.set_ylabel("Objective Score")
        ax.grid(alpha=0.25)
        ax.legend(loc="best")
        fig.tight_layout()
        fig.savefig(output_path, dpi=140)
        plt.close(fig)

    def _build_run_dir(
        self,
        strategy: str,
        objective: OptimizationObjective,
        method: OptimizationMethod,
    ) -> Path:
        timestamp = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
        return (
            self.output_root
            / strategy
            / f"{method.value}_{objective.value}_{timestamp}"
        )

    def _run_command(
        self, cmd: list[str], timeout: int = 7200
    ) -> subprocess.CompletedProcess[str]:
        LOGGER.info("Executing: %s", " ".join(cmd))
        return subprocess.run(
            cmd,
            cwd=str(self.project_root),
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )

    def _resolve_path(self, raw_path: str | Path) -> Path:
        path = Path(raw_path)
        if path.is_absolute():
            return path
        return (self.project_root / path).resolve()

    def _grid_values(self, spec: ParameterSpec, points: int) -> list[Any]:
        if spec.kind == "BooleanParameter":
            return [False, True]

        if spec.kind == "CategoricalParameter" and spec.choices:
            return list(spec.choices)

        if spec.kind == "IntParameter":
            low = int(spec.low)
            high = int(spec.high)
            if points <= 1 or low == high:
                return [int(spec.default)]

            raw_values = {
                int(round(low + (high - low) * idx / (points - 1)))
                for idx in range(points)
            }
            return sorted(raw_values)

        if spec.kind in {"DecimalParameter", "RealParameter"}:
            low = float(spec.low)
            high = float(spec.high)
            if points <= 1 or math.isclose(low, high):
                return [float(spec.default)]

            values = [
                low + (high - low) * idx / (points - 1)
                for idx in range(points)
            ]
            decimals = 4 if spec.decimals is None else spec.decimals
            rounded = sorted({round(value, decimals) for value in values})
            return rounded

        return [spec.default]

    def _parameter_spec_from_call(
        self,
        name: str,
        fn_name: str,
        call: ast.Call,
    ) -> Optional[ParameterSpec]:
        kwargs = {
            kw.arg: self._literal_eval(kw.value)
            for kw in call.keywords
            if kw.arg
        }

        if fn_name == "BooleanParameter":
            default = kwargs.get("default", False)
            return ParameterSpec(
                name=name, kind=fn_name, low=False, high=True, default=default
            )

        if fn_name == "CategoricalParameter":
            if not call.args:
                return None
            choices = self._literal_eval(call.args[0])
            if not isinstance(choices, (list, tuple)):
                return None
            choice_list = list(choices)
            default = kwargs.get(
                "default", choice_list[0] if choice_list else None
            )
            return ParameterSpec(
                name=name,
                kind=fn_name,
                low=None,
                high=None,
                default=default,
                choices=choice_list,
            )

        if len(call.args) < 2:
            return None

        low = self._literal_eval(call.args[0])
        high = self._literal_eval(call.args[1])
        default = kwargs.get("default", low)
        decimals = kwargs.get("decimals")

        return ParameterSpec(
            name=name,
            kind=fn_name,
            low=low,
            high=high,
            default=default,
            decimals=decimals,
        )

    def _call_name(self, node: ast.AST) -> str:
        if isinstance(node, ast.Name):
            return node.id
        if isinstance(node, ast.Attribute):
            return node.attr
        return ""

    def _literal_eval(self, node: ast.AST) -> Any:
        try:
            return ast.literal_eval(node)
        except Exception:
            return None

    def _normalize_drawdown(self, metrics: dict[str, Any]) -> float:
        drawdown = self._safe_float(metrics.get("max_drawdown"))
        if drawdown <= 1.0:
            drawdown *= 100.0
        return max(0.0, drawdown)

    def _normalize_win_rate(self, value: Any) -> float:
        win_rate = self._safe_float(value)
        if win_rate <= 1.0:
            win_rate *= 100.0
        return max(0.0, win_rate)

    def _safe_float(self, value: Any, default: float = 0.0) -> float:
        try:
            result = float(value)
        except (TypeError, ValueError):
            return default
        if math.isinf(result) or math.isnan(result):
            return default
        return result


def _build_default_logger() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(message)s",
    )


if __name__ == "__main__":
    _build_default_logger()
    optimizer = ParameterOptimizer()
    demo_job = OptimizationJob(
        strategy="BollingerBounceStrategy", exchange="kraken"
    )
    LOGGER.info(
        "ParameterOptimizer ready. Example:\n"
        "optimizer.optimize(demo_job, objective=OptimizationObjective.SHARPE, "
        "method=OptimizationMethod.BAYESIAN)"
    )
