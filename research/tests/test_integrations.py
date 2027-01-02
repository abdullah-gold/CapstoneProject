"""Integration tests for the initial testing configuration.

These tests are deterministic and offline. They use synthetic fixtures and
explicitly labelled Reddit mock data; no Reddit/X/Telegram network calls are
made. Binance and RSS tests inject fake clients/transports.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import yaml
from fastapi.testclient import TestClient

from cryptoverse.api.main import create_app
from cryptoverse.api.schemas import HealthResponse
from cryptoverse.cli import main as cli_main
from cryptoverse.config import (
    InfluencerAccountConfig,
    InfluencerListConfig,
    load_config,
    load_influencers,
    load_source_trust,
)
from cryptoverse.evaluation.backtest import backtest
from cryptoverse.features.market_features import compute_market_features
from cryptoverse.filtering.dedup import cluster_duplicates
from cryptoverse.filtering.pipeline import raw_posts_frame
from cryptoverse.ingest.common import extract_coins
from cryptoverse.ingest.influencers import ingest_influencers
from cryptoverse.ingest.news import NewsError, ingest_news
from cryptoverse.ingest.social import (
    RedditClient,
    ingest_reddit,
    mock_reddit_posts,
)
from cryptoverse.ingest.status import source_status_list, source_statuses
from cryptoverse.ingest.storage import read_raw_posts
from cryptoverse.ingest.telegram import TelegramError, ingest_telegram
from cryptoverse.regime.regime import fit_regime, label_regime
from cryptoverse.sentiment.finbert import FinBertScorer
from cryptoverse.sentiment.influencer_signal import estimate_beta, influencer_signal
from cryptoverse.sentiment.pipeline import score_posts
from cryptoverse.sentiment.stream_features import (
    engagement_snapshot_diagnostics,
    stream_features,
)
from cryptoverse.sentiment.weights import resolve_trust
from cryptoverse.utils.frequency import (
    bar_delta,
    bars_for_hours,
    bars_per_year,
    floor_to_frequency,
    frequency_hours,
)
from tests.helpers import CONFIG_PATH, T0
from tests.test_sentiment import FakeFinBertPipeline

BASE = datetime(2025, 1, 1, 0, 0, tzinfo=UTC)


def _write_research_config(
    tmp_path: Path,
    *,
    config_mutator=None,
    influencers_mutator=None,
) -> Path:
    config_data = yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8"))
    if config_mutator is not None:
        config_mutator(config_data)
    trust_data = yaml.safe_load(
        (CONFIG_PATH.parent / "source_trust.yaml").read_text(encoding="utf-8")
    )
    influencer_data = yaml.safe_load(
        (CONFIG_PATH.parent / "influencers.yaml").read_text(encoding="utf-8")
    )
    if influencers_mutator is not None:
        influencers_mutator(influencer_data)
    config_dir = tmp_path / "config"
    config_dir.mkdir(parents=True, exist_ok=True)
    config_path = config_dir / "config.yaml"
    config_path.write_text(yaml.safe_dump(config_data, sort_keys=False), encoding="utf-8")
    (config_dir / "source_trust.yaml").write_text(
        yaml.safe_dump(trust_data, sort_keys=False), encoding="utf-8"
    )
    (config_dir / "influencers.yaml").write_text(
        yaml.safe_dump(influencer_data, sort_keys=False), encoding="utf-8"
    )
    return config_path


def _bars(count: int, *, freq: str, seed: int = 11) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    returns = rng.normal(0.0, 0.004, size=count)
    close = 100.0 * np.exp(np.cumsum(returns))
    open_price = np.concatenate([[100.0], close[:-1]])
    high = np.maximum(open_price, close) * 1.001
    low = np.minimum(open_price, close) * 0.999
    volume = rng.uniform(10.0, 100.0, size=count)
    return pd.DataFrame(
        {
            "timestamp_utc": pd.date_range(BASE, periods=count, freq=freq, tz="UTC"),
            "open": open_price,
            "high": high,
            "low": low,
            "close": close,
            "volume": volume,
        }
    )


def _stream_posts(rows: list[dict[str, object]]) -> pd.DataFrame:
    base = {
        "post_id": "post",
        "timestamp_utc": BASE,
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
    records: list[dict[str, object]] = []
    for index, row in enumerate(rows):
        record = dict(base)
        record["post_id"] = f"post-{index}"
        record["cluster_id"] = f"c{index}"
        record.update(row)
        records.append(record)
    return pd.DataFrame(records)


def _rss_xml(*, guid: str, link: str, title: str, description: str) -> bytes:
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
  <channel>
    <title>Synthetic Test Feed</title>
    <item>
      <title>{title}</title>
      <link>{link}</link>
      <guid>{guid}</guid>
      <pubDate>Wed, 01 Jan 2025 12:00:00 GMT</pubDate>
      <description>{description}</description>
    </item>
  </channel>
</rss>
""".encode()


