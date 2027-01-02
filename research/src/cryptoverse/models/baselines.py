"""Naive and ARIMA baselines."""

from __future__ import annotations

import warnings
from typing import Any

import numpy as np
import pandas as pd

from .base import Forecast

# Small deterministic AIC search grid over (p, d, q). p + q is capped at 2
# so the search stays fast on short hourly training windows.
ARIMA_ORDER_GRID: tuple[tuple[int, int, int], ...] = tuple(
    (p, d, q)
    for d in (0, 1)
    for p in range(3)
    for q in range(3)
    if p + q <= 2
)


def _naive_direction(frame: pd.DataFrame) -> np.ndarray:
    if "return_lag_1" not in frame.columns:
        raise ValueError("naive baseline needs return_lag_1 in the test frame")
    previous_return = pd.to_numeric(frame["return_lag_1"], errors="coerce").to_numpy(dtype=float)
    if not np.isfinite(previous_return).all():
        raise ValueError("return_lag_1 contains null or non-finite values")
    return (previous_return > 0.0).astype(float)


def predict_naive(
    train_frame: pd.DataFrame,
    test_frame: pd.DataFrame,
    *,
    calibration_frame: pd.DataFrame | None = None,
) -> Forecast:
    """Return forecast: return = 0, direction = previous bar direction.

    ``return_lag_1`` at bar ``t`` is the completed return ``r(t)``, so its sign
    is the previous direction visible at the close of bar ``t``.
    """
    del train_frame
    p_up = _naive_direction(test_frame)
    returns = np.zeros(len(test_frame), dtype=float)
    calibration_returns = (
        np.zeros(len(calibration_frame), dtype=float)
        if calibration_frame is not None and not calibration_frame.empty
        else None
    )
    if calibration_frame is not None and not calibration_frame.empty:
        _naive_direction(calibration_frame)
    return Forecast(
        y_hat_return=returns,
        p_up=p_up,
        details={"direction_rule": "previous_return_positive"},
        calibration_y_hat_return=calibration_returns,
    )


def _fit_best_arima(series: np.ndarray) -> tuple[tuple[int, int, int], float, Any]:
    try:
        from statsmodels.tsa.arima.model import ARIMA
    except ImportError as exc:  # pragma: no cover - exercised only without extra
        raise RuntimeError("statsmodels is not installed; run `uv sync --extra dev --extra ml`") from exc

    if len(series) < 4:
        raise ValueError("ARIMA needs at least 4 training observations")
    best: tuple[float, tuple[int, int, int], Any] | None = None
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        for order in ARIMA_ORDER_GRID:
            try:
                result = ARIMA(series, order=order).fit()
                aic = float(result.aic)
            except Exception:
                continue
            if not np.isfinite(aic):
                continue
            if best is None or aic < best[0]:
                best = (aic, order, result)
    if best is None:
        raise RuntimeError("ARIMA could not fit any order in the configured small grid")
    aic, order, result = best
    return order, aic, result


def fit_arima_order(train_returns: pd.Series | np.ndarray) -> tuple[tuple[int, int, int], float]:
    """Choose the ARIMA order by AIC using only the supplied training returns."""
    series = np.asarray(train_returns, dtype=float)
    if series.ndim != 1 or len(series) == 0:
        raise ValueError("train_returns must be a non-empty 1D sequence")
    if not np.isfinite(series).all():
        raise ValueError("train_returns must be finite")
    order, aic, _ = _fit_best_arima(series)
    return order, aic


def _arima_steps(
    frame: pd.DataFrame,
    train_end: pd.Timestamp,
    bar_delta: pd.Timedelta,
    *,
    label: str,
) -> list[int]:
    if "timestamp_utc" not in frame.columns:
        raise ValueError(f"ARIMA {label} frame is missing column: timestamp_utc")
    times = pd.to_datetime(frame["timestamp_utc"], utc=True)
    steps: list[int] = []
    for timestamp in times:
        delta = pd.Timestamp(timestamp) - train_end
        if delta <= pd.Timedelta(0):
            raise ValueError(f"ARIMA {label} timestamps must be after the training fold")
        step = int(round(delta / bar_delta))
        if step < 1:
            raise ValueError(f"ARIMA {label} forecast step must be at least 1")
        steps.append(step)
    return steps


def predict_arima(
    train_frame: pd.DataFrame,
    test_frame: pd.DataFrame,
    *,
    freq: str = "1h",
    calibration_frame: pd.DataFrame | None = None,
) -> Forecast:
    """Fit ARIMA on the supplied training frame and forecast test/calibration rows."""
    required_train = {"timestamp_utc", "target_return"}
    missing_train = required_train - set(train_frame.columns)
    if missing_train:
        raise ValueError(f"ARIMA train frame is missing columns: {sorted(missing_train)}")
    if test_frame.empty:
        raise ValueError("ARIMA test frame must not be empty")

    train = train_frame[["timestamp_utc", "target_return"]].copy()
    train["timestamp_utc"] = pd.to_datetime(train["timestamp_utc"], utc=True)
    train["target_return"] = pd.to_numeric(train["target_return"], errors="coerce")
    train = train.dropna(subset=["timestamp_utc", "target_return"]).sort_values("timestamp_utc")
    if train.empty:
        raise ValueError("ARIMA has no training target returns")

    series = train["target_return"].to_numpy(dtype=float)
    order, aic, fitted = _fit_best_arima(series)
    bar_delta = pd.Timedelta(freq)
    train_end = pd.Timestamp(train["timestamp_utc"].iloc[-1])

    steps = _arima_steps(test_frame, train_end, bar_delta, label="test")
    calibration_steps = (
        _arima_steps(calibration_frame, train_end, bar_delta, label="calibration")
        if calibration_frame is not None and not calibration_frame.empty
        else []
    )
    max_steps = max([*steps, *calibration_steps])
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        forecast_values = np.asarray(fitted.forecast(steps=max_steps), dtype=float)
    if len(forecast_values) != max_steps or not np.isfinite(forecast_values).all():
        raise RuntimeError("ARIMA produced non-finite forecasts")
    y_hat = np.asarray([forecast_values[step - 1] for step in steps], dtype=float)
    p_up = (y_hat > 0.0).astype(float)
    calibration_y_hat = (
        np.asarray([forecast_values[step - 1] for step in calibration_steps], dtype=float)
        if calibration_steps
        else None
    )
    return Forecast(
        y_hat_return=y_hat,
        p_up=p_up,
        details={"order": list(order), "aic": float(aic), "steps": steps},
        calibration_y_hat_return=calibration_y_hat,
    )
