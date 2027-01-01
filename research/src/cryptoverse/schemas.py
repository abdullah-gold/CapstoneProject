"""Pydantic schemas for the CryptoVerse research data contract.

These models mirror docs/schemas.md. Timestamps must be timezone-aware and are
normalized to UTC. Schemas are strict about JSON/table field names because the
same names are used in JSONL and Parquet outputs.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator


def ensure_utc(value: datetime) -> datetime:
    """Require an aware timestamp and normalize it to UTC."""
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("timestamp must be timezone-aware, for example 2025-01-01T00:00:00Z")
    return value.astimezone(UTC)


UtcDatetime = Annotated[datetime, AfterValidator(ensure_utc)]
CoinCode = Annotated[str, Field(min_length=2, max_length=16, pattern=r"^[A-Z0-9]+$")]
NonEmptyStr = Annotated[str, Field(min_length=1)]

SourceType = Literal["news", "crowd", "influencer"]
Setting = Literal["A", "B", "C"]
RegimeLabel = Literal["bull", "bear", "high-vol"]


class SchemaModel(BaseModel):
    """Base config shared by all table schemas."""

    model_config = ConfigDict(extra="forbid")


class Engagement(SchemaModel):
    """Engagement counts captured at a collection time."""

    likes: int = Field(default=0, ge=0)
    reposts: int = Field(default=0, ge=0)
    replies: int = Field(default=0, ge=0)


class RawPost(SchemaModel):
    """One raw post or article stored append-only in data/raw JSONL.

    Fields extend the base master-prompt schema with collection time (section 19)
    and Reddit-only fields from Part C (section 22).
    """

    post_id: NonEmptyStr
    timestamp_utc: UtcDatetime
    source_type: SourceType
    platform: NonEmptyStr
    coin: CoinCode
    text: str
    author_id: NonEmptyStr
    account_created_utc: UtcDatetime | None = None
    followers: int | None = Field(default=None, ge=0)
    following: int | None = Field(default=None, ge=0)
    karma: int | None = Field(default=None, ge=0)
    subreddit: str | None = None
    engagement: Engagement = Field(default_factory=Engagement)
    engagement_collected_at_utc: UtcDatetime | None = None
    lang: str = Field(min_length=2, max_length=16)
    url_or_id: NonEmptyStr
    collected_at_utc: UtcDatetime


class FilteredPost(SchemaModel):
    """Filtering output for one raw post (data/interim or processed Parquet)."""

    post_id: NonEmptyStr
    kappa: Literal[0, 1]
    cluster_id: NonEmptyStr
    cluster_size: int = Field(ge=1)
    novelty: float = Field(gt=0, le=1)
    bot_prob: float = Field(ge=0, le=1)
    flags: list[str] = Field(default_factory=list)


class ScoredPost(SchemaModel):
    """FinBERT scores and credibility weight for one post."""

    post_id: NonEmptyStr
    p_pos: float = Field(ge=0, le=1)
    p_neu: float = Field(ge=0, le=1)
    p_neg: float = Field(ge=0, le=1)
    s: float = Field(ge=-1, le=1)
    c: float = Field(ge=0, le=1)
    trust: float = Field(ge=0, le=1)
    w: float = Field(ge=0)

    @model_validator(mode="after")
    def check_sentiment_definitions(self) -> ScoredPost:
        if abs(self.s - (self.p_pos - self.p_neg)) > 1e-6:
            raise ValueError("s must equal p_pos - p_neg")
        if abs(self.c - max(self.p_pos, self.p_neu, self.p_neg)) > 1e-6:
            raise ValueError("c must equal max(p_pos, p_neu, p_neg)")
        return self


class HourlyFeature(SchemaModel):
    """One row per coin and hour in the processed feature table.

    timestamp_utc is the bar start t. Features use only information strictly
    before t + 1h; targets describe bar t + 1 and are nullable for the latest bar.
    """

    timestamp_utc: UtcDatetime
    coin: CoinCode

    open: float = Field(gt=0)
    high: float = Field(gt=0)
    low: float = Field(gt=0)
    close: float = Field(gt=0)
    volume: float = Field(ge=0)

    # Market features (setting A base).
    return_lag_1: float
    return_lag_2: float
    return_lag_3: float
    return_lag_6: float
    return_lag_12: float
    return_lag_24: float
    volatility_24h: float = Field(ge=0)
    rsi_14: float = Field(ge=0, le=100)
    macd: float
    macd_signal: float
    macd_hist: float
    volume_change: float
    hour_sin: float = Field(ge=-1, le=1)
    hour_cos: float = Field(ge=-1, le=1)
    day_of_week_sin: float = Field(ge=-1, le=1)
    day_of_week_cos: float = Field(ge=-1, le=1)

    # Credibility-weighted stream features (setting C).
    S_news: float = Field(ge=-1, le=1)
    dS_news: float = Field(ge=-2, le=2)
    D_news: float = Field(ge=0)
    A_news: float = Field(ge=0)
    missing_news: bool
    S_crowd: float = Field(ge=-1, le=1)
    dS_crowd: float = Field(ge=-2, le=2)
    D_crowd: float = Field(ge=0)
    A_crowd: float = Field(ge=0)
    missing_crowd: bool

    # Setting B: plain unfiltered, unweighted mean sentiment.
    S_plain_news: float = Field(ge=-1, le=1)
    S_plain_crowd: float = Field(ge=-1, le=1)

    # Influencer signal; None when the influencer stream is disabled.
    I_influencer: float | None = None

    regime: RegimeLabel

    # Setting C regime interactions: S * 1[regime = g].
    S_news_x_bull: float = Field(ge=-1, le=1)
    S_news_x_bear: float = Field(ge=-1, le=1)
    S_news_x_high_vol: float = Field(ge=-1, le=1)
    S_crowd_x_bull: float = Field(ge=-1, le=1)
    S_crowd_x_bear: float = Field(ge=-1, le=1)
    S_crowd_x_high_vol: float = Field(ge=-1, le=1)

    target_return: float | None = None
    target_direction: Literal[0, 1] | None = None

    @model_validator(mode="after")
    def check_target_direction(self) -> HourlyFeature:
        if self.target_return is not None and self.target_direction is not None:
            expected = 1 if self.target_return > 0 else 0
            if self.target_direction != expected:
                raise ValueError("target_direction must be 1 if target_return > 0 else 0")
        return self


class Prediction(SchemaModel):
    """One model prediction for one coin, fold and timestamp."""

    run_id: NonEmptyStr
    model: NonEmptyStr
    setting: Setting
    coin: CoinCode
    fold: int = Field(ge=0)
    timestamp_utc: UtcDatetime
    y_true_return: float
    y_hat_return: float
    p_up: float = Field(ge=0, le=1)
    y_true_direction: Literal[0, 1]
    seed: int
