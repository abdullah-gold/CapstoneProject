from __future__ import annotations

import math
from datetime import timedelta

import numpy as np
import pandas as pd
import pytest

from cryptoverse.evaluation.walk_forward import Fold, walk_forward_folds
from cryptoverse.features.build_table import build_feature_table, merge_post_tables
from cryptoverse.features.market_features import compute_market_features
from cryptoverse.features.settings_abc import (
    select_setting_features,
    setting_feature_columns,
)
from cryptoverse.filtering.pipeline import raw_posts_frame
from cryptoverse.regime.regime import RegimeCutoffs, fit_regime, label_regime
from cryptoverse.schemas import HourlyFeature
from cryptoverse.sentiment.influencer_signal import (
    estimate_beta,
    influencer_signal,
    tune_influencer_hyperparameters,
)
from cryptoverse.sentiment.stream_features import (
    engagement_snapshot_diagnostics,
    stream_features,
)
from tests.helpers import T0, load_default_config, make_raw_post


def _stream_frame(
    rows: list[dict[str, object]],
) -> pd.DataFrame:
    base = {
        "post_id": "post",
        "timestamp_utc": T0,
        "source_type": "news",
        "coin": "BTC",
        "author_id": "author",
        "s": 1.0,
        "kappa": 1,
        "trust": 1.0,
        "bot_prob": 0.0,
        "novelty": 1.0,
        "c": 1.0,
        "cluster_id": "c1",
        "engagement": {"likes": 0, "reposts": 0, "replies": 0},
        "engagement_collected_at_utc": None,
    }
    records = []
    for index, row in enumerate(rows):
        record = dict(base)
        record["post_id"] = f"post-{index}"
        record["cluster_id"] = f"c{index}"
        record.update(row)
        records.append(record)
    return pd.DataFrame(records)


def _bars(hours: int = 80, seed: int = 7) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    returns = rng.normal(0.0, 0.003, size=hours)
    close = 100.0 * np.exp(np.cumsum(returns))
    open_price = np.concatenate([[100.0], close[:-1]])
    high = np.maximum(open_price, close) * 1.001
    low = np.minimum(open_price, close) * 0.999
    volume = rng.uniform(10.0, 100.0, size=hours)
    return pd.DataFrame(
        {
            "timestamp_utc": pd.date_range(T0, periods=hours, freq="1h", tz="UTC"),
            "open": open_price,
            "high": high,
            "low": low,
            "close": close,
            "volume": volume,
        }
    )


def _raw_posts() -> list:
    market_start = T0 + timedelta(hours=33)
    return [
        make_raw_post(
            "news-1",
            timestamp_utc=market_start + timedelta(hours=1, minutes=10),
            source_type="news",
            platform="rss",
            coin="BTC",
            author_id="feed-a",
            text="Synthetic Bitcoin news",
            engagement={"likes": 0, "reposts": 0, "replies": 0},
            engagement_collected_at_utc=None,
        ),
        make_raw_post(
            "crowd-1",
            timestamp_utc=market_start + timedelta(hours=2, minutes=20),
            source_type="crowd",
            platform="reddit",
            coin="BTC",
            author_id="user-a",
            karma=500,
            subreddit="Bitcoin",
            text="Synthetic Bitcoin crowd post",
            engagement={"likes": 5, "reposts": 0, "replies": 1},
            engagement_collected_at_utc=market_start + timedelta(hours=2, minutes=40),
        ),
        make_raw_post(
            "x-1",
            timestamp_utc=market_start + timedelta(hours=3, minutes=5),
            source_type="influencer",
            platform="x",
            coin="BTC",
            author_id="alice",
            followers=1000,
            following=100,
            text="Synthetic Bitcoin influencer post",
            engagement={"likes": 10, "reposts": 1, "replies": 2},
            engagement_collected_at_utc=market_start + timedelta(hours=3, minutes=20),
        ),
    ]


