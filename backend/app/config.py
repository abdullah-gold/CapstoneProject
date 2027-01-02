import os
import secrets
from dataclasses import dataclass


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

    @staticmethod
    def from_env() -> "Settings":
        env = os.environ.get("APP_ENV", "development")
        key = os.environ.get("SECRET_KEY", "")
        if not key and env != "production":
            key = secrets.token_urlsafe(32)  # tokens stop working after a restart
        flag = lambda name, default: os.environ.get(name, default).strip().lower() in ("1", "true", "yes")  # noqa: E731
        def number(name: str, default: str) -> float:
            raw = os.environ.get(name, default)
            try:
                return float(raw)
            except ValueError as exc:
                raise RuntimeError(f"{name} must be a number.") from exc

        interval = number("WS_PRICE_INTERVAL_SECONDS", "5")
        return Settings(
            env=env,
            secret_key=key,
            database_path=os.environ.get("DATABASE_PATH", "cryptoverse.db"),
            database_url=os.environ.get("DATABASE_URL", "").strip(),
            data_source=os.environ.get("DATA_SOURCE", "demo"),
            allow_demo_data=flag("ALLOW_DEMO_DATA", "false"),
            seed_demo_content=flag("SEED_DEMO_CONTENT", "true" if env != "production" else "false"),
            token_ttl_hours=int(os.environ.get("TOKEN_TTL_HOURS", str(24 * 7))),
            ws_price_interval_seconds=interval,
            live_market_base_url=os.environ.get("LIVE_MARKET_BASE_URL", "https://api.binance.com").strip(),
            live_market_cache_seconds=number("LIVE_MARKET_CACHE_SECONDS", "5"),
            live_market_timeout_seconds=number("LIVE_MARKET_TIMEOUT_SECONDS", "10"),
            cors_origins=tuple(o.strip() for o in os.environ.get("CORS_ORIGINS", "").split(",") if o.strip()),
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
        if not 0.1 <= self.ws_price_interval_seconds <= 3600:
            raise RuntimeError("WS_PRICE_INTERVAL_SECONDS must be between 0.1 and 3600.")
        if self.data_source not in ("demo", "live"):
            raise RuntimeError("DATA_SOURCE must be demo or live.")
        if self.data_source == "live":
            if not self.live_market_base_url.startswith(("http://", "https://")):
                raise RuntimeError("LIVE_MARKET_BASE_URL must start with http:// or https://.")
            if not 0.0 <= self.live_market_cache_seconds <= 3600:
                raise RuntimeError("LIVE_MARKET_CACHE_SECONDS must be between 0 and 3600.")
            if not 0.1 <= self.live_market_timeout_seconds <= 120:
                raise RuntimeError("LIVE_MARKET_TIMEOUT_SECONDS must be between 0.1 and 120.")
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
