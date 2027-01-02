"""Influencer beta estimation and decaying influencer signal.

``response_horizon_hours`` (``h``) and ``decay_tau_hours`` (``tau``) are
wall-clock durations in hours. Post buckets and response bars are aligned to
the configured bar frequency (1h by default, 4h for initial testing): a beta
response uses the first configured bar at or after ``t_e + h`` hours.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np
import pandas as pd

from ..utils.frequency import floor_to_frequency, frequency_hours


def _parse_utc(values: pd.Series, name: str) -> pd.Series:
    parsed = pd.to_datetime(values)
    if getattr(parsed.dt, "tz", None) is None:
        if parsed.isna().all():
            return parsed.dt.tz_localize("UTC")
        raise ValueError(f"{name} must be timezone-aware UTC")
    return parsed.dt.tz_convert("UTC")


def _normalise_posts(posts: pd.DataFrame, *, require_beta_columns: bool) -> pd.DataFrame:
    required = {"timestamp_utc", "author_id", "s"}
    if require_beta_columns:
        required.add("coin")
    missing = required - set(posts.columns)
    if missing:
        raise ValueError(f"posts are missing columns: {sorted(missing)}")
    frame = posts.copy()
    if frame.empty:
        return frame
    frame["timestamp_utc"] = _parse_utc(frame["timestamp_utc"], "timestamp_utc")
    frame["s"] = pd.to_numeric(frame["s"], errors="coerce").astype(float)
    if frame["s"].isna().any() or not np.isfinite(frame["s"].to_numpy()).all():
        raise ValueError("s must be numeric and finite")
    if ((frame["s"] < -1.0) | (frame["s"] > 1.0)).any():
        raise ValueError("s must be within [-1, 1]")
    if "source_type" in frame.columns:
        frame = frame[frame["source_type"].astype(str).str.lower() == "influencer"]
    return frame


def _normalise_prices(prices: pd.DataFrame, coin: str | None = None) -> pd.DataFrame:
    required = {"timestamp_utc", "close"}
    missing = required - set(prices.columns)
    if missing:
        raise ValueError(f"prices are missing columns: {sorted(missing)}")
    frame = prices.copy()
    frame["timestamp_utc"] = _parse_utc(frame["timestamp_utc"], "timestamp_utc")
    frame["close"] = pd.to_numeric(frame["close"], errors="coerce").astype(float)
    if frame["close"].isna().any() or (frame["close"] <= 0).any():
        raise ValueError("close prices must be positive and finite")
    if "coin" in frame.columns:
        if coin is not None:
            frame = frame[frame["coin"].astype(str) == coin]
    elif coin is not None:
        frame["coin"] = coin
    if frame["timestamp_utc"].duplicated().any():
        raise ValueError("prices contain duplicate timestamps")
    return frame


def estimate_beta(
    posts: pd.DataFrame,
    prices: pd.DataFrame,
    train_end: pd.Timestamp | str,
    h: int,
    lam: float,
    *,
    freq: str = "1h",
) -> dict[str, float]:
    """Estimate shrunk influencer betas from posts whose response windows finished.

    ``h`` is the response horizon in wall-clock hours. The response bar is the
    first configured bar at or after ``t_e + h`` (exact ``t_e + h`` at 1h when
    divisible). Only posts whose response bar is at or before ``train_end``
    contribute, and a post is skipped if the price for its starting bar or
    response bar is unavailable.
    """
    if h <= 0:
        raise ValueError("h must be positive")
    if lam < 0:
        raise ValueError("lam must be non-negative")
    end = pd.Timestamp(train_end)
    if end.tzinfo is None:
        raise ValueError("train_end must be timezone-aware UTC")
    end = end.tz_convert("UTC")

    post_frame = _normalise_posts(posts, require_beta_columns=True)
    if post_frame.empty:
        return {}
    price_frame = _normalise_prices(prices)
    price_by_coin: dict[str, pd.DataFrame] = {}
    if "coin" not in price_frame.columns:
        coin_values = post_frame["coin"].astype(str).unique()
        if len(coin_values) != 1:
            raise ValueError("prices need a coin column when posts span multiple coins")
        price_frame["coin"] = coin_values[0]
    for coin, group in price_frame.groupby("coin", sort=False):
        price_by_coin[str(coin)] = group.set_index("timestamp_utc")["close"].sort_index()

    bar_hours = frequency_hours(freq)
    response_bars = max(1, int(np.ceil((float(h) / bar_hours) - 1e-12)))
    contributions: dict[str, list[float]] = {}
    for row in post_frame.itertuples(index=False):
        author = str(row.author_id)
        coin = str(row.coin)
        series = price_by_coin.get(coin)
        if series is None:
            continue
        start_bar = pd.Timestamp(floor_to_frequency(row.timestamp_utc.to_pydatetime(), freq))
        response_bar = start_bar + pd.Timedelta(hours=bar_hours * response_bars)
        if response_bar > end:
            continue
        if start_bar not in series.index or response_bar not in series.index:
            continue
        p_start = float(series.loc[start_bar])
        p_end = float(series.loc[response_bar])
        log_return = float(np.log(p_end / p_start))
        sign = float(np.sign(float(row.s)))
        contributions.setdefault(author, []).append(sign * log_return)

    betas: dict[str, float] = {}
    for author, values in contributions.items():
        if not values:
            continue
        n = len(values)
        raw_beta = float(np.mean(values))
        betas[author] = float(raw_beta * n / (n + float(lam)))
    return betas


def _iso_utc(value: pd.Timestamp) -> str:
    return pd.Timestamp(value).tz_convert("UTC").isoformat().replace("+00:00", "Z")


def _fallback_tuning(
    *,
    default_h: int,
    default_tau: float,
    h_grid: Sequence[int],
    tau_grid: Sequence[float],
    reason: str,
    validation: dict[str, Any] | None = None,
    freq: str = "1h",
) -> dict[str, Any]:
    return {
        "objective": (
            "maximize Pearson correlation between validation-slice I_influencer and "
            "next-bar target_return inside the training fold; beta is fit only on the "
            "earlier fit slice"
        ),
        "frequency": freq,
        "tuned": False,
        "reason": reason,
        "selected": {
            "response_horizon_hours": int(default_h),
            "decay_tau_hours": float(default_tau),
        },
        "configured": {
            "response_horizon_hours": int(default_h),
            "decay_tau_hours": float(default_tau),
        },
        "changed": False,
        "grids": {
            "response_horizon_hours": sorted({int(value) for value in h_grid} | {int(default_h)}),
            "decay_tau_hours": sorted({float(value) for value in tau_grid} | {float(default_tau)}),
        },
        "validation": validation or {},
        "tie_break": (
            "higher correlation, then values closest to configured starting values, "
            "then lower grid order"
        ),
    }


def tune_influencer_hyperparameters(
    posts: pd.DataFrame,
    prices: pd.DataFrame,
    train_index: pd.DatetimeIndex,
    targets: pd.Series,
    *,
    validation_fraction: float,
    h_grid: Sequence[int],
    tau_grid: Sequence[float],
    lam: float,
    default_h: int,
    default_tau: float,
    freq: str = "1h",
) -> dict[str, Any]:
    """Tune influencer ``h`` and ``tau`` on a validation slice of training data.

    The chronological training index is split into an earlier fit slice and a
    trailing validation slice. Beta uses posts whose response windows ended by
    the fit slice's final bar; validation targets select the best ``(h, tau)``.
    Test rows or test targets are never passed to this function.
    """
    if default_h <= 0 or default_tau <= 0:
        raise ValueError("default influencer horizon and tau must be positive")
    h_candidates = sorted({int(value) for value in h_grid} | {int(default_h)})
    tau_candidates = sorted({float(value) for value in tau_grid} | {float(default_tau)})
    if any(value <= 0 for value in h_candidates) or any(value <= 0 for value in tau_candidates):
        raise ValueError("influencer tuning grids must contain positive values")
    if not 0.0 < float(validation_fraction) < 0.5:
        raise ValueError("validation_fraction must be between 0 and 0.5")

    index = pd.DatetimeIndex(train_index)
    if index.tz is None:
        raise ValueError("train_index must be timezone-aware UTC")
    index = index.tz_convert("UTC").unique().sort_values()
    if len(index) < 4:
        return _fallback_tuning(
            default_h=default_h,
            default_tau=default_tau,
            h_grid=h_candidates,
            tau_grid=tau_candidates,
            reason="training fold too small for a chronological validation slice",
            freq=freq,
        )
    n_val = max(1, int(np.floor(len(index) * float(validation_fraction))))
    n_val = min(n_val, len(index) - 2)
    fit_index = index[: len(index) - n_val]
    val_index = index[len(index) - n_val :]
    fit_end = fit_index[-1]

    target_series = pd.Series(targets).copy()
    target_series.index = pd.DatetimeIndex(pd.to_datetime(target_series.index, utc=True))
    target_series = pd.to_numeric(target_series, errors="coerce").astype(float)
    validation_targets = target_series.reindex(val_index).dropna()
    validation_targets = validation_targets[np.isfinite(validation_targets.to_numpy())]
    validation_info: dict[str, Any] = {
        "fit_start_utc": _iso_utc(index[0]),
        "fit_end_utc": _iso_utc(fit_end),
        "validation_start_utc": _iso_utc(val_index[0]),
        "validation_end_utc": _iso_utc(val_index[-1]),
        "train_bars": int(len(index)),
        "fit_bars": int(len(fit_index)),
        "validation_bars": int(len(val_index)),
        "validation_target_bars": int(len(validation_targets)),
        "validation_fraction": float(validation_fraction),
    }
    if len(validation_targets) < 2:
        return _fallback_tuning(
            default_h=default_h,
            default_tau=default_tau,
            h_grid=h_candidates,
            tau_grid=tau_candidates,
            reason="insufficient validation target rows",
            validation=validation_info,
            freq=freq,
        )

    targets_array = validation_targets.to_numpy(dtype=float)
    target_centered = targets_array - float(np.mean(targets_array))
    target_norm = float(np.sqrt(np.sum(target_centered**2)))
    best: dict[str, Any] | None = None
    best_rank: tuple[float, float] | None = None
    configured_score: float | None = None
    n_evaluated = 0
    call_freq: dict[str, Any] = {} if freq == "1h" else {"freq": freq}
    for tau_h in h_candidates:
        beta = estimate_beta(posts, prices, fit_end, tau_h, lam, **call_freq)
        if not beta:
            # A candidate horizon with no eligible beta must not win by default
            # with an all-zero signal score over valid negative correlations.
            continue
        for tau in tau_candidates:
            signal = influencer_signal(
                posts,
                beta,
                tau,
                pd.DatetimeIndex(validation_targets.index),
                **call_freq,
            )
            values = signal.to_numpy(dtype=float)
            if len(values) != len(targets_array) or not np.isfinite(values).all():
                score = 0.0
            else:
                signal_centered = values - float(np.mean(values))
                signal_norm = float(np.sqrt(np.sum(signal_centered**2)))
                if target_norm == 0.0 or signal_norm == 0.0:
                    score = 0.0
                else:
                    score = float(np.dot(signal_centered, target_centered) / (signal_norm * target_norm))
                    if not np.isfinite(score):
                        score = 0.0
            n_evaluated += 1
            if tau_h == int(default_h) and tau == float(default_tau):
                configured_score = score
            distance = (
                abs(tau_h - int(default_h)) / float(int(default_h))
                + abs(tau - float(default_tau)) / float(default_tau)
            )
            rank = (score, -distance)
            if best_rank is None or rank > best_rank:
                best_rank = rank
                best = {
                    "response_horizon_hours": int(tau_h),
                    "decay_tau_hours": float(tau),
                    "score": float(score),
                }
    if best is None:
        return _fallback_tuning(
            default_h=default_h,
            default_tau=default_tau,
            h_grid=h_candidates,
            tau_grid=tau_candidates,
            reason="no eligible influencer posts for beta estimation in the fit slice",
            validation=validation_info,
            freq=freq,
        )
    selected = {
        "response_horizon_hours": best["response_horizon_hours"],
        "decay_tau_hours": best["decay_tau_hours"],
    }
    configured = {
        "response_horizon_hours": int(default_h),
        "decay_tau_hours": float(default_tau),
    }
    validation_info["candidates_evaluated"] = int(n_evaluated)
    return {
        "objective": (
            "maximize Pearson correlation between validation-slice I_influencer and "
            "next-bar target_return inside the training fold; beta is fit only on the "
            "earlier fit slice"
        ),
        "frequency": freq,
        "tuned": True,
        "selected": selected,
        "configured": configured,
        "changed": selected != configured,
        "selected_score": best["score"],
        "configured_score": configured_score,
        "grids": {
            "response_horizon_hours": h_candidates,
            "decay_tau_hours": tau_candidates,
        },
        "validation": validation_info,
        "tie_break": (
            "higher correlation, then values closest to configured starting values, "
            "then lower grid order"
        ),
    }


def influencer_signal(
    posts: pd.DataFrame,
    beta: Mapping[str, float],
    tau: float,
    index: pd.DatetimeIndex,
    *,
    freq: str = "1h",
) -> pd.Series:
    """Compute I(t) = sum_{earlier e} s_e * beta_j * exp(-(t - t_e) / tau).

    ``tau`` is in wall-clock hours while post buckets are aligned to ``freq``.
    """
    if tau <= 0:
        raise ValueError("tau must be positive")
    if not isinstance(index, pd.DatetimeIndex):
        index = pd.DatetimeIndex(pd.to_datetime(list(index)))
    if index.tz is None:
        raise ValueError("index must be timezone-aware UTC")
    index = index.tz_convert("UTC")
    if len(index) == 0:
        return pd.Series(dtype=float, index=index, name="I_influencer")

    post_frame = _normalise_posts(posts, require_beta_columns=False)
    if post_frame.empty or not beta:
        return pd.Series(0.0, index=index, dtype=float, name="I_influencer")

    # Assign posts to their bar bucket; posts in [t, t + freq) belong to bar t.
    post_frame["bucket"] = post_frame["timestamp_utc"].dt.floor(freq)
    bucket_totals: dict[pd.Timestamp, float] = {}
    for row in post_frame.itertuples(index=False):
        author = str(row.author_id)
        beta_value = beta.get(author)
        if beta_value is None:
            continue
        bucket = row.bucket
        bucket_totals[bucket] = bucket_totals.get(bucket, 0.0) + float(row.s) * float(beta_value)

    if not bucket_totals:
        return pd.Series(0.0, index=index, dtype=float, name="I_influencer")

    all_times = sorted(set(bucket_totals) | set(index))
    state = 0.0
    previous: pd.Timestamp | None = None
    values_by_time: dict[pd.Timestamp, float] = {}
    for moment in all_times:
        if previous is not None:
            delta_hours = float((moment - previous).total_seconds()) / 3600.0
            state *= float(np.exp(-delta_hours / float(tau)))
        if moment in bucket_totals:
            state += bucket_totals[moment]
        values_by_time[moment] = state
        previous = moment

    values = [values_by_time[moment] for moment in index]
    return pd.Series(values, index=index, dtype=float, name="I_influencer")