def _post_tables() -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    raw = raw_posts_frame(_raw_posts())
    filtered = pd.DataFrame(
        {
            "post_id": ["news-1", "crowd-1", "x-1"],
            "kappa": [1, 1, 1],
            "cluster_id": ["cl-1", "cl-2", "cl-3"],
            "cluster_size": [1, 1, 1],
            "novelty": [1.0, 1.0, 1.0],
            "bot_prob": [0.05, 0.10, 0.20],
            "flags": [[], [], []],
        }
    )
    scored = pd.DataFrame(
        {
            "post_id": ["news-1", "crowd-1", "x-1"],
            "p_pos": [0.6, 0.2, 0.7],
            "p_neu": [0.3, 0.3, 0.2],
            "p_neg": [0.1, 0.5, 0.1],
            "s": [0.5, -0.3, 0.6],
            "c": [0.6, 0.5, 0.7],
            "trust": [1.0, 0.5, 0.8],
            "w": [0.57, 0.225, 0.67],
        }
    )
    return raw, filtered, scored


def test_S_shrinks_to_zero_without_posts() -> None:
    posts = _stream_frame(
        [
            {
                "timestamp_utc": T0,
                "s": 1.0,
                "cluster_id": "dup",
            },
            {
                "timestamp_utc": T0 + timedelta(minutes=20),
                "s": 0.0,
                "cluster_id": "dup",
            },
            {
                "timestamp_utc": T0 + timedelta(hours=2),
                "s": -1.0,
                "cluster_id": "other",
            },
        ]
    )
    grid = pd.date_range(T0, T0 + timedelta(hours=2), freq="1h")
    features = stream_features(posts, "news", k=1.0, index=grid, coins=["BTC"])
    assert len(features) == 3
    hour0 = features.iloc[0]
    hour1 = features.iloc[1]
    hour2 = features.iloc[2]
    assert hour0["timestamp_utc"] == pd.Timestamp(T0)
    assert hour0["missing"] == False  # noqa: E712
    assert hour0["S"] == pytest.approx((1.0 * 1.0 + 1.0 * 0.0) / (2.0 + 1.0))
    assert hour0["S_plain"] == pytest.approx(0.5)
    assert hour0["D"] == pytest.approx(0.5)
    assert hour0["A"] == pytest.approx(math.log(2.0))
    assert hour0["dS"] == pytest.approx(0.0)

    # Empty interior hour: S = 0, missing = True.
    assert hour1["missing"] == True  # noqa: E712
    assert hour1["S"] == 0.0
    assert hour1["dS"] == pytest.approx(-hour0["S"])
    assert hour1["D"] == 0.0
    assert hour1["A"] == 0.0
    assert hour1["S_plain"] == 0.0

    assert hour2["missing"] == False  # noqa: E712
    assert hour2["S"] == pytest.approx(-1.0 / (1.0 + 1.0))
    assert hour2["S_plain"] == pytest.approx(-1.0)
    assert hour2["dS"] == pytest.approx(-1.0 / 2.0 - 0.0)


def test_engagement_snapshot_diagnostics_records_fallbacks() -> None:
    posts = pd.DataFrame(
        {
            "post_id": ["news", "crowd-ok", "crowd-late", "x-missing"],
            "timestamp_utc": [T0 + timedelta(minutes=10)] * 4,
            "source_type": ["news", "crowd", "crowd", "influencer"],
            "engagement_collected_at_utc": [
                None,
                T0 + timedelta(minutes=30),
                T0 + timedelta(hours=2),
                None,
            ],
        }
    )
    diagnostics = engagement_snapshot_diagnostics(posts)
    assert diagnostics["n_posts"] == 4
    assert diagnostics["snapshot_usable"] == 1
    assert diagnostics["snapshot_missing"] == 2
    assert diagnostics["snapshot_after_bar_close"] == 1
    assert diagnostics["fallback_to_one"] == 3
    assert diagnostics["fallback_share"] == pytest.approx(0.75)
    assert diagnostics["by_source"]["news"] == {
        "n_posts": 1,
        "fallback_to_one": 1,
        "fallback_share": 1.0,
    }
    assert diagnostics["by_source"]["crowd"]["fallback_to_one"] == 1
    assert diagnostics["by_source"]["crowd"]["fallback_share"] == pytest.approx(0.5)
    assert diagnostics["by_source"]["influencer"]["fallback_to_one"] == 1
    empty = engagement_snapshot_diagnostics(posts.iloc[0:0])
    assert empty["n_posts"] == 0
    assert empty["fallback_share"] == 0.0


