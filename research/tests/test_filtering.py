from __future__ import annotations

import json
from datetime import timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from cryptoverse.filtering.bot_model import (
    BOT_FEATURE_COLUMNS,
    bot_probability,
    extract_bot_features,
    fit_bot_model,
    write_bot_metrics,
)
from cryptoverse.filtering.dedup import cluster_duplicates
from cryptoverse.filtering.hard_filter import account_age_days, hard_filter
from cryptoverse.filtering.labelling import (
    BOT_LABEL_EXPORT_COLUMNS,
    export_bot_label_sample,
    load_bot_labels,
    prepare_bot_training_data,
)
from cryptoverse.filtering.pipeline import filter_posts, raw_posts_frame
from cryptoverse.filtering.tuning import tune_hard_filter_thresholds
from tests.helpers import T0, load_default_config, make_raw_post


def test_reddit_filter_uses_age_and_karma_without_follower_field() -> None:
    posts = raw_posts_frame(
        [
            make_raw_post(
                "old-low-karma",
                account_created_utc=T0 - timedelta(days=30),
                karma=2,
                text="Bitcoin old account low karma",
            ),
            make_raw_post(
                "young-high-karma",
                account_created_utc=T0 - timedelta(days=2),
                karma=50,
                text="Bitcoin young account high karma",
            ),
            make_raw_post(
                "young-low-karma",
                account_created_utc=T0 - timedelta(days=2),
                karma=5,
                text="Bitcoin young account low karma",
            ),
            make_raw_post(
                "unknown-age",
                account_created_utc=None,
                karma=0,
                text="Bitcoin unknown age",
            ),
        ]
    )
    frame = posts.drop(columns=["followers", "following"])
    assert "followers" not in frame.columns
    kappa = hard_filter(frame, tau_age=7, tau_f=10, tau_karma=10)
    assert kappa.tolist() == [1, 1, 0, 1]
    ages = account_age_days(posts)
    assert ages.iloc[0] == pytest.approx(30.0)
    assert ages.iloc[2] == pytest.approx(2.0)


def test_hard_filter_x_news_and_boundary_rules() -> None:
    news = make_raw_post(
        "news-1",
        source_type="news",
        platform="rss",
        author_id="feed-a",
        account_created_utc=None,
        text="Bitcoin news item",
    )
    x_young_low = make_raw_post(
        "x-young-low",
        source_type="influencer",
        platform="x",
        author_id="alice",
        account_created_utc=T0 - timedelta(days=2),
        followers=5,
        text="BTC update",
    )
    x_young_high = make_raw_post(
        "x-young-high",
        source_type="influencer",
        platform="x",
        author_id="bob",
        account_created_utc=T0 - timedelta(days=2),
        followers=50,
        text="BTC update",
    )
    x_old_low = make_raw_post(
        "x-old-low",
        source_type="influencer",
        platform="x",
        author_id="carol",
        account_created_utc=T0 - timedelta(days=7),
        followers=0,
        text="BTC update",
    )
    frame = raw_posts_frame([news, x_young_low, x_young_high, x_old_low])
    kappa = hard_filter(frame, tau_age=7, tau_f=10, tau_karma=10)
    # Exactly at tau_age is not "young", so it passes.
    assert kappa.tolist() == [1, 0, 1, 1]


def test_hard_filter_rejects_naive_timestamps() -> None:
    frame = raw_posts_frame(
        [make_raw_post("naive", account_created_utc=T0 - timedelta(days=1), karma=1)]
    )
    frame["timestamp_utc"] = frame["timestamp_utc"].dt.tz_localize(None)
    with pytest.raises(ValueError, match="timezone-aware"):
        hard_filter(frame, tau_age=7, tau_f=10, tau_karma=10)


