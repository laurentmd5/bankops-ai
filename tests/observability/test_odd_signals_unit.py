"""Local ODD observability tests: W3C traceparent, metrics, cardinality, PII scrubbing."""

from __future__ import annotations

import json
import logging
from typing import Any
from unittest.mock import AsyncMock

import pytest
from httpx import ASGITransport, AsyncClient
from opentelemetry.sdk.metrics.export import InMemoryMetricReader
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from sqlalchemy.exc import OperationalError

from app.core.config import Settings
from app.core.logging import JsonFormatter, set_correlation_id
from app.main import create_app
from app.observability.telemetry import (
    FORBIDDEN_METRIC_LABELS,
    configure_observability,
    get_tracer,
    sanitize_span_attributes,
    validate_metric_labels,
)
from app.transfers.service import execute_with_retry


def _collect_metric_names_and_labels(
    reader: InMemoryMetricReader,
) -> dict[str, list[dict[str, Any]]]:
    data = reader.get_metrics_data()
    collected: dict[str, list[dict[str, Any]]] = {}
    if data is None:
        return collected
    for resource_metric in data.resource_metrics:
        for scope_metric in resource_metric.scope_metrics:
            for metric in scope_metric.metrics:
                points = [dict(dp.attributes or {}) for dp in metric.data.data_points]
                collected.setdefault(metric.name, []).extend(points)
    return collected


@pytest.mark.unit
@pytest.mark.observability
async def test_odd_w3c_traceparent_propagation_and_http_metrics() -> None:
    span_exporter = InMemorySpanExporter()
    metric_reader = InMemoryMetricReader()
    configure_observability(
        service_name="bankops-test",
        environment="test",
        span_exporter=span_exporter,
        metric_reader=metric_reader,
    )

    app = create_app(configure_otel=False)
    incoming_trace_id = "4bf92f3577b34da6a3ce929d0e0e4736"
    traceparent = f"00-{incoming_trace_id}-00f067aa0ba902b7-01"

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.get("/health/live", headers={"traceparent": traceparent})

    assert resp.status_code == 200
    assert resp.headers["X-Trace-ID"] == incoming_trace_id

    spans = span_exporter.get_finished_spans()
    assert len(spans) == 1
    span = spans[0]
    assert span.name == "HTTP GET /health/live"
    assert format(span.context.trace_id, "032x") == incoming_trace_id
    assert span.attributes is not None
    assert span.attributes["http.route"] == "/health/live"
    assert span.attributes["http.response.status_code"] == 200

    metrics_map = _collect_metric_names_and_labels(metric_reader)
    assert "bankops_http_requests_total" in metrics_map
    assert "bankops_http_request_duration_seconds" in metrics_map
    for label_sets in metrics_map.values():
        for labels in label_sets:
            assert set(labels.keys()).isdisjoint(FORBIDDEN_METRIC_LABELS)


@pytest.mark.unit
@pytest.mark.observability
def test_odd_json_logs_include_trace_id_and_redact_pii() -> None:
    span_exporter = InMemorySpanExporter()
    configure_observability(span_exporter=span_exporter)
    set_correlation_id("corr-odd-001")

    formatter = JsonFormatter()
    tracer = get_tracer("bankops.test")
    with tracer.start_as_current_span("test.log.span") as span:
        expected_trace_id = format(span.get_span_context().trace_id, "032x")
        record = logging.LogRecord(
            name="bankops.test",
            level=logging.INFO,
            pathname=__file__,
            lineno=1,
            msg="synthetic transfer logged",
            args=(),
            exc_info=None,
        )
        record.extra_fields = {
            "email": "alice@synthetic.bankops.local",
            "authorization": "Bearer secret-jwt",
            "iban": "FR7600000000000000000000000",
            "currency": "EUR",
        }
        rendered = json.loads(formatter.format(record))

    assert rendered["trace_id"] == expected_trace_id
    assert rendered["span_id"] != "-"
    assert rendered["correlation_id"] == "corr-odd-001"
    assert rendered["email"] == "[REDACTED]"
    assert rendered["authorization"] == "[REDACTED]"
    assert rendered["iban"] == "[REDACTED]"
    assert rendered["currency"] == "EUR"


@pytest.mark.unit
@pytest.mark.observability
def test_odd_forbidden_high_cardinality_metric_labels_and_span_scrubbing() -> None:
    for forbidden in ("account_id", "customer_id", "transaction_id", "email", "trace_id"):
        with pytest.raises(ValueError, match="forbidden by ADR-009"):
            validate_metric_labels({forbidden: "123"})

    safe = sanitize_span_attributes(
        {
            "banking.currency": "EUR",
            "user.email": "hidden@synthetic.local",
            "http.authorization": "Bearer xyz",
            "account_number": "BKOP-EUR-1234",
        }
    )
    assert safe == {"banking.currency": "EUR"}


class _FakeDeadlock(Exception):
    sqlstate = "40P01"


@pytest.mark.unit
@pytest.mark.observability
async def test_odd_db_retry_emits_metric() -> None:
    metric_reader = InMemoryMetricReader()
    configure_observability(metric_reader=metric_reader)

    session = AsyncMock()
    calls = 0

    async def op() -> str:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise OperationalError("deadlock", {}, _FakeDeadlock())
        return "ok"

    assert await execute_with_retry(session, op, settings=Settings(db_max_retries=2)) == "ok"
    metrics_map = _collect_metric_names_and_labels(metric_reader)
    assert "bankops_db_retries_total" in metrics_map
    assert {"reason": "deadlock_40P01"} in metrics_map["bankops_db_retries_total"]
