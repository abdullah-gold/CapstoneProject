PYTHON ?= .venv/bin/python
UV ?= uv
CONFIG ?= config/config.yaml
ARGS ?=

.PHONY: setup test lint format ingest export-labels tune-thresholds filter sentiment features train eval report api clean

setup:
	$(UV) sync --extra dev --extra ml --extra dl --extra api

test:
	$(PYTHON) -m pytest

lint:
	$(PYTHON) -m ruff check src tests

format:
	$(PYTHON) -m ruff format src tests

ingest export-labels tune-thresholds filter sentiment features train eval report:
	$(PYTHON) -m cryptoverse.cli $@ --config $(CONFIG) $(ARGS)

api:
	CRYPTOVERSE_CONFIG=$(CONFIG) $(PYTHON) -m uvicorn cryptoverse.api.main:app --app-dir src --host 127.0.0.1 --port 8000

clean:
	rm -rf .pytest_cache .ruff_cache
