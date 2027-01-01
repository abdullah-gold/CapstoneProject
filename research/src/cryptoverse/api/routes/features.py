"""Stored hourly feature endpoint."""

from __future__ import annotations

from fastapi import APIRouter

from ..dependencies import CoinQuery, LimitQuery, OffsetQuery, ServiceDep
from ..schemas import FeaturesResponse

router = APIRouter(tags=["features"])


@router.get("/features", response_model=FeaturesResponse)
def features(
    service: ServiceDep,
    coin: CoinQuery,
    limit: LimitQuery = 100,
    offset: OffsetQuery = 0,
) -> dict:
    """Return stored hourly features; falls back to setting-A market features."""
    return service.features(coin, limit=limit, offset=offset)
