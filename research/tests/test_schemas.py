from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from cryptoverse.schemas import FilteredPost, HourlyFeature, Prediction, RawPost, ScoredPost

T0 = datetime(2025, 1, 1, 12, 0, tzinfo=UTC)


def raw_post(**overrides: object) -> RawPost:
    data: dict[str, object] = {
        "post_id": "reddit:abc123",
        "timestamp_utc": T0,
        "source_type": "crowd",
        "platform": "reddit",
        "coin": "BTC",
        "text": "Bitcoin looks strong into the weekly close.",
        "author_id": "t2_user",
        "account_created_utc": T0 - timedelta(days=400),
        "followers": None,
        "karma": 2500,
        "subreddit": "Bitcoin",
        "engagement": {"likes": 12, "reposts": 0, "replies": 4},
        "engagement_collected_at_utc": T0 + timedelta(hours=1),
        "lang": "en",
        "url_or_id": "https://reddit.com/r/Bitcoin/comments/abc123",
        "collected_at_utc": T0 + timedelta(hours=1),
    }
    data.update(overrides)
    return RawPost.model_validate(data)


def hourly_feature(**overrides: object) -> HourlyFeature:
    data: dict[str, object] = {
        "timestamp_utc": T0,
        "coin": "BTC",
        "open": 100.0,
        "high": 102.0,
        "low": 99.0,
        "close": 101.0,
        "volume": 1200.0,
        "return_lag_1": 0.01,
        "return_lag_2": -0.005,
        "return_lag_3": 0.002,
        "return_lag_6": 0.004,
        "return_lag_12": -0.001,
        "return_lag_24": 0.02,
        "volatility_24h": 0.012,
        "rsi_14": 55.0,
        "macd": 0.4,
        "macd_signal": 0.3,
        "macd_hist": 0.1,
        "volume_change": 0.2,
        "hour_sin": 0.5,
        "hour_cos": 0.866,
        "day_of_week_sin": 0.0,
        "day_of_week_cos": 1.0,
        "S_news": 0.25,
        "dS_news": 0.05,
        "D_news": 0.3,
        "A_news": 1.2,
        "missing_news": False,
        "S_crowd": 0.1,
        "dS_crowd": -0.02,
        "D_crowd": 0.4,
        "A_crowd": 2.1,
        "missing_crowd": False,
        "S_plain_news": 0.2,
        "S_plain_crowd": 0.15,
        "I_influencer": 0.03,
        "regime": "bull",
        "S_news_x_bull": 0.25,
        "S_news_x_bear": 0.0,
        "S_news_x_high_vol": 0.0,
        "S_crowd_x_bull": 0.1,
        "S_crowd_x_bear": 0.0,
        "S_crowd_x_high_vol": 0.0,
        "target_return": 0.005,
        "target_direction": 1,
    }
    data.update(overrides)
    return HourlyFeature.model_validate(data)


def prediction(**overrides: object) -> Prediction:
    data: dict[str, object] = {
        "run_id": "run-2027-01-01",
        "model": "credsent_xgb",
        "setting": "C",
        "coin": "BTC",
        "fold": 0,
        "timestamp_utc": T0,
        "y_true_return": 0.004,
        "y_hat_return": 0.001,
        "p_up": 0.62,
        "y_true_direction": 1,
        "seed": 42,
    }
    data.update(overrides)
    return Prediction.model_validate(data)


def test_raw_post_accepts_reddit_without_followers() -> None:
    post = raw_post()
    assert post.followers is None
    assert post.karma == 2500
    assert post.subreddit == "Bitcoin"
    assert post.engagement.replies == 4


def test_raw_post_accepts_news_without_platform_account_fields() -> None:
    post = raw_post(
        post_id="rss:1",
        source_type="news",
        platform="rss",
        author_id="example-outlet",
        account_created_utc=None,
        karma=None,
        subreddit=None,
        url_or_id="https://news.example/article",
    )
    assert post.source_type == "news"
    assert post.account_created_utc is None


def test_raw_post_requires_collection_time() -> None:
    with pytest.raises(ValidationError):
        raw_post(collected_at_utc=None)


def test_raw_post_rejects_naive_timestamp() -> None:
    with pytest.raises(ValidationError, match="timezone-aware"):
        raw_post(timestamp_utc=datetime(2025, 1, 1, 12, 0))


