"""Deterministic seed helpers for Python, NumPy and PyTorch when installed."""

from __future__ import annotations

import random


def set_seed(seed: int) -> None:
    """Seed every optional numeric stack that is available in the environment."""
    random.seed(seed)

    try:
        import numpy as np
    except ImportError:
        np = None  # type: ignore[assignment]
    if np is not None:
        np.random.seed(seed)

    try:
        import torch
    except ImportError:
        return
    torch.manual_seed(seed)
    if torch.cuda.is_available():
        torch.cuda.manual_seed_all(seed)
