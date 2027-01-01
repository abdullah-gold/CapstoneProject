"""Run-aware logging helpers."""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from uuid import uuid4


def new_run_id(prefix: str = "run") -> str:
    """Return a short unique run identifier with a UTC timestamp."""
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    return f"{prefix}-{stamp}-{uuid4().hex[:8]}"


class _RunIdFilter(logging.Filter):
    """Ensure records without an explicit run id still render cleanly."""

    def filter(self, record: logging.LogRecord) -> bool:
        if not hasattr(record, "run_id"):
            record.run_id = "-"
        return True


def configure_logging(level: int = logging.INFO) -> None:
    """Configure a simple, readable root logger once with run ids."""
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)s %(name)s [%(run_id)s] %(message)s",
    )
    run_id_filter = _RunIdFilter()
    for handler in logging.getLogger().handlers:
        if not any(isinstance(existing, _RunIdFilter) for existing in handler.filters):
            handler.addFilter(run_id_filter)


def get_logger(name: str, run_id: str | None = None) -> logging.Logger | logging.LoggerAdapter:
    """Return a logger, optionally annotated with a run id."""
    logger = logging.getLogger(name)
    if run_id:
        return logging.LoggerAdapter(logger, {"run_id": run_id})
    return logger
