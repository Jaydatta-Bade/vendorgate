"""Body limit and problem details, on a small app with no database."""

from collections.abc import AsyncIterator

import httpx
import pytest
from fastapi import FastAPI
from pydantic import BaseModel

from vendorgate.api.limits import BodySizeLimitMiddleware
from vendorgate.api.problems import PROBLEM_JSON, ProblemError, install_problem_handlers

LIMIT = 1_000


class Echo(BaseModel):
    text: str


def small_app() -> FastAPI:
    app = FastAPI()
    app.add_middleware(BodySizeLimitMiddleware, max_bytes=LIMIT)
    install_problem_handlers(app)

    @app.post("/echo")
    async def echo(body: Echo) -> Echo:
        return body

    @app.get("/conflict")
    async def conflict() -> None:
        raise ProblemError(409, "already decided", title="Not awaiting a decision")

    @app.get("/boom")
    async def boom() -> None:
        raise RuntimeError("secret internals")

    return app


@pytest.fixture
async def client() -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=small_app(), raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield client


async def test_body_within_the_limit_passes(client: httpx.AsyncClient) -> None:
    response = await client.post("/echo", json={"text": "hi"})

    assert response.status_code == 200


async def test_declared_length_over_the_limit_is_refused(client: httpx.AsyncClient) -> None:
    response = await client.post("/echo", json={"text": "x" * LIMIT})

    assert response.status_code == 413
    assert response.headers["content-type"] == PROBLEM_JSON
    assert response.json()["detail"] == f"Request body exceeds {LIMIT} bytes."


async def test_streamed_body_over_the_limit_is_refused(client: httpx.AsyncClient) -> None:
    async def chunks() -> AsyncIterator[bytes]:
        yield b'{"text": "'
        for _ in range(5):
            yield b"x" * 300
        yield b'"}'

    response = await client.post(
        "/echo", content=chunks(), headers={"content-type": "application/json"}
    )

    assert "content-length" not in response.request.headers
    assert response.status_code == 413


async def test_problem_error_becomes_problem_details(client: httpx.AsyncClient) -> None:
    response = await client.get("/conflict")

    assert response.status_code == 409
    assert response.headers["content-type"] == PROBLEM_JSON
    assert response.json() == {
        "type": "about:blank",
        "title": "Not awaiting a decision",
        "status": 409,
        "detail": "already decided",
        "instance": "/conflict",
    }


async def test_validation_errors_omit_the_submitted_input(client: httpx.AsyncClient) -> None:
    response = await client.post("/echo", json={"text": 123456789})

    body = response.json()
    assert response.status_code == 422
    assert body["errors"] == [
        {"loc": ["body", "text"], "msg": "Input should be a valid string", "type": "string_type"}
    ]
    assert "123456789" not in response.text


async def test_unexpected_errors_hide_internals(client: httpx.AsyncClient) -> None:
    response = await client.get("/boom")

    assert response.status_code == 500
    assert response.headers["content-type"] == PROBLEM_JSON
    assert "secret internals" not in response.text


async def test_unknown_routes_are_problem_details(client: httpx.AsyncClient) -> None:
    response = await client.get("/nowhere")

    assert response.status_code == 404
    assert response.json()["title"] == "Not Found"
