from __future__ import annotations

import json
import logging
import pickle
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Callable
from uuid import uuid4

import numpy as np
import pandas as pd
from sklearn.ensemble import (
    GradientBoostingClassifier,
    GradientBoostingRegressor,
    RandomForestClassifier,
    RandomForestRegressor,
)
from sklearn.impute import SimpleImputer
from sklearn.metrics import accuracy_score, precision_score, recall_score
from sklearn.metrics import root_mean_squared_error
from sklearn.model_selection import TimeSeriesSplit
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from ml_pipeline.features import FeatureConfig, FeatureEngineer

try:
    from xgboost import XGBClassifier, XGBRegressor

    HAS_XGBOOST = True
except ImportError:
    HAS_XGBOOST = False

try:
    from tensorflow.keras import Sequential
    from tensorflow.keras.callbacks import EarlyStopping
    from tensorflow.keras.layers import Dense, Dropout, Input, LSTM
    from tensorflow.keras.optimizers import Adam

    HAS_TENSORFLOW = True
except ImportError:
    HAS_TENSORFLOW = False

logger = logging.getLogger(__name__)

TARGET_DIRECTION = "direction"
TARGET_RETURN_MAGNITUDE = "return_magnitude"
TARGET_VOLATILITY = "volatility_forecast"


@dataclass
class TrainingConfig:
    model_dir: Path = Path("models")
    target_horizon: int = 5
    volatility_window: int = 20
    cv_splits: int = 5
    random_state: int = 42
    top_n_features: int = 40
    include_lstm: bool = False
    lstm_sequence_length: int = 20
    lstm_epochs: int = 15
    lstm_batch_size: int = 32
    retrain_interval_days: int = 7


@dataclass
class ModelMetadata:
    version: str
    target: str
    algorithm: str
    problem_type: str
    path: str
    metrics: dict[str, float]
    created_at: str


@dataclass
class TrainedModelResult:
    target: str
    problem_type: str
    algorithm: str
    model: Any
    selected_features: list[str]
    cv_metrics: dict[str, float]


@dataclass
class TrainingSummary:
    best_models: dict[str, ModelMetadata]
    comparison_report: pd.DataFrame


class DataCollector:
    REQUIRED_PRICE_COLUMNS = {"open", "high", "low", "close"}

    def collect(
        self,
        source_data: dict[str, pd.DataFrame | Callable[[], pd.DataFrame]],
    ) -> pd.DataFrame:
        if "price" not in source_data:
            raise ValueError("source_data must include a 'price' source")

        resolved: dict[str, pd.DataFrame] = {}
        for source_name, source_value in source_data.items():
            frame = source_value() if callable(source_value) else source_value
            if not isinstance(frame, pd.DataFrame):
                raise TypeError(
                    f"Source '{source_name}' must resolve to a pandas DataFrame"
                )
            resolved[source_name] = self._normalize_frame(frame)

        price_df = resolved["price"].copy()
        price_cols = set(price_df.columns)
        if not self.REQUIRED_PRICE_COLUMNS.issubset(price_cols):
            missing = sorted(self.REQUIRED_PRICE_COLUMNS - price_cols)
            raise ValueError(
                f"Price source is missing required columns: {missing}"
            )

        merged = price_df.copy()
        for source_name, frame in resolved.items():
            if source_name == "price":
                continue
            merged = merged.join(
                self._prefix_non_core_columns(source_name, frame), how="left"
            )

        if "volume" not in merged.columns:
            raise ValueError(
                "Merged data is missing 'volume'. Include volume in price source or volume source."
            )

        merged = merged.sort_index().ffill().bfill()
        return merged

    def _normalize_frame(self, frame: pd.DataFrame) -> pd.DataFrame:
        normalized = frame.copy()
        if not isinstance(normalized.index, pd.DatetimeIndex):
            normalized.index = pd.to_datetime(normalized.index)
        normalized = normalized.sort_index()
        return normalized

    def _prefix_non_core_columns(
        self, source_name: str, frame: pd.DataFrame
    ) -> pd.DataFrame:
        core_cols = {"open", "high", "low", "close", "volume"}
        rename_map = {
            col: f"{source_name}_{col}"
            for col in frame.columns
            if col not in core_cols
        }

        prefixed = frame.rename(columns=rename_map)
        if source_name == "volume" and "volume" in frame.columns:
            prefixed["volume"] = frame["volume"]
        return prefixed


