"""PostgreSQL async messaging & CQRS tests: FIN-013 (dups), FIN-014 (lag), FIN-015 (outage)."""

from __future__ import annotations

from decimal import Decimal

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.accounts.service import create_customer_account
from app.audit.models import AuditLog
from app.core.errors import InsufficientFundsError
from app.core.money import Currency
from app.core.security import UserRole
from app.identity.service import register_user
from app.ledger.models import LedgerEntry
from app.ledger.service import reconcile_ledger
from app.notifications.models import DeadLetterEvent, Notification
from app.read_models.service import get_primary_balance, get_statement_projection
from app.transfers.models import OutboxEvent, OutboxStatus
from app.transfers.service import create_deposit, create_transfer
from workers.notification_consumer.consumer import consume_notification_event
from workers.outbox_publisher.publisher import (
    InMemoryEventBus,
    OutboxMessage,
    publish_pending_outbox_batch,
    replay_dead_letter_event,
)
from workers.projection_consumer.consumer import consume_projection_event


class _FailingBroker:
    """Simulated unavailable broker for FIN-015 outage testing."""

    async def publish(self, message: OutboxMessage) -> None:
        raise ConnectionError(f"Simulated broker outage for event {message.event_id}")


@pytest.mark.integration
@pytest.mark.banking_invariants
async def test_fin_013_duplicate_outbox_delivery_is_idempotent_with_zero_financial_effect(
    db_session: AsyncSession,
) -> None:
    """FIN-013: Same outbox message delivered 3 times -> 1 notification & 0 extra ledger."""
    u1, c1 = await register_user(
        db_session,
        email="fin13-a@synthetic.bankops.local",
        password="SyntheticPassword123!",
        full_name="FIN13 Alice",
    )
    u2, c2 = await register_user(
        db_session,
        email="fin13-b@synthetic.bankops.local",
        password="SyntheticPassword123!",
        full_name="FIN13 Bob",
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
        idempotency_key="fin13-dep",
        account_id=a1_id,
        raw_amount="200.00",
        currency=Currency.EUR,
    )
    await create_transfer(
        db_session,
        actor_user_id=u1_id,
        actor_role=UserRole.CUSTOMER,
        idempotency_key="fin13-trf",
        source_account_id=a1_id,
        destination_account_id=a2_id,
        raw_amount="60.00",
        currency=Currency.EUR,
    )

    ledger_count_before = (
        await db_session.execute(select(func.count(LedgerEntry.id)))
    ).scalar_one()

    bus = InMemoryEventBus()
    batch = await publish_pending_outbox_batch(db_session, bus)
    assert batch.published_count == 2
    assert len(bus.published) == 2

    # Deliver every message 3 times to both notification and projection consumers
    for msg in bus.published:
        assert await consume_notification_event(db_session, msg) is True
        assert await consume_notification_event(db_session, msg) is False
        assert await consume_notification_event(db_session, msg) is False

        assert await consume_projection_event(db_session, msg) is True
        assert await consume_projection_event(db_session, msg) is False
        assert await consume_projection_event(db_session, msg) is False

    # Exactly 2 notifications total (1 deposit + 1 transfer), never 6
    notif_count = (await db_session.execute(select(func.count(Notification.id)))).scalar_one()
    assert notif_count == 2

    # Zero extra financial effects on the ledger
    ledger_count_after = (await db_session.execute(select(func.count(LedgerEntry.id)))).scalar_one()
    assert ledger_count_after == ledger_count_before
    assert (await reconcile_ledger(db_session)).is_balanced is True

    # Projection balances match primary exactly without double counting
    proj_a1 = await get_statement_projection(
        db_session, account_id=a1_id, actor_user_id=u1_id, actor_role=UserRole.CUSTOMER
    )
    assert proj_a1["projected_balance"] == "140"
    assert proj_a1["posted_operations_count"] == 2
    assert proj_a1["is_stale"] is False


