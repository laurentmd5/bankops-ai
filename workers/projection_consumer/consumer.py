"""Idempotent CQRS projection consumer updating account_statement_projections (ADR-006)."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import STORAGE_QUANT
from app.notifications.models import ProcessedEvent
from app.observability.metrics import record_projection_lag
from app.observability.telemetry import get_tracer, sanitize_span_attributes
from app.read_models.models import AccountStatementProjection
from workers.outbox_publisher.publisher import OutboxMessage

CONSUMER_NAME = "projection_consumer"


async def _upsert_projection_delta(
    session: AsyncSession,
    *,
    account_id: UUID,
    currency: str,
    delta: Decimal,
    event_id: UUID,
    event_at: datetime,
) -> None:
    now = datetime.now(UTC)
    existing = await session.get(AccountStatementProjection, account_id)
    if existing is None:
        session.add(
            AccountStatementProjection(
                account_id=account_id,
                currency=currency,
                projected_balance=delta.quantize(STORAGE_QUANT),
                posted_operations_count=1,
                last_event_id=event_id,
                last_event_at=event_at,
                updated_at=now,
            )
        )
    else:
        existing.projected_balance = (existing.projected_balance + delta).quantize(STORAGE_QUANT)
        existing.posted_operations_count += 1
        existing.last_event_id = event_id
        existing.last_event_at = event_at
        existing.updated_at = now


async def consume_projection_event(
    session: AsyncSession,
    message: OutboxMessage,
) -> bool:
    """Apply an outbox event idempotently to the CQRS statement projection read model.

    Returns True if applied, False if deduplicated as a repeat delivery (FIN-013).
    """
    tracer = get_tracer("bankops.cqrs")
    with tracer.start_as_current_span("consumer.projection") as span:
        span.set_attributes(
            sanitize_span_attributes({"messaging.event_type": message.event_type})
        )
        dedup_stmt = (
            pg_insert(ProcessedEvent)
            .values(consumer_name=CONSUMER_NAME, event_id=message.event_id)
            .on_conflict_do_nothing(index_elements=["consumer_name", "event_id"])
            .returning(ProcessedEvent.id)
        )
        inserted = (await session.execute(dedup_stmt)).scalar_one_or_none()
        if inserted is None:
            await session.rollback()
            return False

        src_raw = message.payload.get("source_account_id")
        dst_raw = message.payload.get("destination_account_id")
        currency = str(message.payload.get("currency", ""))
        amount = Decimal(str(message.payload.get("amount", "0"))).quantize(STORAGE_QUANT)

        if isinstance(src_raw, str):
            await _upsert_projection_delta(
                session,
                account_id=UUID(src_raw),
                currency=currency,
                delta=-amount,
                event_id=message.event_id,
                event_at=message.created_at,
            )
        if isinstance(dst_raw, str):
            await _upsert_projection_delta(
                session,
                account_id=UUID(dst_raw),
                currency=currency,
                delta=amount,
                event_id=message.event_id,
                event_at=message.created_at,
            )

        await session.commit()

        lag = max(0.0, (datetime.now(UTC) - message.created_at).total_seconds())
        record_projection_lag(projection_name="account_statement", lag_seconds=lag)
        return True
