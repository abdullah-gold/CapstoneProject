"""Filtering stage: hard filter, duplicate clustering and bot model."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pandas as pd

from ..config import AppConfig
from ..schemas import FilteredPost, RawPost
from .bot_model import (
    BOT_FEATURE_COLUMNS,
    BotModel,
    bot_probability,
    fit_bot_model,
)
from .dedup import cluster_duplicates
from .hard_filter import hard_filter
from .labelling import prepare_bot_training_data
from .tuning import tune_hard_filter_thresholds

FILTERED_COLUMNS = [
    "post_id",
    "kappa",
    "cluster_id",
    "cluster_size",
    "novelty",
    "bot_prob",
    "flags",
]


def raw_posts_frame(posts: Sequence[RawPost]) -> pd.DataFrame:
    """Convert RawPost models to a DataFrame with datetime fields intact."""
    if not posts:
        return pd.DataFrame(columns=list(RawPost.model_fields))
    return pd.DataFrame([post.model_dump() for post in posts])


def filter_posts(
    raw_posts: pd.DataFrame,
    config: AppConfig,
    labels: pd.DataFrame,
    *,
    seed: int | None = None,
    tune_thresholds: bool | None = None,
) -> tuple[pd.DataFrame, BotModel, dict[str, Any]]:
    """Run hard filtering, near-duplicate clustering and bot scoring.

    The bot model is trained only on the labels passed to this call; Phase 4/5
    walk-forward folds call this separately per training window. When
    ``tune_thresholds`` is true (or omitted and ``filtering.tune_thresholds``
    is enabled), tau_age/tau_followers/tau_karma are selected on the supplied
    labels only and the provenance is returned in ``metrics``.
    """
    required = {
        "post_id",
        "timestamp_utc",
        "source_type",
        "platform",
        "coin",
        "text",
        "author_id",
        "account_created_utc",
        "collected_at_utc",
    }
    missing = required - set(raw_posts.columns)
    if missing:
        raise ValueError(f"raw posts are missing columns: {sorted(missing)}")
    if raw_posts.empty:
        raise ValueError("no raw posts to filter")
    if raw_posts["post_id"].duplicated().any():
        raise ValueError("raw posts contain duplicate post_id values")

    should_tune = (
        config.filtering.tune_thresholds if tune_thresholds is None else bool(tune_thresholds)
    )
    effective_filtering = config.filtering
    threshold_tuning: dict[str, Any]
    if should_tune:
        threshold_tuning = tune_hard_filter_thresholds(raw_posts, labels, config.filtering)
        selected = threshold_tuning["selected"]
        effective_filtering = config.filtering.model_copy(
            update={
                "tau_age_days": float(selected["tau_age_days"]),
                "tau_followers": int(selected["tau_followers"]),
                "tau_karma": int(selected["tau_karma"]),
            }
        )
    else:
        threshold_tuning = {
            "tuned": False,
            "reason": "threshold tuning disabled for this call",
            "configured": {
                "tau_age_days": config.filtering.tau_age_days,
                "tau_followers": config.filtering.tau_followers,
                "tau_karma": config.filtering.tau_karma,
            },
            "theta": {
                "value": config.filtering.duplicate_cosine_threshold,
                "tuned": False,
                "reason": "no duplicate-pair annotation exists",
            },
        }

    kappa = hard_filter(
        raw_posts,
        effective_filtering.tau_age_days,
        effective_filtering.tau_followers,
        effective_filtering.tau_karma,
    )
    clusters = cluster_duplicates(raw_posts, effective_filtering.duplicate_cosine_threshold)

    training_data = prepare_bot_training_data(labels, raw_posts)
    if training_data.empty:
        raise ValueError("no labelled posts matched the raw posts; check post_id values")
    model_seed = config.models.base_seed if seed is None else seed
    bot_model = fit_bot_model(training_data, list(BOT_FEATURE_COLUMNS), seed=model_seed)
    bot_prob = bot_probability(bot_model, raw_posts)

    rows: list[dict[str, Any]] = []
    for index in raw_posts.index:
        cluster_size = int(clusters.loc[index, "cluster_size"])
        post_kappa = int(kappa.loc[index])
        probability = float(bot_prob.loc[index])
        flags: list[str] = []
        if post_kappa == 0:
            flags.append("hard_filtered")
        if cluster_size > 1:
            flags.append("duplicate")
        if probability >= 0.5:
            flags.append("bot_flagged")
        validated = FilteredPost(
            post_id=str(raw_posts.loc[index, "post_id"]),
            kappa=post_kappa,
            cluster_id=str(clusters.loc[index, "cluster_id"]),
            cluster_size=cluster_size,
            novelty=float(clusters.loc[index, "novelty"]),
            bot_prob=probability,
            flags=flags,
        )
        rows.append(validated.model_dump())

    filtered = pd.DataFrame(rows, columns=FILTERED_COLUMNS)

    metrics: dict[str, Any] = dict(bot_model.metrics)
    metrics["filter_summary"] = {
        "posts": int(len(raw_posts)),
        "hard_filtered": int((kappa == 0).sum()),
        "duplicate_posts": int((clusters["cluster_size"] > 1).sum()),
        "bot_flagged": int((bot_prob >= 0.5).sum()),
    }
    metrics["threshold_tuning"] = threshold_tuning
    return filtered, bot_model, metrics


def write_filtered_posts(filtered: pd.DataFrame, path: Path) -> None:
    """Write filtered_posts Parquet."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    filtered.to_parquet(path, index=False)