def test_A_counts_distinct_clusters_after_dedup() -> None:
    posts = _stream_frame(
        [
            {"timestamp_utc": T0, "s": 1.0, "cluster_id": "dup"},
            {"timestamp_utc": T0 + timedelta(minutes=10), "s": 1.0, "cluster_id": "dup"},
            {"timestamp_utc": T0 + timedelta(minutes=30), "s": -1.0, "cluster_id": "unique"},
        ]
    )
    features = stream_features(
        posts, "news", k=1.0, index=pd.date_range(T0, periods=1, freq="1h"), coins=["BTC"]
    )
    assert features.iloc[0]["A"] == pytest.approx(math.log(3.0))


def test_setting_B_uses_plain_mean() -> None:
    posts = _stream_frame(
        [
            {
                "source_type": "crowd",
                "s": 1.0,
                "kappa": 0,
                "trust": 1.0,
                "bot_prob": 0.0,
                "novelty": 1.0,
                "c": 1.0,
            },
            {
                "source_type": "crowd",
                "s": -1.0,
                "kappa": 1,
                "trust": 1.0,
                "bot_prob": 0.0,
                "novelty": 1.0,
                "c": 1.0,
            },
        ]
    )
    features = stream_features(
        posts,
        "crowd",
        k=1.0,
        index=pd.date_range(T0, periods=1, freq="1h"),
        coins=["BTC"],
    )
    row = features.iloc[0]
    # Weighted S only sees the second post because kappa=0 zeroes the first weight.
    assert row["S"] == pytest.approx(-1.0 / (1.0 + 1.0))
    # Plain setting-B mean ignores filter, weights and bot probability.
    assert row["S_plain"] == pytest.approx(0.0)


def test_engagement_not_from_future() -> None:
    posts = _stream_frame(
        [
            {
                "s": 1.0,
                "engagement": {"likes": 9, "reposts": 0, "replies": 0},
                "engagement_collected_at_utc": T0 + timedelta(hours=2),
            }
        ]
    )
    grid = pd.date_range(T0, T0 + timedelta(hours=2), freq="1h")
    features = stream_features(posts, "news", k=1.0, index=grid, coins=["BTC"])
    # At bar T0 the prediction time is T0+1h, so a T0+2h snapshot is unavailable.
    assert features.iloc[0]["S"] == pytest.approx(1.0 / (1.0 + 1.0))
    # The post belongs to bar T0 only; later bars have no posts and must not
    # retroactively gain a score from the future snapshot.
    expected_known = math.log(10.0) / (math.log(10.0) + 1.0)
    assert features.iloc[2]["missing"] == True  # noqa: E712
    assert features.iloc[2]["S"] == 0.0
    # Removing the future snapshot does not change bar T0's feature.
    no_snapshot = posts.copy()
    no_snapshot["engagement_collected_at_utc"] = None
    without_future = stream_features(
        no_snapshot, "news", k=1.0, index=grid, coins=["BTC"]
    )
    assert without_future.iloc[0]["S"] == features.iloc[0]["S"]

    known_snapshot = _stream_frame(
        [
            {
                "s": 1.0,
                "engagement": {"likes": 9, "reposts": 0, "replies": 0},
                "engagement_collected_at_utc": T0 + timedelta(minutes=30),
            }
        ]
    )
    known = stream_features(
        known_snapshot,
        "news",
        k=1.0,
        index=pd.date_range(T0, periods=1, freq="1h"),
        coins=["BTC"],
    )
    assert known.iloc[0]["S"] == pytest.approx(expected_known)

    missing_snapshot = _stream_frame(
        [
            {
                "s": 1.0,
                "engagement": {"likes": 9, "reposts": 0, "replies": 0},
                "engagement_collected_at_utc": None,
            }
        ]
    )
    missing = stream_features(
        missing_snapshot,
        "news",
        k=1.0,
        index=pd.date_range(T0, periods=1, freq="1h"),
        coins=["BTC"],
    )
    assert missing.iloc[0]["S"] == pytest.approx(0.5)


