"""Database layer for SQLite (local/tests) and PostgreSQL/TimescaleDB (app deployment).

The rest of the app writes SQL with ``?`` placeholders and mapping-style rows.
This module keeps that interface stable while translating placeholders for
PostgreSQL and applying versioned SQL migrations from ``backend/migrations/``.
"""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Iterable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

LOGGER = logging.getLogger(__name__)
MIGRATIONS_DIR = Path(__file__).resolve().parent.parent / "migrations"

try:  # PostgreSQL is optional for SQLite-only local/test runs.
    import psycopg
    from psycopg.rows import dict_row
except ImportError:  # pragma: no cover - exercised only without psycopg installed
    psycopg = None  # type: ignore[assignment]
    dict_row = None  # type: ignore[assignment]


class IntegrityError(Exception):
    """Dialect-independent integrity/unique-constraint error."""


@dataclass(frozen=True)
class DatabaseInfo:
    dialect: str
    timescale: bool = False


def is_postgres_target(target: str) -> bool:
    return target.startswith(("postgresql://", "postgres://"))


def _sqlite_path(target: str) -> str:
    if target.startswith("sqlite:///"):
        return target[len("sqlite:///") :]
    return target


def _translate_sql(sql: str) -> str:
    # All SQL in this app uses qmark placeholders and contains no literal '?'.
    return sql.replace("?", "%s")


