.DEFAULT_GOAL := help
.PHONY: help setup up down migrate purge dev-keys dev-token run test check audit evals

help:  ## List targets
	@grep -E '^[a-z]+:.*## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*## "} {printf "  %-8s %s\n", $$1, $$2}'

setup:  ## Create .venv, install dependencies and git hooks
	uv sync --locked
	uv run pre-commit install

up:  ## Start infra: Postgres + pgvector, MLflow, OTel collector, Jaeger
	docker compose up -d --build --wait

down:  ## Stop infra (data volumes are kept)
	docker compose down

migrate:  ## Apply database migrations and LangGraph checkpoint tables (needs `make up`)
	uv run alembic upgrade head
	uv run vendorgate setup-checkpoints

purge:  ## Delete document text of requests past the retention period
	uv run vendorgate purge

dev-keys:  ## Create local signing keys in .dev/ (once)
	uv run vendorgate dev-keys

# Example: make dev-token SUB=lena@halden.example ROLES="approver"
dev-token:  ## Print a dev token: make dev-token SUB=<user> ROLES="requester approver"
	@uv run vendorgate dev-token --sub "$(SUB)" $(foreach r,$(ROLES),--role $(r))

# Binds to localhost only. Needs `make dev-keys` once. The specialist agents
# arrive in Phase 5; until then reviews use stubs.
run:  ## Run the orchestrator API on :8000 (needs `make up` and `make migrate`)
	uv run uvicorn vendorgate.api.app:create_app --factory --host 127.0.0.1 --port 8000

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