def test_beta_uses_only_finished_windows() -> None:
    prices = pd.DataFrame(
        {
            "timestamp_utc": pd.date_range(T0, periods=12, freq="1h", tz="UTC"),
            "coin": "BTC",
            "close": [100.0 * math.exp(0.01 * hour) for hour in range(12)],
        }
    )
    posts = pd.DataFrame(
        {
            "timestamp_utc": pd.to_datetime(
                [
                    T0,
                    T0 + timedelta(hours=1),
                    T0 + timedelta(hours=4),
                    T0 + timedelta(hours=2),
                    T0 + timedelta(hours=5),
                ],
                utc=True,
            ),
            "author_id": ["alice", "alice", "alice", "bob", "bob"],
            "coin": ["BTC"] * 5,
            "source_type": ["influencer"] * 5,
            "s": [1.0, -1.0, -1.0, 1.0, -1.0],
        }
    )
    train_end = T0 + timedelta(hours=5)
    beta = estimate_beta(posts, prices, train_end, h=3, lam=1.0)
    # Alice: +0.03 and -0.03 finish inside train; the T0+4h post ends at +7h.
    # Bob: +0.03 finishes at T0+5h; the T0+5h post ends at +8h.
    # Shrinkage with n=2, lambda=1 keeps 2/3 of the mean (mean is 0 for alice).
    # Make alice's mean nonzero by giving only one finished post below.
    one_post = posts.iloc[[0, 1, 2]].copy()
    one_post.loc[one_post.index[1], "timestamp_utc"] = T0 + timedelta(hours=6)
    one_beta = estimate_beta(one_post, prices, train_end, h=3, lam=1.0)
    assert one_beta["alice"] == pytest.approx(0.03 * 1.0 / (1.0 + 1.0))
    assert "bob" not in one_beta
    future_prices = prices.copy()
    future_prices.loc[future_prices.index >= 6, "close"] = 9999.0
    future_posts = posts.copy()
    future_posts.loc[future_posts.index >= 2, "s"] = 1.0
    assert estimate_beta(posts, prices, train_end, h=3, lam=1.0) == pytest.approx(beta)
    assert estimate_beta(one_post, future_prices, train_end, h=3, lam=1.0) == pytest.approx(
        one_beta
    )
    # Posts whose windows finish after train_end do not contribute.
    late_only = posts.iloc[[2, 4]].copy()
    assert estimate_beta(late_only, prices, train_end, h=3, lam=1.0) == {}


def test_influencer_signal_decay_and_causality() -> None:
    posts = pd.DataFrame(
        {
            "timestamp_utc": pd.to_datetime(
                [
                    T0,
                    T0 + timedelta(hours=1),
                    T0 + timedelta(hours=3),
                ],
                utc=True,
            ),
            "author_id": ["alice", "bob", "alice"],
            "coin": ["BTC", "BTC", "BTC"],
            "source_type": ["influencer"] * 3,
            "s": [1.0, 0.5, -1.0],
        }
    )
    beta = {"alice": 2.0, "bob": 1.0}
    index = pd.date_range(T0 - timedelta(hours=1), T0 + timedelta(hours=3), freq="1h")
    signal = influencer_signal(posts, beta, tau=2.0, index=index)
    assert signal.name == "I_influencer"
    assert signal.loc[pd.Timestamp(T0 - timedelta(hours=1))] == 0.0
    assert signal.loc[pd.Timestamp(T0)] == pytest.approx(2.0)
    assert signal.loc[pd.Timestamp(T0 + timedelta(hours=1))] == pytest.approx(
        2.0 * math.exp(-0.5) + 0.5 * 1.0
    )
    assert signal.loc[pd.Timestamp(T0 + timedelta(hours=2))] == pytest.approx(
        2.0 * math.exp(-1.0) + 0.5 * 1.0 * math.exp(-0.5)
    )
    assert signal.loc[pd.Timestamp(T0 + timedelta(hours=3))] == pytest.approx(
        2.0 * math.exp(-1.5) + 0.5 * 1.0 * math.exp(-1.0) - 1.0 * 2.0
    )

    # A new future post must not change already computed past signal values.
    future = pd.concat(
        [
            posts,
            pd.DataFrame(
                {
                    "timestamp_utc": pd.to_datetime([T0 + timedelta(hours=5)], utc=True),
                    "author_id": ["alice"],
                    "coin": ["BTC"],
                    "source_type": ["influencer"],
                    "s": [1.0],
                }
            ),
        ],
        ignore_index=True,
    )
    past_index = pd.date_range(T0 - timedelta(hours=1), T0 + timedelta(hours=3), freq="1h")
    with_future = influencer_signal(future, beta, tau=2.0, index=past_index)
    assert with_future.tolist() == pytest.approx(signal.tolist())


