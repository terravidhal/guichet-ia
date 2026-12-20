PYTHON := .venv/bin/python
PIP := .venv/bin/pip
PYTEST := .venv/bin/pytest
RUFF := .venv/bin/ruff
MYPY := .venv/bin/mypy
ALEMBIC := .venv/bin/alembic
UVICORN := .venv/bin/uvicorn

.PHONY: install dev worker migrate seed ingest ingest-async reindex eval eval-cases test e2e lint

install:
	python3 -m venv .venv
	$(PIP) install -e ".[dev]"

dev:
	$(UVICORN) app.api.main:app --reload --host 0.0.0.0 --port 8000

worker:
	$(PYTHON) -m arq app.worker.WorkerSettings

migrate:
	$(ALEMBIC) upgrade head

seed:
	$(PYTHON) -m app.db.seed

ingest:
	$(PYTHON) -m app.rag.ingest

ingest-async:
	$(PYTHON) -m app.rag.ingest --enqueue

reindex:
	$(PYTHON) -m app.rag.ingest --force

eval:
	$(PYTHON) -m app.eval

eval-cases:
	$(PYTHON) -m evals.run_eval

test:
	$(PYTEST)

e2e:
	RUN_E2E=1 $(PYTEST) tests/e2e -m e2e

lint:
	$(RUFF) check app tests evals
	$(MYPY) app tests evals
