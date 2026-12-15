"""OpenTelemetry tracing, metrics setup, W3C propagation, and PII/cardinality scrubbing."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from opentelemetry import metrics, trace
from opentelemetry.context import Context
from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import MetricReader, PeriodicExportingMetricReader
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import (
    BatchSpanProcessor,
    SimpleSpanProcessor,
    SpanExporter,
)
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator

SENSITIVE_TELEMETRY_KEYS = frozenset(
    {
        "authorization",
        "password",
        "password_hash",
        "secret",
        "token",
        "access_token",
        "jwt",
        "api_key",
        "email",
        "iban",
        "account_number",
        "full_name",
        "bearer",
    }
)

FORBIDDEN_METRIC_LABELS = frozenset(
    {
        "account_id",
        "customer_id",
        "user_id",
        "transaction_id",
        "transfer_id",
        "idempotency_key",
        "email",
        "iban",
        "account_number",
        "token",
        "trace_id",
        "span_id",
        "correlation_id",
    }
)

_propagator = TraceContextTextMapPropagator()


@dataclass
class TelemetryRuntime:
    """Active OpenTelemetry providers for the current process or test harness."""

    tracer_provider: TracerProvider
    meter_provider: MeterProvider


_runtime: TelemetryRuntime | None = None


def configure_observability(
    *,
    service_name: str = "bankops-ai-api",
    environment: str = "local",
    otlp_endpoint: str | None = None,
    span_exporter: SpanExporter | None = None,
    metric_reader: MetricReader | None = None,
) -> TelemetryRuntime:
    """Configure TracerProvider and MeterProvider (in-memory for tests or OTLP for Alloy)."""
    global _runtime

    resource = Resource.create(
        {
            "service.name": service_name,
            "service.version": "0.1.0",
            "deployment.environment": environment,
            "bankops.simulator": True,
        }
    )

    tracer_provider = TracerProvider(resource=resource)
    if span_exporter is not None:
        tracer_provider.add_span_processor(SimpleSpanProcessor(span_exporter))
    elif otlp_endpoint:
        otlp_span_exporter = OTLPSpanExporter(endpoint=f"{otlp_endpoint.rstrip('/')}/v1/traces")
        tracer_provider.add_span_processor(BatchSpanProcessor(otlp_span_exporter))

    readers: list[MetricReader] = []
    if metric_reader is not None:
        readers.append(metric_reader)
    elif otlp_endpoint:
        otlp_metric_exporter = OTLPMetricExporter(
            endpoint=f"{otlp_endpoint.rstrip('/')}/v1/metrics"
        )
        readers.append(PeriodicExportingMetricReader(otlp_metric_exporter))

    meter_provider = MeterProvider(resource=resource, metric_readers=readers)
    _runtime = TelemetryRuntime(tracer_provider=tracer_provider, meter_provider=meter_provider)
    return _runtime


def get_tracer(name: str = "bankops.ai") -> trace.Tracer:
    """Return a Tracer from the configured runtime (or global fallback)."""
    if _runtime is not None:
        return _runtime.tracer_provider.get_tracer(name)
    return trace.get_tracer(name)


def get_meter(name: str = "bankops.ai") -> metrics.Meter:
    """Return a Meter from the configured runtime (or global fallback)."""
    if _runtime is not None:
        return _runtime.meter_provider.get_meter(name)
    return metrics.get_meter(name)


def extract_trace_context(headers: Mapping[str, str]) -> Context:
    """Extract W3C Trace Context (traceparent/tracestate) from incoming HTTP headers."""
    normalized = {k.lower(): v for k, v in headers.items()}
    return _propagator.extract(carrier=normalized)


def get_active_trace_ids() -> tuple[str, str]:
    """Return (trace_id_hex, span_id_hex) for the currently active span, or ('-', '-')."""
    span = trace.get_current_span()
    ctx = span.get_span_context()
    if not ctx.is_valid:
        return "-", "-"
    return format(ctx.trace_id, "032x"), format(ctx.span_id, "016x")


def sanitize_span_attributes(
    attributes: Mapping[str, str | int | float | bool],
) -> dict[str, str | int | float | bool]:
    """Strip sensitive/PII keys before attaching attributes to OpenTelemetry spans."""
    safe: dict[str, str | int | float | bool] = {}
    for key, value in attributes.items():
        lowered = key.lower()
        if any(bad in lowered for bad in SENSITIVE_TELEMETRY_KEYS):
            continue
        safe[key] = value
    return safe


def validate_metric_labels(labels: Mapping[str, str]) -> dict[str, str]:
    """Enforce low-cardinality policy on metric labels at runtime (ADR-009)."""
    for key in labels:
        if key.lower() in FORBIDDEN_METRIC_LABELS:
            raise ValueError(
                f"High-cardinality or sensitive metric label '{key}' is forbidden by ADR-009."
            )
    return dict(labels)
