from __future__ import annotations

import math
from datetime import timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytest

from cryptoverse.config import SourceTrustConfig
from cryptoverse.filtering.pipeline import filter_posts, raw_posts_frame, write_filtered_posts
from cryptoverse.ingest.storage import append_raw_posts, read_raw_posts
from cryptoverse.schemas import ScoredPost
from cryptoverse.sentiment.finbert import FinBertError, FinBertScorer
from cryptoverse.sentiment.pipeline import SCORED_COLUMNS, score_posts, write_scored_posts
from cryptoverse.sentiment.weights import (
    credibility_weight,
    engagement_factor,
    resolve_trust,
)
from tests.helpers import T0, load_default_config, make_raw_post


def _trust_config() -> SourceTrustConfig:
    return SourceTrustConfig.model_validate(
        {
            "news_tiers": {"tier_1": 1.0, "tier_2": 0.7},
            "feeds": [
                {
                    "name": "feed-a",
                    "url": "https://feeds.example/a",
                    "tier": "tier_1",
                    "enabled": True,
                },
                {
                    "name": "feed-b",
                    "url": "https://feeds.example/b",
                    "tier": "tier_2",
                    "enabled": True,
                },
            ],
            "crowd": {"default": 0.4, "subreddits": {"Bitcoin": 0.6}},
            "influencer": {"default": 0.8},
        }
    )


def _scores_for_text(text: str) -> list[dict[str, Any]]:
    lower = text.lower()
    if "good" in lower or "surge" in lower:
        return [
            {"label": "positive", "score": 0.7},
            {"label": "neutral", "score": 0.2},
            {"label": "negative", "score": 0.1},
        ]
    if "bad" in lower or "sell" in lower:
        return [
            {"label": "positive", "score": 0.1},
            {"label": "neutral", "score": 0.2},
            {"label": "negative", "score": 0.7},
        ]
    return [
        {"label": "positive", "score": 0.2},
        {"label": "neutral", "score": 0.6},
        {"label": "negative", "score": 0.2},
    ]


class FakeFinBertPipeline:
    def __init__(self) -> None:
        self.calls: list[list[str]] = []

    def __call__(self, texts: list[str]) -> list[list[dict[str, Any]]]:
        self.calls.append(list(texts))
        return [_scores_for_text(text) for text in texts]


def test_finbert_batches_caches_by_post_id_and_handles_errors(tmp_path: Path) -> None:
    cache_path = tmp_path / "cache" / "finbert.parquet"
    pipeline = FakeFinBertPipeline()
    factory_calls: list[str] = []

    def factory(model_name: str) -> FakeFinBertPipeline:
        factory_calls.append(model_name)
        return pipeline

    scorer = FinBertScorer(
        "ProsusAI/finbert",
        batch_size=2,
        cache_path=cache_path,
        pipeline_factory=factory,
    )
    scores = scorer.score_texts(
        ["good news for Bitcoin", "bad news for Bitcoin", "neutral update"],
        post_ids=["p1", "p2", "p3"],
    )
    assert factory_calls == ["ProsusAI/finbert"]
    assert [len(call) for call in pipeline.calls] == [2, 1]
    assert scores.columns.tolist() == ["p_pos", "p_neu", "p_neg", "s", "c"]
    assert scores.loc[0, "s"] == pytest.approx(0.6)
    assert scores.loc[0, "c"] == pytest.approx(0.7)
    assert scores.loc[1, "s"] == pytest.approx(-0.6)
    assert scores.loc[2, "s"] == pytest.approx(0.0)
    assert scores.loc[2, "c"] == pytest.approx(0.6)
    assert cache_path.exists()
    cached = pd.read_parquet(cache_path)
    assert cached["post_id"].tolist() == ["p1", "p2", "p3"]
    assert cached["s"].tolist() == pytest.approx(scores["s"].tolist())

    def failing_factory(model_name: str) -> FakeFinBertPipeline:
        raise AssertionError("cached posts must not invoke the FinBERT pipeline")

    cached_scorer = FinBertScorer(
        "ProsusAI/finbert",
        batch_size=2,
        cache_path=cache_path,
        pipeline_factory=failing_factory,
    )
    cached_scores = cached_scorer.score_texts(
        ["good news for Bitcoin", "bad news for Bitcoin"], post_ids=["p1", "p2"]
    )
    assert cached_scores["s"].tolist() == pytest.approx([0.6, -0.6])

    second_pipeline = FakeFinBertPipeline()
    mixed_scorer = FinBertScorer(
        "ProsusAI/finbert",
        batch_size=2,
        cache_path=cache_path,
        pipeline_factory=lambda model_name: second_pipeline,
    )
    mixed = mixed_scorer.score_texts(
        ["bad news for Bitcoin", "brand new neutral text"], post_ids=["p2", "p4"]
    )
    assert second_pipeline.calls == [["brand new neutral text"]]
    assert mixed["s"].tolist() == pytest.approx([-0.6, 0.0])

    with pytest.raises(ValueError, match="empty text"):
        scorer.score_texts([""])
    with pytest.raises(ValueError, match="same length"):
        scorer.score_texts(["text"], post_ids=["p1", "p2"])

    def bad_pipeline(texts: list[str]) -> list[list[dict[str, Any]]]:
        return [[{"label": "mixed", "score": 0.5}] for _ in texts]
    bad_scorer = FinBertScorer(
        "ProsusAI/finbert",
        batch_size=2,
        pipeline_factory=lambda model_name: bad_pipeline,
    )
    with pytest.raises(FinBertError, match="unexpected FinBERT label"):
        bad_scorer.score_texts(["some text"], post_ids=["bad-1"])