class LSTMModelArtifact:
    def __init__(self, sequence_length: int, problem_type: str):
        self.sequence_length = sequence_length
        self.problem_type = problem_type
        self.feature_columns: list[str] = []
        self.scaler = StandardScaler()
        self.model: Any = None

    def fit(
        self,
        X: pd.DataFrame,
        y: pd.Series,
        epochs: int,
        batch_size: int,
        random_state: int,
    ) -> None:
        if not HAS_TENSORFLOW:
            raise RuntimeError("TensorFlow not installed; cannot train LSTM")

        np.random.seed(random_state)
        self.feature_columns = X.columns.tolist()

        X_values = X.to_numpy(dtype=np.float32)
        X_scaled = self.scaler.fit_transform(X_values)
        X_seq, y_seq = self._make_sequences(X_scaled, y.to_numpy())
        if len(X_seq) == 0:
            raise ValueError("Not enough samples to build LSTM sequences")

        output_units = 1
        output_activation = (
            "sigmoid" if self.problem_type == "classification" else "linear"
        )
        loss = (
            "binary_crossentropy"
            if self.problem_type == "classification"
            else "mse"
        )

        model = Sequential(
            [
                Input(shape=(self.sequence_length, X_seq.shape[2])),
                LSTM(64, return_sequences=False),
                Dropout(0.2),
                Dense(32, activation="relu"),
                Dense(output_units, activation=output_activation),
            ]
        )
        model.compile(optimizer=Adam(learning_rate=1e-3), loss=loss)

        model.fit(
            X_seq,
            y_seq,
            validation_split=0.2,
            epochs=epochs,
            batch_size=batch_size,
            verbose=0,
            callbacks=[
                EarlyStopping(
                    monitor="val_loss", patience=3, restore_best_weights=True
                )
            ],
        )

        self.model = model

    def predict(self, X: pd.DataFrame) -> np.ndarray:
        if self.model is None:
            raise RuntimeError("LSTM model not fitted")

        X_values = X[self.feature_columns].to_numpy(dtype=np.float32)
        X_scaled = self.scaler.transform(X_values)
        X_seq = self._build_prediction_sequences(X_scaled)
        if len(X_seq) == 0:
            return np.array([])

        raw = self.model.predict(X_seq, verbose=0).reshape(-1)
        if self.problem_type == "classification":
            return (raw >= 0.5).astype(int)
        return raw

    def predict_aligned(self, X: pd.DataFrame) -> np.ndarray:
        pred = self.predict(X)
        if len(pred) == 0:
            return np.array([])
        prefix = np.full(self.sequence_length - 1, np.nan)
        return np.concatenate([prefix, pred])

    def save(self, base_path: Path) -> Path:
        if self.model is None:
            raise RuntimeError("Cannot save unfitted LSTM model")

        model_path = base_path.with_suffix(".keras")
        meta_path = base_path.with_suffix(".pkl")
        self.model.save(model_path)
        payload = {
            "sequence_length": self.sequence_length,
            "problem_type": self.problem_type,
            "feature_columns": self.feature_columns,
            "scaler": self.scaler,
            "model_path": str(model_path),
        }
        with meta_path.open("wb") as handle:
            pickle.dump(payload, handle)
        return meta_path

    @classmethod
    def load(cls, meta_path: Path) -> "LSTMModelArtifact":
        if not HAS_TENSORFLOW:
            raise RuntimeError(
                "TensorFlow not installed; cannot load LSTM model"
            )

        from tensorflow.keras.models import load_model

        with meta_path.open("rb") as handle:
            payload = pickle.load(handle)

        artifact = cls(
            sequence_length=payload["sequence_length"],
            problem_type=payload["problem_type"],
        )
        artifact.feature_columns = payload["feature_columns"]
        artifact.scaler = payload["scaler"]
        artifact.model = load_model(payload["model_path"])
        return artifact

    def _make_sequences(
        self, X: np.ndarray, y: np.ndarray
    ) -> tuple[np.ndarray, np.ndarray]:
        X_seq: list[np.ndarray] = []
        y_seq: list[float] = []

        for idx in range(self.sequence_length - 1, len(X)):
            start = idx - self.sequence_length + 1
            X_seq.append(X[start : idx + 1])
            y_seq.append(y[idx])

        return np.array(X_seq), np.array(y_seq)

    def _build_prediction_sequences(self, X: np.ndarray) -> np.ndarray:
        sequences: list[np.ndarray] = []
        for idx in range(self.sequence_length - 1, len(X)):
            start = idx - self.sequence_length + 1
            sequences.append(X[start : idx + 1])
        return np.array(sequences)