def test_influencer_tuning_uses_validation_slice_only(monkeypatch) -> None:
    import cryptoverse.sentiment.influencer_signal as module

    train_index = pd.date_range(T0, periods=20, freq="1h", tz="UTC")
    validation_index = train_index[15:]
    targets = pd.Series(
        np.linspace(0.01, 0.05, 20),
        index=train_index,
    )
    poisoned_targets = pd.concat(
        [
            targets,
            pd.Series(
                [999.0, -999.0],
                index=pd.date_range(
                    train_index[-1] + timedelta(hours=1), periods=2, freq="1h"
                ),
            ),
        ]
    )
    posts = pd.DataFrame(
        {
            "timestamp_utc": [T0],
            "author_id": ["alice"],
            "coin": ["BTC"],
            "source_type": ["influencer"],
            "s": [1.0],
        }
    )
    prices = pd.DataFrame(
        {
            "timestamp_utc": train_index,
            "close": np.linspace(100.0, 105.0, 20),
        }
    )
    seen_ends: list[pd.Timestamp] = []
    seen_signal_indexes: list[pd.DatetimeIndex] = []

    def fake_estimate_beta(posts_arg, prices_arg, train_end, h, lam):
        assert len(posts_arg) == 1 and len(prices_arg) == 20
        seen_ends.append(pd.Timestamp(train_end))
        assert lam == 2.0
        return {"alice": float(h)}

    def fake_signal(posts_arg, beta, tau, index):
        seen_signal_indexes.append(pd.DatetimeIndex(index))
        values = np.linspace(1.0, 5.0, len(index))
        if beta.get("alice") == 4.0 and tau == 2.0:
            return pd.Series(values, index=index)
        return pd.Series(-values, index=index)

    monkeypatch.setattr(module, "estimate_beta", fake_estimate_beta)
    monkeypatch.setattr(module, "influencer_signal", fake_signal)
    result = tune_influencer_hyperparameters(
        posts,
        prices,
        train_index,
        targets,
        validation_fraction=0.25,
        h_grid=[1, 2, 3, 4],
        tau_grid=[1.0, 2.0, 6.0],
        lam=2.0,
        default_h=3,
        default_tau=6.0,
    )
    assert result["tuned"] is True
    assert result["selected"] == {
        "response_horizon_hours": 4,
        "decay_tau_hours": 2.0,
    }
    assert result["changed"] is True
    assert result["selected_score"] == pytest.approx(1.0)
    assert result["configured_score"] == pytest.approx(-1.0)
    assert result["validation"]["fit_end_utc"] == "2025-01-02T02:00:00Z"
    assert result["validation"]["validation_start_utc"] == "2025-01-02T03:00:00Z"
    assert result["validation"]["validation_bars"] == 5
    assert result["validation"]["validation_target_bars"] == 5
    assert result["validation"]["candidates_evaluated"] == 12
    assert all(end == train_index[14] for end in seen_ends)
    assert all(index.equals(validation_index) for index in seen_signal_indexes)

    poisoned = tune_influencer_hyperparameters(
        posts,
        prices,
        train_index,
        poisoned_targets,
        validation_fraction=0.25,
        h_grid=[1, 2, 3, 4],
        tau_grid=[1.0, 2.0, 6.0],
        lam=2.0,
        default_h=3,
        default_tau=6.0,
    )
    assert poisoned == result

    fallback = tune_influencer_hyperparameters(
        posts,
        prices,
        train_index[:2],
        targets,
        validation_fraction=0.25,
        h_grid=[1, 2, 3, 4],
        tau_grid=[1.0, 2.0, 6.0],
        lam=2.0,
        default_h=3,
        default_tau=6.0,
    )
    assert fallback["tuned"] is False
    assert fallback["selected"] == {
        "response_horizon_hours": 3,
        "decay_tau_hours": 6.0,
    }
    assert "too small" in fallback["reason"]


