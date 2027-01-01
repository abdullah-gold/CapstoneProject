"""Forecast metrics overall and per market regime."""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np
import pandas as pd

REGIME_SEGMENTS = ("bull", "bear", "high-vol")
METRIC_COLUMNS = ("segment", "n", "mae", "rmse", "smape", "directional_accuracy")


def _smape(y_true: np.ndarray, y_hat: np.ndarray) -> float:
    denominator = np.abs(y_true) + np.abs(y_hat)
    numerator = 2.0 * np.abs(y_hat - y_true)
    with np.errstate(divide="ignore", invalid="ignore"):
        values = np.where(denominator == 0.0, 0.0, numerator / denominator)
    return float(np.mean(values) * 100.0)


def _segment_metrics(y_true: np.ndarray, y_hat: np.ndarray) -> dict[str, float | int]:
    if len(y_true) == 0:
        return {
            "n": 0,
            "mae": float("nan"),
            "rmse": float("nan"),
            "smape": float("nan"),
            "directional_accuracy": float("nan"),
        }
    error = y_hat - y_true
    predicted_up = (y_hat > 0.0).astype(int)
    actual_up = (y_true > 0.0).astype(int)
    return {
        "n": int(len(y_true)),
        "mae": float(np.mean(np.abs(error))),
        "rmse": float(np.sqrt(np.mean(error**2))),
        "smape": _smape(y_true, y_hat),
        "directional_accuracy": float(np.mean(predicted_up == actual_up)),
    }


def metrics(
    y_true: Sequence[float] | pd.Series,
    y_hat: Sequence[float] | pd.Series,
    regime: Sequence[str] | pd.Series,
) -> pd.DataFrame:
    """Return MAE, RMSE, SMAPE and directional accuracy overall and per regime.

    Rows are aligned positionally. All three regimes are always present in the
    output even when a regime has no test rows (its metrics are null).
    """
    true_values = np.asarray(pd.Series(y_true).to_numpy(), dtype=float)
    hat_values = np.asarray(pd.Series(y_hat).to_numpy(), dtype=float)
    regime_values = pd.Series(regime).astype(str).to_numpy()
    if not (len(true_values) == len(hat_values) == len(regime_values)):
        raise ValueError("y_true, y_hat and regime must have the same length")
    if len(true_values) == 0:
        raise ValueError("metrics require at least one prediction")
    if not np.isfinite(true_values).all() or not np.isfinite(hat_values).all():
        raise ValueError("y_true and y_hat must be finite")
    invalid = sorted(set(regime_values) - set(REGIME_SEGMENTS))
    if invalid:
        raise ValueError(f"unknown regime labels: {invalid}")

    rows: list[dict[str, object]] = [
        {"segment": "overall", **_segment_metrics(true_values, hat_values)}
    ]
    for label in REGIME_SEGMENTS:
        mask = regime_values == label
        rows.append({"segment": label, **_segment_metrics(true_values[mask], hat_values[mask])})
    return pd.DataFrame(rows, columns=list(METRIC_COLUMNS))