def test_novelty_sums_to_one_per_cluster_and_groups_by_stream_and_coin() -> None:
    duplicate_text = "Bitcoin exchange reserves fall to a new multi-year low"
    posts = pd.DataFrame(
        {
            "post_id": ["a", "b", "c", "d", "e", "f"],
            "source_type": ["news", "news", "news", "news", "crowd", "news"],
            "coin": ["BTC", "BTC", "BTC", "BTC", "BTC", "ETH"],
            "text": [
                duplicate_text,
                duplicate_text,
                duplicate_text,
                "Ethereum staking yields move higher after protocol update",
                duplicate_text,
                duplicate_text,
            ],
        }
    ).set_index("post_id")
    result = cluster_duplicates(posts, theta=0.85)
    assert list(result.columns) == ["cluster_id", "cluster_size", "novelty"]
    # a, b, c are one cluster; d is distinct; e is crowd; f is ETH.
    assert result.loc[["a", "b", "c"], "cluster_id"].nunique() == 1
    assert result.loc[["a", "b", "c"], "cluster_size"].tolist() == [3, 3, 3]
    assert result.loc[["a", "b", "c"], "novelty"].sum() == pytest.approx(1.0)
    assert result.loc["d", "cluster_size"] == 1
    assert result.loc["e", "cluster_size"] == 1
    assert result.loc["f", "cluster_size"] == 1
    assert len(set(result["cluster_id"])) == 4
    with pytest.raises(ValueError, match="theta"):
        cluster_duplicates(posts, theta=0.0)


def test_bot_feature_extraction_is_causal_and_uses_documented_features() -> None:
    posts = [
        make_raw_post(
            "p1",
            timestamp_utc=T0,
            source_type="influencer",
            platform="x",
            author_id="a",
            text="Check https://example.com and www.example.org $BTC guaranteed airdrop",
            account_created_utc=T0 - timedelta(days=10),
            followers=100,
            following=25,
        ),
        make_raw_post(
            "p2",
            timestamp_utc=T0 + timedelta(hours=1),
            source_type="influencer",
            platform="x",
            author_id="a",
            text="Second $ETH post",
            account_created_utc=T0 - timedelta(days=10),
            followers=100,
            following=25,
        ),
        make_raw_post(
            "p3",
            timestamp_utc=T0 + timedelta(hours=2),
            source_type="influencer",
            platform="x",
            author_id="a",
            text="Third $SOL post https://example.net",
            account_created_utc=T0 - timedelta(days=10),
            followers=100,
            following=25,
        ),
    ]
    frame = raw_posts_frame(posts)
    features = extract_bot_features(frame)
    assert list(features.columns) == list(BOT_FEATURE_COLUMNS)
    assert features.loc[0, "account_age_days"] == pytest.approx(10.0)
    assert features.loc[0, "followers"] == 100
    assert features.loc[0, "follower_following_ratio"] == pytest.approx(4.0)
    assert features.loc[0, "link_count"] == 2
    assert features.loc[0, "cashtag_count"] == 1
    assert features.loc[0, "promo_count"] == 2
    assert features.loc[0, "posts_per_hour"] == pytest.approx(1 / 24)
    assert features.loc[2, "posts_per_hour"] == pytest.approx(3 / 24)

    future = raw_posts_frame(
        [
            *posts,
            make_raw_post(
                "p4",
                timestamp_utc=T0 + timedelta(hours=3),
                source_type="influencer",
                platform="x",
                author_id="a",
                text="Future post",
                account_created_utc=T0 - timedelta(days=10),
                followers=100,
                following=25,
            ),
        ]
    )
    with_future = extract_bot_features(future)
    assert with_future.loc[0, "posts_per_hour"] == pytest.approx(features.loc[0, "posts_per_hour"])
    assert with_future.loc[2, "posts_per_hour"] == pytest.approx(features.loc[2, "posts_per_hour"])

    reddit = raw_posts_frame(
        [
            make_raw_post(
                "r1",
                karma=42,
                account_created_utc=T0 - timedelta(days=3),
                text="Reddit post",
            )
        ]
    )
    reddit_features = extract_bot_features(reddit)
    assert reddit_features.loc[0, "followers"] == 42
    assert np.isnan(reddit_features.loc[0, "follower_following_ratio"])


