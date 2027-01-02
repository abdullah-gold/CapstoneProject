"""Bot probability model and account/text feature extraction.

Both Logistic Regression and Random Forest are trained on the labelled sample;
the held-out metrics for both are recorded and the better held-out F1 model is
used for prediction. All fitting is limited to the rows passed in, so callers
can fit separately inside each walk-forward training fold.
"""

from __future__ import annotations

import json
import re
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, cohen_kappa_score, precision_recall_fscore_support, roc_auc_score
from sklearn.model_selection import train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from .hard_filter import as_utc_series

BOT_FEATURE_COLUMNS = (
    "account_age_days",
    "followers",
    "follower_following_ratio",
    "posts_per_hour",
    "link_count",
    "cashtag_count",
    "promo_count",
)

URL_RE = re.compile(r"(?:https?://|www\.)\S+", flags=re.IGNORECASE)
CASHTAG_RE = re.compile(r"(?<![A-Za-z0-9_])\$[A-Za-z][A-Za-z0-9]{0,9}\b")

# Transparent, documented promotional phrases used by the bot text features.
PROMO_PHRASES = (
    "100x",
    "1000x",
    "airdrop",
    "click here",
    "dm me",
    "free signals",
    "giveaway",
    "guaranteed",
    "join now",
    "join our",
    "limited offer",
    "presale",
    "promo code",
    "pump",
    "referral",
    "risk free",
    "risk-free",
    "sign up",
    "telegram",
    "whatsapp",
)
_PROMO_RE = re.compile(
    "|".join(rf"\b{re.escape(phrase)}\b" for phrase in sorted(PROMO_PHRASES, key=len, reverse=True)),
    flags=re.IGNORECASE,
)


def _posts_per_hour(frame: pd.DataFrame) -> pd.Series:
    """Causal count of an author's posts in the trailing 24h, divided by 24."""
    values = pd.Series(1.0 / 24.0, index=frame.index, dtype=float)
    if frame.empty or "timestamp_utc" not in frame.columns or "author_id" not in frame.columns:
        return values
    timestamps = as_utc_series(frame["timestamp_utc"])
    authors = frame["author_id"].fillna("").astype(str)
    for _, group in frame.groupby(authors, sort=False):
        indices = list(group.index)
        indices.sort(key=lambda idx: (pd.isna(timestamps.loc[idx]), timestamps.loc[idx]))
        window: deque[pd.Timestamp] = deque()
        for idx in indices:
            current = timestamps.loc[idx]
            if pd.isna(current):
                values.loc[idx] = 1.0 / 24.0
                continue
            while window and (current - window[0]) > pd.Timedelta(hours=24):
                window.popleft()
            window.append(current)
            values.loc[idx] = len(window) / 24.0
    return values


def extract_bot_features(posts: pd.DataFrame) -> pd.DataFrame:
    """Extract numeric account and text features without looking at the future."""
    features = pd.DataFrame(index=posts.index)

    if {"timestamp_utc", "account_created_utc"} <= set(posts.columns):
        timestamps = as_utc_series(posts["timestamp_utc"])
        created = as_utc_series(posts["account_created_utc"])
        features["account_age_days"] = (timestamps - created).dt.total_seconds() / 86_400.0
    else:
        features["account_age_days"] = np.nan

    followers = (
        pd.to_numeric(posts["followers"], errors="coerce").astype(float)
        if "followers" in posts.columns
        else pd.Series(np.nan, index=posts.index, dtype=float)
    )
    karma = (
        pd.to_numeric(posts["karma"], errors="coerce").astype(float)
        if "karma" in posts.columns
        else pd.Series(np.nan, index=posts.index, dtype=float)
    )
    audience = followers.where(followers.notna(), karma)
    features["followers"] = audience

    following = (
        pd.to_numeric(posts["following"], errors="coerce").astype(float)
        if "following" in posts.columns
        else pd.Series(np.nan, index=posts.index, dtype=float)
    )
    ratio = pd.Series(np.nan, index=posts.index, dtype=float)
    positive_following = following.notna() & (following > 0)
    ratio.loc[positive_following] = (
        audience.loc[positive_following] / following.loc[positive_following]
    )
    zero_following = following.notna() & (following == 0)
    ratio.loc[zero_following] = audience.loc[zero_following]
    features["follower_following_ratio"] = ratio

    features["posts_per_hour"] = _posts_per_hour(posts)

    if "text" in posts.columns:
        texts = posts["text"].fillna("").astype(str)
    else:
        texts = pd.Series("", index=posts.index, dtype=object)
    features["link_count"] = texts.map(lambda value: len(URL_RE.findall(value))).astype(float)
    features["cashtag_count"] = texts.map(lambda value: len(CASHTAG_RE.findall(value))).astype(float)
    features["promo_count"] = texts.map(lambda value: len(_PROMO_RE.findall(value))).astype(float)
    return features[list(BOT_FEATURE_COLUMNS)].astype(float)