class ModelRegistry:
    def __init__(self, model_dir: Path):
        self.model_dir = model_dir
        self.model_dir.mkdir(parents=True, exist_ok=True)
        self.registry_path = self.model_dir / "registry.json"
        if not self.registry_path.exists():
            self._save_registry([])

    def register(
        self,
        *,
        target: str,
        algorithm: str,
        problem_type: str,
        model_path: Path,
        metrics: dict[str, float],
    ) -> ModelMetadata:
        registry = self._load_registry()
        version = self._new_version(target)
        metadata = ModelMetadata(
            version=version,
            target=target,
            algorithm=algorithm,
            problem_type=problem_type,
            path=str(model_path),
            metrics=metrics,
            created_at=datetime.now(UTC).isoformat(),
        )

        registry.append(metadata.__dict__)
        self._save_registry(registry)
        return metadata

    def latest(self, target: str) -> ModelMetadata | None:
        entries = [
            entry
            for entry in self._load_registry()
            if entry["target"] == target
        ]
        if not entries:
            return None
        latest_entry = max(entries, key=lambda entry: entry["created_at"])
        return ModelMetadata(**latest_entry)

    def load_model_bundle(self, metadata: ModelMetadata) -> dict[str, Any]:
        model_path = Path(metadata.path)
        if metadata.algorithm == "lstm":
            artifact = LSTMModelArtifact.load(model_path)
            return {"model": artifact, "metadata": metadata}

        with model_path.open("rb") as handle:
            bundle = pickle.load(handle)
        bundle["metadata"] = metadata
        return bundle

    def _new_version(self, target: str) -> str:
        return f"{target}-{datetime.now(UTC).strftime('%Y%m%d%H%M%S')}-{uuid4().hex[:6]}"

    def _load_registry(self) -> list[dict[str, Any]]:
        with self.registry_path.open("r", encoding="utf-8") as handle:
            return json.load(handle)

    def _save_registry(self, payload: list[dict[str, Any]]) -> None:
        with self.registry_path.open("w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2)


class PricePredictionTrainer:
    def __init__(
        self,
        config: TrainingConfig | None = None,
        feature_config: FeatureConfig | None = None,
    ):
        self.config = config or TrainingConfig()
        self.feature_engineer = FeatureEngineer(feature_config)
        self.data_collector = DataCollector()
        self.model_registry = ModelRegistry(self.config.model_dir)

    def train_from_sources(
        self,
        source_data: dict[str, pd.DataFrame | Callable[[], pd.DataFrame]],
    ) -> TrainingSummary:
        merged_df = self.data_collector.collect(source_data)
        feature_df = self.feature_engineer.generate_features(merged_df)

        X_full = self._prepare_feature_matrix(feature_df)
        targets = self._build_targets(merged_df)

        best_models: dict[str, ModelMetadata] = {}
        all_rows: list[dict[str, Any]] = []

        for target_name, y_raw in targets.items():
            y_aligned = y_raw.reindex(X_full.index)
            mask = y_aligned.notna()

            X = X_full.loc[mask]
            y = y_aligned.loc[mask]
            if len(X) < max(50, self.config.cv_splits + 10):
                logger.warning(
                    "Skipping target %s due to insufficient rows: %d",
                    target_name,
                    len(X),
                )
                continue

            problem_type = self._problem_type(target_name)
            selected = self.feature_engineer.select_features(
                X,
                y,
                method="correlation",
                top_n=min(self.config.top_n_features, X.shape[1]),
            )
            X_selected = X[selected]

            results = self._train_target_models(
                X_selected,
                y,
                target=target_name,
                problem_type=problem_type,
            )
            if not results:
                continue

            for result in results:
                all_rows.append(
                    {
                        "target": result.target,
                        "problem_type": result.problem_type,
                        "algorithm": result.algorithm,
                        **result.cv_metrics,
                    }
                )

            best_result = self._select_best_result(results, problem_type)
            metadata = self._save_result(best_result)
            best_models[target_name] = metadata

        comparison = pd.DataFrame(all_rows)
        report_path = self.config.model_dir / "model_comparison_report.csv"
        if not comparison.empty:
            comparison.to_csv(report_path, index=False)
        return TrainingSummary(
            best_models=best_models, comparison_report=comparison
        )

    def load_model_for_target(self, target: str) -> dict[str, Any]:
        metadata = self.model_registry.latest(target)
        if metadata is None:
            raise FileNotFoundError(f"No model found for target: {target}")
        return self.model_registry.load_model_bundle(metadata)

    def predict(
        self,
        target: str,
        data: pd.DataFrame,
    ) -> np.ndarray:
        bundle = self.load_model_for_target(target)
        metadata: ModelMetadata = bundle["metadata"]

        features = self.feature_engineer.generate_features(data)
        model = bundle["model"]

        if metadata.algorithm == "lstm":
            artifact = model
            aligned = features.reindex(
                columns=artifact.feature_columns
            ).replace([np.inf, -np.inf], np.nan)
            aligned = aligned.fillna(method="ffill").fillna(method="bfill")
            return artifact.predict_aligned(aligned)

        selected_features = bundle["selected_features"]
        X_pred = features.reindex(columns=selected_features).replace(
            [np.inf, -np.inf], np.nan
        )
        X_pred = X_pred.fillna(method="ffill").fillna(method="bfill")
        return model.predict(X_pred)

    def should_retrain(self, target: str, now: datetime | None = None) -> bool:
        current_time = now or datetime.now(UTC)
        latest = self.model_registry.latest(target)
        if latest is None:
            return True

        trained_at = datetime.fromisoformat(latest.created_at)
        due_at = trained_at + timedelta(days=self.config.retrain_interval_days)
        return current_time >= due_at

    def next_retrain_time(self, target: str) -> datetime:
        latest = self.model_registry.latest(target)
        if latest is None:
            return datetime.now(UTC)
        trained_at = datetime.fromisoformat(latest.created_at)
        return trained_at + timedelta(days=self.config.retrain_interval_days)

    def retrain_if_due(
        self,
        source_data: dict[str, pd.DataFrame | Callable[[], pd.DataFrame]],
        targets: list[str] | None = None,
        force: bool = False,
    ) -> TrainingSummary | None:
        check_targets = targets or [
            TARGET_DIRECTION,
            TARGET_RETURN_MAGNITUDE,
            TARGET_VOLATILITY,
        ]

        if force:
            return self.train_from_sources(source_data)

        due = any(self.should_retrain(target) for target in check_targets)
        if not due:
            logger.info("Weekly retraining not due yet; skipping")
            return None
        return self.train_from_sources(source_data)

    def _train_target_models(
        self,
        X: pd.DataFrame,
        y: pd.Series,
        *,
        target: str,
        problem_type: str,
    ) -> list[TrainedModelResult]:
        algorithms = self._build_algorithm_factories(problem_type)
        results: list[TrainedModelResult] = []

        for algorithm_name, factory in algorithms.items():
            try:
                cv_metrics = self._cross_validate(
                    X, y, factory, problem_type, algorithm_name
                )
                model = factory()
                if algorithm_name == "lstm":
                    model.fit(
                        X,
                        y,
                        epochs=self.config.lstm_epochs,
                        batch_size=self.config.lstm_batch_size,
                        random_state=self.config.random_state,
                    )
                else:
                    model.fit(X, y)

                results.append(
                    TrainedModelResult(
                        target=target,
                        problem_type=problem_type,
                        algorithm=algorithm_name,
                        model=model,
                        selected_features=X.columns.tolist(),
                        cv_metrics=cv_metrics,
                    )
                )
            except Exception as exc:
                logger.warning(
                    "Training failed for target=%s algorithm=%s: %s",
                    target,
                    algorithm_name,
                    exc,
                )

        return results

    def _cross_validate(
        self,
        X: pd.DataFrame,
        y: pd.Series,
        model_factory: Callable[[], Any],
        problem_type: str,
        algorithm_name: str,
    ) -> dict[str, float]:
        tscv = TimeSeriesSplit(n_splits=self.config.cv_splits)
        fold_metrics: list[dict[str, float]] = []

        for train_idx, test_idx in tscv.split(X):
            X_train = X.iloc[train_idx]
            X_test = X.iloc[test_idx]
            y_train = y.iloc[train_idx]
            y_test = y.iloc[test_idx]

            model = model_factory()
            if algorithm_name == "lstm":
                model.fit(
                    X_train,
                    y_train,
                    epochs=max(5, self.config.lstm_epochs // 2),
                    batch_size=self.config.lstm_batch_size,
                    random_state=self.config.random_state,
                )
                y_pred = model.predict_aligned(X_test)
                valid = ~np.isnan(y_pred)
                y_true_eval = y_test.to_numpy()[valid]
                y_pred_eval = y_pred[valid]
            else:
                model.fit(X_train, y_train)
                y_pred_eval = model.predict(X_test)
                y_true_eval = y_test.to_numpy()

            if len(y_true_eval) == 0:
                continue

            if problem_type == "classification":
                fold_metrics.append(
                    {
                        "accuracy": float(
                            accuracy_score(y_true_eval, y_pred_eval)
                        ),
                        "precision": float(
                            precision_score(
                                y_true_eval, y_pred_eval, zero_division=0
                            )
                        ),
                        "recall": float(
                            recall_score(
                                y_true_eval, y_pred_eval, zero_division=0
                            )
                        ),
                    }
                )
            else:
                fold_metrics.append(
                    {
                        "rmse": float(
                            root_mean_squared_error(y_true_eval, y_pred_eval)
                        ),
                    }
                )

        if not fold_metrics:
            raise ValueError("Cross-validation produced no valid folds")

        metric_names = fold_metrics[0].keys()
        averaged = {
            metric: float(np.mean([fold[metric] for fold in fold_metrics]))
            for metric in metric_names
        }
        return averaged

    def _build_algorithm_factories(
        self, problem_type: str
    ) -> dict[str, Callable[[], Any]]:
        if problem_type == "classification":
            factories: dict[str, Callable[[], Any]] = {
                "random_forest": lambda: Pipeline(
                    [
                        ("imputer", SimpleImputer(strategy="median")),
                        (
                            "model",
                            RandomForestClassifier(
                                n_estimators=300,
                                random_state=self.config.random_state,
                                n_jobs=-1,
                            ),
                        ),
                    ]
                )
            }
            if HAS_XGBOOST:
                factories["xgboost"] = lambda: Pipeline(
                    [
                        ("imputer", SimpleImputer(strategy="median")),
                        (
                            "model",
                            XGBClassifier(
                                n_estimators=300,
                                learning_rate=0.05,
                                max_depth=6,
                                subsample=0.9,
                                colsample_bytree=0.9,
                                random_state=self.config.random_state,
                                n_jobs=-1,
                                eval_metric="logloss",
                            ),
                        ),
                    ]
                )
            else:
                factories["xgboost"] = lambda: Pipeline(
                    [
                        ("imputer", SimpleImputer(strategy="median")),
                        (
                            "model",
                            GradientBoostingClassifier(
                                random_state=self.config.random_state
                            ),
                        ),
                    ]
                )

            if self.config.include_lstm and HAS_TENSORFLOW:
                factories["lstm"] = lambda: LSTMModelArtifact(
                    sequence_length=self.config.lstm_sequence_length,
                    problem_type="classification",
                )
            return factories

        factories = {
            "random_forest": lambda: Pipeline(
                [
                    ("imputer", SimpleImputer(strategy="median")),
                    (
                        "model",
                        RandomForestRegressor(
                            n_estimators=300,
                            random_state=self.config.random_state,
                            n_jobs=-1,
                        ),
                    ),
                ]
            )
        }

        if HAS_XGBOOST:
            factories["xgboost"] = lambda: Pipeline(
                [
                    ("imputer", SimpleImputer(strategy="median")),
                    (
                        "model",
                        XGBRegressor(
                            n_estimators=300,
                            learning_rate=0.05,
                            max_depth=6,
                            subsample=0.9,
                            colsample_bytree=0.9,
                            random_state=self.config.random_state,
                            n_jobs=-1,
                        ),
                    ),
                ]
            )
        else:
            factories["xgboost"] = lambda: Pipeline(
                [
                    ("imputer", SimpleImputer(strategy="median")),
                    (
                        "model",
                        GradientBoostingRegressor(
                            random_state=self.config.random_state
                        ),
                    ),
                ]
            )

        if self.config.include_lstm and HAS_TENSORFLOW:
            factories["lstm"] = lambda: LSTMModelArtifact(
                sequence_length=self.config.lstm_sequence_length,
                problem_type="regression",
            )
        return factories

    def _save_result(self, result: TrainedModelResult) -> ModelMetadata:
        target_dir = self.config.model_dir / result.target
        target_dir.mkdir(parents=True, exist_ok=True)

        timestamp = datetime.now(UTC).strftime("%Y%m%d%H%M%S")
        base_name = f"{result.algorithm}_{timestamp}"

        if result.algorithm == "lstm":
            base_path = target_dir / base_name
            model_path = result.model.save(base_path)
        else:
            model_path = target_dir / f"{base_name}.pkl"
            with model_path.open("wb") as handle:
                pickle.dump(
                    {
                        "model": result.model,
                        "selected_features": result.selected_features,
                        "target": result.target,
                        "problem_type": result.problem_type,
                        "algorithm": result.algorithm,
                    },
                    handle,
                )

        metadata = self.model_registry.register(
            target=result.target,
            algorithm=result.algorithm,
            problem_type=result.problem_type,
            model_path=model_path,
            metrics=result.cv_metrics,
        )
        return metadata

    def _select_best_result(
        self,
        results: list[TrainedModelResult],
        problem_type: str,
    ) -> TrainedModelResult:
        if problem_type == "classification":
            return max(
                results,
                key=lambda item: item.cv_metrics.get("accuracy", -np.inf),
            )
        return min(
            results, key=lambda item: item.cv_metrics.get("rmse", np.inf)
        )

    def _build_targets(self, df: pd.DataFrame) -> dict[str, pd.Series]:
        horizon = self.config.target_horizon
        returns = df["close"].pct_change()
        future_return = df["close"].shift(-horizon) / df["close"] - 1

        direction = (future_return > 0).astype(float)
        return_magnitude = future_return.abs()
        volatility_forecast = (
            returns.rolling(self.config.volatility_window)
            .std()
            .shift(-horizon)
        )

        return {
            TARGET_DIRECTION: direction,
            TARGET_RETURN_MAGNITUDE: return_magnitude,
            TARGET_VOLATILITY: volatility_forecast,
        }

    def _prepare_feature_matrix(
        self, feature_df: pd.DataFrame
    ) -> pd.DataFrame:
        numeric = feature_df.select_dtypes(include=[np.number]).copy()
        numeric = numeric.replace([np.inf, -np.inf], np.nan)
        numeric = numeric.dropna(axis=1, how="all")
        numeric = numeric.ffill().bfill()
        return numeric

    def _problem_type(self, target: str) -> str:
        if target == TARGET_DIRECTION:
            return "classification"
        return "regression"


__all__ = [
    "TrainingConfig",
    "ModelMetadata",
    "TrainingSummary",
    "DataCollector",
    "ModelRegistry",
    "PricePredictionTrainer",
    "TARGET_DIRECTION",
    "TARGET_RETURN_MAGNITUDE",
    "TARGET_VOLATILITY",
]
