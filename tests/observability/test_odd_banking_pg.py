"""PostgreSQL ODD observability tests: verify business spans, metrics, and zero PII leakage."""

from __future__ import annotations

from typing import Any

import pytest
from opentelemetry.sdk.metrics.export import InMemoryMetricReader
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from sqlalchemy.ext.asyncio import AsyncSession

from app.accounts.service import create_customer_account
from app.core.errors import InsufficientFundsError
from app.core.money import Currency
from app.core.security import UserRole
from app.identity.service import register_user
from app.ledger.service import reconcile_ledger
from app.observability.telemetry import (
    FORBIDDEN_METRIC_LABELS,
    SENSITIVE_TELEMETRY_KEYS,
    configure_observability,
)
from app.transfers.service import create_deposit, create_transfer


def _collect_metrics(reader: InMemoryMetricReader) -> dict[str, list[dict[str, Any]]]:
    data = reader.get_metrics_data()
    out: dict[str, list[dict[str, Any]]] = {}
    if data is None:
        return out
    for rm in data.resource_metrics:
        for sm in rm.scope_metrics:
            for metric in sm.metrics:
                out.setdefault(metric.name, []).extend(
                    dict(dp.attributes or {}) for dp in metric.data.data_points
                )
    return out


@pytest.mark.integration
@pytest.mark.observability
async def test_odd_banking_flows_emit_expected_spans_and_low_cardinality_metrics(
    db_session: AsyncSession,
) -> None:
    span_exporter = InMemorySpanExporter()
    metric_reader = InMemoryMetricReader()
    configure_observability(
        service_name="bankops-odd-pg",
        environment="ci",
        span_exporter=span_exporter,
        metric_reader=metric_reader,
    )

    u1, c1 = await register_user(
        db_session,
        email="odd-a@synthetic.bankops.local",
        password="SyntheticPassword123!",
        full_name="ODD Alice",
    )
    u2, c2 = await register_user(
        db_session,
        email="odd-b@synthetic.bankops.local",
        password="SyntheticPassword123!",
        full_name="ODD Bob",
    )
    a1 = await create_customer_account(
        db_session, actor_user_id=u1.id, customer_id=c1.id, currency=Currency.EUR
    )
    a2 = await create_customer_account(
        db_session, actor_user_id=u2.id, customer_id=c2.id, currency=Currency.EUR
    )
    u1_id, a1_id, a2_id = u1.id, a1.id, a2.id

    await create_deposit(
        db_session,
        actor_user_id=u1_id,
        actor_role=UserRole.CUSTOMER,
        idempotency_key="odd-dep-1",
        account_id=a1_id,
        raw_amount="100.00",
        currency=Currency.EUR,
    )
    await create_transfer(
        db_session,
        actor_user_id=u1_id,
        actor_role=UserRole.CUSTOMER,
        idempotency_key="odd-trf-1",
        source_account_id=a1_id,
        destination_account_id=a2_id,
        raw_amount="40.00",
        currency=Currency.EUR,
    )
    # Replay same key -> emits idempotency hit metric
    await create_transfer(
        db_session,
        actor_user_id=u1_id,
        actor_role=UserRole.CUSTOMER,
        idempotency_key="odd-trf-1",
        source_account_id=a1_id,
        destination_account_id=a2_id,
        raw_amount="40.00",
        currency=Currency.EUR,
    )
    # Insufficient funds -> emits rejected_insufficient_funds outcome
    with pytest.raises(InsufficientFundsError):
        await create_transfer(
            db_session,
            actor_user_id=u1_id,
            actor_role=UserRole.CUSTOMER,
            idempotency_key="odd-trf-nsf",
            source_account_id=a1_id,
            destination_account_id=a2_id,
            raw_amount="999.00",
            currency=Currency.EUR,
        )

    report = await reconcile_ledger(db_session)
    assert report.is_balanced is True

    # 1. Verify spans exist and contain ZERO PII/sensitive keys
    span_names = {s.name for s in span_exporter.get_finished_spans()}
    assert {"banking.deposit", "banking.transfer", "banking.reconcile_ledger"}.issubset(span_names)

    for span in span_exporter.get_finished_spans():
        attrs = dict(span.attributes or {})
        for key, value in attrs.items():
            assert not any(bad in key.lower() for bad in SENSITIVE_TELEMETRY_KEYS)
            assert "odd-a@synthetic.bankops.local" not in str(value)

    # 2. Verify metrics exist and respect strict low-cardinality policy
    metrics_map = _collect_metrics(metric_reader)
    assert "bankops_transfers_total" in metrics_map
    assert "bankops_transfer_duration_seconds" in metrics_map
    assert "bankops_idempotency_hits_total" in metrics_map
    assert "bankops_reconciliation_discrepancies_total" in metrics_map

    outcomes = {lbl["outcome"] for lbl in metrics_map["bankops_transfers_total"]}
    assert {"posted", "replayed", "rejected_insufficient_funds"}.issubset(outcomes)
    assert {"command_type": "TRANSFER", "result": "replayed"} in metrics_map[
        "bankops_idempotency_hits_total"
    ]
    assert {"result": "balanced"} in metrics_map["bankops_reconciliation_discrepancies_total"]

    for label_sets in metrics_map.values():
        for labels in label_sets:
            assert set(labels.keys()).isdisjoint(FORBIDDEN_METRIC_LABELS)
