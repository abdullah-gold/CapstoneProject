"""Causal market regime labelling with training-window volatility cut-offs."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from ..utils.frequency import bars_for_hours


@dataclass(frozen=True)
class RegimeCutoffs:
    """Volatility cut-off fitted on a training window only."""

    vol_threshold: float
    vol_window_hours: int
    percentile: float


def _normalise_prices(prices: pd.DataFrame) -> pd.DataFrame:
    required = {"timestamp_utc", "close"}
    missing = required - set(prices.columns)
    if missing:
        raise ValueError(f"prices are missing columns: {sorted(missing)}")
    frame = prices.copy()
    parsed = pd.to_datetime(frame["timestamp_utc"])
    if getattr(parsed.dt, "tz", None) is None:
        if parsed.isna().all():
            parsed = parsed.dt.tz_localize("UTC")
        else:
            raise ValueError("timestamp_utc must be timezone-aware UTC")
    frame["timestamp_utc"] = parsed.dt.tz_convert("UTC")
    frame["close"] = pd.to_numeric(frame["close"], errors="coerce").astype(float)
    if frame["close"].isna().any() or (frame["close"] <= 0).any():
        raise ValueError("close prices must be positive and finite")
    if frame["timestamp_utc"].duplicated().any():
        raise ValueError("prices contain duplicate timestamps")
    if "coin" in frame.columns and frame["coin"].nunique() > 1:
        raise ValueError("regime functions expect a single coin's prices")
    return frame.sort_values("timestamp_utc").reset_index(drop=True)


def _infer_bar_hours(timestamps: pd.Series) -> float:
    """Infer bar spacing in hours from the median timestamp delta."""
    if len(timestamps) < 2:
        return 1.0
    diffs = timestamps.diff().dropna()
    if diffs.empty:
        return 1.0
    median = diffs.median()
    hours = float(median.total_seconds()) / 3600.0
    return hours if hours > 0.0 else 1.0


def _rolling_stats(
    prices: pd.DataFrame,
    window_hours: int,
    *,
    freq: str | None = None,
) -> pd.DataFrame:
    """Compute trailing volatility using a wall-clock window in hours.

    ``RegimeCutoffs.vol_window_hours`` keeps its contract as a duration in
    hours. Bar count is derived from the configured frequency (or inferred
    from the observed timestamp spacing when no frequency is supplied), so a
    24h window is 24 bars at 1h and 6 bars at 4h.
    """
    if window_hours <= 0:
        raise ValueError("vol_window_hours must be positive")
    frame = _normalise_prices(prices)
    if freq is not None:
        bars = bars_for_hours(float(window_hours), freq)
    else:
        bars = max(1, int(round(float(window_hours) / _infer_bar_hours(frame["timestamp_utc"]))))
    log_return = np.log(frame["close"] / frame["close"].shift(1))
    frame["_log_return"] = log_return
    frame["_vol"] = log_return.rolling(bars, min_periods=bars).std(ddof=0)
    frame["_mean_return"] = log_return.rolling(bars, min_periods=bars).mean()
    return frame


def fit_regime(
    prices: pd.DataFrame,
    train_end: pd.Timestamp | str,
    q: float,
    *,
    vol_window_hours: int = 24,
    freq: str | None = None,
) -> RegimeCutoffs:
    """Fit the high-volatility quantile using bars at or before ``train_end``.

    ``vol_window_hours`` is a wall-clock duration; ``freq`` optionally states
    the configured bar frequency. Without ``freq`` it is inferred from price
    timestamp spacing (1h remains the default for legacy hourly fixtures).
    """
    if not 0.0 < float(q) <= 1.0:
        raise ValueError("q must be in (0, 1]")
    end = pd.Timestamp(train_end)
    if end.tzinfo is None:
        raise ValueError("train_end must be timezone-aware UTC")
    end = end.tz_convert("UTC")
    frame = _rolling_stats(prices, int(vol_window_hours), freq=freq)
    training = frame[frame["timestamp_utc"] <= end]["_vol"].dropna()
    if training.empty:
        raise ValueError("not enough training prices to fit regime cut-offs")
    threshold = float(np.quantile(training.to_numpy(dtype=float), float(q)))
    return RegimeCutoffs(
        vol_threshold=threshold,
        vol_window_hours=int(vol_window_hours),
        percentile=float(q),
    )


def label_regime(
    prices: pd.DataFrame,
    cutoffs: RegimeCutoffs,
    *,
    freq: str | None = None,
) -> pd.Series:
    """Label bars causally as high-vol, bull or bear.

    Rows without enough trailing history to compute the rolling window are
    returned as ``None`` so callers cannot silently invent a regime. The
    cutoffs window is a wall-clock duration converted to bars using ``freq``
    when given, otherwise inferred from the price timestamps.
    """
    ordered = _normalise_prices(prices)
    stats = _rolling_stats(ordered, cutoffs.vol_window_hours, freq=freq)
    labels: list[str | None] = []
    for vol, mean_return in zip(stats["_vol"], stats["_mean_return"], strict=True):
        if pd.isna(vol) or pd.isna(mean_return):
            labels.append(None)
        elif float(vol) > float(cutoffs.vol_threshold):
            labels.append("high-vol")
        elif float(mean_return) > 0.0:
            labels.append("bull")
        else:
            labels.append("bear")
    ordered_labels = pd.Series(labels, index=ordered["timestamp_utc"], name="regime", dtype="object")
    return ordered_labels
