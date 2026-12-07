.PHONY: up up-db down ingest eval ablate test security e2e lint clean

PYTHON ?= .venv/Scripts/python.exe

up:
	docker compose up -d --build

up-db:
	docker compose up -d postgres

down:
	docker compose down

ingest:
	$(PYTHON) -m ingest.cli

eval:
	$(PYTHON) -m evals.runner --config=$(CONFIG)

ablate:
	$(PYTHON) -m evals.runner --ablate

test:
	$(PYTHON) -m pytest tests/unit tests/integration

security:
	$(PYTHON) -m pytest tests/security

e2e:
	$(PYTHON) -m pytest tests/e2e

lint:
	$(PYTHON) -m ruff check .
	$(PYTHON) -m ruff format --check .
	$(PYTHON) -m pyright
	PYTHONPATH=. $(PYTHON) scripts/check_imports.py

clean:
	rm -rf __pycache__ .pytest_cache .ruff_cache