def test_bot_model_metrics_selection_and_probabilities() -> None:
    rows = []
    for index in range(10):
        rows.append(
            {
                "post_id": f"bot-{index}",
                "label": 1,
                "account_age_days": 1.0,
                "followers": 2.0,
                "follower_following_ratio": 0.1,
                "posts_per_hour": 5.0,
                "link_count": 2.0,
                "cashtag_count": 3.0,
                "promo_count": 4.0,
                "annotator_1": 1,
                "annotator_2": 1,
            }
        )
    for index in range(10):
        rows.append(
            {
                "post_id": f"human-{index}",
                "label": 0,
                "account_age_days": 900.0,
                "followers": 5000.0,
                "follower_following_ratio": 8.0,
                "posts_per_hour": 0.05,
                "link_count": 0.0,
                "cashtag_count": 0.0,
                "promo_count": 0.0,
                "annotator_1": 0,
                "annotator_2": 0,
            }
        )
    rows[0]["annotator_2"] = 0  # one annotator disagreement -> kappa < 1
    labelled = pd.DataFrame(rows)
    model = fit_bot_model(labelled, list(BOT_FEATURE_COLUMNS), seed=7)
    metrics = model.metrics
    assert metrics["n_labelled"] == 20
    assert metrics["n_train"] == 16
    assert metrics["n_test"] == 4
    assert metrics["selected"] in {"logistic_regression", "random_forest"}
    assert metrics["annotator_cohen_kappa"] is not None
    assert -1.0 <= metrics["annotator_cohen_kappa"] <= 1.0
    for key in ("logistic_regression", "random_forest"):
        assert {"precision", "recall", "f1", "accuracy", "roc_auc"} <= set(metrics[key])
        assert 0.0 <= metrics[key]["f1"] <= 1.0
    best_other = (
        metrics["random_forest"]
        if metrics["selected"] == "logistic_regression"
        else metrics["logistic_regression"]
    )
    assert metrics[metrics["selected"]]["f1"] >= best_other["f1"]

    predict_frame = labelled[["post_id", *BOT_FEATURE_COLUMNS]]
    probabilities = bot_probability(model, predict_frame)
    assert len(probabilities) == 20
    assert probabilities.between(0, 1).all()
    assert probabilities.iloc[:10].mean() > probabilities.iloc[10:].mean()

    with pytest.raises(ValueError, match="both bot and non-bot"):
        fit_bot_model(labelled.assign(label=1), list(BOT_FEATURE_COLUMNS))


def test_tune_hard_filter_thresholds_from_labelled_sample() -> None:
    # Clearly synthetic fixture: configured thresholds make false positives, so
    # tuning should select the labelled optimum and leave theta untouched.
    posts = raw_posts_frame(
        [
            make_raw_post(
                "x-bot",
                source_type="influencer",
                platform="x",
                account_created_utc=T0 - timedelta(days=1),
                followers=25,
            ),
            make_raw_post(
                "x-human",
                source_type="influencer",
                platform="x",
                account_created_utc=T0 - timedelta(days=2),
                followers=50,
            ),
            make_raw_post(
                "r-bot",
                source_type="crowd",
                platform="reddit",
                account_created_utc=T0 - timedelta(days=1),
                karma=30,
            ),
            make_raw_post(
                "r-human",
                source_type="crowd",
                platform="reddit",
                account_created_utc=T0 - timedelta(days=2),
                karma=45,
            ),
            make_raw_post(
                "news-human",
                source_type="news",
                platform="rss",
                account_created_utc=T0 - timedelta(hours=1),
                author_id="feed-a",
            ),
        ]
    )
    labels = pd.DataFrame(
        {
            "post_id": ["x-bot", "x-human", "r-bot", "r-human", "news-human"],
            "label": [1, 0, 1, 0, 0],
        }
    )
    config = load_default_config()
    filtering = config.filtering.model_copy(
        update={
            "tau_age_days": 7.0,
            "tau_followers": 100,
            "tau_karma": 60,
            "tau_age_grid": [3.0, 7.0],
            "tau_followers_grid": [20, 40, 80],
            "tau_karma_grid": [20, 40],
        }
    )
    result = tune_hard_filter_thresholds(posts, labels, filtering)
    assert result["tuned"] is True
    assert result["selected"] == {
        "tau_age_days": 7.0,
        "tau_followers": 40,
        "tau_karma": 40,
    }
    assert result["configured"] == {
        "tau_age_days": 7.0,
        "tau_followers": 100,
        "tau_karma": 60,
    }
    assert result["changed"] is True
    assert result["metrics"]["f1"] == pytest.approx(1.0)
    assert result["configured_metrics"]["f1"] < 1.0
    assert result["theta"] == {
        "value": 0.85,
        "tuned": False,
        "reason": (
            "no duplicate-pair annotation exists; bot labels cannot identify "
            "which posts are near-duplicates, so theta stays at the configured value"
        ),
    }
    assert tune_hard_filter_thresholds(posts, labels, filtering) == result

    with pytest.raises(ValueError, match="both bot and non-bot"):
        tune_hard_filter_thresholds(
            posts,
            labels.assign(label=[1, 1, 1, 1, 1]),
            filtering,
        )

    tuned_config = config.model_copy(update={"filtering": filtering})
    filtered, _, metrics = filter_posts(posts, tuned_config, labels)
    assert metrics["threshold_tuning"]["selected"] == result["selected"]
    # x-bot and r-bot are hard-filtered; the two human accounts and news stay.
    assert dict(zip(filtered["post_id"], filtered["kappa"], strict=True)) == {
        "x-bot": 0,
        "x-human": 1,
        "r-bot": 0,
        "r-human": 1,
        "news-human": 1,
    }


