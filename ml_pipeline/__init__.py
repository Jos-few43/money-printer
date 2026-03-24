"""
ML Pipeline Package

Feature engineering and model training for trade prediction.

Modules:
    features: Generate ML features from price/volume data

Usage:
    from ml_pipeline import FeatureEngineer

    engineer = FeatureEngineer()
    features = engineer.generate_features(ohlcv_df)
"""

from ml_pipeline.features import FeatureEngineer, FeatureConfig
from ml_pipeline.training import (
    DataCollector,
    ModelMetadata,
    ModelRegistry,
    PricePredictionTrainer,
    TrainingConfig,
    TrainingSummary,
)

__all__ = [
    "FeatureEngineer",
    "FeatureConfig",
    "TrainingConfig",
    "TrainingSummary",
    "ModelMetadata",
    "DataCollector",
    "ModelRegistry",
    "PricePredictionTrainer",
]
