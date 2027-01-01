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
