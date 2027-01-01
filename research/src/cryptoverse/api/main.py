"""Read-only FastAPI application for stored CryptoVerse research outputs."""

from __future__ import annotations

import logging
import math
import os
import threading
import time
from collections import deque
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from .. import __version__
from ..config import AppConfig, load_config
from ..utils.time import format_utc, utc_now
from .routes import experiments, features, health, market, predict, sentiment
from .service import (
    ApiDataService,
    ApiServiceError,
    DataUnavailableError,
    InvalidRequestError,
    PredictionUnavailableError,
    RunNotFoundError,
)

LOGGER = logging.getLogger(__name__)


class _InMemoryRateLimiter:
    """Fixed-window per-client rate limiter; adequate for local read-only use."""

    def __init__(self, limit_per_minute: int) -> None:
        self.limit = int(limit_per_minute)
        self._events: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def check(self, key: str) -> tuple[bool, int]:
        now = time.monotonic()
        cutoff = now - 60.0
        with self._lock:
            events = self._events.setdefault(key, deque())
            while events and events[0] <= cutoff:
                events.popleft()
            if len(events) >= self.limit:
                retry_after = max(1, int(math.ceil(60.0 - (now - events[0]))))
                return False, retry_after
            events.append(now)
            return True, 0


def _default_config_path() -> Path:
    env_value = os.environ.get("CRYPTOVERSE_CONFIG")
    if env_value:
        return Path(env_value)
    cwd_path = Path.cwd() / "config" / "config.yaml"
    if cwd_path.exists():
        return cwd_path
    return Path(__file__).resolve().parents[3] / "config" / "config.yaml"


def create_app(
    config_path: str | Path | None = None,
    *,
    base_dir: str | Path | None = None,
    config: AppConfig | None = None,
    rate_limit_per_minute: int | None = None,
) -> FastAPI:
    """Create the API app bound to a config and research base directory."""
    resolved_config_path = Path(config_path) if config_path is not None else _default_config_path()
    if config is None:
        config = load_config(resolved_config_path)
    root = Path(base_dir) if base_dir is not None else resolved_config_path.resolve().parent.parent
    service = ApiDataService(config, root)
    limit = int(
        rate_limit_per_minute
        if rate_limit_per_minute is not None
        else config.api.rate_limit_per_minute
    )
    if limit <= 0:
        raise ValueError("rate_limit_per_minute must be positive")

    app = FastAPI(
        title="CryptoVerse Research API",
        version=__version__,
        description=(
            "Read-only research API over stored CryptoVerse artifacts. "
            "Responses never train models; POST /predict uses a saved artifact. "
            "Every response includes model_version and last_updated."
        ),
    )
    app.state.service = service
    app.state.rate_limiter = _InMemoryRateLimiter(limit)

    for router in (
        health.router,
        market.router,
        sentiment.router,
        features.router,
        experiments.router,
        predict.router,
    ):
        app.include_router(router)

    def _json_error(
        status_code: int,
        detail: Any,
        *,
        headers: dict[str, str] | None = None,
    ) -> JSONResponse:
        payload = jsonable_encoder({**service.error_payload(detail)})
        response = JSONResponse(status_code=status_code, content=payload, headers=headers)
        response.headers["X-Model-Version"] = service.service_version
        response.headers["X-Last-Updated"] = format_utc(utc_now())
        return response

    @app.exception_handler(StarletteHTTPException)
    async def http_exception_handler(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        del request
        return _json_error(exc.status_code, exc.detail, headers=exc.headers)

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
        del request
        return _json_error(422, jsonable_encoder(exc.errors()))

    @app.exception_handler(InvalidRequestError)
    async def invalid_request_handler(request: Request, exc: InvalidRequestError) -> JSONResponse:
        del request
        return _json_error(422, str(exc))

    @app.exception_handler(RunNotFoundError)
    async def run_not_found_handler(request: Request, exc: RunNotFoundError) -> JSONResponse:
        del request
        return _json_error(404, str(exc))

    @app.exception_handler(DataUnavailableError)
    async def data_unavailable_handler(request: Request, exc: DataUnavailableError) -> JSONResponse:
        del request
        return _json_error(503, str(exc))

    @app.exception_handler(PredictionUnavailableError)
    async def prediction_unavailable_handler(
        request: Request, exc: PredictionUnavailableError
    ) -> JSONResponse:
        del request
        return _json_error(503, str(exc))

    @app.exception_handler(ApiServiceError)
    async def api_service_error_handler(request: Request, exc: ApiServiceError) -> JSONResponse:
        del request
        return _json_error(400, str(exc))

    @app.exception_handler(Exception)
    async def unexpected_error_handler(request: Request, exc: Exception) -> JSONResponse:
        LOGGER.exception("unhandled API error for %s", request.url.path)
        del exc
        return _json_error(500, "internal server error")

    @app.middleware("http")
    async def headers_and_rate_limit(request: Request, call_next):
        client_key = request.client.host if request.client else "unknown"
        allowed, retry_after = app.state.rate_limiter.check(client_key)
        if not allowed:
            response = _json_error(
                429,
                "rate limit exceeded",
                headers={"Retry-After": str(retry_after)},
            )
            return response
        response = await call_next(request)
        response.headers.setdefault("X-Model-Version", service.service_version)
        response.headers.setdefault("X-Last-Updated", format_utc(utc_now()))
        return response

    return app


app = create_app()