def test_raw_post_normalizes_offset_to_utc() -> None:
    offset = timezone(timedelta(hours=6))
    post = raw_post(timestamp_utc=datetime(2025, 1, 1, 18, 0, tzinfo=offset))
    assert post.timestamp_utc == T0
    assert post.timestamp_utc.utcoffset() == timedelta(0)


def test_raw_post_rejects_unknown_source_and_extra_field() -> None:
    with pytest.raises(ValidationError):
        raw_post(source_type="blog")
    with pytest.raises(ValidationError):
        raw_post(unexpected="value")


def test_raw_post_rejects_negative_engagement_and_lowercase_coin() -> None:
    with pytest.raises(ValidationError):
        raw_post(engagement={"likes": -1, "reposts": 0, "replies": 0})
    with pytest.raises(ValidationError):
        raw_post(coin="btc")


def test_filtered_post_constraints() -> None:
    row = FilteredPost(
        post_id="reddit:abc123",
        kappa=1,
        cluster_id="cluster-1",
        cluster_size=2,
        novelty=0.5,
        bot_prob=0.1,
        flags=["duplicate"],
    )
    assert row.novelty == 0.5

    with pytest.raises(ValidationError):
        FilteredPost(
            post_id="p",
            kappa=2,
            cluster_id="c",
            cluster_size=1,
            novelty=1.0,
            bot_prob=0.0,
        )
    with pytest.raises(ValidationError):
        FilteredPost(
            post_id="p",
            kappa=1,
            cluster_id="c",
            cluster_size=0,
            novelty=1.0,
            bot_prob=0.0,
        )
    with pytest.raises(ValidationError):
        FilteredPost(
            post_id="p",
            kappa=1,
            cluster_id="c",
            cluster_size=1,
            novelty=0.0,
            bot_prob=0.0,
        )


def test_scored_post_consistent_values() -> None:
    row = ScoredPost(
        post_id="p",
        p_pos=0.7,
        p_neu=0.2,
        p_neg=0.1,
        s=0.6,
        c=0.7,
        trust=0.5,
        w=0.21,
    )
    assert row.w >= 0

    with pytest.raises(ValidationError, match="s must equal"):
        ScoredPost(post_id="p", p_pos=0.7, p_neu=0.2, p_neg=0.1, s=0.4, c=0.7, trust=0.5, w=0.21)
    with pytest.raises(ValidationError, match="c must equal"):
        ScoredPost(post_id="p", p_pos=0.7, p_neu=0.2, p_neg=0.1, s=0.6, c=0.5, trust=0.5, w=0.21)
    with pytest.raises(ValidationError):
        ScoredPost(post_id="p", p_pos=1.2, p_neu=0.2, p_neg=0.1, s=1.1, c=1.2, trust=0.5, w=0.21)


def test_hourly_feature_accepts_valid_row_and_optional_influencer() -> None:
    row = hourly_feature()
    assert row.regime == "bull"
    assert row.target_direction == 1

    disabled = hourly_feature(I_influencer=None, target_return=None, target_direction=None)
    assert disabled.I_influencer is None
    assert disabled.target_return is None


def test_hourly_feature_rejects_inconsistent_target_direction() -> None:
    with pytest.raises(ValidationError, match="target_direction"):
        hourly_feature(target_return=0.002, target_direction=0)


def test_hourly_feature_rejects_invalid_regime_and_bounds() -> None:
    with pytest.raises(ValidationError):
        hourly_feature(regime="sideways")
    with pytest.raises(ValidationError):
        hourly_feature(S_news=1.5)
    with pytest.raises(ValidationError):
        hourly_feature(rsi_14=101.0)
    with pytest.raises(ValidationError):
        hourly_feature(volume=-1.0)


def test_prediction_valid_and_rejects_bad_setting() -> None:
    row = prediction()
    assert row.setting == "C"

    with pytest.raises(ValidationError):
        prediction(setting="D")
    with pytest.raises(ValidationError):
        prediction(p_up=1.1)
    with pytest.raises(ValidationError):
        prediction(y_true_direction=2)
    with pytest.raises(ValidationError):
        prediction(timestamp_utc=datetime(2025, 1, 1, 12, 0))
