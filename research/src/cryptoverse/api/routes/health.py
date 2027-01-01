"""Health endpoint."""

from __future__ import annotations

from fastapi import APIRouter

from ..dependencies import ServiceDep
from ..schemas import HealthResponse

router = APIRouter(tags=["health"])


@router.get("/health", response_model=HealthResponse)
def health(service: ServiceDep) -> dict:
    """Report API liveness and version metadata."""
    return service.health()