@pytest.mark.integration
@pytest.mark.banking_invariants
async def test_fin_014_cqrs_projection_lag_detected_and_never_authorizes_debit(
    db_session: AsyncSession,
) -> None:
    """FIN-014: Delayed CQRS projection exposes is_stale=True & lag>0; debits check primary."""
    u1, c1 = await register_user(
        db_session,
        email="fin14-a@synthetic.bankops.local",
        password="SyntheticPassword123!",
        full_name="FIN14 Alice",
    )
    u2, c2 = await register_user(
        db_session,
        email="fin14-b@synthetic.bankops.local",
        password="SyntheticPassword123!",
        full_name="FIN14 Bob",
    )
    a1 = await create_customer_account(
        db_session, actor_user_id=u1.id, customer_id=c1.id, currency=Currency.EUR
    )
    a2 = await create_customer_account(
        db_session, actor_user_id=u2.id, customer_id=c2.id, currency=Currency.EUR
    )
    u1_id, a1_id, a2_id = u1.id, a1.id, a2.id

    # Deposit 100 EUR and project it so projection shows 100 EUR
    await create_deposit(
        db_session,
        actor_user_id=u1_id,
        actor_role=UserRole.CUSTOMER,
        idempotency_key="fin14-dep",
        account_id=a1_id,
        raw_amount="100.00",
        currency=Currency.EUR,
    )
    bus = InMemoryEventBus()
    await publish_pending_outbox_batch(db_session, bus)
    for msg in bus.published:
        await consume_projection_event(db_session, msg)

    # Now transfer 80 EUR out (primary balance = 20 EUR), WITHOUT running projection consumer yet
    await create_transfer(
        db_session,
        actor_user_id=u1_id,
        actor_role=UserRole.CUSTOMER,
        idempotency_key="fin14-trf-1",
        source_account_id=a1_id,
        destination_account_id=a2_id,
        raw_amount="80.00",
        currency=Currency.EUR,
    )

    # Stale projection still shows 100 EUR, but MUST explicitly report stale + lag > 0
    stale_proj = await get_statement_projection(
        db_session, account_id=a1_id, actor_user_id=u1_id, actor_role=UserRole.CUSTOMER
    )
    assert stale_proj["consistency"] == "eventual"
    assert stale_proj["projected_balance"] == "100"
    assert stale_proj["is_stale"] is True
    assert stale_proj["projection_lag_seconds"] > 0

    # Primary read is strongly consistent (20 EUR)
    primary = await get_primary_balance(
        db_session, account_id=a1_id, actor_user_id=u1_id, actor_role=UserRole.CUSTOMER
    )
    assert primary["consistency"] == "strong"
    assert primary["balance"] == "20"

    # Attempting to debit 50 EUR (which stale projection would wrongly appear to cover) MUST fail
    with pytest.raises(InsufficientFundsError):
        await create_transfer(
            db_session,
            actor_user_id=u1_id,
            actor_role=UserRole.CUSTOMER,
            idempotency_key="fin14-trf-overdraft",
            source_account_id=a1_id,
            destination_account_id=a2_id,
            raw_amount="50.00",
            currency=Currency.EUR,
        )

    # Once projection catches up, lag drops to 0 and projected_balance matches primary (20 EUR)
    bus2 = InMemoryEventBus()
    await publish_pending_outbox_batch(db_session, bus2)
    for msg in bus2.published:
        await consume_projection_event(db_session, msg)

    fresh_proj = await get_statement_projection(
        db_session, account_id=a1_id, actor_user_id=u1_id, actor_role=UserRole.CUSTOMER
    )
    assert fresh_proj["is_stale"] is False
    assert fresh_proj["projection_lag_seconds"] == 0.0
    assert fresh_proj["projected_balance"] == "20"


@pytest.mark.integration
@pytest.mark.banking_invariants
async def test_fin_015_broker_outage_preserves_committed_transfer_dlq_and_audited_replay(
    db_session: AsyncSession,
) -> None:
    """FIN-015: Broker outage preserves committed transfer, routes to DLQ, audited replay."""
    admin, _ = await register_user(
        db_session,
        email="fin15-admin@synthetic.bankops.local",
        password="SyntheticPassword123!",
        full_name="FIN15 Admin",
        role=UserRole.ADMIN,
    )
    u1, c1 = await register_user(
        db_session,
        email="fin15-a@synthetic.bankops.local",
        password="SyntheticPassword123!",
        full_name="FIN15 Alice",
    )
    a1 = await create_customer_account(
        db_session, actor_user_id=u1.id, customer_id=c1.id, currency=Currency.EUR
    )
    admin_id, u1_id, a1_id = admin.id, u1.id, a1.id

    await create_deposit(
        db_session,
        actor_user_id=u1_id,
        actor_role=UserRole.CUSTOMER,
        idempotency_key="fin15-dep",
        account_id=a1_id,
        raw_amount="150.00",
        currency=Currency.EUR,
    )

    failing = _FailingBroker()
    # Attempt 1 -> stays PENDING for retry
    r1 = await publish_pending_outbox_batch(db_session, failing, max_attempts=2)
    assert r1.published_count == 0
    assert r1.retried_count == 1
    assert r1.dead_lettered_count == 0

    # Attempt 2 -> hits max_attempts=2 -> routed to DLQ
    r2 = await publish_pending_outbox_batch(db_session, failing, max_attempts=2)
    assert r2.published_count == 0
    assert r2.dead_lettered_count == 1

    # Committed deposit and ledger remain 100% valid despite broker outage
    primary = await get_primary_balance(
        db_session, account_id=a1_id, actor_user_id=u1_id, actor_role=UserRole.CUSTOMER
    )
    assert Decimal(primary["balance"]) == Decimal("150")
    assert (await reconcile_ledger(db_session)).is_balanced is True

    dlq_row = (await db_session.execute(select(DeadLetterEvent))).scalar_one()
    outbox_row = await db_session.get(OutboxEvent, dlq_row.outbox_event_id)
    assert outbox_row is not None and outbox_row.status == OutboxStatus.DEAD_LETTER.value

    # Broker recovers -> audited replay puts event back to PENDING and logs audit entry
    await replay_dead_letter_event(db_session, dlq_id=dlq_row.id, actor_user_id=admin_id)

    audit_count = (
        await db_session.execute(
            select(func.count(AuditLog.id)).where(AuditLog.action == "DLQ_EVENT_REPLAYED")
        )
    ).scalar_one()
    assert audit_count == 1

    healthy_bus = InMemoryEventBus()
    r3 = await publish_pending_outbox_batch(db_session, healthy_bus, max_attempts=2)
    assert r3.published_count == 1
    assert len(healthy_bus.published) == 1
