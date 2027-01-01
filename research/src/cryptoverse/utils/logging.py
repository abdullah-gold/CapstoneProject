"""Run-aware logging helpers."""

from __future__ import annotations

import logging


def configure_logging(level: int = logging.INFO) -> None:
    """Configure a simple, readable root logger once."""
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )


def get_logger(name: str, run_id: str | None = None) -> logging.Logger | logging.LoggerAdapter:
    """Return a logger, optionally annotated with a run id."""
    logger = logging.getLogger(name)
    if run_id:
        return logging.LoggerAdapter(logger, {"run_id": run_id})
    return logger
