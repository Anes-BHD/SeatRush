"""OpenTelemetry setup and W3C trace context carried through outbox, Kafka and RabbitMQ.

Spans are always created, so logs carry trace IDs. They are exported only when
OTEL_EXPORTER_OTLP_ENDPOINT is set.
"""
import os

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator

_propagator = TraceContextTextMapPropagator()
tracer = trace.get_tracer("seatrush")


def setup(service: str) -> None:
    provider = TracerProvider(resource=Resource.create({"service.name": service}))
    if os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT"):
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

        provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
    trace.set_tracer_provider(provider)


def current_traceparent() -> str | None:
    carrier: dict[str, str] = {}
    _propagator.inject(carrier)
    return carrier.get("traceparent")


def span(name: str, traceparent: str | bytes | None = None):
    """Start a span, continuing the given trace if there is one."""
    if isinstance(traceparent, bytes):
        traceparent = traceparent.decode()
    context = _propagator.extract({"traceparent": traceparent}) if traceparent else None
    return tracer.start_as_current_span(name, context=context)