def test_influencer_tuning_skips_empty_beta_candidates(monkeypatch) -> None:
    import cryptoverse.sentiment.influencer_signal as module

    train_index = pd.date_range(T0, periods=12, freq="1h", tz="UTC")
    targets = pd.Series(np.linspace(0.01, 0.05, 12), index=train_index)
    posts = pd.DataFrame(
        {
            "timestamp_utc": [T0],
            "author_id": ["alice"],
            "coin": ["BTC"],
            "source_type": ["influencer"],
            "s": [1.0],
        }
    )
    prices = pd.DataFrame(
        {"timestamp_utc": train_index, "close": np.linspace(100.0, 105.0, 12)}
    )

    def fake_estimate_beta(posts_arg, prices_arg, train_end, h, lam):
        # Only horizon 2 has an eligible finished window in this fixture.
        return {"alice": 1.0} if int(h) == 2 else {}

    def fake_signal(posts_arg, beta, tau, index):
        # Valid candidate has negative validation correlation; the invalid
        # empty-beta horizon must not win with an all-zero score.
        return pd.Series(np.linspace(1.0, -1.0, len(index)), index=index)

    monkeypatch.setattr(module, "estimate_beta", fake_estimate_beta)
    monkeypatch.setattr(module, "influencer_signal", fake_signal)
    result = tune_influencer_hyperparameters(
        posts,
        prices,
        train_index,
        targets,
        validation_fraction=0.25,
        h_grid=[1, 2],
        tau_grid=[1.0],
        lam=1.0,
        default_h=1,
        default_tau=1.0,
    )
    assert result["tuned"] is True
    assert result["selected"] == {"response_horizon_hours": 2, "decay_tau_hours": 1.0}
    assert result["selected_score"] < 0.0
    assert result["configured_score"] is None
    assert result["validation"]["candidates_evaluated"] == 1

    monkeypatch.setattr(module, "estimate_beta", lambda *args, **kwargs: {})
    fallback = tune_influencer_hyperparameters(
        posts,
        prices,
        train_index,
        targets,
        validation_fraction=0.25,
        h_grid=[1, 2],
        tau_grid=[1.0],
        lam=1.0,
        default_h=1,
        default_tau=1.0,
    )
    assert fallback["tuned"] is False
    assert fallback["selected"] == {
        "response_horizon_hours": 1,
        "decay_tau_hours": 1.0,
    }
    assert "no eligible influencer posts" in fallback["reason"]


def test_regime_cutoffs_fit_on_train_only_and_labels_are_causal() -> None:
    returns = np.array([0.001 if index % 2 == 0 else -0.001 for index in range(60)])
    returns[30:] = np.where(np.arange(30) % 2 == 0, 0.05, -0.05)
    prices = pd.DataFrame(
        {
            "timestamp_utc": pd.date_range(T0, periods=60, freq="1h", tz="UTC"),
            "close": 100.0 * np.exp(np.cumsum(returns)),
        }
    )
    train_end = prices["timestamp_utc"].iloc[49]
    cutoffs = fit_regime(prices, train_end, 0.8, vol_window_hours=24)
    assert isinstance(cutoffs, RegimeCutoffs)
    assert cutoffs.vol_window_hours == 24
    assert cutoffs.percentile == pytest.approx(0.8)
    train_returns = np.log(prices["close"] / prices["close"].shift(1)).iloc[:50]
    rolling_vol = train_returns.rolling(24, min_periods=24).std(ddof=0).dropna()
    assert cutoffs.vol_threshold == pytest.approx(np.quantile(rolling_vol, 0.8))

    future_changed = prices.copy()
    future_changed.loc[50:, "close"] = 1.0
    altered = fit_regime(future_changed, train_end, 0.8, vol_window_hours=24)
    assert altered.vol_threshold == pytest.approx(cutoffs.vol_threshold)

    labels = label_regime(prices, cutoffs)
    assert labels.iloc[0] is None
    assert set(labels.iloc[24:].dropna()) <= {"bull", "bear", "high-vol"}
    high_cutoff = RegimeCutoffs(vol_threshold=-1.0, vol_window_hours=24, percentile=0.8)
    assert label_regime(prices, high_cutoff).iloc[30] == "high-vol"
    huge_cutoff = RegimeCutoffs(vol_threshold=100.0, vol_window_hours=24, percentile=0.8)
    uptrend = prices.copy()
    uptrend["close"] = 100.0 * np.exp(0.002 * np.arange(60))
    assert label_regime(uptrend, huge_cutoff).iloc[40] == "bull"
    downtrend = prices.copy()
    downtrend["close"] = 100.0 * np.exp(-0.002 * np.arange(60))
    assert label_regime(downtrend, huge_cutoff).iloc[40] == "bear"


