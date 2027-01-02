"""Run with:  uvicorn app.main:create_app --factory --port 8000"""

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from . import community, db, live_market, market, ws
from .config import Settings
from .errors import ApiError
from .middleware import RequestBodyLimitMiddleware
from .ratelimit import RateLimiter
from .routes import router

PUBLIC_CACHE = ("/v1/markets/", "/v1/news/", "/v1/trading/orderbook/")


def source_statuses(settings: Settings) -> dict[str, dict[str, str]]:
    """Report configured external source status without making network calls.

    Status values follow the research pipeline vocabulary: working, disabled,
    awaiting_credentials, mock or error. Missing credentials never crash the
    backend; disabled integrations report why they are inactive.
    """
    if settings.data_source == "live":
        binance = {
            "status": "working",
            "detail": "public Binance REST market data enabled; no API key required",
        }
    else:
        binance = {
            "status": "disabled",
            "detail": "demo data source active; live Binance market data disabled",
        }
    return {
        "binance": binance,
        "news": {
            "status": "disabled",
            "detail": "RSS news ingestion runs in the research pipeline; not enabled in this backend",
        },
        "reddit": {
            "status": "disabled",
            "detail": "official Reddit collection disabled pending approved access and credentials",
        },
        "influencer": {
            "status": "disabled",
            "detail": (
                "X integration disabled pending explicit approval, X_BEARER_TOKEN and a "
                "non-zero read budget; no paid requests are made"
            ),
        },
        "telegram": {
            "status": "disabled",
            "detail": "Telegram public-channel placeholder disabled; no network calls",
        },
    }


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    settings.validate()

    app = FastAPI(
        title="CryptoVerse API",
        docs_url=None if settings.production else "/docs",
        redoc_url=None,
        openapi_url=None if settings.production else "/openapi.json",
    )
    app.state.settings = settings
    app.state.limiter = RateLimiter()

    if settings.data_source == "live":
        market.set_live_provider(
            live_market.LiveMarket(
                settings.live_market_base_url,
                cache_seconds=settings.live_market_cache_seconds,
                timeout_seconds=settings.live_market_timeout_seconds,
            )
        )
    else:
        market.set_live_provider(None)

    app.state.database = db.init(settings.database_target)
    if settings.seed_demo_content:
        conn = db.connect(settings.database_target)
        try:
            community.seed(conn)
        finally:
            conn.close()

    app.add_middleware(RequestBodyLimitMiddleware, max_bytes=settings.max_request_body_bytes)

    if settings.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=list(settings.cors_origins),
            allow_methods=["GET", "POST", "PUT", "DELETE"],
            allow_headers=["Authorization", "Content-Type"],
        )

    @app.exception_handler(ApiError)
    async def api_error(_: Request, exc: ApiError):
        return JSONResponse({"detail": exc.detail}, status_code=exc.status)

    @app.exception_handler(RequestValidationError)
    async def validation_error(_: Request, exc: RequestValidationError):
        first = exc.errors()[0] if exc.errors() else {}
        where = ".".join(str(p) for p in first.get("loc", ()) if p not in ("body", "query", "path"))
        detail = f"{where}: {first.get('msg', 'invalid input')}" if where else str(first.get("msg", "Invalid input."))
        return JSONResponse({"detail": detail}, status_code=422)

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        public = request.method == "GET" and request.url.path.startswith(PUBLIC_CACHE)
        response.headers["Cache-Control"] = "public, max-age=15" if public else "no-store"
        return response

    @app.get("/health")
    def health():
        info = app.state.database
        return {
            "status": "ok",
            "dataSource": settings.data_source,
            "env": settings.env,
            "database": info.dialect,
            "timescale": info.timescale,
            "sources": source_statuses(settings),
        }

    app.include_router(router)
    app.include_router(ws.router)
    return app