def resolve_bot_labels(labelled: pd.DataFrame) -> tuple[pd.Series, float | None]:
    has_annotators = {"annotator_1", "annotator_2"} <= set(labelled.columns)
    labels: pd.Series | None = None
    if "label" in labelled.columns:
        candidate = pd.to_numeric(labelled["label"], errors="coerce")
        invalid = candidate.notna() & ~candidate.isin([0, 1])
        if invalid.any():
            raise ValueError("label values must be 0 or 1")
        if candidate.notna().any() or not has_annotators:
            labels = candidate

    if has_annotators:
        a1 = pd.to_numeric(labelled["annotator_1"], errors="coerce")
        a2 = pd.to_numeric(labelled["annotator_2"], errors="coerce")
        valid_values = (a1.notna() & ~a1.isin([0, 1])) | (a2.notna() & ~a2.isin([0, 1]))
        if valid_values.any():
            raise ValueError("annotator labels must be 0 or 1")
        both = a1.notna() & a2.notna()
        kappa = None
        if both.any():
            if pd.concat([a1[both], a2[both]]).nunique() >= 2:
                kappa = float(cohen_kappa_score(a1[both], a2[both]))
            else:
                kappa = 1.0
        if labels is None:
            consensus = pd.Series(np.nan, index=labelled.index, dtype=float)
            agree = both & (a1 == a2)
            consensus.loc[agree] = a1.loc[agree]
            labels = consensus
        return labels, kappa

    if labels is not None:
        return labels, None
    raise ValueError("labelled data needs a label column or annotator_1/annotator_2 columns")


def _positive_proba(pipeline: Pipeline, features: pd.DataFrame) -> np.ndarray:
    model = pipeline.named_steps["model"]
    classes = list(model.classes_)
    if 1 not in classes:
        return np.zeros(len(features), dtype=float)
    positive_index = classes.index(1)
    probabilities = pipeline.predict_proba(features)
    return probabilities[:, positive_index].astype(float)


@dataclass
class BotModel:
    feature_names: tuple[str, ...]
    logistic: Pipeline
    random_forest: Pipeline
    selected: str
    metrics: dict[str, Any]

    def predict_proba(self, posts: pd.DataFrame) -> np.ndarray:
        features = _ensure_feature_columns(posts, self.feature_names)
        pipeline = self.logistic if self.selected == "logistic_regression" else self.random_forest
        return _positive_proba(pipeline, features)


def _ensure_feature_columns(posts: pd.DataFrame, feature_names: tuple[str, ...]) -> pd.DataFrame:
    if all(name in posts.columns for name in feature_names):
        frame = posts[list(feature_names)].apply(pd.to_numeric, errors="coerce").astype(float)
    else:
        extracted = extract_bot_features(posts)
        missing = [name for name in feature_names if name not in extracted.columns]
        if missing:
            raise ValueError(f"cannot build bot features: {missing}")
        frame = extracted[list(feature_names)]
    return frame


def _binary_metrics(y_true: np.ndarray, y_pred: np.ndarray, y_score: np.ndarray) -> dict[str, float]:
    precision, recall, f1, _ = precision_recall_fscore_support(
        y_true, y_pred, average="binary", zero_division=0
    )
    metrics = {
        "precision": float(precision),
        "recall": float(recall),
        "f1": float(f1),
        "accuracy": float(accuracy_score(y_true, y_pred)),
    }
    if len(np.unique(y_true)) == 2:
        metrics["roc_auc"] = float(roc_auc_score(y_true, y_score))
    else:
        metrics["roc_auc"] = float("nan")
    return metrics


