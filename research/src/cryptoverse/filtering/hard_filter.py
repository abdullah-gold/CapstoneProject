"""Hard account-age/audience filter (kappa) for news and social posts."""

from __future__ import annotations

import numpy as np
import pandas as pd


def as_utc_series(values: pd.Series) -> pd.Series:
    """Parse timestamps and require timezone awareness, returning UTC series."""
    if values.empty or values.isna().all():
        return pd.Series(pd.NaT, index=values.index, dtype="datetime64[ns, UTC]")
    parsed = pd.to_datetime(values)
    if parsed.dtype == object:
        converted = []
        for value in parsed:
            if pd.isna(value):
                converted.append(pd.NaT)
                continue
            timestamp = pd.Timestamp(value)
            if timestamp.tzinfo is None:
                raise ValueError("timestamps must be timezone-aware UTC")
            converted.append(timestamp.tz_convert("UTC"))
        return pd.Series(converted, index=values.index, dtype="datetime64[ns, UTC]")
    if getattr(parsed.dt, "tz", None) is None:
        raise ValueError("timestamps must be timezone-aware UTC")
    return parsed.dt.tz_convert("UTC")


def account_age_days(posts: pd.DataFrame) -> pd.Series:
    """Account age in days at post time (never at collection time)."""
    required = {"timestamp_utc", "account_created_utc"}
    missing = required - set(posts.columns)
    if missing:
        raise ValueError(f"posts are missing columns: {sorted(missing)}")
    timestamps = as_utc_series(posts["timestamp_utc"])
    created = as_utc_series(posts["account_created_utc"])
    return (timestamps - created).dt.total_seconds() / 86_400.0


def hard_filter(
    posts: pd.DataFrame,
    tau_age: float,
    tau_f: int,
    tau_karma: int = 10,
) -> pd.Series:
    """Return kappa per post: 0 when young account AND low audience, else 1.

    Reddit has no follower count, so its audience proxy is author karma and the
    threshold is ``tau_karma`` (Part C section 22). News items are not subject
    to the account filter because they are scored by outlet trust. Missing
    account fields do not trigger a filter (the rule is not proven true).
    """
    if tau_age < 0 or tau_f < 0 or tau_karma < 0:
        raise ValueError("filter thresholds must be non-negative")
    if posts.empty:
        return pd.Series(dtype=int, index=posts.index, name="kappa")
    missing = {"timestamp_utc", "account_created_utc"} - set(posts.columns)
    if missing:
        raise ValueError(f"posts are missing columns: {sorted(missing)}")

    ages = account_age_days(posts).astype(float)
    platform = (
        posts["platform"].astype(str).str.lower()
        if "platform" in posts.columns
        else pd.Series("", index=posts.index)
    )
    source_type = (
        posts["source_type"].astype(str).str.lower()
        if "source_type" in posts.columns
        else pd.Series("", index=posts.index)
    )
    is_reddit = platform.eq("reddit")

    if "followers" in posts.columns:
        followers = pd.to_numeric(posts["followers"], errors="coerce").astype(float)
    else:
        followers = pd.Series(np.nan, index=posts.index, dtype=float)
    if "karma" in posts.columns:
        karma = pd.to_numeric(posts["karma"], errors="coerce").astype(float)
    else:
        karma = pd.Series(np.nan, index=posts.index, dtype=float)
    use_karma = is_reddit | (followers.isna() & karma.notna())
    audience = karma.where(use_karma, followers)
    threshold = pd.Series(float(tau_f), index=posts.index).where(~use_karma, float(tau_karma))

    young = ages.notna() & (ages < float(tau_age))
    low_audience = audience.notna() & (audience < threshold)
    fail = young & low_audience & source_type.ne("news")
    kappa = np.where(fail, 0, 1).astype(int)
    return pd.Series(kappa, index=posts.index, name="kappa")
