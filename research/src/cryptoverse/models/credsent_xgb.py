"""CredSent-XGB: XGBoost regressor and classifier on setting-C features.

Implementation lives in :mod:`cryptoverse.models.ml` (shared XGBoost fitting
with validation-only early stopping and TreeSHAP). This module enforces the
setting-C-only contract of the proposed model.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from ..config import XGBoostConfig
from .base import Forecast
from .ml import fit_predict_xgboost


def fit_predict_credsent_xgb(
    X_fit: pd.DataFrame | np.ndarray,
    y_return_fit: pd.Series | np.ndarray,
    y_direction_fit: pd.Series | np.ndarray,
    X_val: pd.DataFrame | np.ndarray,
    y_return_val: pd.Series | np.ndarray,
    y_direction_val: pd.Series | np.ndarray,
    X_test: pd.DataFrame | np.ndarray,
    cfg: XGBoostConfig,
    seed: int,
    *,
    setting: str = "C",
    X_calibration: pd.DataFrame | np.ndarray | None = None,
) -> Forecast:
    """Fit CredSent-XGB; raises if called outside feature setting C."""
    if setting != "C":
        raise ValueError("CredSent-XGB is defined only for setting C features")
    return fit_predict_xgboost(
        X_fit,
        y_return_fit,
        y_direction_fit,
        X_val,
        y_return_val,
        y_direction_val,
        X_test,
        cfg,
        seed,
        X_calibration=X_calibration,
    )


def credsent_feature_metadata(setting: str) -> dict[str, Any]:
    """Small metadata helper describing the CredSent-XGB setting requirement."""
    if setting != "C":
        raise ValueError("CredSent-XGB is defined only for setting C features")
    return {"model": "credsent_xgb", "setting": "C", "xgb_regressor": True, "xgb_classifier": True}
