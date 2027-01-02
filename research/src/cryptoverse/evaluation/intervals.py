"""Split-conformal prediction intervals and interval-coverage metrics.

The calibration scores are absolute residuals on a temporal calibration slice
carved from each walk-forward training fold. That slice is separate from model
fitting and hyperparameter/threshold tuning, and test targets are never used to
compute interval bounds.
"""

from __future__ import annotations

import math
from collections.abc import Sequence

import numpy as np
import pandas as pd

INTERVAL_PREDICTIONS_FILENAME = "interval_predictions.parquet"
INTERVAL_METRICS_FILENAME = "interval_metrics.parquet"
INTERVAL_AGGREGATE_FILENAME = "interval_aggregate.parquet"
INTERVAL_AGGREGATE_CSV_FILENAME = "interval_aggregate.csv"
INTERVAL_SEGMENTS = ("overall", "bull", "bear", "high-vol")
INTERVAL_PREDICTION_COLUMNS = (
    "run_id",
    "model",
    "setting",
    "coin",
    "seed",
    "fold",
    "timestamp_utc",
    "regime",
    "y_true_return",
    "y_hat_return",
    "lower_return",
    "upper_return",
    "interval_width",
    "covered",
    "target_coverage",
)
INTERVAL_METRIC_COLUMNS = ("segment", "n", "coverage", "mean_width")


def conformal_quantile(residuals: Sequence[float] | np.ndarray, coverage: float) -> float:
    """Return the finite-sample split-conformal absolute-residual quantile.

    For ``n`` calibration residuals and target coverage ``c``, the rank is
    ``ceil((n + 1) * c)``; if that exceeds ``n`` the largest residual is used,
    which is the conservative attainable split-conformal radius for small
    calibration sets.
    """
    target = float(coverage)
    if not 0.0 < target < 1.0:
        raise ValueError("coverage must be strictly between 0 and 1")
    values = np.asarray(residuals, dtype=float)
    if values.ndim != 1:
        raise ValueError("calibration residuals must be 1D")
    if len(values) == 0:
        raise ValueError("at least one calibration residual is required")
    if not np.isfinite(values).all():
        raise ValueError("calibration residuals must be finite")
    scores = np.sort(np.abs(values))
    rank = int(math.ceil((len(scores) + 1) * target))
    rank = min(max(rank, 1), len(scores))
    return float(scores[rank - 1])


def conformal_interval_bounds(
    y_hat: Sequence[float] | np.ndarray,
    radius: float,
) -> tuple[np.ndarray, np.ndarray]:
    """Return symmetric conformal lower/upper bounds around point forecasts."""
    predictions = np.asarray(y_hat, dtype=float)
    if predictions.ndim != 1:
        raise ValueError("point forecasts must be 1D")
    if not np.isfinite(predictions).all():
        raise ValueError("point forecasts must be finite")
    width = float(radius)
    if not np.isfinite(width) or width < 0.0:
        raise ValueError("conformal radius must be finite and non-negative")
    return predictions - width, predictions + width


def interval_metrics(interval_frame: pd.DataFrame) -> pd.DataFrame:
    """Compute empirical coverage and mean width overall and by regime."""
    required = {"y_true_return", "lower_return", "upper_return", "interval_width", "covered", "regime"}
    missing = required - set(interval_frame.columns)
    if missing:
        raise ValueError(f"interval predictions are missing columns: {sorted(missing)}")
    if interval_frame.empty:
        raise ValueError("interval metrics require at least one prediction")
    rows: list[dict[str, object]] = []
    for segment in INTERVAL_SEGMENTS:
        subset = (
            interval_frame
            if segment == "overall"
            else interval_frame[interval_frame["regime"].astype(str) == segment]
        )
        if subset.empty:
            rows.append({"segment": segment, "n": 0, "coverage": float("nan"), "mean_width": float("nan")})
            continue
        rows.append(
            {
                "segment": segment,
                "n": int(len(subset)),
                "coverage": float(np.mean(subset["covered"].astype(bool))),
                "mean_width": float(np.mean(pd.to_numeric(subset["interval_width"], errors="raise"))),
            }
        )
    return pd.DataFrame(rows, columns=list(INTERVAL_METRIC_COLUMNS))


def aggregate_interval_metrics(metric_frame: pd.DataFrame) -> pd.DataFrame:
    """Mean/std over seeds per model/setting/coin/segment."""
    required = {
        "model",
        "setting",
        "coin",
        "seed",
        "segment",
        "n",
        "coverage",
        "mean_width",
    }
    missing = required - set(metric_frame.columns)
    if missing:
        raise ValueError(f"interval metrics are missing columns: {sorted(missing)}")
    if metric_frame.empty:
        raise ValueError("interval metrics frame is empty")
    rows: list[dict[str, object]] = []
    for keys, group in metric_frame.groupby(["model", "setting", "coin", "segment"], sort=True):
        record: dict[str, object] = dict(zip(["model", "setting", "coin", "segment"], keys, strict=True))
        record["n_seeds"] = int(group["seed"].nunique())
        for column in ("n", "coverage", "mean_width"):
            values = pd.to_numeric(group[column], errors="coerce").to_numpy(dtype=float)
            record[f"{column}_mean"] = float(np.nanmean(values)) if np.isfinite(values).any() else float("nan")
            record[f"{column}_std"] = (
                float(np.nanstd(values, ddof=1))
                if np.isfinite(values).sum() > 1
                else 0.0
            )
        rows.append(record)
    aggregate = pd.DataFrame(rows)
    order = {segment: index for index, segment in enumerate(INTERVAL_SEGMENTS)}
    aggregate["_segment_order"] = aggregate["segment"].map(order).fillna(99)
    aggregate = (
        aggregate.sort_values(["coin", "setting", "model", "_segment_order"])
        .drop(columns="_segment_order")
        .reset_index(drop=True)
    )
    return aggregate
