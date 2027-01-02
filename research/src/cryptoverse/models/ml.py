"""XGBoost and SVR models with training-fold-only validation and scaling."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.svm import SVR

from ..config import XGBoostConfig
from .base import Forecast


def split_train_validation(
    train_frame: pd.DataFrame,
    validation_fraction: float,
    *,
    timestamp_column: str = "timestamp_utc",
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Split a training fold chronologically into fit and validation slices."""
    if not 0.0 < float(validation_fraction) < 0.5:
        raise ValueError("validation_fraction must be between 0 and 0.5")
    if timestamp_column not in train_frame.columns:
        raise ValueError(f"train frame is missing column: {timestamp_column}")
    if len(train_frame) < 4:
        raise ValueError("training fold too small for an internal validation slice")
    ordered = train_frame.sort_values(timestamp_column).reset_index(drop=True)
    n_val = max(1, int(np.floor(len(ordered) * float(validation_fraction))))
    n_val = min(n_val, len(ordered) - 2)
    if n_val < 1:
        raise ValueError("training fold too small for validation")
    fit = ordered.iloc[: len(ordered) - n_val].reset_index(drop=True)
    val = ordered.iloc[len(ordered) - n_val :].reset_index(drop=True)
    return fit, val


def _as_2d_float(X: pd.DataFrame | np.ndarray, name: str) -> np.ndarray:
    values = np.asarray(X, dtype=float)
    if values.ndim != 2:
        raise ValueError(f"{name} must be a 2D feature matrix")
    if values.shape[1] == 0:
        raise ValueError(f"{name} must have at least one feature column")
    if not np.isfinite(values).all():
        raise ValueError(f"{name} contains null or non-finite values")
    return values


def _as_1d_float(y: pd.Series | np.ndarray, name: str) -> np.ndarray:
    values = np.asarray(y, dtype=float)
    if values.ndim != 1:
        raise ValueError(f"{name} must be 1D")
    if not np.isfinite(values).all():
        raise ValueError(f"{name} contains null or non-finite values")
    return values


def _gain_importance(booster: Any, feature_names: list[str]) -> dict[str, float]:
    """Map booster gain importance to feature names, including zero-gain features."""
    try:
        raw = booster.get_score(importance_type="gain")
    except Exception:
        raw = {}
    values: dict[str, float] = {}
    for index, name in enumerate(feature_names):
        value = raw.get(name)
        if value is None:
            value = raw.get(f"f{index}", 0.0)
        values[name] = float(value)
    return values


def tree_shap_matrix(
    xgb: Any,
    booster: Any,
    X_test: np.ndarray,
    feature_names: list[str],
) -> np.ndarray | None:
    """Exact TreeSHAP contributions ``(n_test, n_features)`` via pred_contribs.

    XGBoost appends one bias column, which is dropped here. No labels are
    involved; test features are used only for interpretation. Returns ``None``
    if the booster cannot provide contributions.
    """
    try:
        matrix = xgb.DMatrix(X_test, feature_names=feature_names)
        contributions = np.asarray(booster.predict(matrix, pred_contribs=True), dtype=float)
        if contributions.ndim != 2 or contributions.shape[1] < len(feature_names):
            return None
        return contributions[:, : len(feature_names)]
    except Exception:
        return None


def _shap_mean_abs(matrix: np.ndarray | None, feature_names: list[str]) -> dict[str, float]:
    """Map an exact TreeSHAP matrix to mean absolute contributions by feature."""
    if matrix is None:
        return {}
    return {
        name: float(np.mean(np.abs(matrix[:, index])))
        for index, name in enumerate(feature_names)
    }

