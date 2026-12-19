PYTHON := .venv/bin/python
PIP := .venv/bin/pip
PYTEST := .venv/bin/pytest
RUFF := .venv/bin/ruff
MYPY := .venv/bin/mypy
ALEMBIC := .venv/bin/alembic
UVICORN := .venv/bin/uvicorn

.PHONY: install dev migrate seed ingest eval test lint

install:
	python3 -m venv .venv
	$(PIP) install -e ".[dev]"

dev:
	$(UVICORN) app.api.main:app --reload --host 0.0.0.0 --port 8000

migrate:
	$(ALEMBIC) upgrade head

seed:
	$(PYTHON) -m app.db.seed

ingest:
	$(PYTHON) -m app.rag.ingest

eval:
	$(PYTHON) -m app.eval

test:
	$(PYTEST)

lint:
	$(RUFF) check app tests
	$(MYPY) app tests
