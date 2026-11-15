import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from opentelemetry import metrics, trace
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import InMemoryMetricReader
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from vendorgate.auth.devkeys import write_dev_keys

# No exporters or MLflow calls from tests; tests that check telemetry install
# an in-memory provider instead (see `spans`).
os.environ["VENDORGATE_OTEL_ENABLED"] = "false"
os.environ["VENDORGATE_MLFLOW_ENABLED"] = "false"

_span_exporter = InMemorySpanExporter()
_metric_reader = InMemoryMetricReader()


@pytest.fixture
def isolated_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Keep a developer's .env and app shell variables out of a test."""
    monkeypatch.chdir(tmp_path)
    for name in [n for n in os.environ if n.startswith(("VENDORGATE_", "ANTHROPIC_"))]:
        monkeypatch.delenv(name)


@pytest.fixture(scope="session")
def key_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Dev issuer and service key pairs, made once per test session."""
    directory = tmp_path_factory.mktemp("keys")
    write_dev_keys(directory)
    return directory


@pytest.fixture
def spans() -> Iterator[InMemorySpanExporter]:
    """Spans finished during the test, from a process-wide in-memory provider.

    OpenTelemetry allows one global tracer provider per process, so it is
    installed on first use and cleared around each test.
    """
    if not isinstance(trace.get_tracer_provider(), TracerProvider):
        provider = TracerProvider()
        provider.add_span_processor(SimpleSpanProcessor(_span_exporter))
        trace.set_tracer_provider(provider)
    _span_exporter.clear()
    yield _span_exporter
    _span_exporter.clear()


@pytest.fixture
def metric_reader() -> InMemoryMetricReader:
    """Reads metrics from a process-wide in-memory meter provider.

    Values are cumulative across the session, so tests assert on attribute
    values of their own (a unique model or step name).
    """
    if not isinstance(metrics.get_meter_provider(), MeterProvider):
        metrics.set_meter_provider(MeterProvider(metric_readers=[_metric_reader]))
    return _metric_reader