def test_write_bot_metrics_sanitizes_non_finite_values(tmp_path: Path) -> None:
    metrics_path = tmp_path / "bot_metrics.json"
    write_bot_metrics(
        {"model": {"f1": 0.8, "roc_auc": float("nan")}, "n": np.int64(12), "ok": np.bool_(True)},
        metrics_path,
    )
    payload = json.loads(metrics_path.read_text(encoding="utf-8"))
    assert payload["model"]["f1"] == 0.8
    assert payload["model"]["roc_auc"] is None
    assert payload["n"] == 12
    assert payload["ok"] is True


def test_label_export_load_and_prepare_training_data(tmp_path: Path) -> None:
    posts = raw_posts_frame(
        [
            make_raw_post(
                f"post-{index:02d}",
                timestamp_utc=T0 + timedelta(hours=index),
                source_type="crowd",
                platform="reddit",
                author_id=f"author-{index}",
                account_created_utc=T0 - timedelta(days=index + 1),
                karma=10 + index,
                subreddit="Bitcoin",
                text=f"Bitcoin synthetic post {index} https://example.com/{index} $BTC",
            )
            for index in range(8)
        ]
    )
    export_path = tmp_path / "labels" / "sample.csv"
    exported = export_bot_label_sample(posts, export_path, sample_size=6, seed=42)
    assert len(exported) == 6
    assert list(exported.columns) == BOT_LABEL_EXPORT_COLUMNS
    assert exported["post_id"].is_unique
    assert exported["annotator_1"].isna().all()
    assert exported["annotator_2"].isna().all()
    assert export_path.exists()
    first_bytes = export_path.read_bytes()
    export_bot_label_sample(posts, export_path, sample_size=6, seed=42)
    assert export_path.read_bytes() == first_bytes

    with pytest.raises(FileNotFoundError, match="bot labels file not found"):
        load_bot_labels(tmp_path / "missing.csv")

    invalid_path = tmp_path / "invalid.csv"
    pd.DataFrame({"post_id": ["post-00"]}).to_csv(invalid_path, index=False)
    with pytest.raises(ValueError, match="label"):
        load_bot_labels(invalid_path)

    labels = pd.DataFrame(
        {
            "post_id": exported["post_id"].iloc[:5],
            "label": [1, 0, 1, 0, 0],
        }
    )
    labels_path = tmp_path / "bot_labels.csv"
    labels.to_csv(labels_path, index=False)
    loaded = load_bot_labels(labels_path)
    training = prepare_bot_training_data(loaded, posts)
    assert len(training) == 5
    assert set(BOT_FEATURE_COLUMNS) <= set(training.columns)
    assert training["post_id"].is_unique
    assert training["label"].tolist() == [1, 0, 1, 0, 0]
    expected_audience = [int(post_id.split("-")[1]) + 10 for post_id in training["post_id"]]
    assert training["followers"].tolist() == expected_audience
