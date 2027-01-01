"""Coins and stored market price endpoints."""

from __future__ import annotations

from fastapi import APIRouter

from ..dependencies import (
    CoinQuery,
    LimitQuery,
    OffsetQuery,
    ServiceDep,
    UtcEndQuery,
    UtcStartQuery,
)
from ..schemas import CoinsResponse, PricesResponse

router = APIRouter(tags=["market"])


@router.get("/coins", response_model=CoinsResponse)
def coins(
    service: ServiceDep,
    limit: LimitQuery = 100,
    offset: OffsetQuery = 0,
) -> dict:
    """List configured coins and which stored feature tables contain them."""
    return service.coins(limit=limit, offset=offset)


@router.get("/prices", response_model=PricesResponse)
def prices(
    service: ServiceDep,
    coin: CoinQuery,
    start: UtcStartQuery = None,
    end: UtcEndQuery = None,
    limit: LimitQuery = 100,
    offset: OffsetQuery = 0,
) -> dict:
    """Return stored hourly market bars for one coin (inclusive time range)."""
    return service.prices(coin, start=start, end=end, limit=limit, offset=offset)
