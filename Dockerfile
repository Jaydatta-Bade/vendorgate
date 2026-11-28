# One image for the orchestrator and the agents; the command picks the service.
# syntax=docker/dockerfile:1

FROM ghcr.io/astral-sh/uv:0.12.5 AS uv

# The web UI is built here; only its static files reach the runtime image.
FROM node:24.22.3-trixie-slim AS web
WORKDIR /app/web
COPY web/package.json web/package-lock.json ./
RUN --mount=type=cache,target=/root/.npm npm ci --no-audit --no-fund
COPY web ./
COPY data/vendors /app/data/vendors
RUN npm run build

FROM python:3.14.7-slim-trixie AS build
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/app/.venv
WORKDIR /app
# Dependencies first, so code changes reuse this layer.
COPY pyproject.toml uv.lock README.md LICENSE ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --no-install-project
COPY src ./src
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev

FROM python:3.14.7-slim-trixie AS runtime
# Take Debian's security fixes, and drop pip: nothing is installed at run time,
# and its vendored copies of certifi, urllib3 and others lag behind ours.
RUN apt-get update \
    && apt-get upgrade -y --no-install-recommends \
    && rm -rf /var/lib/apt/lists/* \
    && python -m pip uninstall -y pip \
    && useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin vendorgate
WORKDIR /app
# The project is installed from /app/src, and the packs resolve data/ next to it.
COPY --from=build /app/.venv ./.venv
COPY --from=build /app/src ./src
COPY data ./data
COPY --from=web /app/web/dist ./web/dist
COPY alembic.ini ./
COPY migrations ./migrations
ENV PATH=/app/.venv/bin:$PATH \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
USER vendorgate
EXPOSE 8000 8101 8102 8103
CMD ["uvicorn", "vendorgate.api.app:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