def test_frequency_helpers_convert_durations_and_reject_invalid_inputs() -> None:
    assert bar_delta("1h") == pd.Timedelta(hours=1)
    assert bar_delta("4h") == pd.Timedelta(hours=4)
    assert frequency_hours("1h") == pytest.approx(1.0)
    assert frequency_hours("4h") == pytest.approx(4.0)
    assert bars_for_hours(24, "1h") == 24
    assert bars_for_hours(24, "4h") == 6
    assert bars_for_hours(1, "4h") == 1  # clamped to at least one bar
    assert bars_per_year("1h") == pytest.approx(8760.0)
    assert bars_per_year("4h") == pytest.approx(2190.0)
    assert floor_to_frequency(datetime(2025, 1, 1, 5, 30, tzinfo=UTC), "4h") == datetime(
        2025, 1, 1, 4, 0, tzinfo=UTC
    )

    with pytest.raises(ValueError, match="positive"):
        bar_delta("0h")
    with pytest.raises(ValueError, match="positive"):
        bars_for_hours(0, "1h")
    with pytest.raises(ValueError, match="positive"):
        bars_for_hours(float("nan"), "1h")
    with pytest.raises(ValueError, match="timezone-aware"):
        floor_to_frequency(datetime(2025, 1, 1, 5, 30), "4h")


def test_market_features_on_4h_bars_use_six_bar_volatility_window() -> None:
    bars = _bars(80, freq="4h")
    features = compute_market_features(
        bars,
        coin="BTC",
        freq="4h",
        return_lags=[1, 2, 3, 6, 12, 24],
    )
    assert ((features["timestamp_utc"].diff().dropna()) == pd.Timedelta(hours=4)).all()

    log_return = np.log(bars["close"] / bars["close"].shift(1))
    expected_vol = log_return.rolling(window=6, min_periods=6).std(ddof=0)
    expected = pd.Series(
        expected_vol.to_numpy(), index=pd.DatetimeIndex(bars["timestamp_utc"])
    )
    actual = features.set_index(pd.DatetimeIndex(features["timestamp_utc"]))["volatility_24h"]
    assert actual.notna().all()
    np.testing.assert_allclose(actual.to_numpy(), expected.reindex(actual.index).to_numpy())

    # Stringently verify this is a wall-clock 24h (6-bar) window, not 24 bars.
    wrong_vol = log_return.rolling(window=24, min_periods=24).std(ddof=0)
    wrong = pd.Series(wrong_vol.to_numpy(), index=pd.DatetimeIndex(bars["timestamp_utc"]))
    assert not np.allclose(actual.to_numpy(), wrong.reindex(actual.index).to_numpy())