def fit_predict_xgboost(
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
    X_calibration: pd.DataFrame | np.ndarray | None = None,
) -> Forecast:
    """Fit XGBoost regressor and classifier with early stopping on validation."""
    try:
        import xgboost as xgb
    except ImportError as exc:  # pragma: no cover - exercised only without extra
        raise RuntimeError("xgboost is not installed; run `uv sync --extra dev --extra ml`") from exc

    raw_fit = _as_2d_float(X_fit, "X_fit")
    feature_names = (
        [str(name) for name in X_fit.columns]
        if isinstance(X_fit, pd.DataFrame)
        else [f"f{index}" for index in range(raw_fit.shape[1])]
    )
    X_fit_arr = raw_fit
    X_val_arr = _as_2d_float(X_val, "X_val")
    X_test_arr = _as_2d_float(X_test, "X_test")
    X_cal_arr = _as_2d_float(X_calibration, "X_calibration") if X_calibration is not None else None
    if len(feature_names) != X_fit_arr.shape[1]:
        raise ValueError("feature names do not match X_fit columns")
    if (
        X_fit_arr.shape[1] != X_val_arr.shape[1]
        or X_fit_arr.shape[1] != X_test_arr.shape[1]
        or (X_cal_arr is not None and X_fit_arr.shape[1] != X_cal_arr.shape[1])
    ):
        raise ValueError("X_fit, X_val, X_test and X_calibration must have the same number of columns")
    ret_fit = _as_1d_float(y_return_fit, "y_return_fit")
    ret_val = _as_1d_float(y_return_val, "y_return_val")
    dir_fit = _as_1d_float(y_direction_fit, "y_direction_fit")
    dir_val = _as_1d_float(y_direction_val, "y_direction_val")
    if len(ret_fit) != len(X_fit_arr) or len(ret_val) != len(X_val_arr):
        raise ValueError("X and y lengths differ")
    if len(dir_fit) != len(X_fit_arr) or len(dir_val) != len(X_val_arr):
        raise ValueError("X and direction lengths differ")
    if any(not set(np.unique(values)).issubset({0.0, 1.0}) for values in (dir_fit, dir_val)):
        raise ValueError("direction labels must be 0 or 1")

    common = {
        "n_estimators": int(cfg.n_estimators),
        "max_depth": int(cfg.max_depth),
        "learning_rate": float(cfg.learning_rate),
        "subsample": float(cfg.subsample),
        "colsample_bytree": float(cfg.colsample_bytree),
        "early_stopping_rounds": int(cfg.early_stopping_rounds),
        "random_state": int(seed),
        "n_jobs": 1,
        "tree_method": "hist",
        "verbosity": 0,
    }

    regressor = xgb.XGBRegressor(
        objective="reg:squarederror",
        eval_metric="rmse",
        **common,
    )
    regressor.fit(
        X_fit_arr,
        ret_fit,
        eval_set=[(X_val_arr, ret_val)],
        verbose=False,
    )
    y_hat = np.asarray(regressor.predict(X_test_arr), dtype=float)
    calibration_y_hat = (
        np.asarray(regressor.predict(X_cal_arr), dtype=float)
        if X_cal_arr is not None
        else None
    )

    classifier = None
    base_rate: float | None = None
    if len(np.unique(dir_fit)) == 2:
        classifier = xgb.XGBClassifier(
            objective="binary:logistic",
            eval_metric="logloss",
            **common,
        )
        classifier.fit(
            X_fit_arr,
            dir_fit.astype(int),
            eval_set=[(X_val_arr, dir_val.astype(int))],
            verbose=False,
        )
        p_up = np.asarray(classifier.predict_proba(X_test_arr)[:, 1], dtype=float)
        validation_p_up = np.asarray(classifier.predict_proba(X_val_arr)[:, 1], dtype=float)
    else:
        # Degenerate training slice: emit the observed base rate deterministically.
        base_rate = float(np.mean(dir_fit))
        p_up = np.full(len(X_test_arr), base_rate, dtype=float)
        validation_p_up = np.full(len(X_val_arr), base_rate, dtype=float)

    p_up = np.clip(p_up, 0.0, 1.0)
    validation_p_up = np.clip(validation_p_up, 0.0, 1.0)
    if (
        not np.isfinite(y_hat).all()
        or not np.isfinite(p_up).all()
        or (calibration_y_hat is not None and not np.isfinite(calibration_y_hat).all())
    ):
        raise RuntimeError("XGBoost produced non-finite predictions")
    shap_matrix = tree_shap_matrix(xgb, regressor.get_booster(), X_test_arr, feature_names)
    details: dict[str, Any] = {
        "best_iteration_regressor": int(getattr(regressor, "best_iteration", 0) or 0),
        "n_fit": int(len(X_fit_arr)),
        "n_val": int(len(X_val_arr)),
        "feature_importance_gain": _gain_importance(regressor.get_booster(), feature_names),
        "shap_mean_abs": _shap_mean_abs(shap_matrix, feature_names),
    }
    if classifier is not None:
        details["best_iteration_classifier"] = int(getattr(classifier, "best_iteration", 0) or 0)
    if calibration_y_hat is not None:
        details["n_calibration"] = int(len(calibration_y_hat))
    return Forecast(
        y_hat_return=y_hat,
        p_up=p_up,
        details=details,
        validation_p_up=validation_p_up,
        calibration_y_hat_return=calibration_y_hat,
        feature_names=feature_names,
        shap_values=shap_matrix,
        model_artifact={
            "regressor": regressor,
            "classifier": classifier,
            "feature_names": feature_names,
            "base_rate": base_rate,
        },
    )


@dataclass(frozen=True)
class SVRFit:
    """Fitted SVR pipeline and selected hyperparameters."""

    pipeline: Pipeline
    params: dict[str, Any]
    validation_rmse: float
    n_train: int
    validation_p_up: np.ndarray | None = None


