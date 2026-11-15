"""OpenTelemetry set-up shared by the orchestrator and the agents (ADR-0016).

Each process names itself, exports traces and metrics over OTLP to the
collector, and instruments outgoing httpx calls (orchestrator to agents) and
psycopg. Incoming FastAPI requests are instrumented per app. With telemetry
off, nothing is installed and the OpenTelemetry API stays a no-op. The SDK
providers flush on interpreter exit, so no explicit shutdown is needed.
"""

from fastapi import FastAPI
from opentelemetry import metrics, trace
from opentelemetry.exporter.otlp.proto.grpc.metric_exporter import OTLPMetricExporter
from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
from opentelemetry.instrumentation.psycopg import PsycopgInstrumentor
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.sdk.trace.sampling import ParentBased, TraceIdRatioBased

from vendorgate import __version__
from vendorgate.common.config import Settings

# Attribute names used across VendorGate's own spans.
USER_ID = "user.id"
REQUEST_ID = "vendorgate.request_id"

# Health checks would otherwise be most of the traces.
_EXCLUDED_URLS = "healthz,readyz"

_configured = False


def configure_telemetry(settings: Settings, service_name: str) -> None:
    """Install the global tracer and meter providers, once per process.

    The providers are process-wide in OpenTelemetry, so later calls (for
    example a second app built in the same process) leave them as they are.
    """
    global _configured  # OpenTelemetry providers are process-global
    if _configured or not settings.otel_enabled:
        return
    resource = Resource.create(
        {
            "service.name": service_name,
            "service.namespace": "vendorgate",
            "service.version": __version__,
            "deployment.environment.name": settings.app_env,
        }
    )
    endpoint = str(settings.otel_exporter_otlp_endpoint)
    tracer_provider = TracerProvider(
        resource=resource,
        sampler=ParentBased(TraceIdRatioBased(settings.otel_trace_sample_ratio)),
    )
    tracer_provider.add_span_processor(
        BatchSpanProcessor(OTLPSpanExporter(endpoint=endpoint, insecure=True))
    )
    trace.set_tracer_provider(tracer_provider)
    reader = PeriodicExportingMetricReader(
        OTLPMetricExporter(endpoint=endpoint, insecure=True),
        export_interval_millis=settings.otel_metric_export_interval_s * 1_000,
    )
    metrics.set_meter_provider(MeterProvider(resource=resource, metric_readers=[reader]))
    HTTPXClientInstrumentor().instrument()
    PsycopgInstrumentor().instrument(enable_commenter=False)
    _configured = True


def instrument_app(app: FastAPI, settings: Settings) -> None:
    """Trace incoming requests to `app`, except health checks."""
    if settings.otel_enabled:
        FastAPIInstrumentor.instrument_app(app, excluded_urls=_EXCLUDED_URLS)
