"""Long-or-flat backtest with transaction costs and slippage sensitivity."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import asdict, dataclass
from typing import Any

import numpy as np
import pandas as pd

from ..utils.frequency import bars_per_year

TRADING_HOURS_PER_YEAR = 8760.0


@dataclass(frozen=True)
class BacktestResult:
    """Summary of one long-or-flat backtest over an ordered return series."""

    n_bars: int
    threshold: float
    fee: float
    slippage: float
    gross_return: float
    net_return: float
    sharpe: float
    max_drawdown: float
    win_rate: float
    trade_count: int
    buy_hold_return: float
    active_bars: int = 0
    winning_bars: int = 0

    def as_dict(self) -> dict[str, Any]:
        values = asdict(self)
        values.pop("active_bars")
        values.pop("winning_bars")
        return values


def _series(values: Sequence[float] | pd.Series, name: str) -> np.ndarray:
    array = np.asarray(pd.Series(values).to_numpy(), dtype=float)
    if array.ndim != 1:
        raise ValueError(f"{name} must be 1D")
    if len(array) == 0:
        raise ValueError(f"{name} must not be empty")
    if not np.isfinite(array).all():
        raise ValueError(f"{name} must be finite")
    return array


def _validate_costs(fee: float, slippage: float, threshold: float) -> None:
    if not np.isfinite(fee) or fee < 0:
        raise ValueError("fee must be finite and non-negative")
    if not np.isfinite(slippage) or slippage < 0:
        raise ValueError("slippage must be finite and non-negative")
    if not np.isfinite(threshold) or not 0.0 <= float(threshold) <= 1.0:
        raise ValueError("threshold must be within [0, 1]")


def simulate_positions(
    p_up: Sequence[float] | pd.Series,
    returns: Sequence[float] | pd.Series,
    fee: float,
    slippage: float,
    threshold: float,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Return (positions, net_returns, position_changes) for a scalar threshold.

    Row ``i`` forecasts the return over the next configured bar (stored as that
    row's target return). A long position is opened at the close of bar ``i`` when
    ``p_up[i] > threshold`` and earns that row's next-bar return. A position
    change (including the first entry) pays ``fee + slippage`` per unit change.
    """
    probabilities = _series(p_up, "p_up")
    realized = _series(returns, "returns")
    if len(probabilities) != len(realized):
        raise ValueError("p_up and returns must have the same length")
    _validate_costs(fee, slippage, threshold)
    positions = (probabilities > float(threshold)).astype(float)
    previous = np.concatenate(([0.0], positions[:-1]))
    changes = np.abs(positions - previous)
    net = positions * realized - (float(fee) + float(slippage)) * changes
    return positions, net, changes


def _sharpe(net: np.ndarray, *, freq: str = "1h") -> float:
    if len(net) < 2:
        return 0.0
    std = float(np.std(net, ddof=1))
    if std == 0.0 or not np.isfinite(std):
        return 0.0
    return float(np.mean(net) / std * np.sqrt(bars_per_year(freq)))


def _max_drawdown(net: np.ndarray) -> float:
    equity = np.concatenate(([1.0], 1.0 + np.cumsum(net)))
    peaks = np.maximum.accumulate(equity)
    drawdown = equity / peaks - 1.0
    return float(max(0.0, -float(drawdown.min())))


def backtest(
    p_up: Sequence[float] | pd.Series,
    returns: Sequence[float] | pd.Series,
    fee: float,
    slippage: float,
    threshold: float,
    *,
    freq: str = "1h",
) -> BacktestResult:
    """Long-or-flat backtest with costs charged on every position change.

    Sharpe annualization uses 24/7 bars at the configured ``freq``: ``sqrt(8760)``
    for 1h bars and ``sqrt(2190)`` for 4h bars.
    """
    positions, net, changes = simulate_positions(p_up, returns, fee, slippage, threshold)
    realized = _series(returns, "returns")
    gross = positions * realized
    active = positions > 0.0
    active_bars = int(active.sum())
    winning_bars = int((net[active] > 0.0).sum()) if active_bars else 0
    win_rate = float(winning_bars / active_bars) if active_bars else float("nan")
    return BacktestResult(
        n_bars=int(len(realized)),
        threshold=float(threshold),
        fee=float(fee),
        slippage=float(slippage),
        gross_return=float(gross.sum()),
        net_return=float(net.sum()),
        sharpe=_sharpe(net, freq=freq),
        max_drawdown=_max_drawdown(net),
        win_rate=win_rate,
        trade_count=int(changes.sum()),
        buy_hold_return=float(realized.sum()),
        active_bars=active_bars,
        winning_bars=winning_bars,
    )


def select_threshold(
    p_up: Sequence[float] | pd.Series,
    returns: Sequence[float] | pd.Series,
    fee: float,
    slippage: float,
    grid: Sequence[float],
) -> float:
    """Pick the validation threshold with the highest net return (ties: lowest)."""
    candidates = sorted({float(value) for value in grid})
    if not candidates:
        raise ValueError("threshold grid must not be empty")
    for value in candidates:
        if not 0.0 <= value <= 1.0:
            raise ValueError("threshold grid values must be within [0, 1]")
    best_threshold = candidates[0]
    best_net = -np.inf
    for candidate in candidates:
        result = backtest(p_up, returns, fee, slippage, candidate)
        if result.net_return > best_net + 1e-15:
            best_net = result.net_return
            best_threshold = candidate
    return float(best_threshold)


def combine_backtests(
    parts: Sequence[tuple[BacktestResult, np.ndarray]],
    *,
    fee: float,
    slippage: float,
    freq: str = "1h",
) -> BacktestResult:
    """Aggregate fold-level backtests into one strategy summary.

    Each test fold starts flat (costs reset per fold), matching the separate
    out-of-sample test windows. Net returns are concatenated chronologically
    for Sharpe and drawdown calculations.
    """
    if not parts:
        raise ValueError("at least one fold backtest is required")
    net = np.concatenate([np.asarray(values, dtype=float) for _, values in parts])
    results = [result for result, _ in parts]
    total_active = sum(result.active_bars for result in results)
    total_wins = sum(result.winning_bars for result in results)
    thresholds = [result.threshold for result in results]
    return BacktestResult(
        n_bars=int(len(net)),
        threshold=float(np.mean(thresholds)),
        fee=float(fee),
        slippage=float(slippage),
        gross_return=float(sum(result.gross_return for result in results)),
        net_return=float(sum(result.net_return for result in results)),
        sharpe=_sharpe(net, freq=freq),
        max_drawdown=_max_drawdown(net),
        win_rate=float(total_wins / total_active) if total_active else float("nan"),
        trade_count=int(sum(result.trade_count for result in results)),
        buy_hold_return=float(sum(result.buy_hold_return for result in results)),
        active_bars=int(total_active),
        winning_bars=int(total_wins),
    )
