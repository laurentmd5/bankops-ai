"""Transactional Outbox Publisher with SKIP LOCKED, bounded retries, DLQ, and audited replay."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import record_audit_log
from app.core.errors import ResourceNotFoundError
from app.notifications.models import DeadLetterEvent
from app.observability.metrics import record_dlq_event, record_outbox_event
from app.observability.telemetry import get_tracer, sanitize_span_attributes
from app.transfers.models import OutboxEvent, OutboxStatus


@dataclass(frozen=True)
class OutboxMessage:
    """Immutable message envelope published from the transactional outbox."""

    event_id: UUID
    aggregate_type: str
    aggregate_id: UUID
    event_type: str
    payload: dict[str, Any]
    created_at: datetime


class EventPublisher(Protocol):
    """Transport abstraction (in-process bus, RabbitMQ, etc.)."""

    async def publish(self, message: OutboxMessage) -> None: ...


class InMemoryEventBus:
    """Simple deterministic in-memory bus for local/CI delivery verification."""

    def __init__(self) -> None:
        self.published: list[OutboxMessage] = []

    async def publish(self, message: OutboxMessage) -> None:
        self.published.append(message)


@dataclass(frozen=True)
class PublishBatchResult:
    """Summary of one outbox polling batch."""

    published_count: int
    retried_count: int
    dead_lettered_count: int


async def publish_pending_outbox_batch(
    session: AsyncSession,
    publisher: EventPublisher,
    *,
    batch_size: int = 50,
    max_attempts: int = 3,
) -> PublishBatchResult:
    """Poll PENDING outbox events using SKIP LOCKED, publish, and route persistent errors to DLQ."""
    stmt = (
        select(OutboxEvent)
        .where(OutboxEvent.status == OutboxStatus.PENDING.value)
        .order_by(OutboxEvent.created_at.asc())
        .limit(batch_size)
        .with_for_update(skip_locked=True)
    )
    events = list((await session.execute(stmt)).scalars().all())
    published_count = 0
    retried_count = 0
    dead_lettered_count = 0

    tracer = get_tracer("bankops.outbox")
    for event in events:
        msg = OutboxMessage(
            event_id=event.id,
            aggregate_type=event.aggregate_type,
            aggregate_id=event.aggregate_id,
            event_type=event.event_type,
            payload=event.payload,
            created_at=event.created_at,
        )
        with tracer.start_as_current_span("outbox.publish") as span:
            span.set_attributes(
                sanitize_span_attributes({"messaging.event_type": event.event_type})
            )
            event.attempts += 1
            try:
                await publisher.publish(msg)
                event.status = OutboxStatus.PUBLISHED.value
                event.published_at = datetime.now(UTC)
                published_count += 1
                record_outbox_event(event_type=event.event_type, status="published")
            except Exception as exc:
                if event.attempts >= max_attempts:
                    event.status = OutboxStatus.DEAD_LETTER.value
                    session.add(
                        DeadLetterEvent(
                            outbox_event_id=event.id,
                            consumer_name="outbox_publisher",
                            event_type=event.event_type,
                            payload=event.payload,
                            error_message=str(exc)[:500],
                            attempts=event.attempts,
                        )
                    )
                    dead_lettered_count += 1
                    record_outbox_event(event_type=event.event_type, status="dead_letter")
                    record_dlq_event(consumer="outbox_publisher")
                else:
                    retried_count += 1
                    record_outbox_event(event_type=event.event_type, status="retry")

    await session.commit()
    return PublishBatchResult(
        published_count=published_count,
        retried_count=retried_count,
        dead_lettered_count=dead_lettered_count,
    )


async def replay_dead_letter_event(
    session: AsyncSession,
    *,
    dlq_id: UUID,
    actor_user_id: UUID,
) -> OutboxEvent:
    """Audited replay of a DLQ event back to PENDING outbox state (ADR-007)."""
    dlq = await session.get(DeadLetterEvent, dlq_id)
    if dlq is None:
        raise ResourceNotFoundError("Dead letter event not found.")

    outbox = await session.get(OutboxEvent, dlq.outbox_event_id)
    if outbox is None:
        raise ResourceNotFoundError("Associated outbox event not found.")

    outbox.status = OutboxStatus.PENDING.value
    outbox.attempts = 0
    dlq.replayed_at = datetime.now(UTC)

    record_audit_log(
        session,
        actor_id=actor_user_id,
        action="DLQ_EVENT_REPLAYED",
        entity_type="outbox_event",
        entity_id=outbox.id,
        details={"dlq_id": str(dlq.id), "event_type": outbox.event_type},
    )
    await session.commit()
    return outbox
