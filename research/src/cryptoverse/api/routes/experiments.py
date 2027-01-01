"""Saved experiment, results and backtest endpoints."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Path

from ..dependencies import LimitQuery, OffsetQuery, ServiceDep
from ..schemas import (
    BacktestResponse,
    ExperimentResultsResponse,
    ExperimentsResponse,
)

RunIdPath = Annotated[str, Path(min_length=1, max_length=128)]

router = APIRouter(tags=["experiments"])


@router.get("/experiments", response_model=ExperimentsResponse)
def experiments(
    service: ServiceDep,
    limit: LimitQuery = 100,
    offset: OffsetQuery = 0,
) -> dict:
    """List saved training/evaluation runs, newest first."""
    return service.experiments(limit=limit, offset=offset)


@router.get("/experiments/{run_id}/results", response_model=ExperimentResultsResponse)
def experiment_results(
    service: ServiceDep,
    run_id: RunIdPath,
    limit: LimitQuery = 100,
    offset: OffsetQuery = 0,
) -> dict:
    """Return saved aggregate metric rows and compact metadata for one run."""
    return service.experiment_results(run_id, limit=limit, offset=offset)


@router.get("/backtest/{run_id}", response_model=BacktestResponse)
def backtest(
    service: ServiceDep,
    run_id: RunIdPath,
    limit: LimitQuery = 100,
    offset: OffsetQuery = 0,
) -> dict:
    """Return stored backtest rows for one run."""
    return service.backtest(run_id, limit=limit, offset=offset)
