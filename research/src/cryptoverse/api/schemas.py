"""Pydantic request and response schemas for the read-only research API."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from ..schemas import CoinCode, UtcDatetime

StreamName = Literal["news", "crowd", "influencer"]
ModelName = Literal["xgboost", "credsent_xgb"]
SettingName = Literal["A", "B", "C"]
SourceStatusName = Literal["working", "disabled", "awaiting_credentials", "mock", "error"]


class ApiModel(BaseModel):
    """Base API schema that rejects unknown request/response fields."""

    model_config = ConfigDict(extra="forbid")


class Envelope(ApiModel):
    """Common metadata required on every API response body."""

    model_version: str
    last_updated: UtcDatetime


class ErrorResponse(Envelope):
    detail: Any


class SourceStatus(ApiModel):
    status: SourceStatusName
    detail: str


class HealthResponse(Envelope):
    status: Literal["ok"] = "ok"
    service: str
    version: str
    sources: dict[str, SourceStatus] = Field(default_factory=dict)


class CoinInfo(ApiModel):
    coin: CoinCode
    has_market_features: bool
    has_hourly_features: bool


class CoinsResponse(Envelope):
    synthetic_demo: bool
    items: list[CoinInfo]
    total: int = Field(ge=0)
    limit: int = Field(ge=1)
    offset: int = Field(ge=0)


class PriceBar(ApiModel):
    coin: CoinCode
    timestamp_utc: UtcDatetime
    open: float = Field(gt=0)
    high: float = Field(gt=0)
    low: float = Field(gt=0)
    close: float = Field(gt=0)
    volume: float = Field(ge=0)


class PricesResponse(Envelope):
    synthetic_demo: bool
    coin: CoinCode
    start: UtcDatetime | None
    end: UtcDatetime | None
    items: list[PriceBar]
    total: int = Field(ge=0)
    limit: int = Field(ge=1)
    offset: int = Field(ge=0)
    source: str


class SentimentPoint(ApiModel):
    coin: CoinCode
    timestamp_utc: UtcDatetime
    stream: StreamName
    S: float | None = None
    dS: float | None = None
    D: float | None = None
    A: float | None = None
    S_plain: float | None = None
    missing: bool | None = None
    I_influencer: float | None = None


class SentimentResponse(Envelope):
    synthetic_demo: bool
    coin: CoinCode
    stream: StreamName
    start: UtcDatetime | None
    end: UtcDatetime | None
    items: list[SentimentPoint]
    total: int = Field(ge=0)
    limit: int = Field(ge=1)
    offset: int = Field(ge=0)
    source: str


class FeatureRecord(ApiModel):
    """One stored feature row; extra columns are preserved verbatim."""

    model_config = ConfigDict(extra="allow")

    coin: CoinCode
    timestamp_utc: UtcDatetime


class FeaturesResponse(Envelope):
    synthetic_demo: bool
    coin: CoinCode
    source: str
    complete: bool
    items: list[FeatureRecord]
    total: int = Field(ge=0)
    limit: int = Field(ge=1)
    offset: int = Field(ge=0)


class ExperimentSummary(ApiModel):
    run_id: str
    created_at_utc: UtcDatetime
    git_hash: str
    git_dirty: bool | None
    seed: int
    coins: list[str]
    models: list[str]
    settings: list[str]
    n_results: int = Field(ge=0)
    n_skipped: int = Field(ge=0)
    has_report: bool
    has_backtest: bool
    has_ablation: bool
    synthetic_demo: bool


class ExperimentsResponse(Envelope):
    synthetic_demo: bool
    items: list[ExperimentSummary]
    total: int = Field(ge=0)
    limit: int = Field(ge=1)
    offset: int = Field(ge=0)


class ExperimentResultItem(ApiModel):
    """One aggregate metric row; the exact metric columns vary by run phase."""

    model_config = ConfigDict(extra="allow")


class ExperimentResultsResponse(Envelope):
    synthetic_demo: bool
    run_id: str
    metadata: dict[str, Any]
    results_source: str
    items: list[ExperimentResultItem]
    total: int = Field(ge=0)
    limit: int = Field(ge=1)
    offset: int = Field(ge=0)


class BacktestRecord(ApiModel):
    """One backtest row from backtest.parquet."""

    model_config = ConfigDict(extra="allow")


class BacktestResponse(Envelope):
    synthetic_demo: bool
    run_id: str
    items: list[BacktestRecord]
    total: int = Field(ge=0)
    limit: int = Field(ge=1)
    offset: int = Field(ge=0)
    source: str


class PredictRequest(ApiModel):
    coin: CoinCode
    hour: UtcDatetime
    model: ModelName | None = None
    setting: SettingName | None = None
    run_id: str | None = Field(default=None, min_length=1, max_length=128)


class PredictResponse(Envelope):
    run_id: str
    coin: CoinCode
    model: str
    setting: SettingName
    requested_hour_utc: UtcDatetime
    feature_timestamp_utc: UtcDatetime
    feature_source: str
    y_hat_return: float
    p_up: float = Field(ge=0, le=1)
    threshold: float
    position: Literal[0, 1]
    seed: int
    fold: int
    trained_until_utc: UtcDatetime | None = None
    synthetic_demo: bool
