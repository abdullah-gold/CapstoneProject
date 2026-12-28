import os
import secrets
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    env: str = "development"
    secret_key: str = ""
    database_path: str = "cryptoverse.db"
    data_source: str = "demo"
    allow_demo_data: bool = False
    seed_demo_content: bool = True
    token_ttl_hours: int = 24 * 7
    cors_origins: tuple[str, ...] = ()

    @staticmethod
    def from_env() -> "Settings":
        env = os.environ.get("APP_ENV", "development")
        key = os.environ.get("SECRET_KEY", "")
        if not key and env != "production":
            key = secrets.token_urlsafe(32)  # tokens stop working after a restart
        flag = lambda name, default: os.environ.get(name, default).strip().lower() in ("1", "true", "yes")  # noqa: E731
        return Settings(
            env=env,
            secret_key=key,
            database_path=os.environ.get("DATABASE_PATH", "cryptoverse.db"),
            data_source=os.environ.get("DATA_SOURCE", "demo"),
            allow_demo_data=flag("ALLOW_DEMO_DATA", "false"),
            seed_demo_content=flag("SEED_DEMO_CONTENT", "true" if env != "production" else "false"),
            token_ttl_hours=int(os.environ.get("TOKEN_TTL_HOURS", str(24 * 7))),
            cors_origins=tuple(o.strip() for o in os.environ.get("CORS_ORIGINS", "").split(",") if o.strip()),
        )

    @property
    def production(self) -> bool:
        return self.env == "production"

    def validate(self) -> None:
        if self.env not in ("development", "test", "production"):
            raise RuntimeError("APP_ENV must be development, test or production.")
        if self.data_source not in ("demo", "live"):
            raise RuntimeError("DATA_SOURCE must be demo or live.")
        if self.data_source == "live":
            raise NotImplementedError("The live market data source is not implemented yet. See app/market.py.")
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
