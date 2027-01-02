import math
import os
import secrets
from dataclasses import dataclass
from urllib.parse import urlsplit


def _env_flag(name: str, default: str) -> bool:
    return os.environ.get(name, default).strip().lower() in ("1", "true", "yes")


def _env_number(name: str, default: str) -> float:
    raw = os.environ.get(name, default)
    try:
        value = float(raw)
    except ValueError as exc:
        raise RuntimeError(f"{name} must be a number.") from exc
    if not math.isfinite(value):
        raise RuntimeError(f"{name} must be a finite number.")
    return value


def _env_integer(name: str, default: str) -> int:
    raw = os.environ.get(name, default)
    try:
        return int(raw)
    except ValueError as exc:
        raise RuntimeError(f"{name} must be an integer.") from exc


@dataclass(frozen=True)
class Settings:
    env: str = "development"
    secret_key: str = ""
    database_path: str = "cryptoverse.db"
    database_url: str = ""
    data_source: str = "demo"
    allow_demo_data: bool = False
    seed_demo_content: bool = True
    token_ttl_hours: int = 24 * 7
    ws_price_interval_seconds: float = 5.0
    live_market_base_url: str = "https://api.binance.com"
    live_market_cache_seconds: float = 5.0
    live_market_timeout_seconds: float = 10.0
    cors_origins: tuple[str, ...] = ()
    max_request_body_bytes: int = 1_000_000

    @staticmethod
    def from_env() -> "Settings":
        env = os.environ.get("APP_ENV", "development").strip()
        key = os.environ.get("SECRET_KEY", "")
        if not key and env != "production":
            key = secrets.token_urlsafe(32)  # tokens stop working after a restart
        origins = tuple(
            origin.removesuffix("/")
            for origin in (part.strip() for part in os.environ.get("CORS_ORIGINS", "").split(","))
            if origin
        )
        return Settings(
            env=env,
            secret_key=key,
            database_path=os.environ.get("DATABASE_PATH", "cryptoverse.db").strip(),
            database_url=os.environ.get("DATABASE_URL", "").strip(),
            data_source=os.environ.get("DATA_SOURCE", "demo").strip(),
            allow_demo_data=_env_flag("ALLOW_DEMO_DATA", "false"),
            seed_demo_content=_env_flag("SEED_DEMO_CONTENT", "true" if env != "production" else "false"),
            token_ttl_hours=_env_integer("TOKEN_TTL_HOURS", str(24 * 7)),
            ws_price_interval_seconds=_env_number("WS_PRICE_INTERVAL_SECONDS", "5"),
            live_market_base_url=os.environ.get("LIVE_MARKET_BASE_URL", "https://api.binance.com").strip(),
            live_market_cache_seconds=_env_number("LIVE_MARKET_CACHE_SECONDS", "5"),
            live_market_timeout_seconds=_env_number("LIVE_MARKET_TIMEOUT_SECONDS", "10"),
            cors_origins=origins,
            max_request_body_bytes=_env_integer("MAX_REQUEST_BODY_BYTES", "1000000"),
        )

    @property
    def production(self) -> bool:
        return self.env == "production"

    @property
    def database_target(self) -> str:
        return self.database_url or self.database_path

    def validate(self) -> None:
        if self.env not in ("development", "test", "production"):
            raise RuntimeError("APP_ENV must be development, test or production.")
        if self.database_url and not self.database_url.startswith(("postgresql://", "postgres://")):
            raise RuntimeError("DATABASE_URL must be a postgresql:// or postgres:// URL.")
        if not self.database_target:
            raise RuntimeError("DATABASE_PATH or DATABASE_URL must be configured.")
        if not 1 <= self.token_ttl_hours <= 24 * 365:
            raise RuntimeError("TOKEN_TTL_HOURS must be between 1 and 8760.")
        if not 0.1 <= self.ws_price_interval_seconds <= 3600:
            raise RuntimeError("WS_PRICE_INTERVAL_SECONDS must be between 0.1 and 3600.")
        if self.data_source not in ("demo", "live"):
            raise RuntimeError("DATA_SOURCE must be demo or live.")
        live_url = urlsplit(self.live_market_base_url)
        if live_url.scheme not in ("http", "https") or not live_url.netloc:
            raise RuntimeError("LIVE_MARKET_BASE_URL must be an http:// or https:// URL.")
        if not 0.0 <= self.live_market_cache_seconds <= 3600:
            raise RuntimeError("LIVE_MARKET_CACHE_SECONDS must be between 0 and 3600.")
        if not 0.1 <= self.live_market_timeout_seconds <= 120:
            raise RuntimeError("LIVE_MARKET_TIMEOUT_SECONDS must be between 0.1 and 120.")
        if not 1024 <= self.max_request_body_bytes <= 10_000_000:
            raise RuntimeError("MAX_REQUEST_BODY_BYTES must be between 1024 and 10000000.")
        for origin in self.cors_origins:
            if origin == "*":
                continue
            parsed = urlsplit(origin)
            if (
                parsed.scheme not in ("http", "https")
                or not parsed.netloc
                or parsed.path not in ("", "/")
                or parsed.query
                or parsed.fragment
            ):
                raise RuntimeError("CORS_ORIGINS entries must be * or http(s) origins without a path.")
        if self.production:
            if len(self.secret_key) < 32:
                raise RuntimeError("SECRET_KEY must be set to at least 32 characters in production.")
            if self.data_source == "demo" and not self.allow_demo_data:
                raise RuntimeError(
                    "Simulated market data cannot run in production. Implement a live source, "
                    "or set ALLOW_DEMO_DATA=true for a labelled demo deployment."
                )
        if len(self.secret_key) < 16:
            raise RuntimeError("SECRET_KEY is too short.")
