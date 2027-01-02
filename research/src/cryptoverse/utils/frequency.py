"""Frequency helpers shared by bar-based features and evaluation.

The research configuration supports hourly (``1h``) and four-hour (``4h``)
bars.  Bar-based quantities (lags, indicator periods, sequence windows and
walk-forward embargo bars) are counted in bars; duration-based configuration
values (``vol_window_hours``, ``response_horizon_hours``,
``decay_tau_hours``) are expressed in wall-clock hours and converted here.
"""

from __future__ import annotations

import math
from datetime import UTC, datetime

import pandas as pd

SUPPORTED_FREQUENCIES = ("1h", "4h")


def bar_delta(freq: str) -> pd.Timedelta:
    """Validate a configured frequency string and return its bar duration."""
    delta = pd.Timedelta(freq)
    if delta <= pd.Timedelta(0):
        raise ValueError(f"frequency must be positive, got {freq!r}")
    return delta


def frequency_hours(freq: str) -> float:
    """Return bar duration in hours for a configured frequency."""
    return float(bar_delta(freq).total_seconds()) / 3600.0


def bars_for_hours(hours: float, freq: str = "1h") -> int:
    """Convert a wall-clock duration in hours to a positive bar count.

    Supported frequencies divide common windows evenly (24h = 24 bars at 1h
    and 6 bars at 4h).  Non-divisible durations round to the nearest bar and
    are clamped to at least one bar.
    """
    if not math.isfinite(float(hours)) or float(hours) <= 0:
        raise ValueError("hours must be positive and finite")
    bars = float(hours) / frequency_hours(freq)
    return max(1, int(round(bars)))


def floor_to_frequency(value: datetime, freq: str = "1h") -> datetime:
    """Floor an aware datetime to the start of its UTC bar for ``freq``."""
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("timestamp must be timezone-aware")
    delta_seconds = float(bar_delta(freq).total_seconds())
    timestamp = pd.Timestamp(value).tz_convert("UTC").timestamp()
    floored = math.floor(timestamp / delta_seconds) * delta_seconds
    return datetime.fromtimestamp(floored, tz=UTC)


def bars_per_year(freq: str = "1h") -> float:
    """Annualization factor (24/7 market) for returns observed every bar."""
    return 365.0 * 24.0 / frequency_hours(freq)
