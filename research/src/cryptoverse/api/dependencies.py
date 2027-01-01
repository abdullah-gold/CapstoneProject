"""Shared FastAPI dependencies and annotated query aliases."""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Query, Request

from .schemas import UtcDatetime
from .service import ApiDataService


def get_service(request: Request) -> ApiDataService:
    """Return the API data service configured for this app instance."""
    return request.app.state.service


ServiceDep = Annotated[ApiDataService, Depends(get_service)]
CoinQuery = Annotated[str, Query(min_length=2, max_length=16)]
LimitQuery = Annotated[int, Query(ge=1, le=1000)]
OffsetQuery = Annotated[int, Query(ge=0)]
UtcStartQuery = Annotated[UtcDatetime | None, Query()]
UtcEndQuery = Annotated[UtcDatetime | None, Query()]
