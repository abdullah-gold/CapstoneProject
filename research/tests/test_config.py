from __future__ import annotations

from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from cryptoverse.config import load_config, load_influencers, load_source_trust

ROOT = Path(__file__).resolve().parents[1]


def test_shipped_config_loads_with_initial_testing_configuration() -> None:
    cfg = load_config(ROOT / "config/config.yaml")

    assert cfg.project.name == "cryptoverse"
    assert cfg.project.language == "en"
    # Initial-testing configuration: six liquid USDT pairs on 4h bars. This is
    # an approved deviation from the master-prompt BTC/ETH/SOL hourly default;
    # the code keeps 1h compatibility and 1h remains the typed model default.
    assert cfg.data.coins == ["BTC", "ETH", "SOL", "BNB", "XRP", "DOGE"]
    assert cfg.data.delisted_coins == []
    assert cfg.data.frequency == "4h"
    assert cfg.data.history_months == 12
    assert cfg.sources.binance.enabled is True
    assert cfg.sources.binance.base_url == "https://api.binance.com"
    assert cfg.sources.binance.page_limit == 1000
    assert cfg.sources.news.enabled is True
    assert cfg.sources.reddit.enabled is False
    assert cfg.sources.reddit.mock is True
    assert cfg.sources.reddit.subreddits == [
        "CryptoCurrency",
        "Bitcoin",
        "ethereum",
        "solana",
        "CryptoMarkets",
    ]
    assert cfg.sources.influencer.enabled is False
    assert cfg.sources.influencer.platform == "x"
    assert cfg.sources.telegram.enabled is False
    assert cfg.sources.telegram.mode == "public_channel"
    assert cfg.sources.telegram.channels == []
    assert cfg.filtering.tau_age_days == 7
    assert cfg.filtering.tau_followers == 10
    assert cfg.filtering.tau_karma == 10
    assert cfg.filtering.duplicate_cosine_threshold == 0.85
    assert cfg.filtering.tune_thresholds is True
    assert cfg.filtering.tau_age_grid == [1.0, 3.0, 7.0, 14.0, 30.0]
    assert cfg.filtering.tau_followers_grid == [0, 5, 10, 25, 50, 100, 500]
    assert cfg.filtering.tau_karma_grid == [0, 5, 10, 25, 50, 100, 500]
    assert cfg.sentiment.shrinkage_k == 1.0
    assert cfg.influencer.response_horizon_hours == 3
    assert cfg.influencer.decay_tau_hours == 6
    assert cfg.influencer.beta_shrinkage_lambda == 5
    assert cfg.influencer.tune_on_validation is True
    assert cfg.influencer.response_horizon_grid == [1, 2, 3, 4, 5, 6]
    assert cfg.influencer.decay_tau_grid == [1.0, 3.0, 6.0, 12.0, 24.0]
    assert cfg.influencer.budget.max_reads_per_day == 0
    assert cfg.influencer.budget.max_total_reads == 0
    assert cfg.regime.vol_window_hours == 24
    assert cfg.regime.high_vol_percentile == 0.80
    assert cfg.features.sequence_length == 24
    assert cfg.features.return_lags_hours == [1, 2, 3, 6, 12, 24]
    assert cfg.walk_forward.train_min_share == 0.60
    assert cfg.walk_forward.test_window_days == 30
    assert cfg.walk_forward.embargo_bars == 1
    assert cfg.backtest.fee == 0.001
    assert cfg.backtest.default_slippage == 0.0005
    assert cfg.backtest.slippage_grid == [0.0, 0.0005, 0.001, 0.002]
    assert cfg.backtest.threshold is None
    assert cfg.models.neural_seeds == 5
    assert cfg.models.xgboost.max_depth == 4


def test_shipped_source_files_exist_and_have_no_invented_entries() -> None:
    cfg = load_config(ROOT / "config/config.yaml")
    trust_path = ROOT / cfg.trust_file
    influencers_path = ROOT / cfg.influencers_file
    assert trust_path.exists()
    assert influencers_path.exists()

    trust = load_source_trust(trust_path)
    assert trust.news_tiers.tier_1 == 1.0
    assert trust.news_tiers.tier_2 == 0.7
    assert trust.crowd.default == 0.5
    assert trust.influencer.default == 0.8
    assert [(feed.name, feed.url, feed.tier) for feed in trust.feeds] == [
        ("cointelegraph", "https://cointelegraph.com/rss", "tier_1"),
        ("decrypt", "https://decrypt.co/feed", "tier_1"),
        ("bitcoinmagazine", "https://bitcoinmagazine.com/feed/", "tier_2"),
        ("cryptoslate", "https://cryptoslate.com/feed/", "tier_2"),
    ]
    assert all(feed.enabled for feed in trust.feeds)
    assert trust.crowd.subreddits["Bitcoin"] == 0.5

    influencers = load_influencers(influencers_path)
    assert influencers.accounts == []
    assert "crypto market analysis" in influencers.inclusion_rule


def test_config_rejects_unknown_key(tmp_path: Path) -> None:
    data = yaml.safe_load((ROOT / "config/config.yaml").read_text(encoding="utf-8"))
    data["unknown_setting"] = True
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(data), encoding="utf-8")

    with pytest.raises(ValidationError):
        load_config(path)


def test_config_rejects_lowercase_coin_and_invalid_frequency(tmp_path: Path) -> None:
    data = yaml.safe_load((ROOT / "config/config.yaml").read_text(encoding="utf-8"))
    data["data"]["coins"] = ["btc"]
    data["data"]["frequency"] = "5m"
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(data), encoding="utf-8")

    with pytest.raises(ValidationError):
        load_config(path)


def test_config_validates_delisted_coins(tmp_path: Path) -> None:
    data = yaml.safe_load((ROOT / "config/config.yaml").read_text(encoding="utf-8"))
    data["data"]["delisted_coins"] = ["TESTDELIST"]
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    assert load_config(path).data.delisted_coins == ["TESTDELIST"]

    for bad in (["testdelist"], ["DUP", "DUP"]):
        data["data"]["delisted_coins"] = bad
        path.write_text(yaml.safe_dump(data), encoding="utf-8")
        with pytest.raises(ValidationError):
            load_config(path)


def test_config_rejects_non_spot_binance_market_and_lowercase_quote(tmp_path: Path) -> None:
    data = yaml.safe_load((ROOT / "config/config.yaml").read_text(encoding="utf-8"))
    data["sources"]["binance"]["market"] = "futures"
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    with pytest.raises(ValidationError):
        load_config(path)

    data = yaml.safe_load((ROOT / "config/config.yaml").read_text(encoding="utf-8"))
    data["sources"]["binance"]["quote_asset"] = "usdt"
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    with pytest.raises(ValidationError):
        load_config(path)


def test_missing_config_file_fails_clearly(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError, match="config file not found"):
        load_config(tmp_path / "missing.yaml")
