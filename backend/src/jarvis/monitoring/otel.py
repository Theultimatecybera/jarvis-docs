"""OpenTelemetry tracing and metrics hooks."""

from __future__ import annotations

from opentelemetry import metrics, trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, SpanExporter

_configured = False


def configure_otel(
    *,
    service_name: str = "jarvis-backend",
    otlp_endpoint: str = "",
    custom_exporter: SpanExporter | None = None,
) -> TracerProvider:
    """Initialize OpenTelemetry TracerProvider and MeterProvider once."""
    global _configured
    resource = Resource.create({"service.name": service_name})
    provider = TracerProvider(resource=resource)
    if custom_exporter is not None:
        provider.add_span_processor(BatchSpanProcessor(custom_exporter))
    elif otlp_endpoint:
        provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=otlp_endpoint)))

    if not _configured:
        trace.set_tracer_provider(provider)
        metrics.set_meter_provider(MeterProvider(resource=resource))
        _configured = True
    return provider


def get_tracer(name: str = "jarvis") -> trace.Tracer:
    return trace.get_tracer(name)


def get_meter(name: str = "jarvis") -> metrics.Meter:
    return metrics.get_meter(name)
