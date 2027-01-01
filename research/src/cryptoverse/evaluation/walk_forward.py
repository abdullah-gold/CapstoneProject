"""Expanding-window walk-forward folds with an embargo gap."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass

import numpy as np
import pandas as pd

from ..config import WalkForwardConfig


@dataclass(frozen=True)
class Fold:
    """One walk-forward split of an ordered hourly index."""

    index: int
    train_start: pd.Timestamp
    train_end: pd.Timestamp
    test_start: pd.Timestamp
    test_end: pd.Timestamp
    train_index: pd.DatetimeIndex
    test_index: pd.DatetimeIndex


def walk_forward_folds(index: pd.DatetimeIndex, cfg: WalkForwardConfig) -> Iterator[Fold]:
    """Yield expanding training windows and fixed-length test windows.

    In every fold ``max(train timestamps) + embargo < min(test timestamps)``
    holds strictly, so there is no overlap and at least the configured embargo
    gap between training and test. No random splitting is used.
    """
    idx = pd.DatetimeIndex(index)
    if idx.tz is None:
        raise ValueError("walk-forward index must be timezone-aware UTC")
    idx = idx.tz_convert("UTC").unique().sort_values()
    if cfg.embargo_bars < 0:
        raise ValueError("embargo_bars must be non-negative")
    if len(idx) < 3:
        return

    diffs = idx.to_series().diff().dropna()
    bar_span = diffs.median() if len(diffs) else pd.Timedelta(hours=1)
    if pd.isna(bar_span) or bar_span <= pd.Timedelta(0):
        bar_span = pd.Timedelta(hours=1)
    embargo = bar_span * int(cfg.embargo_bars)
    train_size = max(1, int(np.floor(len(idx) * float(cfg.train_min_share))))
    if train_size >= len(idx):
        return

    initial_train_end = idx[train_size - 1]
    candidates = idx[idx > initial_train_end + embargo]
    if len(candidates) == 0:
        return
    test_start = candidates[0]
    fold_number = 0
    while True:
        test_bound = test_start + pd.Timedelta(days=int(cfg.test_window_days))
        test_index = idx[(idx >= test_start) & (idx < test_bound)]
        if len(test_index) == 0:
            break
        test_min = test_index[0]
        # Strictly require max(train) + embargo < min(test).
        train_index = idx[(idx < test_min) & ((idx + embargo) < test_min)]
        if len(train_index) == 0:
            break
        yield Fold(
            index=fold_number,
            train_start=train_index[0],
            train_end=train_index[-1],
            test_start=test_index[0],
            test_end=test_index[-1],
            train_index=train_index,
            test_index=test_index,
        )
        fold_number += 1
        next_start = test_start + pd.Timedelta(days=int(cfg.step_days))
        if next_start <= test_start:
            raise ValueError("step_days must move the test window forward")
        later = idx[idx >= next_start]
        if len(later) == 0:
            break
        test_start = later[0]
