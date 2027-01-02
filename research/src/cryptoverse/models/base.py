"""Shared model prediction containers."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np


@dataclass(frozen=True)
class Forecast:
    """Forecast arrays for a model on one fold's test rows."""

    y_hat_return: np.ndarray
    p_up: np.ndarray
    details: dict[str, Any] = field(default_factory=dict)
    # Validation-slice probabilities from the same training-fold fit, used
    # only for tuning the backtest threshold inside the training fold.
    validation_p_up: np.ndarray | None = None
    # Point forecasts on a separate calibration slice from the same training
    # fold, used only for split-conformal prediction intervals.
    calibration_y_hat_return: np.ndarray | None = None
    # Exact TreeSHAP test-set contributions (n_test, n_features) for tree models.
    feature_names: list[str] | None = None
    shap_values: np.ndarray | None = None
    # Fitted objects for optional model-artifact export (never serialized into metadata).
    model_artifact: dict[str, Any] | None = None
