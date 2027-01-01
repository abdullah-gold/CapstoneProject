PYTHON ?= .venv/bin/python
UV ?= uv
CONFIG ?= config/config.yaml
ARGS ?=

.PHONY: setup test lint format ingest export-labels filter sentiment features train eval report clean

setup:
	$(UV) sync --extra dev --extra ml --extra dl

test:
	$(PYTHON) -m pytest

lint:
	$(PYTHON) -m ruff check src tests

format:
	$(PYTHON) -m ruff format src tests

ingest export-labels filter sentiment features train eval report:
	$(PYTHON) -m cryptoverse.cli $@ --config $(CONFIG) $(ARGS)

clean:
	rm -rf .pytest_cache .ruff_cache