def fit_bot_model(
    labelled: pd.DataFrame,
    features: list[str],
    *,
    seed: int = 42,
    test_size: float = 0.2,
) -> BotModel:
    """Fit Logistic Regression and Random Forest on labelled data.

    Rows with missing/disagreeing labels are excluded. Both models are scored
    on the same held-out split and the better held-out F1 is selected.
    """
    if not features:
        raise ValueError("features must contain at least one feature name")
    if not 0.0 < float(test_size) < 1.0:
        raise ValueError("test_size must be in (0, 1)")
    frame = labelled.copy()
    labels, annotator_kappa = resolve_bot_labels(frame)

    missing = [name for name in features if name not in frame.columns]
    if missing:
        extracted = extract_bot_features(frame)
        for name in features:
            if name not in frame.columns and name in extracted.columns:
                frame[name] = extracted[name]
    still_missing = [name for name in features if name not in frame.columns]
    if still_missing:
        raise ValueError(f"labelled data is missing feature columns: {still_missing}")

    valid = labels.notna()
    frame = frame.loc[valid].copy()
    y = labels.loc[valid].astype(int).to_numpy()
    if len(y) < 4:
        raise ValueError("bot model needs at least 4 labelled rows")
    if len(np.unique(y)) < 2:
        raise ValueError("bot model needs both bot and non-bot labelled examples")
    X = frame[list(features)].apply(pd.to_numeric, errors="coerce").astype(float)

    class_counts = np.bincount(y, minlength=2)
    n_test = max(1, int(np.ceil(float(test_size) * len(y))))
    stratify = y if class_counts.min() >= 2 and n_test >= int((class_counts > 0).sum()) else None
    X_train, X_test, y_train, y_test = train_test_split(
        X,
        y,
        test_size=test_size,
        random_state=seed,
        stratify=stratify,
    )

    logistic = Pipeline(
        [
            ("imputer", SimpleImputer(strategy="median", keep_empty_features=True)),
            ("scaler", StandardScaler()),
            (
                "model",
                LogisticRegression(max_iter=1000, random_state=seed, solver="lbfgs"),
            ),
        ]
    )
    random_forest = Pipeline(
        [
            ("imputer", SimpleImputer(strategy="median", keep_empty_features=True)),
            (
                "model",
                RandomForestClassifier(
                    n_estimators=200,
                    max_depth=8,
                    random_state=seed,
                    n_jobs=1,
                ),
            ),
        ]
    )
    logistic.fit(X_train, y_train)
    random_forest.fit(X_train, y_train)

    logistic_probs = _positive_proba(logistic, X_test)
    forest_probs = _positive_proba(random_forest, X_test)
    logistic_metrics = _binary_metrics(y_test, (logistic_probs >= 0.5).astype(int), logistic_probs)
    forest_metrics = _binary_metrics(y_test, (forest_probs >= 0.5).astype(int), forest_probs)
    if forest_metrics["f1"] > logistic_metrics["f1"]:
        selected = "random_forest"
    else:
        selected = "logistic_regression"

    metrics: dict[str, Any] = {
        "n_labelled": int(len(y)),
        "n_train": int(len(y_train)),
        "n_test": int(len(y_test)),
        "features": list(features),
        "annotator_cohen_kappa": annotator_kappa,
        "logistic_regression": logistic_metrics,
        "random_forest": forest_metrics,
        "selected": selected,
        "seed": int(seed),
    }
    return BotModel(
        feature_names=tuple(features),
        logistic=logistic,
        random_forest=random_forest,
        selected=selected,
        metrics=metrics,
    )


def bot_probability(model: BotModel, posts: pd.DataFrame) -> pd.Series:
    """Return predicted bot probability in [0, 1] for each post row."""
    if posts.empty:
        return pd.Series(dtype=float, index=posts.index, name="bot_prob")
    probabilities = np.clip(model.predict_proba(posts), 0.0, 1.0)
    return pd.Series(probabilities, index=posts.index, name="bot_prob")


def _json_safe(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    if isinstance(value, np.generic):
        value = value.item()
    if isinstance(value, float) and not np.isfinite(value):
        return None
    return value


def write_bot_metrics(metrics: dict[str, Any], path: Path) -> None:
    """Write bot filter metrics as JSON (non-finite values become null)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(_json_safe(metrics), indent=2, sort_keys=True) + "\n", encoding="utf-8")