def test_stream_features_on_4h_bars_bucket_posts_and_use_4h_bar_close() -> None:
    grid = pd.date_range(BASE, periods=3, freq="4h", tz="UTC")
    posts = _stream_posts(
        [
            {"timestamp_utc": BASE + timedelta(hours=1), "s": 1.0},
            {"timestamp_utc": BASE + timedelta(hours=5), "s": -1.0},
        ]
    )
    features = stream_features(posts, "news", k=1.0, index=grid, coins=["BTC"], freq="4h")
    assert features["timestamp_utc"].tolist() == list(grid)
    assert features["S"].tolist() == pytest.approx([0.5, -0.5, 0.0])
    assert features["dS"].tolist() == pytest.approx([0.0, -1.0, 0.5])
    assert features["missing"].tolist() == [False, False, True]

    inside = BASE + timedelta(minutes=10)
    usable_ts = BASE + timedelta(hours=4)  # exactly at 4h bar close
    late_ts = BASE + timedelta(hours=4, seconds=1)
    posts = _stream_posts(
        [
            {
                "timestamp_utc": inside,
                "s": 1.0,
                "engagement": {"likes": 9, "reposts": 0, "replies": 0},
                "engagement_collected_at_utc": usable_ts,
            },
            {
                "timestamp_utc": inside,
                "s": 1.0,
                "engagement": {"likes": 9, "reposts": 0, "replies": 0},
                "engagement_collected_at_utc": late_ts,
            },
        ]
    )
    features = stream_features(
        posts, "news", k=1.0, index=grid[:1], coins=["BTC"], freq="4h"
    )
    usable_weight = np.log1p(9.0)
    expected_s = (usable_weight * 1.0 + 1.0 * 1.0) / (usable_weight + 1.0 + 1.0)
    assert features["S"].iloc[0] == pytest.approx(expected_s)

    diagnostics = engagement_snapshot_diagnostics(posts, freq="4h")
    assert diagnostics["snapshot_usable"] == 1
    assert diagnostics["snapshot_after_bar_close"] == 1
    assert diagnostics["fallback_to_one"] == 1


def test_regime_4h_uses_wall_clock_vol_window_without_future_leakage() -> None:
    prices = _bars(60, freq="4h")[["timestamp_utc", "close"]]
    train_end = prices["timestamp_utc"].iloc[49]
    cutoffs = fit_regime(prices, train_end, 0.8, vol_window_hours=24, freq="4h")
    assert cutoffs.vol_window_hours == 24
    inferred = fit_regime(prices, train_end, 0.8, vol_window_hours=24)
    assert inferred.vol_threshold == pytest.approx(cutoffs.vol_threshold)

    returns = np.log(prices["close"] / prices["close"].shift(1))
    expected_vol = returns.rolling(6, min_periods=6).std(ddof=0).iloc[:50].dropna()
    assert cutoffs.vol_threshold == pytest.approx(np.quantile(expected_vol, 0.8))

    labels = label_regime(prices, cutoffs, freq="4h")
    assert labels.iloc[:6].isna().all()
    assert set(labels.iloc[6:].dropna()) <= {"bull", "bear", "high-vol"}

    altered = prices.copy()
    altered.loc[50:, "close"] = 1.0
    refit = fit_regime(altered, train_end, 0.8, vol_window_hours=24, freq="4h")
    assert refit.vol_threshold == pytest.approx(cutoffs.vol_threshold)


def test_influencer_4h_response_horizon_signal_decay_and_preview_frequency() -> None:
    prices = pd.DataFrame(
        {
            "timestamp_utc": pd.date_range(BASE, periods=8, freq="4h", tz="UTC"),
            "close": 100.0 * np.exp(0.01 * np.arange(1, 9)),
        }
    )
    posts = pd.DataFrame(
        {
            "post_id": ["p1", "p2"],
            "timestamp_utc": [BASE + timedelta(minutes=30), BASE + timedelta(hours=4, minutes=30)],
            "source_type": ["influencer", "influencer"],
            "coin": ["BTC", "BTC"],
            "author_id": ["alice", "bob"],
            "s": [1.0, 1.0],
        }
    )
    # h=3h uses the first 4h bar at or after t_e+3h, i.e. the next 4h bar.
    train_end = BASE + timedelta(hours=4)
    beta = estimate_beta(
        posts,
        prices,
        train_end,
        h=3,
        lam=0.0,
        freq="4h",
    )
    expected = float(np.log(prices["close"].iloc[1] / prices["close"].iloc[0]))
    assert beta == pytest.approx({"alice": expected})
    # h=5h needs the bar two 4h steps ahead, which is after train_end.
    assert estimate_beta(posts, prices, train_end, h=5, lam=0.0, freq="4h") == {}

    signal = influencer_signal(
        posts.iloc[[0]],
        {"alice": 1.0},
        tau=6.0,
        index=pd.DatetimeIndex(prices["timestamp_utc"].iloc[:2]),
        freq="4h",
    )
    assert signal.iloc[0] == pytest.approx(1.0)
    assert signal.iloc[1] == pytest.approx(float(np.exp(-4.0 / 6.0)))


