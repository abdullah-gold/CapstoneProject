"""Sentiment and credibility scoring stage."""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from ..config import SourceTrustConfig
from ..schemas import FilteredPost, ScoredPost
from .finbert import SCORE_COLUMNS, FinBertScorer
from .weights import credibility_weight, engagement_factor, resolve_trust

SCORED_COLUMNS = ["post_id", "p_pos", "p_neu", "p_neg", "s", "c", "trust", "w"]
FILTERED_COLUMNS = ["post_id", "kappa", "cluster_id", "cluster_size", "novelty", "bot_prob", "flags"]


def score_posts(
    raw_posts: pd.DataFrame,
    filtered: pd.DataFrame,
    source_trust: SourceTrustConfig,
    scorer: FinBertScorer,
) -> pd.DataFrame:
    """Join raw posts with filtering results, score sentiment and compute w."""
    raw_required = {"post_id", "text", "source_type", "author_id", "engagement", "collected_at_utc"}
    missing_raw = raw_required - set(raw_posts.columns)
    if missing_raw:
        raise ValueError(f"raw posts are missing columns: {sorted(missing_raw)}")
    missing_filtered = set(FILTERED_COLUMNS) - set(filtered.columns)
    if missing_filtered:
        raise ValueError(f"filtered posts are missing columns: {sorted(missing_filtered)}")
    if raw_posts.empty:
        return pd.DataFrame(columns=SCORED_COLUMNS)
    if raw_posts["post_id"].duplicated().any():
        raise ValueError("raw posts contain duplicate post_id values")
    if filtered["post_id"].duplicated().any():
        raise ValueError("filtered posts contain duplicate post_id values")

    raw_frame = raw_posts.reset_index(drop=True).copy()
    filtered_frame = filtered.reset_index(drop=True).copy()
    raw_ids = set(raw_frame["post_id"].astype(str))
    filtered_ids = set(filtered_frame["post_id"].astype(str))
    if raw_ids != filtered_ids:
        raise ValueError(
            "raw and filtered post_id sets differ: "
            f"{len(raw_ids - filtered_ids)} raw missing from filtered, "
            f"{len(filtered_ids - raw_ids)} filtered missing from raw"
        )

    for row in filtered_frame.to_dict("records"):
        record = dict(row)
        flags = record.get("flags")
        if flags is not None and not isinstance(flags, list):
            record["flags"] = [str(flag) for flag in flags]
        validated_filtered = FilteredPost.model_validate(record)
        if validated_filtered.post_id not in raw_ids:
            raise ValueError(f"filtered post not in raw posts: {validated_filtered.post_id}")

    scores = scorer.score_texts(
        raw_frame["text"].astype(str).tolist(),
        post_ids=raw_frame["post_id"].astype(str).tolist(),
    )
    scores = scores.reset_index(drop=True)
    merged = raw_frame.merge(filtered_frame, on="post_id", how="inner", validate="one_to_one")
    merged = merged.reset_index(drop=True)
    for column in SCORE_COLUMNS:
        merged[column] = scores[column].to_numpy()

    merged["trust"] = resolve_trust(merged, source_trust).to_numpy()
    merged["engagement_factor"] = engagement_factor(merged).to_numpy()
    merged["w"] = credibility_weight(merged).to_numpy()

    rows: list[dict[str, object]] = []
    for record in merged.to_dict("records"):
        validated = ScoredPost.model_validate({column: record[column] for column in SCORED_COLUMNS})
        rows.append(validated.model_dump())
    return pd.DataFrame(rows, columns=SCORED_COLUMNS)


def write_scored_posts(scored: pd.DataFrame, path: Path) -> None:
    """Write scored_posts Parquet."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    scored.to_parquet(path, index=False)
