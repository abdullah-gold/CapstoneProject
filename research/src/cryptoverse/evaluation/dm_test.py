"""Diebold-Mariano tests with Harvey-Leybourne-Newbold correction and Holm adjustment."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
import pandas as pd
from scipy import stats


@dataclass(frozen=True)
class DMResult:
    """Result of one two-sided Diebold-Mariano comparison."""

    statistic: float
    p_value: float
    mean_loss_diff: float
    n: int
    loss: str
    h: int


def _finite_errors(values: Sequence[float] | pd.Series, name: str) -> np.ndarray:
    array = np.asarray(pd.Series(values).to_numpy(), dtype=float)
    if array.ndim != 1:
        raise ValueError(f"{name} must be 1D")
    if len(array) < 2:
        raise ValueError(f"{name} needs at least two observations")
    if not np.isfinite(array).all():
        raise ValueError(f"{name} must be finite")
    return array


def diebold_mariano(
    e1: Sequence[float] | pd.Series,
    e2: Sequence[float] | pd.Series,
    loss: str = "squared",
    h: int = 1,
) -> DMResult:
    """Compare forecasts e1 vs e2 with HLN small-sample DM correction.

    The loss differential is ``L(e1) - L(e2)``; a positive statistic means
    model 1 has larger forecast loss than model 2 (model 2 is better). Swapping
    the two models negates the statistic and preserves the two-sided p-value.
    """
    first = _finite_errors(e1, "e1")
    second = _finite_errors(e2, "e2")
    if len(first) != len(second):
        raise ValueError("e1 and e2 must have the same length")
    if loss not in {"squared", "absolute"}:
        raise ValueError("loss must be 'squared' or 'absolute'")
    if int(h) < 1:
        raise ValueError("h must be a positive integer")
    horizon = int(h)
    n = len(first)
    if n <= 2 * horizon:
        raise ValueError("not enough observations for the requested forecast horizon")

    if loss == "squared":
        loss1 = first**2
        loss2 = second**2
    else:
        loss1 = np.abs(first)
        loss2 = np.abs(second)
    differential = loss1 - loss2
    mean_diff = float(np.mean(differential))
    centred = differential - mean_diff
    gamma0 = float(np.mean(centred**2))
    long_run_variance = gamma0
    for lag in range(1, horizon):
        weight = 1.0 - lag / horizon
        autocovariance = float(np.mean(centred[lag:] * centred[:-lag]))
        long_run_variance += 2.0 * weight * autocovariance
    if long_run_variance <= 0.0 or not np.isfinite(long_run_variance):
        long_run_variance = gamma0
    if long_run_variance == 0.0:
        return DMResult(
            statistic=0.0,
            p_value=1.0,
            mean_loss_diff=mean_diff,
            n=n,
            loss=loss,
            h=horizon,
        )
    raw = mean_diff / np.sqrt(long_run_variance / n)
    hln_factor = np.sqrt((n + 1 - 2 * horizon + horizon * (horizon - 1) / n) / n)
    statistic = float(raw * hln_factor)
    p_value = float(2.0 * stats.t.sf(abs(statistic), df=n - 1))
    return DMResult(
        statistic=statistic,
        p_value=p_value,
        mean_loss_diff=mean_diff,
        n=n,
        loss=loss,
        h=horizon,
    )


def holm_correction(p_values: Sequence[float]) -> list[float]:
    """Return Holm step-down adjusted p-values in the original order."""
    values = [float(value) for value in p_values]
    if any(not np.isfinite(value) or not 0.0 <= value <= 1.0 for value in values):
        raise ValueError("p-values must be finite and within [0, 1]")
    m = len(values)
    if m == 0:
        return []
    order = sorted(range(m), key=lambda index: values[index])
    adjusted = [0.0] * m
    running = 0.0
    for rank, original_index in enumerate(order):
        candidate = min(1.0, (m - rank) * values[original_index])
        running = max(running, candidate)
        adjusted[original_index] = running
    return adjusted