def test_influencer_tuning_propagates_4h_frequency(monkeypatch: pytest.MonkeyPatch) -> None:
    import cryptoverse.sentiment.influencer_signal as module

    train_index = pd.date_range(BASE, periods=12, freq="4h", tz="UTC")
    targets = pd.Series(np.linspace(0.005, 0.02, 12), index=train_index)
    posts = pd.DataFrame(
        {
            "post_id": ["p1"],
            "timestamp_utc": [BASE],
            "source_type": ["influencer"],
            "coin": ["BTC"],
            "author_id": ["alice"],
            "s": [1.0],
        }
    )
    prices = pd.DataFrame({"timestamp_utc": train_index, "close": np.linspace(100.0, 112.0, 12)})
    beta_calls: list[dict[str, object]] = []
    signal_calls: list[dict[str, object]] = []

    def fake_estimate_beta(posts_arg, prices_arg, train_end, h, lam, **kwargs):
        beta_calls.append({"h": h, "freq": kwargs.get("freq")})
        return {"alice": 1.0}

    def fake_signal(posts_arg, beta, tau, index, **kwargs):
        signal_calls.append({"tau": tau, "freq": kwargs.get("freq")})
        return pd.Series(np.linspace(1.0, 2.0, len(index)), index=index)

    monkeypatch.setattr(module, "estimate_beta", fake_estimate_beta)
    monkeypatch.setattr(module, "influencer_signal", fake_signal)
    result = module.tune_influencer_hyperparameters(
        posts,
        prices,
        train_index,
        targets,
        validation_fraction=0.25,
        h_grid=[1, 3, 6],
        tau_grid=[3.0, 6.0],
        lam=1.0,
        default_h=3,
        default_tau=6.0,
        freq="4h",
    )
    assert result["frequency"] == "4h"
    assert result["tuned"] is True
    assert beta_calls and all(call["freq"] == "4h" for call in beta_calls)
    assert signal_calls and all(call["freq"] == "4h" for call in signal_calls)


def test_backtest_sharpe_annualization_uses_configured_frequency() -> None:
    p_up = [0.9, 0.9, 0.1, 0.9]
    returns = [0.01, 0.02, 0.03, 0.01]
    hourly = backtest(p_up, returns, 0.001, 0.0005, threshold=0.5)
    four_hour = backtest(p_up, returns, 0.001, 0.0005, threshold=0.5, freq="4h")
    assert four_hour.net_return == pytest.approx(hourly.net_return)
    assert four_hour.sharpe == pytest.approx(hourly.sharpe / 2.0)


def test_source_statuses_report_initial_configuration() -> None:
    config = load_config(CONFIG_PATH)
    trust = load_source_trust(CONFIG_PATH.parent / "source_trust.yaml")
    influencers = load_influencers(CONFIG_PATH.parent / "influencers.yaml")
    statuses = source_statuses(
        config,
        trust_config=trust,
        influencer_config=influencers,
        environ={},
    )
    assert statuses["binance"]["status"] == "working"
    assert "4h" in statuses["binance"]["detail"]
    assert "6 coin" in statuses["binance"]["detail"]
    assert statuses["news"]["status"] == "working"
    for feed_name in ("cointelegraph", "decrypt", "bitcoinmagazine", "cryptoslate"):
        assert feed_name in statuses["news"]["detail"]
    assert statuses["reddit"]["status"] == "mock"
    assert statuses["influencer"]["status"] == "disabled"
    assert "budget" in statuses["influencer"]["detail"] or "approval" in statuses["influencer"]["detail"]
    assert statuses["telegram"]["status"] == "disabled"
    assert set(statuses) == {"binance", "news", "reddit", "influencer", "telegram"}
    assert source_status_list(statuses) == statuses


