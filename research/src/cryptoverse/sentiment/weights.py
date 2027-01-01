"""Source trust resolution, engagement factor and credibility weights."""

from __future__ import annotations

from collections.abc import Mapping

import numpy as np
import pandas as pd

from ..config import SourceTrustConfig


def resolve_trust(posts: pd.DataFrame, source_trust: SourceTrustConfig) -> pd.Series:
    """Assign trust values from source_trust.yaml to each raw post row."""
    if "source_type" not in posts.columns:
        raise ValueError("posts are missing column: source_type")
    feed_tiers = {"tier_1": source_trust.news_tiers.tier_1, "tier_2": source_trust.news_tiers.tier_2}
    feeds_by_name = {feed.name: feed for feed in source_trust.feeds}
    values: list[float] = []
    for row in posts.itertuples(index=False):
        row_dict = row._asdict()
        source_type = str(row_dict.get("source_type", "")).lower()
        if source_type == "news":
            feed_name = str(row_dict.get("author_id", ""))
            feed = feeds_by_name.get(feed_name)
            if feed is None:
                raise ValueError(f"no trust feed configured for news author_id {feed_name!r}")
            values.append(float(feed_tiers[feed.tier]))
        elif source_type == "crowd":
            subreddit = row_dict.get("subreddit")
            subreddit_trust = source_trust.crowd.subreddits.get(str(subreddit)) if subreddit else None
            values.append(float(subreddit_trust if subreddit_trust is not None else source_trust.crowd.default))
        elif source_type == "influencer":
            values.append(float(source_trust.influencer.default))
        else:
            raise ValueError(f"unknown source_type for trust lookup: {source_type!r}")
    return pd.Series(values, index=posts.index, dtype=float, name="trust")


def _engagement_total(row: pd.Series) -> float:
    if "engagement" in row.index:
        value = row["engagement"]
        if isinstance(value, Mapping):
            return float(value.get("likes", 0) + value.get("reposts", 0) + value.get("replies", 0))
        if not pd.isna(value):
            return float(value)
    likes = float(row.get("likes", 0) or 0)
    reposts = float(row.get("reposts", 0) or 0)
    replies = float(row.get("replies", 0) or 0)
    return likes + reposts + replies


def engagement_factor(posts: pd.DataFrame) -> pd.Series:
    """Engagement factor: ln(1 + engagement) when snapshot exists, else 1.

    A missing snapshot (for example RSS news which has no engagement) uses
    factor 1 as required by the implementation notes in section 15. Reddit and
    X snapshots use ln(1 + likes + reposts + replies).
    """
    if "engagement_factor" in posts.columns:
        factors = pd.to_numeric(posts["engagement_factor"], errors="coerce").astype(float)
        if factors.isna().any():
            raise ValueError("engagement_factor must be numeric and non-null")
        if (factors < 0).any():
            raise ValueError("engagement_factor must be non-negative")
        return pd.Series(factors.to_numpy(), index=posts.index, dtype=float, name="engagement_factor")

    has_snapshot_column = "engagement_collected_at_utc" in posts.columns
    factors: list[float] = []
    for _, row in posts.iterrows():
        total = _engagement_total(row)
        if not np.isfinite(total) or total < 0:
            raise ValueError(f"engagement total must be finite and non-negative, got {total}")
        if has_snapshot_column:
            snapshot = row["engagement_collected_at_utc"]
            available = snapshot is not None and not pd.isna(snapshot)
        else:
            available = True
        factors.append(float(np.log1p(total)) if available else 1.0)
    return pd.Series(factors, index=posts.index, dtype=float, name="engagement_factor")


def credibility_weight(
    scored: pd.DataFrame,
    trust: Mapping[str, float] | pd.Series | None = None,
) -> pd.Series:
    """Compute w = kappa * trust * (1 - bot_prob) * novelty * c * engagement_factor.

    If ``scored`` already has a ``trust`` column it is used directly; otherwise
    ``trust`` must map values found in ``trust_key`` (or ``source_type``).
    Sentiment ``c`` is read directly or derived as max(p_pos, p_neu, p_neg).
    """
    if scored.empty:
        return pd.Series(dtype=float, index=scored.index, name="w")

    required = {"kappa", "bot_prob", "novelty"}
    missing = required - set(scored.columns)
    if missing:
        raise ValueError(f"scored data is missing columns: {sorted(missing)}")

    if "c" in scored.columns:
        confidence = pd.to_numeric(scored["c"], errors="coerce").astype(float)
    elif {"p_pos", "p_neu", "p_neg"} <= set(scored.columns):
        confidence = scored[["p_pos", "p_neu", "p_neg"]].max(axis=1).astype(float)
    else:
        raise ValueError("scored data needs c or p_pos/p_neu/p_neg columns")

    if "trust" in scored.columns:
        trust_values = pd.to_numeric(scored["trust"], errors="coerce").astype(float)
    else:
        if trust is None:
            raise ValueError("trust values are missing: provide a trust column or trust mapping")
        if "trust_key" in scored.columns:
            key_values = scored["trust_key"]
        elif "source_type" in scored.columns:
            key_values = scored["source_type"]
        else:
            raise ValueError("scored data needs trust_key or source_type to resolve trust")
        trust_values = pd.Series(
            [float(trust.get(str(key), np.nan)) for key in key_values],
            index=scored.index,
            dtype=float,
        )
        if trust_values.isna().any():
            raise ValueError("trust mapping is missing a key present in scored data")

    factors = (
        pd.to_numeric(scored["engagement_factor"], errors="coerce").astype(float)
        if "engagement_factor" in scored.columns
        else engagement_factor(scored)
    )
    values = (
        pd.to_numeric(scored["kappa"], errors="coerce").astype(float)
        * trust_values
        * (1.0 - pd.to_numeric(scored["bot_prob"], errors="coerce").astype(float))
        * pd.to_numeric(scored["novelty"], errors="coerce").astype(float)
        * confidence
        * factors
    )
    if values.isna().any() or not np.isfinite(values.to_numpy()).all():
        raise ValueError("credibility weight inputs contain null or non-finite values")
    if (values < 0).any():
        raise ValueError("credibility weights must be non-negative")
    return pd.Series(values.to_numpy(), index=scored.index, dtype=float, name="w")