def _rmse(actual: np.ndarray, predicted: np.ndarray) -> float:
    return float(np.sqrt(np.mean((predicted - actual) ** 2)))


def fit_svr_model(
    X_fit: pd.DataFrame | np.ndarray,
    y_fit: pd.Series | np.ndarray,
    X_val: pd.DataFrame | np.ndarray,
    y_val: pd.Series | np.ndarray,
    *,
    c_grid: list[float],
    epsilon_grid: list[float],
) -> SVRFit:
    """Tune RBF-SVR on an internal validation slice, then refit on the training fold.

    The StandardScaler is fit only on the supplied training data; validation is
    used solely for hyperparameter selection, and test features are never seen.
    """
    if not c_grid or not epsilon_grid:
        raise ValueError("SVR grids must not be empty")
    X_fit_arr = _as_2d_float(X_fit, "X_fit")
    X_val_arr = _as_2d_float(X_val, "X_val")
    y_fit_arr = _as_1d_float(y_fit, "y_fit")
    y_val_arr = _as_1d_float(y_val, "y_val")
    if X_fit_arr.shape[1] != X_val_arr.shape[1]:
        raise ValueError("SVR feature matrices must have the same number of columns")
    if len(y_fit_arr) != len(X_fit_arr) or len(y_val_arr) != len(X_val_arr):
        raise ValueError("SVR X and y lengths differ")
    X_full_arr = np.concatenate([X_fit_arr, X_val_arr], axis=0)
    y_full_arr = np.concatenate([y_fit_arr, y_val_arr], axis=0)

    best: tuple[float, float, float] | None = None
    for c_value in c_grid:
        for epsilon_value in epsilon_grid:
            pipeline = Pipeline(
                [
                    ("scaler", StandardScaler()),
                    ("model", SVR(kernel="rbf", C=float(c_value), epsilon=float(epsilon_value), gamma="scale")),
                ]
            )
            pipeline.fit(X_fit_arr, y_fit_arr)
            score = _rmse(y_val_arr, np.asarray(pipeline.predict(X_val_arr), dtype=float))
            if best is None or score < best[0]:
                best = (score, float(c_value), float(epsilon_value))
    if best is None:
        raise RuntimeError("SVR grid search did not produce a model")
    best_rmse, best_c, best_epsilon = best

    final_pipeline = Pipeline(
        [
            ("scaler", StandardScaler()),
            ("model", SVR(kernel="rbf", C=best_c, epsilon=best_epsilon, gamma="scale")),
        ]
    )
    final_pipeline.fit(X_full_arr, y_full_arr)
    validation_predictions = np.asarray(final_pipeline.predict(X_val_arr), dtype=float)
    validation_p_up = np.clip((validation_predictions > 0.0).astype(float), 0.0, 1.0)
    return SVRFit(
        pipeline=final_pipeline,
        params={"C": best_c, "epsilon": best_epsilon, "gamma": "scale"},
        validation_rmse=best_rmse,
        n_train=int(len(X_full_arr)),
        validation_p_up=validation_p_up,
    )


def predict_svr(
    fit: SVRFit,
    X_test: pd.DataFrame | np.ndarray,
    *,
    X_calibration: pd.DataFrame | np.ndarray | None = None,
) -> Forecast:
    """Predict next-bar return with a fitted SVR; p_up is the forecast sign."""
    X_test_arr = _as_2d_float(X_test, "X_test")
    X_cal_arr = _as_2d_float(X_calibration, "X_calibration") if X_calibration is not None else None
    expected = getattr(fit.pipeline.named_steps["scaler"], "n_features_in_", None)
    if expected is not None and X_test_arr.shape[1] != int(expected):
        raise ValueError("SVR test features have a different column count than training")
    if expected is not None and X_cal_arr is not None and X_cal_arr.shape[1] != int(expected):
        raise ValueError("SVR calibration features have a different column count than training")
    y_hat = np.asarray(fit.pipeline.predict(X_test_arr), dtype=float)
    calibration_y_hat = (
        np.asarray(fit.pipeline.predict(X_cal_arr), dtype=float)
        if X_cal_arr is not None
        else None
    )
    if not np.isfinite(y_hat).all() or (
        calibration_y_hat is not None and not np.isfinite(calibration_y_hat).all()
    ):
        raise RuntimeError("SVR produced non-finite predictions")
    p_up = (y_hat > 0.0).astype(float)
    details = {
        "params": fit.params,
        "validation_rmse": float(fit.validation_rmse),
        "n_train": int(fit.n_train),
    }
    if calibration_y_hat is not None:
        details["n_calibration"] = int(len(calibration_y_hat))
    return Forecast(
        y_hat_return=y_hat,
        p_up=p_up,
        details=details,
        validation_p_up=fit.validation_p_up,
        calibration_y_hat_return=calibration_y_hat,
    )
