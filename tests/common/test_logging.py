import asyncio
import json
import logging
from collections.abc import Iterator
from typing import Any

import pytest
import structlog
from opentelemetry import trace

from vendorgate.common.logging import REDACTED, bind_request_id, configure_logging, get_logger


@pytest.fixture(autouse=True)
def restore_logging() -> Iterator[None]:
    root = logging.getLogger()
    handlers, level = root.handlers[:], root.level
    yield
    structlog.reset_defaults()
    structlog.contextvars.clear_contextvars()
    root.handlers, root.level = handlers, level


def read_lines(capsys: pytest.CaptureFixture[str]) -> list[dict[str, Any]]:
    return [json.loads(line) for line in capsys.readouterr().out.splitlines()]


def test_emits_one_json_object_per_event(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging()

    get_logger("vendorgate.test").info("request_received", vendor="Acme")

    [line] = read_lines(capsys)
    assert line["event"] == "request_received"
    assert line["vendor"] == "Acme"
    assert line["level"] == "info"
    assert line["logger"] == "vendorgate.test"
    assert line["timestamp"].endswith("Z")


def test_stdlib_loggers_share_the_json_format(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging()

    logging.getLogger("uvicorn.error").warning("port %d in use", 8000)

    [line] = read_lines(capsys)
    assert line["event"] == "port 8000 in use"
    assert line["level"] == "warning"


def test_level_filters_lower_severity(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging("WARNING")

    log = get_logger("vendorgate.test")
    log.info("hidden")
    log.warning("shown")

    assert [line["event"] for line in read_lines(capsys)] == ["shown"]


def test_request_id_is_bound_only_inside_block(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging()
    log = get_logger("vendorgate.test")

    with bind_request_id("req-123") as request_id:
        log.info("inside")
    log.info("outside")

    inside, outside = read_lines(capsys)
    assert request_id == "req-123"
    assert inside["request_id"] == "req-123"
    assert "request_id" not in outside


def test_generates_request_id_when_missing() -> None:
    with bind_request_id() as request_id:
        assert len(request_id) == 36


async def test_concurrent_tasks_keep_their_own_request_id(
    capsys: pytest.CaptureFixture[str],
) -> None:
    configure_logging()
    log = get_logger("vendorgate.test")

    async def handle(request_id: str) -> None:
        with bind_request_id(request_id):
            await asyncio.sleep(0)
            log.info("handled", expected=request_id)

    await asyncio.gather(handle("a"), handle("b"))

    lines = read_lines(capsys)
    assert len(lines) == 2
    assert all(line["request_id"] == line["expected"] for line in lines)


def test_redacts_values_under_sensitive_keys(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging()

    get_logger("vendorgate.test").info(
        "calling_agent",
        api_key="sk-live-abc",
        headers={"Authorization": "Bearer abc", "Accept": "application/json"},
        database_url="postgresql://u:p@db/x",
        attempt=2,
        replicas=["postgresql://u:p@replica/x"],
    )

    [line] = read_lines(capsys)
    assert line["api_key"] == REDACTED
    assert line["database_url"] == REDACTED
    assert line["headers"] == {"Authorization": REDACTED, "Accept": "application/json"}
    assert line["attempt"] == 2
    assert line["replicas"] == [f"postgresql://u:{REDACTED}@replica/x"]


def test_redacts_credentials_embedded_in_text(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging()

    logging.getLogger("psycopg").error(
        "cannot connect to postgresql://vendorgate:hunter2@db:5432/vg with Bearer eyJhbGciOi.x.y"
    )

    [line] = read_lines(capsys)
    assert "hunter2" not in line["event"]
    assert "eyJhbGciOi" not in line["event"]
    assert f"postgresql://vendorgate:{REDACTED}@db:5432/vg" in line["event"]


def test_console_renderer_is_human_readable(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging(json=False)

    get_logger("vendorgate.test").info("plain_text")

    out = capsys.readouterr().out
    assert "plain_text" in out
    assert not out.lstrip().startswith("{")


@pytest.mark.usefixtures("spans")
def test_lines_logged_inside_a_span_carry_its_trace_and_span_ids(
    capsys: pytest.CaptureFixture[str],
) -> None:
    configure_logging()
    logger = get_logger("vendorgate.test")

    with trace.get_tracer("test").start_as_current_span("work") as span:
        logger.info("inside")
    logger.info("outside")

    inside, outside = read_lines(capsys)
    context = span.get_span_context()
    assert inside["trace_id"] == f"{context.trace_id:032x}"
    assert inside["span_id"] == f"{context.span_id:016x}"
    assert "trace_id" not in outside
