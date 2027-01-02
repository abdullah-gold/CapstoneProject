"""Typed loaders for config/*.yaml. No hard-coded paths or secrets in code."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator

UnitInterval = Annotated[float, Field(ge=0, le=1)]
PositiveInt = Annotated[int, Field(gt=0)]


class ConfigModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ProjectConfig(ConfigModel):
    name: str
    language: str = "en"


class DataConfig(ConfigModel):
    coins: list[str] = Field(min_length=1)
    # Delisted assets are recorded explicitly instead of being dropped from the
    # universe, to avoid survivorship bias (master prompt section 19).
    delisted_coins: list[str] = Field(default_factory=list)
    frequency: Literal["1h", "4h"] = "1h"
    history_months: PositiveInt = 12
    timezone: Literal["UTC"] = "UTC"
    raw_dir: str = "data/raw"
    interim_dir: str = "data/interim"
    processed_dir: str = "data/processed"
    labels_dir: str = "data/labels"
    results_dir: str = "data/results"

    @field_validator("coins")
    @classmethod
    def coins_are_uppercase(cls, coins: list[str]) -> list[str]:
        if any(coin != coin.upper() for coin in coins):
            raise ValueError("coin symbols must be uppercase (for example BTC)")
        return coins

    @field_validator("delisted_coins")
    @classmethod
    def delisted_coins_are_unique_uppercase(cls, coins: list[str]) -> list[str]:
        if any(coin != coin.upper() for coin in coins):
            raise ValueError("delisted coin symbols must be uppercase (for example LUNA)")
        if len(set(coins)) != len(coins):
            raise ValueError("delisted_coins must not contain duplicates")
        return coins


class BinanceSourceConfig(ConfigModel):
    enabled: bool = True
    market: Literal["spot"] = "spot"
    quote_asset: str = "USDT"
    base_url: str = "https://api.binance.com"
    page_limit: int = Field(default=1000, ge=1, le=1000)
    request_timeout_seconds: PositiveInt = 30
    max_retries: int = Field(default=5, ge=0)
    backoff_base_seconds: float = Field(default=0.5, gt=0)
    backoff_max_seconds: float = Field(default=30.0, gt=0)

    @field_validator("quote_asset")
    @classmethod
    def quote_asset_is_uppercase(cls, value: str) -> str:
        if value != value.upper():
            raise ValueError("quote_asset must be uppercase (for example USDT)")
        return value


class NewsSourceConfig(ConfigModel):
    enabled: bool = True
    request_timeout_seconds: PositiveInt = 30
    max_retries: int = Field(default=5, ge=0)
    backoff_base_seconds: float = Field(default=0.5, gt=0)
    backoff_max_seconds: float = Field(default=30.0, gt=0)


class RedditSourceConfig(ConfigModel):
    enabled: bool = True
    subreddits: list[str] = Field(default_factory=list)
    base_url: str = "https://oauth.reddit.com"
    token_url: str = "https://www.reddit.com/api/v1/access_token"
    request_timeout_seconds: PositiveInt = 30
    max_requests_per_minute: PositiveInt = 60
    max_retries: int = Field(default=5, ge=0)
    backoff_base_seconds: float = Field(default=0.5, gt=0)
    backoff_max_seconds: float = Field(default=30.0, gt=0)
    user_cache_file: str = "reddit_users.json"
    language: Literal["en"] = "en"
    # Deterministic synthetic Reddit fixtures for local testing only. Mock mode
    # never makes network calls or requires OAuth credentials.
    mock: bool = False


class InfluencerSourceConfig(ConfigModel):
    enabled: bool = False
    platform: Literal["x"] = "x"
    base_url: str = "https://api.x.com/2"
    max_results_per_request: int = Field(default=100, ge=1, le=100)
    request_timeout_seconds: PositiveInt = 30
    budget_file: str = "x_budget_usage.json"


class TelegramSourceConfig(ConfigModel):
    """Disabled placeholder for future public-channel Telegram support."""

    enabled: bool = False
    mode: Literal["public_channel"] = "public_channel"
    channels: list[str] = Field(default_factory=list)
    base_url: str = "https://api.telegram.org"
    request_timeout_seconds: PositiveInt = 30
    max_retries: int = Field(default=5, ge=0)
    backoff_base_seconds: float = Field(default=0.5, gt=0)
    backoff_max_seconds: float = Field(default=30.0, gt=0)


class SourcesConfig(ConfigModel):
    binance: BinanceSourceConfig
    news: NewsSourceConfig
    reddit: RedditSourceConfig
    influencer: InfluencerSourceConfig
    telegram: TelegramSourceConfig = Field(default_factory=TelegramSourceConfig)


class FilteringConfig(ConfigModel):
    tau_age_days: float = Field(ge=0)
    tau_followers: int = Field(ge=0)
    tau_karma: int = Field(ge=0)
    duplicate_cosine_threshold: UnitInterval
    tune_thresholds: bool = True
    tau_age_grid: list[float] = Field(
        default_factory=lambda: [1.0, 3.0, 7.0, 14.0, 30.0]
    )
    tau_followers_grid: list[int] = Field(
        default_factory=lambda: [0, 5, 10, 25, 50, 100, 500]
    )
    tau_karma_grid: list[int] = Field(
        default_factory=lambda: [0, 5, 10, 25, 50, 100, 500]
    )

    @field_validator("tau_age_grid")
    @classmethod
    def tau_age_grid_nonnegative(cls, values: list[float]) -> list[float]:
        if not values or any(value < 0 for value in values):
            raise ValueError("tau_age_grid must contain non-negative values")
        return values

    @field_validator("tau_followers_grid", "tau_karma_grid")
    @classmethod
    def audience_grid_nonnegative(cls, values: list[int]) -> list[int]:
        if not values or any(value < 0 for value in values):
            raise ValueError("audience threshold grids must contain non-negative values")
        return values


class SentimentConfig(ConfigModel):
    model_name: str
    batch_size: PositiveInt
    shrinkage_k: float = Field(gt=0)


class BudgetConfig(ConfigModel):
    max_reads_per_day: int = Field(ge=0)
    max_total_reads: int = Field(ge=0)


class InfluencerConfig(ConfigModel):
    response_horizon_hours: PositiveInt
    decay_tau_hours: float = Field(gt=0)
    beta_shrinkage_lambda: float = Field(ge=0)
    tune_on_validation: bool = True
    response_horizon_grid: list[int] = Field(
        default_factory=lambda: [1, 2, 3, 4, 5, 6]
    )
    decay_tau_grid: list[float] = Field(
        default_factory=lambda: [1.0, 3.0, 6.0, 12.0, 24.0]
    )
    budget: BudgetConfig

    @field_validator("response_horizon_grid")
    @classmethod
    def response_horizon_grid_positive(cls, values: list[int]) -> list[int]:
        if not values or any(value <= 0 for value in values):
            raise ValueError("response_horizon_grid must contain positive integers")
        return values

    @field_validator("decay_tau_grid")
    @classmethod
    def decay_tau_grid_positive(cls, values: list[float]) -> list[float]:
        if not values or any(value <= 0 for value in values):
            raise ValueError("decay_tau_grid must contain positive values")
        return values


class RegimeConfig(ConfigModel):
    vol_window_hours: PositiveInt
    high_vol_percentile: float = Field(gt=0, le=1)


class FeaturesConfig(ConfigModel):
    sequence_length: PositiveInt
    return_lags_hours: list[PositiveInt] = Field(min_length=1)


class WalkForwardConfig(ConfigModel):
    train_min_share: float = Field(gt=0, lt=1)
    test_window_days: PositiveInt
    step_days: PositiveInt
    embargo_bars: int = Field(ge=0)


class BacktestConfig(ConfigModel):
    fee: UnitInterval
    default_slippage: UnitInterval
    slippage_grid: list[UnitInterval] = Field(min_length=1)
    threshold: float | None = Field(default=None, ge=0, le=1)
    threshold_grid: list[UnitInterval] = Field(
        default_factory=lambda: [0.5, 0.55, 0.6, 0.65, 0.7, 0.75, 0.8, 0.85, 0.9]
    )

    @field_validator("threshold_grid")
    @classmethod
    def threshold_grid_nonempty(cls, values: list[float]) -> list[float]:
        if not values:
            raise ValueError("threshold_grid must not be empty")
        return values


class XGBoostConfig(ConfigModel):
    max_depth: PositiveInt
    n_estimators: PositiveInt = 500
    learning_rate: float = Field(gt=0, le=1)
    subsample: float = Field(gt=0, le=1)
    colsample_bytree: float = Field(gt=0, le=1)
    early_stopping_rounds: PositiveInt


class DLConfig(ConfigModel):
    hidden_size: PositiveInt
    num_layers: PositiveInt
    dropout: UnitInterval
    transformer_layers: PositiveInt
    transformer_heads: PositiveInt
    d_model: PositiveInt
    learning_rate: float = Field(gt=0, le=1)
    max_epochs: PositiveInt
    patience: PositiveInt
    batch_size: PositiveInt = 32
    huber_delta: float = Field(default=1.0, gt=0)

    @field_validator("d_model")
    @classmethod
    def d_model_divisible_by_heads(cls, value: int, info) -> int:
        heads = info.data.get("transformer_heads")
        if heads is not None and value % heads != 0:
            raise ValueError("d_model must be divisible by transformer_heads")
        return value


class ModelsConfig(ConfigModel):
    neural_seeds: PositiveInt
    base_seed: int
    validation_fraction: float = Field(default=0.15, gt=0, lt=0.5)
    svr_c_grid: list[float] = Field(default_factory=lambda: [0.1, 1.0, 10.0])
    svr_epsilon_grid: list[float] = Field(default_factory=lambda: [0.0001, 0.001, 0.01])
    xgboost: XGBoostConfig
    dl: DLConfig

    @field_validator("svr_c_grid")
    @classmethod
    def svr_c_positive(cls, values: list[float]) -> list[float]:
        if not values or any(value <= 0 for value in values):
            raise ValueError("svr_c_grid must contain positive values")
        return values

    @field_validator("svr_epsilon_grid")
    @classmethod
    def svr_epsilon_nonnegative(cls, values: list[float]) -> list[float]:
        if not values or any(value < 0 for value in values):
            raise ValueError("svr_epsilon_grid must contain non-negative values")
        return values


class ApiConfig(ConfigModel):
    """Read-only API settings. Rate limiting is in-memory per client IP."""

    rate_limit_per_minute: PositiveInt = 120
    default_model: Literal["xgboost", "credsent_xgb"] = "xgboost"
    default_setting: Literal["A", "B", "C"] = "A"


class IntervalsConfig(ConfigModel):
    """Optional split-conformal prediction intervals."""

    enabled: bool = False
    coverage: float = Field(default=0.90, gt=0, lt=1)
    calibration_fraction: float = Field(default=0.15, gt=0, lt=0.5)


class AppConfig(ConfigModel):
    project: ProjectConfig
    trust_file: str
    influencers_file: str
    data: DataConfig
    sources: SourcesConfig
    filtering: FilteringConfig
    sentiment: SentimentConfig
    influencer: InfluencerConfig
    regime: RegimeConfig
    features: FeaturesConfig
    walk_forward: WalkForwardConfig
    backtest: BacktestConfig
    models: ModelsConfig
    intervals: IntervalsConfig = Field(default_factory=IntervalsConfig)
    api: ApiConfig = Field(default_factory=ApiConfig)


class NewsTiersConfig(ConfigModel):
    tier_1: UnitInterval
    tier_2: UnitInterval


class FeedConfig(ConfigModel):
    name: str
    url: str
    tier: Literal["tier_1", "tier_2"]
    enabled: bool = True
    language: Literal["en"] = "en"


class CrowdTrustConfig(ConfigModel):
    default: UnitInterval
    subreddits: dict[str, UnitInterval] = Field(default_factory=dict)


class InfluencerTrustConfig(ConfigModel):
    default: UnitInterval


class SourceTrustConfig(ConfigModel):
    news_tiers: NewsTiersConfig
    feeds: list[FeedConfig] = Field(default_factory=list)
    crowd: CrowdTrustConfig
    influencer: InfluencerTrustConfig


class InfluencerAccountConfig(ConfigModel):
    handle: str = Field(min_length=1)
    platform: Literal["x"] = "x"
    reason: str = Field(min_length=1)
    added_by: str | None = None


class InfluencerListConfig(ConfigModel):
    inclusion_rule: str = Field(min_length=1)
    accounts: list[InfluencerAccountConfig] = Field(default_factory=list)


def _read_yaml(path: Path) -> dict:
    if not path.exists():
        raise FileNotFoundError(f"config file not found: {path}")
    with path.open("r", encoding="utf-8") as handle:
        data = yaml.safe_load(handle)
    if not isinstance(data, dict):
        raise ValueError(f"config file must contain a mapping: {path}")
    return data


def load_config(path: Path | str = "config/config.yaml") -> AppConfig:
    """Load and validate config.yaml."""
    return AppConfig.model_validate(_read_yaml(Path(path)))


def load_source_trust(path: Path | str) -> SourceTrustConfig:
    """Load and validate source_trust.yaml."""
    return SourceTrustConfig.model_validate(_read_yaml(Path(path)))


def load_influencers(path: Path | str) -> InfluencerListConfig:
    """Load and validate influencers.yaml."""
    return InfluencerListConfig.model_validate(_read_yaml(Path(path)))
