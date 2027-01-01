"""Influencer beta estimation and decaying hourly influencer signal."""

from __future__ import annotations

from collections.abc import Mapping

import numpy as np
import pandas as pd

from ..utils.time import floor_to_hour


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
) -> dict[str, float]:
    """Estimate shrunk influencer betas from posts whose response windows finished.

    Only posts with ``t_e + h <= train_end`` contribute, and a post is skipped
    if the price for its starting bar or response bar is unavailable.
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

    contributions: dict[str, list[float]] = {}
    for row in post_frame.itertuples(index=False):
        author = str(row.author_id)
        coin = str(row.coin)
        series = price_by_coin.get(coin)
        if series is None:
            continue
        start_bar = pd.Timestamp(floor_to_hour(row.timestamp_utc.to_pydatetime()))
        response_bar = start_bar + pd.Timedelta(hours=int(h))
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


def influencer_signal(
    posts: pd.DataFrame,
    beta: Mapping[str, float],
    tau: float,
    index: pd.DatetimeIndex,
) -> pd.Series:
    """Compute I(t) = sum_{earlier e} s_e * beta_j * exp(-(t - t_e) / tau)."""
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

    # Assign posts to their hour bucket; posts in [t, t+1h) belong to bar t.
    post_frame["bucket"] = post_frame["timestamp_utc"].dt.floor("h")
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
