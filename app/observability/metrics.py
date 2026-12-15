"""Low-cardinality technical and business OpenTelemetry metrics (ADR-009)."""

from __future__ import annotations

from app.observability.telemetry import get_meter, validate_metric_labels


def record_http_request(
    *,
    method: str,
    route: str,
    status_code: int,
    duration_seconds: float,
) -> None:
    """Record HTTP request count and latency using normalized route template."""
    meter = get_meter("bankops.http")
    status_class = f"{status_code // 100}xx"
    count_labels = validate_metric_labels(
        {"method": method.upper(), "route": route, "status_class": status_class}
    )
    dur_labels = validate_metric_labels({"method": method.upper(), "route": route})

    counter = meter.create_counter(
        name="bankops_http_requests_total",
        description="Total HTTP requests by normalized route and status class.",
    )
    histogram = meter.create_histogram(
        name="bankops_http_request_duration_seconds",
        unit="s",
        description="HTTP request duration in seconds by normalized route.",
    )
    counter.add(1, count_labels)
    histogram.record(duration_seconds, dur_labels)


def record_transfer_outcome(
    *,
    transfer_type: str,
    currency: str,
    outcome: str,
    duration_seconds: float,
) -> None:
    """Record business transfer count and execution latency."""
    meter = get_meter("bankops.transfers")
    count_labels = validate_metric_labels(
        {"transfer_type": transfer_type, "currency": currency, "outcome": outcome}
    )
    dur_labels = validate_metric_labels({"transfer_type": transfer_type, "currency": currency})

    counter = meter.create_counter(
        name="bankops_transfers_total",
        description="Total financial operations by type, currency, and business outcome.",
    )
    histogram = meter.create_histogram(
        name="bankops_transfer_duration_seconds",
        unit="s",
        description="Transactional execution latency for financial commands.",
    )
    counter.add(1, count_labels)
    histogram.record(duration_seconds, dur_labels)


def record_idempotency_hit(*, command_type: str, result: str) -> None:
    """Record idempotency replay, in-progress conflict, or payload mismatch."""
    meter = get_meter("bankops.idempotency")
    labels = validate_metric_labels({"command_type": command_type, "result": result})
    counter = meter.create_counter(
        name="bankops_idempotency_hits_total",
        description="Idempotency key hits by command type and outcome.",
    )
    counter.add(1, labels)


def record_db_retry(*, reason: str) -> None:
    """Record bounded PostgreSQL retry triggered by 40P01 or 40001."""
    meter = get_meter("bankops.db")
    labels = validate_metric_labels({"reason": reason})
    counter = meter.create_counter(
        name="bankops_db_retries_total",
        description="PostgreSQL transient transaction retries by SQLSTATE reason.",
    )
    counter.add(1, labels)


def record_reconciliation_result(*, is_balanced: bool) -> None:
    """Record accounting reconciliation outcome (balanced vs unbalanced)."""
    meter = get_meter("bankops.ledger")
    labels = validate_metric_labels({"result": "balanced" if is_balanced else "unbalanced"})
    counter = meter.create_counter(
        name="bankops_reconciliation_discrepancies_total",
        description="Ledger reconciliation checks by outcome.",
    )
    counter.add(1, labels)


def record_outbox_event(*, event_type: str, status: str) -> None:
    """Record outbox publisher event outcome (published, retry, dead_letter)."""
    meter = get_meter("bankops.messaging")
    labels = validate_metric_labels({"event_type": event_type, "status": status})
    counter = meter.create_counter(
        name="bankops_outbox_events_total",
        description="Outbox events processed by event type and outcome.",
    )
    counter.add(1, labels)


def record_dlq_event(*, consumer: str) -> None:
    """Record routing of an event into the Dead Letter Queue."""
    meter = get_meter("bankops.messaging")
    labels = validate_metric_labels({"consumer": consumer})
    counter = meter.create_counter(
        name="bankops_dlq_events_total",
        description="Events routed to Dead Letter Queue by consumer/publisher.",
    )
    counter.add(1, labels)


def record_projection_lag(*, projection_name: str, lag_seconds: float) -> None:
    """Record CQRS projection freshness lag in seconds."""
    meter = get_meter("bankops.cqrs")
    labels = validate_metric_labels({"projection": projection_name})
    histogram = meter.create_histogram(
        name="bankops_projection_lag_seconds",
        unit="s",
        description="Observed lag between committed ledger events and CQRS projection.",
    )
    histogram.record(max(0.0, lag_seconds), labels)
