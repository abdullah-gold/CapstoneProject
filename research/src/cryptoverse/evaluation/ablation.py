"""CredSent-XGB ablation variants and post-level transforms."""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

ABLATION_VARIANTS = (
    "reference",
    "no_hard_filter",
    "uniform_weights",
    "no_influencer",
    "no_regime_interactions",
    "merged_streams",
    "no_confidence",
)

REGIME_INTERACTION_COLUMNS = (
    "S_news_x_bull",
    "S_news_x_bear",
    "S_news_x_high_vol",
    "S_crowd_x_bull",
    "S_crowd_x_bear",
    "S_crowd_x_high_vol",
)
MERGED_CROWD_COLUMNS = (
    "S_crowd",
    "dS_crowd",
    "D_crowd",
    "A_crowd",
    "missing_crowd",
    "S_crowd_x_bull",
    "S_crowd_x_bear",
    "S_crowd_x_high_vol",
)


@dataclass(frozen=True)
class AblationSpec:
    """Human-readable operational definition recorded in run metadata."""

    name: str
    description: str


ABLATION_SPECS: dict[str, AblationSpec] = {
    "reference": AblationSpec("reference", "full CredSent-XGB with setting-C features"),
    "no_hard_filter": AblationSpec(
        "no_hard_filter", "set kappa = 1 for all posts so hard-filtered posts receive weight"
    ),
    "uniform_weights": AblationSpec(
        "uniform_weights",
        "keep kappa=1 posts and duplicate collapse, neutralize trust/bot/novelty/confidence/"
        "engagement so w = 1 for every retained post",
    ),
    "no_influencer": AblationSpec(
        "no_influencer", "disable the influencer stream and drop I_influencer from setting C"
    ),
    "no_regime_interactions": AblationSpec(
        "no_regime_interactions", "drop all S x regime interaction feature columns"
    ),
    "merged_streams": AblationSpec(
        "merged_streams", "merge crowd posts into the news stream so setting C has one S stream"
    ),
    "no_confidence": AblationSpec(
        "no_confidence", "set FinBERT confidence c = 1 for every post in the credibility weight"
    ),
}


def variant_config_dict(variant: str | None) -> dict[str, object]:
    """Metadata describing what one ablation changes."""
    key = variant or "reference"
    if key not in ABLATION_SPECS:
        raise ValueError(f"unknown ablation variant: {variant}")
    spec = ABLATION_SPECS[key]
    return {"variant": spec.name, "description": spec.description}


def apply_post_ablation(merged: pd.DataFrame, variant: str | None) -> pd.DataFrame:
    """Apply a post-level ablation transform to merged raw/filtered/scored posts.

    Input rows are the merged output of ``merge_post_tables`` (all raw posts,
    with filter flags and scores). Variants only remove or reweight signals;
    no label is read.
    """
    if variant is None or variant == "reference":
        return merged
    if variant not in ABLATION_SPECS:
        raise ValueError(f"unknown ablation variant: {variant}")
    frame = merged.copy()
    if variant == "no_hard_filter":
        frame["kappa"] = 1
        return frame
    if variant == "no_confidence":
        frame["c"] = 1.0
        return frame
    if variant == "uniform_weights":
        if frame.empty:
            return frame
        keep = pd.to_numeric(frame["kappa"]).astype(int) == 1
        frame = frame.loc[keep].copy()
        if frame.empty:
            return frame
        frame["_ts_sort"] = pd.to_datetime(frame["timestamp_utc"], utc=True)
        frame = (
            frame.sort_values(["_ts_sort", "post_id"])
            .drop_duplicates("cluster_id", keep="first")
            .drop(columns="_ts_sort")
            .reset_index(drop=True)
        )
        frame["kappa"] = 1
        frame["trust"] = 1.0
        frame["bot_prob"] = 0.0
        frame["novelty"] = 1.0
        frame["c"] = 1.0
        frame["cluster_size"] = 1
        frame["engagement_collected_at_utc"] = None
        return frame
    if variant == "merged_streams":
        source = frame["source_type"].astype(str).str.lower()
        frame.loc[source == "crowd", "source_type"] = "news"
        return frame
    if variant == "no_influencer":
        return frame
    if variant == "no_regime_interactions":
        return frame
    raise ValueError(f"unknown ablation variant: {variant}")


def ablation_drop_columns(variant: str | None) -> list[str]:
    """Encoded design-matrix columns dropped for a variant."""
    if variant == "merged_streams":
        return list(MERGED_CROWD_COLUMNS)
    if variant == "no_regime_interactions":
        return list(REGIME_INTERACTION_COLUMNS)
    return []
