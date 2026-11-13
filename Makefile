.DEFAULT_GOAL := help
.PHONY: help setup up down migrate run test check audit evals

help:  ## List targets
	@grep -E '^[a-z]+:.*## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*## "} {printf "  %-8s %s\n", $$1, $$2}'

setup:  ## Create .venv, install dependencies and git hooks
	uv sync --locked
	uv run pre-commit install

up:  ## Start infra: Postgres + pgvector, MLflow, OTel collector, Jaeger
	docker compose up -d --build --wait

down:  ## Stop infra (data volumes are kept)
	docker compose down

migrate:  ## Apply database migrations (needs `make up`)
	uv run alembic upgrade head

run:  ## Run orchestrator and agents
	@echo "make run: the orchestrator and agents arrive in Phase 3 and Phase 5 (see docs/PLAN.md)." >&2
	@exit 1

test:  ## Run tests with coverage
	uv run pytest --cov --cov-report=term

check:  ## Lint, format check, type check and test (what CI runs)
	uv run ruff check .
	uv run ruff format --check .
	uv run mypy src tests migrations
	uv run pytest --cov --cov-report=term

# en-core-web-sm is a spaCy model wheel pinned by URL (not on PyPI); pip-audit
# cannot resolve URL requirements and no advisory database covers it.
audit:  ## Check locked dependencies for known vulnerabilities
	uv export --locked --no-dev --no-emit-project --no-emit-package en-core-web-sm --format requirements.txt -o .audit-requirements.txt
	uv run pip-audit --strict --disable-pip -r .audit-requirements.txt; status=$$?; rm -f .audit-requirements.txt; exit $$status

evals:  ## Run golden-set and adversarial evals
	@echo "make evals: evals arrive in Phase 7 (see docs/PLAN.md)." >&2
	@exit 1