def test_walk_forward_no_overlap() -> None:
    index = pd.date_range(T0, periods=240, freq="1h", tz="UTC")
    config = load_default_config()
    config.walk_forward.train_min_share = 0.5
    config.walk_forward.test_window_days = 1
    config.walk_forward.step_days = 1
    config.walk_forward.embargo_bars = 1
    folds = list(walk_forward_folds(index, config.walk_forward))
    assert len(folds) > 2
    for fold in folds:
        assert fold.train_index.max() + pd.Timedelta(hours=1) < fold.test_index.min()
        assert fold.train_end < fold.test_start
        assert fold.test_start == fold.test_index.min()
        assert fold.test_end == fold.test_index.max()
        assert len(fold.train_index) > 0 and len(fold.test_index) > 0
    assert all(folds[i].train_end <= folds[i + 1].train_end for i in range(len(folds) - 1))
    # A tiny index cannot form a fold.
    tiny = pd.date_range(T0, periods=2, freq="1h", tz="UTC")
    assert list(walk_forward_folds(tiny, config.walk_forward)) == []


def test_no_future_in_features() -> None:
    bars = _bars()
    config = load_default_config()
    # Hourly synthetic fixture; shipped config defaults to 4h.
    config.data.frequency = "1h"
    config.sources.influencer.enabled = True
    market = compute_market_features(
        bars,
        coin="BTC",
        return_lags=config.features.return_lags_hours,
    )
    raw, filtered, scored = _post_tables()
    merged = merge_post_tables(raw, filtered, scored)
    assert len(merged) == 3

    for setting in ("A", "B", "C"):
        table = build_feature_table(
            "BTC",
            setting,
            None,
            market_features=market,
            scored_posts=merged,
            config=config,
            prices=bars,
        )
        assert len(table) == len(market)
        for row in table.to_dict("records"):
            record = {
                name: (None if pd.isna(row[name]) else row[name])
                for name in HourlyFeature.model_fields
            }
            HourlyFeature.model_validate(record)
        assert table.attrs["setting"] == setting
        columns = setting_feature_columns(setting)
        selected = select_setting_features(table, setting)
        assert list(selected.columns) == list(columns)
    table_c = build_feature_table(
        "BTC",
        "C",
        None,
        market_features=market,
        scored_posts=merged,
        config=config,
        prices=bars,
    )
    assert "I_influencer" in table_c.columns
    assert table_c["I_influencer"].notna().any()
    assert table_c.attrs["influencer_tuning"]["tuned"] is False
    assert "full-range preview" in table_c.attrs["influencer_tuning"]["reason"]

    # Fixed fold with train_end before bar t; future truncation must not alter row t.
    timestamps = pd.DatetimeIndex(market["timestamp_utc"])
    fold = Fold(
        index=0,
        train_start=timestamps[0],
        train_end=timestamps[10],
        test_start=timestamps[11],
        test_end=timestamps[-1],
        train_index=timestamps[:11],
        test_index=timestamps[11:],
    )
    full = build_feature_table(
        "BTC",
        "C",
        fold,
        market_features=market,
        scored_posts=merged,
        config=config,
        prices=bars,
    )
    t_bar = timestamps[20]
    future_post = make_raw_post(
        "future-x",
        timestamp_utc=t_bar + timedelta(hours=2),
        source_type="influencer",
        platform="x",
        coin="BTC",
        author_id="alice",
        followers=1000,
        following=100,
        text="Future synthetic post",
        engagement={"likes": 1000, "reposts": 0, "replies": 0},
        engagement_collected_at_utc=t_bar + timedelta(hours=2, minutes=10),
    )
    raw_with_future = raw_posts_frame([*_raw_posts(), future_post])
    filtered_with_future = pd.concat(
        [
            filtered,
            pd.DataFrame(
                {
                    "post_id": ["future-x"],
                    "kappa": [1],
                    "cluster_id": ["cl-future"],
                    "cluster_size": [1],
                    "novelty": [1.0],
                    "bot_prob": [0.0],
                    "flags": [[]],
                }
            ),
        ],
        ignore_index=True,
    )
    scored_with_future = pd.concat(
        [
            scored,
            pd.DataFrame(
                {
                    "post_id": ["future-x"],
                    "p_pos": [0.9],
                    "p_neu": [0.05],
                    "p_neg": [0.05],
                    "s": [0.85],
                    "c": [0.9],
                    "trust": [0.8],
                    "w": [0.72],
                }
            ),
        ],
        ignore_index=True,
    )
    merged_future = merge_post_tables(raw_with_future, filtered_with_future, scored_with_future)
    with_future = build_feature_table(
        "BTC",
        "C",
        fold,
        market_features=market,
        scored_posts=merged_future,
        config=config,
        prices=bars,
    )
    row_full = full[full["timestamp_utc"] == t_bar].reset_index(drop=True)
    row_future = with_future[with_future["timestamp_utc"] == t_bar].reset_index(drop=True)
    feature_columns = [
        column for column in full.columns if column not in {"target_return", "target_direction"}
    ]
    pd.testing.assert_frame_equal(
        row_full[feature_columns],
        row_future[feature_columns],
        check_exact=False,
        rtol=1e-12,
        atol=1e-12,
    )

    # Truncate bars at bar t and posts at t+1h; features for bar t stay identical.
    truncated_bars = bars[bars["timestamp_utc"] <= t_bar].reset_index(drop=True)
    truncated_market = compute_market_features(
        truncated_bars,
        coin="BTC",
        return_lags=config.features.return_lags_hours,
    )
    truncated_posts = merged_future[merged_future["timestamp_utc"] < t_bar + timedelta(hours=1)]
    truncated = build_feature_table(
        "BTC",
        "C",
        fold,
        market_features=truncated_market,
        scored_posts=truncated_posts,
        config=config,
        prices=truncated_bars,
    )
    row_truncated = truncated[truncated["timestamp_utc"] == t_bar].reset_index(drop=True)
    assert len(row_truncated) == 1
    assert truncated.attrs["influencer_tuning"] == full.attrs["influencer_tuning"]
    assert with_future.attrs["influencer_tuning"] == full.attrs["influencer_tuning"]
    pd.testing.assert_frame_equal(
        row_full[feature_columns],
        row_truncated[feature_columns],
        check_exact=False,
        rtol=1e-12,
        atol=1e-12,
    )


def test_pipeline_runs_without_influencer() -> None:
    bars = _bars()
    config = load_default_config()
    config.data.frequency = "1h"
    config.sources.influencer.enabled = False
    market = compute_market_features(
        bars,
        coin="BTC",
        return_lags=config.features.return_lags_hours,
    )
    raw, filtered, scored = _post_tables()
    merged = merge_post_tables(raw, filtered, scored)
    for setting in ("A", "B", "C"):
        table = build_feature_table(
            "BTC",
            setting,
            None,
            market_features=market,
            scored_posts=merged,
            config=config,
            prices=bars,
        )
        assert table["I_influencer"].isna().all()
        selected = select_setting_features(table, setting, include_influencer=False)
        assert "I_influencer" not in selected.columns