def test_source_statuses_report_missing_credentials_and_errors_without_crashing() -> None:
    config = load_config(CONFIG_PATH)
    config.sources.reddit.enabled = True
    config.sources.reddit.mock = False
    config.sources.influencer.enabled = True
    config.influencer.budget.max_reads_per_day = 10
    config.influencer.budget.max_total_reads = 10
    config.sources.telegram.enabled = True
    config.sources.telegram.channels = ["example_channel"]
    statuses = source_statuses(
        config,
        trust_config=None,
        influencer_config=None,
        environ={},
        errors={"binance": "synthetic upstream error"},
    )
    assert statuses["binance"] == {"status": "error", "detail": "synthetic upstream error"}
    assert statuses["news"]["status"] == "error"
    assert statuses["reddit"]["status"] == "awaiting_credentials"
    assert "REDDIT_CLIENT_ID" in statuses["reddit"]["detail"]
    assert statuses["influencer"]["status"] == "awaiting_credentials"
    assert "X_BEARER_TOKEN" in statuses["influencer"]["detail"]
    assert statuses["telegram"]["status"] == "awaiting_credentials"
    assert "TELEGRAM_BOT_TOKEN" in statuses["telegram"]["detail"]


def test_reddit_mock_mode_is_labelled_deterministic_and_makes_no_network_calls(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = load_config(CONFIG_PATH)
    assert config.sources.reddit.enabled is False
    assert config.sources.reddit.mock is True

    def forbid(*args, **kwargs):
        raise AssertionError("Reddit network/credential path must not run in mock mode")

    monkeypatch.setattr(RedditClient, "__init__", forbid)
    monkeypatch.setattr("cryptoverse.ingest.social.reddit_credentials_from_env", forbid)

    start, end = T0, T0 + timedelta(hours=2)
    collected = T0 + timedelta(hours=3)
    direct_a = mock_reddit_posts(config, start, end, collected_at=collected)
    direct_b = mock_reddit_posts(config, start, end, collected_at=collected)
    assert direct_a == direct_b
    assert direct_a

    summaries = ingest_reddit(
        config,
        start_utc=start,
        end_utc=end,
        base_dir=tmp_path,
        collected_at=collected,
        run_id="reddit-mock-test",
    )
    assert len(summaries) == len(config.sources.reddit.subreddits)
    assert all(summary.mock for summary in summaries)
    assert all(summary.error is None for summary in summaries)
    stored = read_raw_posts(tmp_path / "data/raw", source_types=["crowd"])
    assert len(stored) == sum(summary.written for summary in summaries) == 30
    assert {post.platform for post in stored} == {"reddit_mock"}
    assert all(post.post_id.startswith("mock-reddit:") for post in stored)
    assert all("[SYNTHETIC MOCK REDDIT - NOT REAL DATA]" in post.text for post in stored)
    assert all(start <= post.timestamp_utc < end for post in stored)

    second = ingest_reddit(
        config,
        start_utc=start,
        end_utc=end,
        base_dir=tmp_path,
        collected_at=collected,
        run_id="reddit-mock-test-2",
    )
    assert sum(summary.written for summary in second) == 0
    assert sum(summary.skipped for summary in second) == 30

    # With mock disabled and official collection disabled, ingestion is a no-op.
    official_disabled = config.model_copy(
        update={
            "sources": config.sources.model_copy(
                update={"reddit": config.sources.reddit.model_copy(update={"mock": False})}
            )
        }
    )
    assert (
        ingest_reddit(
            official_disabled,
            start_utc=start,
            end_utc=end,
            base_dir=tmp_path / "official",
            run_id="reddit-disabled-test",
        )
        == []
    )
    assert not (tmp_path / "official" / "data").exists()


def test_x_disabled_zero_budget_and_unconfigured_accounts_make_no_network_calls(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = load_config(CONFIG_PATH)
    accounts = _influencer_accounts()
    assert config.sources.influencer.enabled is False
    assert config.influencer.budget.max_reads_per_day == 0
    assert config.influencer.budget.max_total_reads == 0
    assert accounts.accounts

    def forbid(*args, **kwargs):
        raise AssertionError("X client must not be constructed")

    monkeypatch.setattr("cryptoverse.ingest.influencers.XClient", forbid)
    assert (
        ingest_influencers(
            config,
            accounts,
            start_utc=T0,
            end_utc=T0 + timedelta(hours=1),
            base_dir=tmp_path,
            run_id="x-disabled-test",
        )
        == []
    )

    config.sources.influencer.enabled = True
    assert (
        ingest_influencers(
            config,
            accounts,
            start_utc=T0,
            end_utc=T0 + timedelta(hours=1),
            base_dir=tmp_path,
            run_id="x-zero-budget-test",
        )
        == []
    )
    assert not (tmp_path / "data").exists()


def _influencer_accounts() -> InfluencerListConfig:
    return InfluencerListConfig(
        inclusion_rule="Synthetic test fixture only",
        accounts=[
            InfluencerAccountConfig(
                handle="synthetic_account",
                reason="Synthetic test fixture only",
                added_by="tests",
            )
        ],
    )


def test_telegram_placeholder_is_disabled_and_makes_no_network_calls(tmp_path: Path) -> None:
    config = load_config(CONFIG_PATH)
    assert config.sources.telegram.enabled is False
    assert config.sources.telegram.mode == "public_channel"
    assert config.sources.telegram.channels == []
    assert (
        ingest_telegram(
            config,
            start_utc=T0,
            end_utc=T0 + timedelta(hours=1),
            base_dir=tmp_path,
        )
        == []
    )
    assert not (tmp_path / "data").exists()

    enabled = config.model_copy(
        update={
            "sources": config.sources.model_copy(
                update={
                    "telegram": config.sources.telegram.model_copy(
                        update={"enabled": True, "channels": ["example_channel"]}
                    )
                }
            )
        }
    )
    with pytest.raises(TelegramError, match="placeholder"):
        ingest_telegram(
            enabled,
            start_utc=T0,
            end_utc=T0 + timedelta(hours=1),
            base_dir=tmp_path,
        )
    assert not (tmp_path / "data").exists()


def test_rss_news_ingestion_attribution_dedup_trust_and_sentiment(tmp_path: Path) -> None:
    config = load_config(CONFIG_PATH)
    trust = load_source_trust(CONFIG_PATH.parent / "source_trust.yaml")
    title = "Bitcoin surges as institutional demand grows"
    description = "BTC traders watch the market."
    xml_by_url = {
        feed.url: _rss_xml(
            guid=f"article-{feed.name}",
            link=f"https://news.example.invalid/{feed.name}",
            title=title,
            description=description,
        )
        for feed in trust.feeds
    }
    calls: list[str] = []

    class FakeNewsClient:
        def fetch(self, url: str) -> bytes:
            calls.append(url)
            return xml_by_url[url]

    client = FakeNewsClient()
    start, end = T0 - timedelta(hours=1), T0 + timedelta(hours=1)
    summaries = ingest_news(
        config,
        trust,
        start_utc=start,
        end_utc=end,
        base_dir=tmp_path,
        client=client,
        collected_at=T0 + timedelta(hours=2),
        run_id="rss-integration-test",
    )
    assert [summary.feed for summary in summaries] == [feed.name for feed in trust.feeds]
    assert all(summary.error is None for summary in summaries)
    assert all(summary.fetched == 1 and summary.written == 1 for summary in summaries)
    assert calls == [feed.url for feed in trust.feeds]

    raw_posts = read_raw_posts(tmp_path / "data/raw", source_types=["news"])
    assert len(raw_posts) == 4
    assert {post.author_id for post in raw_posts} == {feed.name for feed in trust.feeds}
    assert all(post.platform == "rss" for post in raw_posts)
    assert all(post.coin == "BTC" for post in raw_posts)
    assert all("Bitcoin surges" in post.text for post in raw_posts)
    assert len({post.url_or_id for post in raw_posts}) == 4

    raw_frame = raw_posts_frame(raw_posts)
    clusters = cluster_duplicates(raw_frame, theta=config.filtering.duplicate_cosine_threshold)
    assert clusters["cluster_size"].tolist() == [4, 4, 4, 4]
    assert clusters["novelty"].tolist() == pytest.approx([0.25, 0.25, 0.25, 0.25])
    assert clusters["cluster_id"].nunique() == 1

    tier_by_feed = {"cointelegraph": 1.0, "decrypt": 1.0, "bitcoinmagazine": 0.7, "cryptoslate": 0.7}
    expected_trust = raw_frame["author_id"].map(tier_by_feed)
    assert resolve_trust(raw_frame, trust).tolist() == pytest.approx(expected_trust.tolist())

    filtered = pd.DataFrame(
        {
            "post_id": raw_frame["post_id"],
            "kappa": 1,
            "cluster_id": clusters["cluster_id"],
            "cluster_size": clusters["cluster_size"],
            "novelty": clusters["novelty"],
            "bot_prob": 0.0,
            "flags": [[] for _ in range(len(raw_frame))],
        }
    )
    scorer = FinBertScorer(
        "ProsusAI/finbert",
        batch_size=4,
        cache_path=tmp_path / "data/interim/finbert_cache.parquet",
        pipeline_factory=lambda model_name: FakeFinBertPipeline(),
    )
    scored = score_posts(raw_frame, filtered, trust, scorer)
    assert scored["trust"].tolist() == pytest.approx(expected_trust.tolist())
    assert (scored["s"] > 0).all()
    assert (scored["w"] > 0).all()

    failed = trust.model_copy(
        update={
            "feeds": [
                *trust.feeds[:1],
                trust.feeds[1].model_copy(update={"url": "https://feeds.example.invalid/bad"}),
            ]
        }
    )

    class PartialNewsClient:
        def fetch(self, url: str) -> bytes:
            if url.endswith("/bad"):
                raise NewsError("feed request failed (status 503): unavailable")
            return xml_by_url[trust.feeds[0].url]

    partial = ingest_news(
        config,
        failed,
        start_utc=start,
        end_utc=end,
        base_dir=tmp_path,
        client=PartialNewsClient(),
        collected_at=T0 + timedelta(hours=2),
        run_id="rss-partial-failure",
    )
    assert partial[0].error is None and partial[0].skipped == 1  # already stored by first run
    assert partial[1].error and "status 503" in partial[1].error


def test_six_coin_aliases_cover_initial_testing_universe() -> None:
    coins = ["BTC", "ETH", "SOL", "BNB", "XRP", "DOGE"]
    assert extract_coins("BNB, XRP and Dogecoin move with Bitcoin", coins) == [
        "BTC",
        "BNB",
        "XRP",
        "DOGE",
    ]
    assert extract_coins("solution ethernet", coins) == []


def test_cli_ingest_prints_source_statuses_and_handles_missing_credentials(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    config_path = _write_research_config(tmp_path)
    assert (
        cli_main(
            [
                "ingest",
                "--config",
                str(config_path),
                "--source",
                "telegram",
                "--start",
                "2025-01-01T00:00:00Z",
                "--end",
                "2025-01-01T04:00:00Z",
            ]
        )
        == 0
    )
    output = capsys.readouterr().out
    assert "source binance: status=working" in output
    assert "source news: status=working" in output
    assert "source reddit: status=mock" in output
    assert "source influencer: status=disabled" in output
    assert "source telegram: status=disabled" in output

    capsys.readouterr()
    assert (
        cli_main(
            [
                "ingest",
                "--config",
                str(config_path),
                "--source",
                "reddit",
                "--start",
                "2025-01-01T00:00:00Z",
                "--end",
                "2025-01-01T02:00:00Z",
            ]
        )
        == 0
    )
    output = capsys.readouterr().out
    assert "reddit mock r/CryptoCurrency: fetched=6 written=6 skipped=0" in output
    stored = read_raw_posts(tmp_path / "data/raw", source_types=["crowd"])
    assert len(stored) == 30
    assert {post.platform for post in stored} == {"reddit_mock"}

    # Missing credentials for enabled official integrations must not crash the CLI.
    for name in (
        "REDDIT_CLIENT_ID",
        "REDDIT_CLIENT_SECRET",
        "REDDIT_USER_AGENT",
        "X_BEARER_TOKEN",
        "TELEGRAM_BOT_TOKEN",
    ):
        monkeypatch.delenv(name, raising=False)

    def enable_official_sources(data: dict) -> None:
        data["sources"]["reddit"]["enabled"] = True
        data["sources"]["reddit"]["mock"] = False
        data["sources"]["influencer"]["enabled"] = True
        data["influencer"]["budget"]["max_reads_per_day"] = 10
        data["influencer"]["budget"]["max_total_reads"] = 10
        data["sources"]["telegram"]["enabled"] = True
        data["sources"]["telegram"]["channels"] = ["example_channel"]

    def add_account(data: dict) -> None:
        data["accounts"] = [
            {
                "handle": "synthetic_account",
                "platform": "x",
                "reason": "Synthetic test fixture only",
                "added_by": "tests",
            }
        ]

    missing_dir = tmp_path / "missing-creds"
    missing_config = _write_research_config(
        missing_dir,
        config_mutator=enable_official_sources,
        influencers_mutator=add_account,
    )
    assert (
        cli_main(
            [
                "ingest",
                "--config",
                str(missing_config),
                "--source",
                "reddit",
                "--source",
                "influencer",
                "--source",
                "telegram",
                "--start",
                "2025-01-01T00:00:00Z",
                "--end",
                "2025-01-01T02:00:00Z",
            ]
        )
        == 0
    )
    output = capsys.readouterr().out
    assert "source reddit: status=awaiting_credentials" in output
    assert "source influencer: status=awaiting_credentials" in output
    assert "source telegram: status=awaiting_credentials" in output
    assert "reddit: skipped" in output
    assert "influencer: skipped" in output
    assert "telegram: skipped" in output
    assert not (missing_dir / "data/raw/crowd").exists()
    assert not (missing_dir / "data/raw/influencer").exists()


def test_api_health_reports_source_statuses_and_missing_configs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config_path = _write_research_config(tmp_path)
    with TestClient(create_app(config_path=config_path)) as client:
        response = client.get("/health")
        assert response.status_code == 200
        payload = response.json()
        HealthResponse.model_validate(payload)
        assert payload["status"] == "ok"
        assert payload["sources"]["binance"]["status"] == "working"
        assert payload["sources"]["news"]["status"] == "working"
        assert payload["sources"]["reddit"]["status"] == "mock"
        assert payload["sources"]["influencer"]["status"] == "disabled"
        assert payload["sources"]["telegram"]["status"] == "disabled"

    for name in (
        "REDDIT_CLIENT_ID",
        "REDDIT_CLIENT_SECRET",
        "REDDIT_USER_AGENT",
        "X_BEARER_TOKEN",
        "TELEGRAM_BOT_TOKEN",
    ):
        monkeypatch.delenv(name, raising=False)

    def enable_official_sources(data: dict) -> None:
        data["sources"]["reddit"]["enabled"] = True
        data["sources"]["reddit"]["mock"] = False
        data["sources"]["influencer"]["enabled"] = True
        data["influencer"]["budget"]["max_reads_per_day"] = 10
        data["influencer"]["budget"]["max_total_reads"] = 10
        data["sources"]["telegram"]["enabled"] = True

    broken_dir = tmp_path / "broken"
    broken_config = _write_research_config(
        broken_dir,
        config_mutator=enable_official_sources,
    )
    (broken_dir / "config/source_trust.yaml").unlink()
    with TestClient(create_app(config_path=broken_config)) as client:
        response = client.get("/health")
        assert response.status_code == 200
        payload = response.json()
        HealthResponse.model_validate(payload)
        assert payload["sources"]["binance"]["status"] == "working"
        assert payload["sources"]["news"]["status"] == "error"
        assert payload["sources"]["reddit"]["status"] == "awaiting_credentials"
        assert payload["sources"]["influencer"]["status"] == "awaiting_credentials"
        assert payload["sources"]["telegram"]["status"] == "awaiting_credentials"
