"""Saved-model inference endpoint (never trains inside a request)."""

from __future__ import annotations

from fastapi import APIRouter

from ..dependencies import ServiceDep
from ..schemas import PredictRequest, PredictResponse

router = APIRouter(tags=["predict"])


@router.post("/predict", response_model=PredictResponse)
def predict(payload: PredictRequest, service: ServiceDep) -> dict:
    """Predict next-hour return/direction with a saved XGBoost artifact."""
    return service.predict(
        payload.coin,
        payload.hour,
        model=payload.model,
        setting=payload.setting,
        run_id=payload.run_id,
    )
