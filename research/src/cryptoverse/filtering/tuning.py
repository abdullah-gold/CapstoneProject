"""Deterministic tuning of hard-filter thresholds on labelled posts.

The bot label is the only labelled outcome available, so the objective is the
F1 score of "hard filter removes this post" against ``label == 1`` (bot). The
duplicate cosine threshold ``theta`` is deliberately not tuned because bot
labels do not identify which post pairs are duplicates.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from ..config import FilteringConfig
from .bot_model import resolve_bot_labels
from .hard_filter import account_age_days


def _candidate_values(values: Sequence[float], current: float) -> list[float]:
    return sorted({float(value) for value in values} | {float(current)})


def _metrics(y_true: np.ndarray, predicted: np.ndarray) -> dict[str, float | int]:
    tp = int(np.sum(predicted & y_true))
    fp = int(np.sum(predicted & ~y_true))
    fn = int(np.sum(~predicted & y_true))
    tn = int(np.sum(~predicted & ~y_true))
    precision = tp / (tp + fp) if (tp + fp) else 0.0
    recall = tp / (tp + fn) if (tp + fn) else 0.0
    specificity = tn / (tn + fp) if (tn + fp) else 0.0
    f1 = 2 * tp / (2 * tp + fp + fn) if (2 * tp + fp + fn) else 0.0
    return {
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "tn": tn,
        "f1": float(f1),
        "precision": float(precision),
        "recall": float(recall),
        "specificity": float(specificity),
    }


def _threshold_rank(
    metrics: dict[str, float | int],
    *,
    tau_age: float,
    tau_f: int,
    tau_karma: int,
    current: dict[str, float],
) -> tuple[float, float, float, float, float]:
    age_scale = max(float(current["tau_age_days"]), 1.0)
    followers_scale = max(float(current["tau_followers"]), 1.0)
    karma_scale = max(float(current["tau_karma"]), 1.0)
    distance = (
        abs(tau_age - float(current["tau_age_days"])) / age_scale
        + abs(tau_f - float(current["tau_followers"])) / followers_scale
        + abs(tau_karma - float(current["tau_karma"])) / karma_scale
    )
    return (
        float(metrics["f1"]),
        float(metrics["precision"]),
        float(metrics["specificity"]),
        float(metrics["recall"]),
        -distance,
    )


def tune_hard_filter_thresholds(
    posts: pd.DataFrame,
    labels: pd.DataFrame,
    filtering: FilteringConfig,
) -> dict[str, Any]:
    """Select ``tau_age_days``, ``tau_followers`` and ``tau_karma`` on labels.

    Rows are matched by ``post_id``; missing or disagreeing annotator labels
    are excluded exactly as in bot model fitting. Candidate grids always
    include the configured starting values, so tuning can never pick a lower
    F1 than the configured baseline. Ties prefer higher precision, then
    specificity, then recall, then values closest to the configured starting
    values, with deterministic grid ordering as the final tie-break.
    """
    required = {"post_id", "timestamp_utc", "account_created_utc"}
    missing = required - set(posts.columns)
    if missing:
        raise ValueError(f"posts are missing columns: {sorted(missing)}")
    if "post_id" not in labels.columns:
        raise ValueError("labels are missing column: post_id")

    label_values, annotator_kappa = resolve_bot_labels(labels.copy())
    label_frame = pd.DataFrame(
        {
            "post_id": labels["post_id"].astype(str),
            "_label": label_values.to_numpy(),
        }
    )
    if label_frame["post_id"].duplicated().any():
        raise ValueError("labels contain duplicate post_id values")
    frame = posts.copy()
    frame["post_id"] = frame["post_id"].astype(str)
    if frame["post_id"].duplicated().any():
        raise ValueError("posts contain duplicate post_id values")
    merged = frame.merge(label_frame, on="post_id", how="inner", validate="one_to_one")
    merged = merged[merged["_label"].notna()].reset_index(drop=True)
    if len(merged) < 4:
        raise ValueError("threshold tuning needs at least 4 labelled rows matched to posts")
    y_true = merged["_label"].astype(int).to_numpy() == 1
    if len(np.unique(y_true)) < 2:
        raise ValueError("threshold tuning needs both bot and non-bot labelled examples")

    ages = account_age_days(merged).astype(float).to_numpy()
    platform = (
        merged["platform"].astype(str).str.lower()
        if "platform" in merged.columns
        else pd.Series("", index=merged.index)
    )
    source_type = (
        merged["source_type"].astype(str).str.lower()
        if "source_type" in merged.columns
        else pd.Series("", index=merged.index)
    )
    is_reddit = platform.eq("reddit").to_numpy()
    followers = (
        pd.to_numeric(merged["followers"], errors="coerce").astype(float)
        if "followers" in merged.columns
        else pd.Series(np.nan, index=merged.index, dtype=float)
    )
    karma = (
        pd.to_numeric(merged["karma"], errors="coerce").astype(float)
        if "karma" in merged.columns
        else pd.Series(np.nan, index=merged.index, dtype=float)
    )
    use_karma = (is_reddit | (followers.isna() & karma.notna())).to_numpy()
    audience = karma.where(use_karma, followers).astype(float).to_numpy()
    not_news = source_type.ne("news").to_numpy()
    age_known = np.isfinite(ages)
    audience_known = np.isfinite(audience)

    current = {
        "tau_age_days": float(filtering.tau_age_days),
        "tau_followers": float(filtering.tau_followers),
        "tau_karma": float(filtering.tau_karma),
    }
    age_grid = _candidate_values(filtering.tau_age_grid, current["tau_age_days"])
    followers_grid = [int(value) for value in _candidate_values(
        filtering.tau_followers_grid, current["tau_followers"]
    )]
    karma_grid = [int(value) for value in _candidate_values(
        filtering.tau_karma_grid, current["tau_karma"]
    )]

    best: dict[str, Any] | None = None
    best_rank: tuple[float, float, float, float, float] | None = None
    configured_metrics: dict[str, float | int] | None = None
    n_candidates = 0
    for tau_age in age_grid:
        young = age_known & (ages < float(tau_age)) & not_news
        for tau_f in followers_grid:
            for tau_karma in karma_grid:
                threshold = np.where(use_karma, float(tau_karma), float(tau_f))
                low_audience = audience_known & (audience < threshold)
                predicted = young & low_audience
                metrics = _metrics(y_true, predicted)
                n_candidates += 1
                if (
                    tau_age == current["tau_age_days"]
                    and tau_f == current["tau_followers"]
                    and tau_karma == current["tau_karma"]
                ):
                    configured_metrics = metrics
                rank = _threshold_rank(
                    metrics,
                    tau_age=tau_age,
                    tau_f=tau_f,
                    tau_karma=tau_karma,
                    current=current,
                )
                if best_rank is None or rank > best_rank:
                    best_rank = rank
                    best = {
                        "tau_age_days": float(tau_age),
                        "tau_followers": int(tau_f),
                        "tau_karma": int(tau_karma),
                        "metrics": metrics,
                    }
    assert best is not None and configured_metrics is not None
    selected = {
        "tau_age_days": best["tau_age_days"],
        "tau_followers": best["tau_followers"],
        "tau_karma": best["tau_karma"],
    }
    return {
        "objective": (
            "maximize F1 of hard-filtered posts (kappa=0) against bot label=1 on "
            "labelled rows; ties prefer precision, specificity, recall, then values "
            "closest to configured starting values"
        ),
        "tuned": True,
        "n_labelled": int(len(merged)),
        "n_positive": int(y_true.sum()),
        "n_negative": int((~y_true).sum()),
        "annotator_cohen_kappa": annotator_kappa,
        "selected": selected,
        "configured": {
            "tau_age_days": filtering.tau_age_days,
            "tau_followers": filtering.tau_followers,
            "tau_karma": filtering.tau_karma,
        },
        "changed": selected
        != {
            "tau_age_days": float(filtering.tau_age_days),
            "tau_followers": int(filtering.tau_followers),
            "tau_karma": int(filtering.tau_karma),
        },
        "metrics": best["metrics"],
        "configured_metrics": configured_metrics,
        "grids": {
            "tau_age_days": age_grid,
            "tau_followers": followers_grid,
            "tau_karma": karma_grid,
        },
        "n_candidates": n_candidates,
        "theta": {
            "value": filtering.duplicate_cosine_threshold,
            "tuned": False,
            "reason": (
                "no duplicate-pair annotation exists; bot labels cannot identify "
                "which posts are near-duplicates, so theta stays at the configured value"
            ),
        },
    }


def write_filter_tuning(result: dict[str, Any], path: Path) -> Path:
    """Write threshold tuning provenance as deterministic JSON."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(result, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return path
