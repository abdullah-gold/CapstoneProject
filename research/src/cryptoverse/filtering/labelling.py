"""Bot-labelling sample export and label file loading."""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from .bot_model import BOT_FEATURE_COLUMNS, extract_bot_features

BOT_LABEL_EXPORT_COLUMNS = [
    "post_id",
    "timestamp_utc",
    "source_type",
    "platform",
    "coin",
    "author_id",
    "text",
    "account_age_days",
    "followers",
    "karma",
    "following",
    "follower_following_ratio",
    "posts_per_hour",
    "link_count",
    "cashtag_count",
    "promo_count",
    "annotator_1",
    "annotator_2",
]


def export_bot_label_sample(
    posts: pd.DataFrame,
    output_path: Path,
    *,
    sample_size: int = 1000,
    seed: int = 42,
) -> pd.DataFrame:
    """Export a deterministic sample of raw posts with blank annotator columns."""
    if sample_size <= 0:
        raise ValueError("sample_size must be positive")
    if posts.empty:
        raise ValueError("no raw posts available to export for labelling")
    if "post_id" not in posts.columns:
        raise ValueError("posts are missing column: post_id")

    frame = posts.reset_index(drop=True).copy()
    features = extract_bot_features(frame)
    for column in BOT_FEATURE_COLUMNS:
        if column not in frame.columns:
            frame[column] = features[column]

    if len(frame) > sample_size:
        frame = frame.sample(n=sample_size, random_state=seed)
    frame = frame.sort_values(["post_id"]).reset_index(drop=True)

    export = pd.DataFrame(index=frame.index)
    for column in BOT_LABEL_EXPORT_COLUMNS:
        if column in {"annotator_1", "annotator_2"}:
            export[column] = pd.Series([None] * len(frame), dtype="object")
        elif column in frame.columns:
            export[column] = frame[column]
        else:
            export[column] = None
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    export.to_csv(output_path, index=False)
    return export


def load_bot_labels(path: Path) -> pd.DataFrame:
    """Load bot labels CSV and check that required annotation columns exist."""
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(
            f"bot labels file not found: {path}; export a sample with the export-labels stage first"
        )
    labels = pd.read_csv(path)
    if "post_id" not in labels.columns:
        raise ValueError("bot labels file must contain a post_id column")
    if "label" not in labels.columns and not {"annotator_1", "annotator_2"} <= set(labels.columns):
        raise ValueError(
            "bot labels file must contain label or both annotator_1 and annotator_2 columns"
        )
    return labels


def prepare_bot_training_data(labels: pd.DataFrame, raw_posts: pd.DataFrame) -> pd.DataFrame:
    """Join annotation labels with features computed from the matching raw posts."""
    if "post_id" not in labels.columns:
        raise ValueError("labels are missing column: post_id")
    if "post_id" not in raw_posts.columns:
        raise ValueError("raw posts are missing column: post_id")

    labels = labels.copy()
    labels["post_id"] = labels["post_id"].astype(str)
    features = extract_bot_features(raw_posts)
    features.insert(0, "post_id", raw_posts["post_id"].astype(str).to_numpy())
    overlapping = [column for column in BOT_FEATURE_COLUMNS if column in labels.columns]
    if overlapping:
        labels = labels.drop(columns=overlapping)
    return labels.merge(features, on="post_id", how="inner")
