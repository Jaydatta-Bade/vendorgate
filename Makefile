.DEFAULT_GOAL := help
.PHONY: help setup up down migrate purge dev-keys dev-token ingest-policies demo run web web-dev test check audit evals evals-compare

help:  ## List targets
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*## "} {printf "  %-16s %s\n", $$1, $$2}'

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

# Sibling checkout the AnchorAG image is built from (docker-compose.yml).
export ANCHORAG_DIR ?= ../anchorag

# Re-run after editing data/policies; AnchorAG replaces a file's earlier copy.
ingest-policies:  ## Load data/policies into AnchorAG's vendorgate-policies collection
	docker compose --profile anchorag run --rm --build anchorag \
		python -m anchorag.ingestion.markdown --collection vendorgate-policies \
		$(patsubst data/policies/%,/policies/%,$(wildcard data/policies/*.md))

# Binds to localhost only. Needs `make dev-keys` once. Reviews whose agent is
# not built yet run on stubs (see *_REVIEW_MODE in .env.example). Starts
# ClauseLens and AnchorAG (Compose) if they are not already running.
# Everything a first review needs, in order; safe to re-run. Then `make run`.
demo:  ## Prepare a first review: infra, keys, database, web UI and policies
	docker compose up -d --build --wait
	@test -f .dev/jwt_public.pem || uv run vendorgate dev-keys
	$(MAKE) migrate web ingest-policies
	@echo
	@echo "Ready. Run 'make run', open http://127.0.0.1:8000 and sign in with a token from:"
	@echo "  make dev-token SUB=mira@halden.example ROLES=requester"
	@echo "  make dev-token SUB=lena@halden.example ROLES=approver"

run:  ## Run the orchestrator (:8000) and the agents (:8101-8103); needs `make up` and `make migrate`
	./scripts/run-services.sh

web:  ## Build the web UI into web/dist (served by the API at /)
	cd web && npm ci --no-audit --no-fund && npm run build

web-dev:  ## Run the web UI with hot reload on :5173 (calls the API on :8000)
	cd web && npm run dev

test:  ## Run tests with coverage
	uv run pytest --cov --cov-report=term

check:  ## Lint, format check, type check and test (what CI runs)
	uv run ruff check .
	uv run ruff format --check .
	uv run mypy src tests migrations evals
	uv run pytest --cov --cov-report=term

# orjson 3.13.0 is the latest release and has no fixed version yet.
# It comes in through langsmith and langgraph; drop these ignores once a fix ships.
AUDIT_IGNORE := --ignore-vuln PYSEC-2026-4403 --ignore-vuln PYSEC-2026-4404 \
	--ignore-vuln PYSEC-2026-4405 --ignore-vuln PYSEC-2026-4406

# en-core-web-sm is a spaCy model wheel pinned by URL (not on PyPI); pip-audit
# cannot resolve URL requirements and no advisory database covers it.
audit:  ## Check locked dependencies for known vulnerabilities
	uv export --locked --no-dev --no-emit-project --no-emit-package en-core-web-sm --format requirements.txt -o .audit-requirements.txt
	uv run pip-audit --strict --disable-pip -r .audit-requirements.txt $(AUDIT_IGNORE); status=$$?; rm -f .audit-requirements.txt; exit $$status

# Evals call the real model and cost API credits; each suite prints its
# estimate first and stops at EVAL_RUN_CAP_USD / EVAL_TOTAL_CAP_USD
# (evals/README.md). Needs `make up`, ClauseLens and AnchorAG (as `make run`).
EVAL_JUDGE_MODEL ?= claude-sonnet-5-5
EVAL_COMPARE_MODEL ?= claude-sonnet-5-5

evals:  ## Run retrieval, golden (2 repeats, judged) and adversarial evals; costs API credits
	uv run python -m evals.run --suite retrieval
	uv run python -m evals.run --suite golden --repeats 2 --judge --judge-model $(EVAL_JUDGE_MODEL)
	uv run python -m evals.run --suite adversarial
	uv run python -m evals.report

evals-compare:  ## Run the 10 compare cases on EVAL_COMPARE_MODEL (more expensive)
	uv run python -m evals.run --suite compare --model $(EVAL_COMPARE_MODEL) --allow-expensive
	uv run python -m evals.report