def test_weight_zero_when_filtered() -> None:
    posts = pd.DataFrame(
        {
            "post_id": ["kept", "filtered"],
            "kappa": [1, 0],
            "trust": [1.0, 1.0],
            "bot_prob": [0.0, 0.0],
            "novelty": [1.0, 1.0],
            "c": [1.0, 1.0],
            "engagement_factor": [1.0, 1.0],
        }
    )
    weights = credibility_weight(posts)
    assert weights.iloc[0] > 0.0
    assert weights.iloc[1] == 0.0


def test_engagement_factor_and_weight_formula_zero_when_filtered() -> None:
    posts = pd.DataFrame(
        {
            "post_id": ["a", "b", "c"],
            "kappa": [1, 0, 1],
            "trust": [1.0, 0.7, 0.5],
            "bot_prob": [0.2, 0.0, 0.5],
            "novelty": [0.5, 1.0, 0.25],
            "c": [0.9, 0.8, 0.7],
            "engagement": [
                {"likes": 1, "reposts": 1, "replies": 1},
                {"likes": 100, "reposts": 0, "replies": 0},
                {"likes": 0, "reposts": 0, "replies": 0},
            ],
            "engagement_collected_at_utc": pd.Series(
                [T0 + timedelta(hours=1), None, T0 + timedelta(hours=1)], dtype="object"
            ),
        }
    )
    factors = engagement_factor(posts)
    # a has a snapshot with 3 total; b has no snapshot -> factor 1; c snapshot total 0 -> ln(1)=0.
    assert factors.tolist() == pytest.approx([math.log(4), 1.0, 0.0])
    posts["engagement_factor"] = factors

    weights = credibility_weight(posts)
    expected_a = 1 * 1.0 * (1 - 0.2) * 0.5 * 0.9 * math.log(4)
    assert weights.iloc[0] == pytest.approx(expected_a)
    assert weights.iloc[1] == 0.0  # kappa=0 gives w=0
    assert weights.iloc[2] == 0.0  # ln(1+0)=0

    missing_trust = posts.drop(columns=["trust"])
    missing_trust["source_type"] = ["news", "crowd", "influencer"]
    mapped = credibility_weight(
        missing_trust, {"news": 1.0, "crowd": 0.6, "influencer": 0.8}
    )
    assert mapped.tolist() == pytest.approx(
        [expected_a, 0.0, 0.0]
    )
    with pytest.raises(ValueError, match="trust mapping is missing"):
        credibility_weight(missing_trust, {"news": 1.0})

    bad_engagement = posts.drop(columns=["engagement_factor"]).copy()
    bad_engagement["engagement"] = [
        {"likes": -1, "reposts": 0, "replies": 0},
        {"likes": 100, "reposts": 0, "replies": 0},
        {"likes": 0, "reposts": 0, "replies": 0},
    ]
    with pytest.raises(ValueError, match="non-negative"):
        engagement_factor(bad_engagement)


