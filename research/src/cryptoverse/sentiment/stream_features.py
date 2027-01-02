"""News/crowd stream features on the configured bar frequency (1h or 4h).

Timing contract: bar ``t`` covers ``[t, t + freq)`` and may use only posts with
timestamp strictly before ``t + freq``. A post is assigned to the bar containing
its publish time (floored to the configured frequency). Engagement snapshots
collected after the prediction time (the close of bar ``t``) are not used;
those items fall back to engagement factor 1.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np
import pandas as pd

from ..utils.frequency import bar_delta, floor_to_frequency

STREAM_FEATURE_COLUMNS = ["timestamp_utc", "coin", "S", "dS", "D", "A", "S_plain", "missing"]

_WEIGHT_COMPONENTS = ("kappa", "trust", "bot_prob", "novelty", "c")
_ENGAGEMENT_SNAPSHOT_COLUMN = "engagement_collected_at_utc"


def _parse_utc(values: pd.Series, name: str) -> pd.Series:
    parsed = pd.to_datetime(values)
    if getattr(parsed.dt, "tz", None) is None:
        if parsed.isna().all():
            return parsed.dt.tz_localize("UTC")
        raise ValueError(f"{name} must be timezone-aware UTC")
    return parsed.dt.tz_convert("UTC")


def _engagement_totals(frame: pd.DataFrame) -> pd.Series:
    if "engagement" in frame.columns:
        totals: list[float] = []
        for value in frame["engagement"]:
            if isinstance(value, Mapping):
                total = float(value.get("likes", 0) + value.get("reposts", 0) + value.get("replies", 0))
            elif value is None or (isinstance(value, float) and np.isnan(value)) or pd.isna(value):
                total = 0.0
            else:
                total = float(value)
            if not np.isfinite(total) or total < 0:
                raise ValueError(f"engagement total must be finite and non-negative, got {total}")
            totals.append(total)
        return pd.Series(totals, index=frame.index, dtype=float)

    totals = []
    for column in ("likes", "reposts", "replies"):
        if column in frame.columns:
            values = pd.to_numeric(frame[column], errors="coerce").fillna(0.0).astype(float)
        else:
            values = pd.Series(0.0, index=frame.index, dtype=float)
        totals.append(values)
    summed = totals[0] + totals[1] + totals[2]
    if (summed < 0).any() or not np.isfinite(summed.to_numpy()).all():
        raise ValueError("engagement total must be finite and non-negative")
    return summed.astype(float)


def _snapshot_times(frame: pd.DataFrame) -> pd.Series:
    if _ENGAGEMENT_SNAPSHOT_COLUMN not in frame.columns:
        return pd.Series(pd.NaT, index=frame.index, dtype="datetime64[ns, UTC]")
    values = frame[_ENGAGEMENT_SNAPSHOT_COLUMN]
    if values.isna().all():
        return pd.Series(pd.NaT, index=frame.index, dtype="datetime64[ns, UTC]")
    return _parse_utc(values, _ENGAGEMENT_SNAPSHOT_COLUMN)


def engagement_snapshot_diagnostics(
    posts: pd.DataFrame,
    *,
    freq: str = "1h",
) -> dict[str, Any]:
    """Summarize posts whose engagement snapshot falls back to factor 1.

    Bar ``t`` covers ``[t, t + freq)``. A post's snapshot is usable only when
    its collection time is at or before the close of the bar containing the post.
    Missing snapshots (for example RSS news, or social posts without a stored
    snapshot) and snapshots collected after prediction time both fall back to
    engagement factor 1. This summary is recorded in run metadata so the
    section 15 limitation stays visible with every run.
    """
    total = int(len(posts))
    if total == 0:
        return {
            "rule": (
                "engagement_factor=1 when the engagement snapshot is missing or "
                "collected after the bar close (prediction time)"
            ),
            "n_posts": 0,
            "snapshot_usable": 0,
            "snapshot_missing": 0,
            "snapshot_after_bar_close": 0,
            "fallback_to_one": 0,
            "fallback_share": 0.0,
            "by_source": {},
        }
    if "timestamp_utc" not in posts.columns:
        raise ValueError("posts are missing column: timestamp_utc")
    timestamps = _parse_utc(posts["timestamp_utc"], "timestamp_utc")
    bar_close = timestamps.dt.floor(freq) + bar_delta(freq)
    snapshots = _snapshot_times(posts)
    has_snapshot = snapshots.notna()
    usable = has_snapshot & (snapshots <= bar_close)
    after_bar_close = has_snapshot & (snapshots > bar_close)
    missing = ~has_snapshot
    fallback = ~usable

    by_source: dict[str, dict[str, Any]] = {}
    if "source_type" in posts.columns:
        source_values = posts["source_type"].astype(str).str.lower()
        for source in sorted(source_values.unique()):
            mask = source_values == source
            count = int(mask.sum())
            fallback_count = int(fallback[mask].sum())
            by_source[str(source)] = {
                "n_posts": count,
                "fallback_to_one": fallback_count,
                "fallback_share": float(fallback_count / count) if count else 0.0,
            }

    return {
        "rule": (
            "engagement_factor=1 when the engagement snapshot is missing or "
            "collected after the bar close (prediction time)"
        ),
        "n_posts": total,
        "snapshot_usable": int(usable.sum()),
        "snapshot_missing": int(missing.sum()),
        "snapshot_after_bar_close": int(after_bar_close.sum()),
        "fallback_to_one": int(fallback.sum()),
        "fallback_share": float(fallback.sum() / total),
        "by_source": by_source,
    }


def _has_weight_components(frame: pd.DataFrame) -> bool:
    return all(column in frame.columns for column in _WEIGHT_COMPONENTS)


def _base_weights(frame: pd.DataFrame) -> tuple[pd.Series, bool]:
    """Return weights excluding the engagement factor and whether w was precomputed.

    When the credibility components are present we recompute the base weight
    so the engagement factor can be applied causally per bar. If only ``w`` is
    present it already contains the stored engagement factor and is used as-is.
    """
    if _has_weight_components(frame):
        values = pd.Series(1.0, index=frame.index, dtype=float)
        for column in _WEIGHT_COMPONENTS:
            component = pd.to_numeric(frame[column], errors="coerce").astype(float)
            if component.isna().any() or not np.isfinite(component.to_numpy()).all():
                raise ValueError(f"{column} must be numeric and non-null")
            if column == "bot_prob":
                if ((component < 0) | (component > 1)).any():
                    raise ValueError("bot_prob must be within [0, 1]")
                component = 1.0 - component
            values = values * component
        if (values < 0).any():
            raise ValueError("credibility weights must be non-negative")
        return values.astype(float), False
    if "w" in frame.columns:
        weights = pd.to_numeric(frame["w"], errors="coerce").astype(float)
        if weights.isna().any() or not np.isfinite(weights.to_numpy()).all():
            raise ValueError("w must be numeric and non-null")
        if (weights < 0).any():
            raise ValueError("w must be non-negative")
        return weights.astype(float), True
    raise ValueError(
        "scored posts need either weight components (kappa, trust, bot_prob, novelty, c) or w"
    )


def _grid_for_coin(
    coin: str,
    index: pd.DatetimeIndex | Mapping[str, Sequence[object]] | None,
    timestamps: pd.Series,
    freq: str,
) -> pd.DatetimeIndex:
    if isinstance(index, Mapping):
        if coin in index:
            grid = pd.DatetimeIndex(pd.to_datetime(list(index[coin])))
        elif timestamps.empty:
            return pd.DatetimeIndex([], tz="UTC")
        else:
            grid = pd.date_range(timestamps.min(), timestamps.max(), freq=freq)
    elif index is not None:
        grid = pd.DatetimeIndex(pd.to_datetime(list(index)))
    elif timestamps.empty:
        return pd.DatetimeIndex([], tz="UTC")
    else:
        start = floor_to_frequency(timestamps.min().to_pydatetime(), freq)
        end = floor_to_frequency(timestamps.max().to_pydatetime(), freq)
        grid = pd.date_range(start, end, freq=freq)
    if grid.tz is None:
        raise ValueError("hour index must be timezone-aware UTC")
    grid = grid.tz_convert("UTC").unique().sort_values()
    return grid


def stream_features(
    scored: pd.DataFrame,
    stream: str,
    k: float,
    *,
    index: pd.DatetimeIndex | Mapping[str, Sequence[object]] | None = None,
    coins: Sequence[str] | None = None,
    freq: str = "1h",
) -> pd.DataFrame:
    """Aggregate scored posts into configured-frequency features for one stream.

    Returns one row per ``(coin, timestamp_utc)`` with ``S``, ``dS``, ``D``,
    ``A``, ``S_plain`` and boolean ``missing``. Empty bars have ``S = 0``,
    ``S_plain = 0``, ``D = 0``, ``A = 0`` and ``missing = True``.

    ``index`` optionally fixes the continuous bar grid (a single
    ``DatetimeIndex`` or a ``{coin: timestamps}`` mapping); otherwise the grid
    spans the stream's observed bars. ``coins`` lets callers request rows for
    coins that have no stream posts in the supplied frame. ``freq`` defaults to
    ``1h`` for backward compatibility and must match the configured frequency.
    """
    bar_size = bar_delta(freq)
    if stream not in {"news", "crowd"}:
        raise ValueError("stream must be 'news' or 'crowd'")
    if not np.isfinite(k) or float(k) <= 0:
        raise ValueError("k must be positive")
    required = {"timestamp_utc", "coin", "source_type", "s"}
    missing = required - set(scored.columns)
    if missing:
        raise ValueError(f"scored posts are missing columns: {sorted(missing)}")

    if scored.empty:
        frame = scored.copy()
    else:
        frame = scored.copy()
        frame["timestamp_utc"] = _parse_utc(frame["timestamp_utc"], "timestamp_utc")
        frame["s"] = pd.to_numeric(frame["s"], errors="coerce").astype(float)
        if frame["s"].isna().any() or not np.isfinite(frame["s"].to_numpy()).all():
            raise ValueError("s must be numeric and finite")
        if ((frame["s"] < -1.0) | (frame["s"] > 1.0)).any():
            raise ValueError("s must be within [-1, 1]")
        frame = frame[frame["source_type"].astype(str).str.lower() == stream]

    if frame.empty and not scored.empty:
        # Keep schema columns even when this stream has no posts.
        frame = scored.iloc[0:0].copy()

    requested_coins: list[str] = []
    if isinstance(index, Mapping):
        requested_coins.extend(str(key) for key in index)
    if coins is not None:
        requested_coins.extend(str(coin) for coin in coins)
    if not frame.empty:
        requested_coins.extend(str(coin) for coin in frame["coin"].unique())
    coin_order = list(dict.fromkeys(requested_coins))
    if not coin_order:
        return pd.DataFrame(columns=STREAM_FEATURE_COLUMNS)

    results: list[pd.DataFrame] = []
    for coin in coin_order:
        coin_posts = frame[frame["coin"].astype(str) == coin].copy() if not frame.empty else frame.copy()
        timestamp_series = (
            coin_posts["timestamp_utc"] if not coin_posts.empty else pd.Series(dtype=object)
        )
        grid = _grid_for_coin(coin, index, timestamp_series, freq)
        if len(grid) == 0:
            continue

        if coin_posts.empty:
            out = pd.DataFrame(
                {
                    "timestamp_utc": grid,
                    "coin": coin,
                    "S": 0.0,
                    "dS": 0.0,
                    "D": 0.0,
                    "A": 0.0,
                    "S_plain": 0.0,
                    "missing": True,
                }
            )
            results.append(out)
            continue

        coin_posts["timestamp_utc"] = _parse_utc(coin_posts["timestamp_utc"], "timestamp_utc")
        coin_posts["bucket"] = coin_posts["timestamp_utc"].dt.floor(freq)
        base, precomputed_weight = _base_weights(coin_posts)
        # Recompute the engagement factor per bar so snapshots after bar close are excluded.
        totals = _engagement_totals(coin_posts)
        snapshots = _snapshot_times(coin_posts)
        bucket_records: dict[pd.Timestamp, list[tuple[float, float, str | None]]] = {}
        for idx, row in coin_posts.iterrows():
            bucket = row["bucket"]
            bar_close = bucket + bar_size
            snapshot = snapshots.loc[idx]
            if precomputed_weight:
                weight = float(base.loc[idx])
            elif pd.isna(snapshot):
                weight = float(base.loc[idx])
            elif snapshot <= bar_close:
                weight = float(base.loc[idx]) * float(np.log1p(float(totals.loc[idx])))
            else:
                # Snapshot is only known after prediction time: fall back to factor 1.
                weight = float(base.loc[idx])
            s_value = float(row["s"])
            cluster = row.get("cluster_id")
            cluster_str = None if cluster is None or pd.isna(cluster) else str(cluster)
            bucket_records.setdefault(bucket, []).append((weight, s_value, cluster_str))

        # Compute on a continuous configured-frequency grid so dS = S(t) - S(t - freq)
        # is defined even when the caller's requested index has a missing bar.
        start = pd.Timestamp(floor_to_frequency(grid.min().to_pydatetime(), freq))
        end = pd.Timestamp(floor_to_frequency(grid.max().to_pydatetime(), freq))
        continuous = pd.date_range(start, end, freq=freq)
        grid_records: list[dict[str, object]] = []
        for timestamp in continuous:
            bucket = timestamp.floor(freq)
            rows = bucket_records.get(bucket)
            if not rows:
                grid_records.append(
                    {
                        "timestamp_utc": timestamp,
                        "coin": coin,
                        "S": 0.0,
                        "D": 0.0,
                        "A": 0.0,
                        "S_plain": 0.0,
                        "missing": True,
                    }
                )
                continue
            weights = np.array([row[0] for row in rows], dtype=float)
            sentiments = np.array([row[1] for row in rows], dtype=float)
            cluster_ids = {row[2] for row in rows if row[2] is not None}
            sum_w = float(weights.sum())
            S = float(np.dot(weights, sentiments) / (sum_w + float(k)))
            if sum_w > 0:
                weighted_mean = float(np.dot(weights, sentiments) / sum_w)
                variance = float(np.dot(weights, (sentiments - weighted_mean) ** 2) / sum_w)
                D = float(np.sqrt(max(0.0, variance)))
            else:
                D = 0.0
            if cluster_ids:
                A = float(np.log1p(len(cluster_ids)))
            else:
                A = float(np.log1p(len(rows)))
            grid_records.append(
                {
                    "timestamp_utc": timestamp,
                    "coin": coin,
                    "S": S,
                    "D": D,
                    "A": A,
                    "S_plain": float(sentiments.mean()),
                    "missing": False,
                }
            )
        out = pd.DataFrame(grid_records)
        out["dS"] = out["S"].diff().fillna(0.0).astype(float)
        out["missing"] = out["missing"].astype(bool)
        out = out[out["timestamp_utc"].isin(grid)].reset_index(drop=True)
        results.append(out[STREAM_FEATURE_COLUMNS])

    if not results:
        return pd.DataFrame(columns=STREAM_FEATURE_COLUMNS)
    combined = pd.concat(results, ignore_index=True)
    return combined.sort_values(["coin", "timestamp_utc"]).reset_index(drop=True)[STREAM_FEATURE_COLUMNS]
