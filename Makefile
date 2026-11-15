.DEFAULT_GOAL := help
.PHONY: help setup up down migrate purge dev-keys dev-token ingest-policies run test check audit evals

help:  ## List targets
	@grep -E '^[a-z]+:.*## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*## "} {printf "  %-8s %s\n", $$1, $$2}'

setup:  ## Create .venv, install dependencies and git hooks
	uv sync --locked
	uv run pre-commit install

up:  ## Start infra: Postgres + pgvector, MLflow, OTel collector, Jaeger, Prometheus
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

ANCHORAG_DIR ?= ../anchorag

# Re-run after editing data/policies; AnchorAG replaces a file's earlier copy.
ingest-policies:  ## Load data/policies into AnchorAG's vendorgate-policies collection
	cd $(ANCHORAG_DIR) && env -u VIRTUAL_ENV uv run python -m anchorag.ingestion.markdown \
		--collection vendorgate-policies $(abspath $(wildcard data/policies/*.md))

# Binds to localhost only. Needs `make dev-keys` once. Reviews whose agent is
# not built yet run on stubs (see *_REVIEW_MODE in .env.example). Starts
# ClauseLens (Compose) and AnchorAG (host) unless they are already running.
run:  ## Run the orchestrator (:8000) and the agents (:8101-8103); needs `make up` and `make migrate`
	./scripts/run-services.sh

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