def test_resolve_trust_uses_feed_tier_and_subreddit_values() -> None:
    posts = pd.DataFrame(
        {
            "source_type": ["news", "news", "crowd", "crowd", "influencer"],
            "author_id": ["feed-a", "feed-b", "alice", "bob", "carol"],
            "subreddit": [None, None, "Bitcoin", "UnknownSub", None],
        }
    )
    trust = resolve_trust(posts, _trust_config())
    assert trust.tolist() == pytest.approx([1.0, 0.7, 0.6, 0.4, 0.8])

    unknown_feed = pd.DataFrame(
        {"source_type": ["news"], "author_id": ["unapproved-feed"], "subreddit": [None]}
    )
    with pytest.raises(ValueError, match="no trust feed configured"):
        resolve_trust(unknown_feed, _trust_config())


def test_synthetic_end_to_end_produces_filtered_and_scored_posts(tmp_path: Path) -> None:
    # Clearly synthetic fixtures: two duplicate news posts, two unique news posts,
    # three bot-like young Reddit accounts and three older human Reddit accounts.
    raw_posts = [
        make_raw_post(
            "news-dup-1",
            timestamp_utc=T0,
            source_type="news",
            platform="rss",
            author_id="feed-a",
            coin="BTC",
            text="Bitcoin ETF inflows surge to a record",
        ),
        make_raw_post(
            "news-dup-2",
            timestamp_utc=T0 + timedelta(minutes=10),
            source_type="news",
            platform="rss",
            author_id="feed-a",
            coin="BTC",
            text="Bitcoin ETF inflows surge to a record",
        ),
        make_raw_post(
            "news-uniq-btc",
            timestamp_utc=T0 + timedelta(minutes=20),
            source_type="news",
            platform="rss",
            author_id="feed-a",
            coin="BTC",
            text="Bitcoin miners sell reserves as halving approaches",
        ),
        make_raw_post(
            "news-uniq-eth",
            timestamp_utc=T0 + timedelta(minutes=30),
            source_type="news",
            platform="rss",
            author_id="feed-a",
            coin="ETH",
            text="Ethereum validators approve a fee update",
        ),
    ]
    for index in range(3):
        raw_posts.append(
            make_raw_post(
                f"bot-{index}",
                timestamp_utc=T0 + timedelta(minutes=40 + index),
                source_type="crowd",
                platform="reddit",
                coin="BTC",
                author_id=f"bot-author-{index}",
                account_created_utc=T0 - timedelta(days=1),
                karma=2,
                subreddit="Bitcoin",
                text="Bitcoin 100x guaranteed airdrop click here",
                engagement={"likes": 1, "reposts": 0, "replies": 0},
                engagement_collected_at_utc=T0 + timedelta(hours=2),
            )
        )
    human_texts = [
        "Bitcoin mining difficulty reaches fresh highs",
        "Bitcoin lightning capacity expands this quarter",
        "Bitcoin merchant adoption grows in emerging markets",
    ]
    for index, human_text in enumerate(human_texts):
        raw_posts.append(
            make_raw_post(
                f"human-{index}",
                timestamp_utc=T0 + timedelta(minutes=50 + index),
                source_type="crowd",
                platform="reddit",
                coin="BTC",
                author_id=f"human-author-{index}",
                account_created_utc=T0 - timedelta(days=500),
                karma=5000,
                subreddit="Bitcoin",
                text=human_text,
                engagement={"likes": 10, "reposts": 0, "replies": 2},
                engagement_collected_at_utc=T0 + timedelta(hours=2),
            )
        )

    raw_dir = tmp_path / "data" / "raw"
    result = append_raw_posts(raw_dir, raw_posts)
    assert result.written == 10
    stored = read_raw_posts(raw_dir)
    raw_frame = raw_posts_frame(stored)
    assert len(raw_frame) == 10

    labels = pd.DataFrame(
        {
            "post_id": [post.post_id for post in stored],
            "label": [1 if post.post_id.startswith("bot-") else 0 for post in stored],
        }
    )
    config = load_default_config()
    filtered, model, metrics = filter_posts(raw_frame, config, labels)
    assert len(filtered) == 10
    assert model.selected in {"logistic_regression", "random_forest"}
    assert metrics["n_labelled"] == 10
    assert metrics["filter_summary"] == {
        "posts": 10,
        "hard_filtered": 3,
        "duplicate_posts": 5,
        "bot_flagged": 3,
    }

    filtered_path = tmp_path / "data" / "processed" / "filtered_posts.parquet"
    write_filtered_posts(filtered, filtered_path)
    filtered_roundtrip = pd.read_parquet(filtered_path)
    assert len(filtered_roundtrip) == 10
    assert set(filtered_roundtrip["post_id"]) == set(raw_frame["post_id"])

    pipeline = FakeFinBertPipeline()
    scorer = FinBertScorer(
        "ProsusAI/finbert",
        batch_size=4,
        cache_path=tmp_path / "data" / "interim" / "finbert_cache.parquet",
        pipeline_factory=lambda model_name: pipeline,
    )
    scored = score_posts(raw_frame, filtered_roundtrip, _trust_config(), scorer)
    assert scored.columns.tolist() == SCORED_COLUMNS
    assert len(scored) == 10
    for row in scored.to_dict("records"):
        ScoredPost.model_validate(row)
    assert (scored["w"] >= 0).all()

    merged = scored.merge(filtered_roundtrip, on="post_id", how="inner")
    bot_rows = merged[merged["post_id"].str.startswith("bot-")]
    assert (bot_rows["kappa"] == 0).all()
    assert (bot_rows["w"] == 0).all()

    duplicate_rows = merged[merged["post_id"].isin(["news-dup-1", "news-dup-2"])]
    assert duplicate_rows["cluster_size"].tolist() == [2, 2]
    assert duplicate_rows["novelty"].tolist() == pytest.approx([0.5, 0.5])
    assert duplicate_rows["trust"].tolist() == pytest.approx([1.0, 1.0])

    dup_row = merged[merged["post_id"] == "news-dup-1"].iloc[0]
    expected_dup_weight = (
        1 * 1.0 * (1 - dup_row["bot_prob"]) * 0.5 * dup_row["c"] * 1.0
    )
    assert dup_row["w"] == pytest.approx(expected_dup_weight)

    human_row = merged[merged["post_id"] == "human-0"].iloc[0]
    expected_human_weight = (
        1
        * 0.6
        * (1 - human_row["bot_prob"])
        * 1.0
        * human_row["c"]
        * math.log(1 + 10 + 0 + 2)
    )
    assert human_row["trust"] == pytest.approx(0.6)
    assert human_row["w"] == pytest.approx(expected_human_weight)

    pipeline_calls_after_first = len(pipeline.calls)
    cached = score_posts(raw_frame, filtered_roundtrip, _trust_config(), scorer)
    assert len(pipeline.calls) == pipeline_calls_after_first
    assert cached["w"].tolist() == pytest.approx(scored["w"].tolist())

    scored_path = tmp_path / "data" / "processed" / "scored_posts.parquet"
    write_scored_posts(scored, scored_path)
    scored_roundtrip = pd.read_parquet(scored_path)
    assert scored_roundtrip.columns.tolist() == SCORED_COLUMNS
    assert len(scored_roundtrip) == 10
    assert scored_roundtrip["post_id"].is_unique
    assert np.isfinite(scored_roundtrip["w"].to_numpy()).all()