def _connect_raw(target: str) -> tuple[Any, str]:
    if is_postgres_target(target):
        if psycopg is None:
            raise RuntimeError(
                "DATABASE_URL points to PostgreSQL but psycopg is not installed. "
                "Run: pip install -r requirements.txt"
            )
        return psycopg.connect(target, autocommit=True, row_factory=dict_row), "postgresql"
    path = _sqlite_path(target)
    conn = sqlite3.connect(path, timeout=10, isolation_level=None, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    if path != ":memory:":
        conn.execute("PRAGMA journal_mode=WAL")
    return conn, "sqlite"


class Cursor:
    """Small cursor wrapper exposing the subset used by the app."""

    def __init__(self, raw: Any, dialect: str):
        self._raw = raw
        self.dialect = dialect

    def fetchone(self) -> Any:
        return self._raw.fetchone()

    def fetchall(self) -> list[Any]:
        return self._raw.fetchall()

    def __iter__(self) -> Iterator[Any]:
        return iter(self._raw)

    @property
    def rowcount(self) -> int:
        return int(self._raw.rowcount)

    @property
    def lastrowid(self) -> int | None:
        # PostgreSQL statements use RETURNING id; SQLite still exposes lastrowid.
        return getattr(self._raw, "lastrowid", None)


class Connection:
    """Thin compatibility wrapper around sqlite3 and psycopg connections."""

    def __init__(self, raw: Any, dialect: str):
        self._raw = raw
        self.dialect = dialect

    @property
    def is_postgres(self) -> bool:
        return self.dialect == "postgresql"

    def execute(self, sql: str, params: Sequence[Any] | None = None) -> Cursor:
        query = _translate_sql(sql) if self.is_postgres else sql
        args: Sequence[Any] = () if params is None else params
        raw_cursor = self._raw.cursor()
        try:
            raw_cursor.execute(query, args)
        except sqlite3.IntegrityError as exc:
            raise IntegrityError(str(exc)) from exc
        except Exception as exc:
            if psycopg is not None and isinstance(exc, psycopg.IntegrityError):
                raise IntegrityError(str(exc)) from exc
            raise
        return Cursor(raw_cursor, self.dialect)

    def close(self) -> None:
        self._raw.close()


def connect(target: str) -> Connection:
    raw, dialect = _connect_raw(target)
    return Connection(raw, dialect)


def _split_sql(sql: str) -> list[str]:
    lines = []
    for line in sql.splitlines():
        stripped = line.strip()
        if stripped.startswith("--"):
            continue
        lines.append(line)
    return [stmt.strip() for stmt in "\n".join(lines).split(";") if stmt.strip()]


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _migration_files(dialect: str) -> Iterable[Path]:
    folder = MIGRATIONS_DIR / ("postgres" if dialect == "postgresql" else "sqlite")
    return sorted(folder.glob("*.sql"))


def _apply_migrations(raw: Any, dialect: str) -> None:
    is_postgres = dialect == "postgresql"
    history_sql = (
        "CREATE TABLE IF NOT EXISTS schema_migrations("
        "version TEXT PRIMARY KEY, applied_at TEXT NOT NULL)"
    )
    if is_postgres:
        raw.execute(history_sql)
        applied = {row["version"] for row in raw.execute("SELECT version FROM schema_migrations").fetchall()}
    else:
        raw.execute(history_sql)
        applied = {row["version"] for row in raw.execute("SELECT version FROM schema_migrations").fetchall()}

    for path in _migration_files(dialect):
        version = path.stem
        if version in applied:
            continue
        statements = _split_sql(path.read_text(encoding="utf-8"))
        if is_postgres:
            raw.execute("BEGIN")
            try:
                for statement in statements:
                    raw.execute(statement)
                raw.execute(
                    "INSERT INTO schema_migrations(version, applied_at) VALUES(%s, %s)",
                    (version, _utc_now()),
                )
            except BaseException:
                raw.execute("ROLLBACK")
                raise
            else:
                raw.execute("COMMIT")
        else:
            raw.execute("BEGIN IMMEDIATE")
            try:
                for statement in statements:
                    raw.execute(statement)
                raw.execute(
                    "INSERT INTO schema_migrations(version, applied_at) VALUES(?, ?)",
                    (version, _utc_now()),
                )
            except BaseException:
                raw.execute("ROLLBACK")
                raise
            else:
                raw.execute("COMMIT")


def _upgrade_sqlite(raw: sqlite3.Connection) -> None:
    """Keep databases created by earlier versions working after migration."""
    order_cols = {row["name"] for row in raw.execute("PRAGMA table_info(orders)")}
    if "fee_bdt" in order_cols and "fee_usdt" not in order_cols:
        raw.execute("ALTER TABLE orders RENAME COLUMN fee_bdt TO fee_usdt")

    for table in ("polls", "poll_options"):
        cols = {row["name"] for row in raw.execute(f"PRAGMA table_info({table})")}
        if "position" not in cols:
            raw.execute(f"ALTER TABLE {table} ADD COLUMN position INTEGER NOT NULL DEFAULT 0")
            if table == "polls":
                raw.execute(
                    "UPDATE polls SET position = ("
                    "SELECT COUNT(*) FROM polls p2 WHERE p2.rowid < polls.rowid) + 1 "
                    "WHERE position = 0"
                )
            else:
                raw.execute(
                    "UPDATE poll_options SET position = ("
                    "SELECT COUNT(*) FROM poll_options o2 "
                    "WHERE o2.poll_id = poll_options.poll_id AND o2.rowid < poll_options.rowid) + 1 "
                    "WHERE position = 0"
                )


def _enable_timescale(raw: Any) -> bool:
    """Turn price_ticks into a TimescaleDB hypertable when the extension exists."""
    try:
        available = raw.execute(
            "SELECT 1 AS ok FROM pg_available_extensions WHERE name = 'timescaledb'"
        ).fetchone()
        if not available:
            LOGGER.info("TimescaleDB extension not installed; using plain PostgreSQL tables.")
            return False
        raw.execute("CREATE EXTENSION IF NOT EXISTS timescaledb")
        raw.execute("SELECT create_hypertable('price_ticks', 'time', if_not_exists => TRUE)")
        return True
    except Exception as exc:  # pragma: no cover - depends on local PostgreSQL install
        LOGGER.warning("Could not enable TimescaleDB hypertable: %s", exc)
        return False


def init(target: str) -> DatabaseInfo:
    raw, dialect = _connect_raw(target)
    try:
        _apply_migrations(raw, dialect)
        if dialect == "sqlite":
            _upgrade_sqlite(raw)
            return DatabaseInfo(dialect="sqlite", timescale=False)
        timescale = _enable_timescale(raw)
        return DatabaseInfo(dialect=dialect, timescale=timescale)
    finally:
        raw.close()


@contextmanager
def tx(conn: Connection):
    """One write transaction. Rolls back on any error, including ApiError."""
    conn.execute("BEGIN IMMEDIATE" if not conn.is_postgres else "BEGIN")
    try:
        yield
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    else:
        conn.execute("COMMIT")


def lock_user(conn: Connection, uid: int) -> None:
    """Serialize a user's writes on PostgreSQL; SQLite transactions already do this."""
    if conn.is_postgres:
        conn.execute("SELECT id FROM users WHERE id = ? FOR UPDATE", (uid,)).fetchone()
