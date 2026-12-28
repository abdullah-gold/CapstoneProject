"""Forecasts. DEMO ONLY: a deterministic stand-in, not a model.

Plug your trained models in here. Keep the return shape: the frontend draws the median, the 80% range
and the four metrics, and shows the model name, version and cycle times. Metrics must come from your
backtests, never be invented.
"""

import random

from . import market
from .errors import ApiError

HORIZONS = {"4h": (12, 0.012), "1d": (12, 0.03), "7d": (14, 0.075)}


def forecast(symbol: str, horizon: str) -> dict:
    asset = market.asset_by_symbol(symbol)
    if not asset:
        raise ApiError(404, "Unknown asset.")
    if horizon not in HORIZONS:
        raise ApiError(422, "horizon must be 4h, 1d or 7d.")
    steps, vol = HORIZONS[horizon]
    rng = random.Random(f"{symbol}:{horizon}")
    drift = (rng.random() - 0.5) * vol
    points = []
    for i in range(steps):
        t = (i + 1) / steps
        median = asset["priceUsdt"] * (1 + drift * t)
        w = vol * (t**0.5) * 1.28
        points.append({"median": median, "low": median * (1 - w), "high": median * (1 + w)})
    c = market.cycle()
    return {
        "symbol": symbol,
        "horizon": horizon,
        "points": points,
        "metrics": {
            "smapePct": round(1 + rng.random() * 3.5, 2),
            "directionalAccuracyPct": round(52 + rng.random() * 12, 1),
            "intervalCoveragePct": round(74 + rng.random() * 12, 1),
            "backtestNetReturnPct": round(-3 + rng.random() * 9, 1),
        },
        "model": {"name": "Demo model", "version": "0"},
        "updatedAt": c["updatedAt"],
        "nextRunAt": c["nextRunAt"],
    }
