"""Idempotent notification consumer (at-least-once safe, zero financial side-effects)."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.notifications.models import Notification, ProcessedEvent
from app.observability.telemetry import get_tracer, sanitize_span_attributes
from workers.outbox_publisher.publisher import OutboxMessage

CONSUMER_NAME = "notification_consumer"


async def consume_notification_event(
    session: AsyncSession,
    message: OutboxMessage,
) -> bool:
    """Process an outbox event idempotently to emit synthetic notifications.

    Returns True if processed for the first time, False if deduplicated as a duplicate delivery.
    NEVER modifies accounts or ledger_entries.
    """
    tracer = get_tracer("bankops.notifications")
    with tracer.start_as_current_span("consumer.notification") as span:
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

        dest_id_raw = message.payload.get("destination_account_id")
        currency = str(message.payload.get("currency", ""))
        amount = str(message.payload.get("amount", ""))
        if isinstance(dest_id_raw, str):
            session.add(
                Notification(
                    event_id=message.event_id,
                    recipient_account_id=UUID(dest_id_raw),
                    channel="synthetic_webhook",
                    event_type=message.event_type,
                    summary=f"{message.event_type}: {amount} {currency} (synthetic notification)",
                )
            )

        await session.commit()
        return True
