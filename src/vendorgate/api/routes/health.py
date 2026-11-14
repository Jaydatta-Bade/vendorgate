"""Liveness and readiness probes."""

import asyncio
from typing import Annotated

import psycopg
from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse

from vendorgate.api.dependencies import get_services
from vendorgate.api.problems import problem_response
from vendorgate.api.services import Services

router = APIRouter(tags=["health"])

_READY_TIMEOUT_S = 2.0


@router.get("/healthz")
async def healthz() -> dict[str, str]:
    """The process is up. Does not touch dependencies."""
    return {"status": "ok"}


@router.get("/readyz", response_model=None)
async def readyz(services: Annotated[Services, Depends(get_services)]) -> JSONResponse:
    """The database answers, so requests can be served."""
    try:
        async with asyncio.timeout(_READY_TIMEOUT_S), services.pool.connection() as conn:
            await conn.execute("SELECT 1")
    except (TimeoutError, psycopg.Error) as exc:
        return problem_response(503, detail=f"database unavailable: {type(exc).__name__}")
    return JSONResponse({"status": "ready"})
