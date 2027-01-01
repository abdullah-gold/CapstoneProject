"""Stored hourly sentiment endpoints."""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Query

from ..dependencies import (
    CoinQuery,
    LimitQuery,
    OffsetQuery,
    ServiceDep,
    UtcEndQuery,
    UtcStartQuery,
)
from ..schemas import SentimentResponse

StreamQuery = Annotated[Literal["news", "crowd", "influencer"], Query()]

router = APIRouter(tags=["sentiment"])


@router.get("/sentiment", response_model=SentimentResponse)
def sentiment(
    service: ServiceDep,
    coin: CoinQuery,
    stream: StreamQuery,
    start: UtcStartQuery = None,
    end: UtcEndQuery = None,
    limit: LimitQuery = 100,
    offset: OffsetQuery = 0,
) -> dict:
    """Return stored hourly sentiment features for one coin and stream."""
    return service.sentiment(coin, stream, start=start, end=end, limit=limit, offset=offset)
