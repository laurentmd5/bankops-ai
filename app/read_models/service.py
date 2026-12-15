"""CQRS Query Side (Phase 1): strongly consistent primary reads with explicit metadata."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.accounts.service import get_account_with_access_check
from app.core.security import UserRole
from app.observability.metrics import record_projection_lag
from app.read_models.models import AccountStatementProjection
from app.transfers.models import Transfer


async def get_primary_balance(
    session: AsyncSession,
    *,
    account_id: UUID,
    actor_user_id: UUID,
    actor_role: UserRole,
) -> dict[str, Any]:
    """Read authoritative balance directly from PostgreSQL primary."""
    account = await get_account_with_access_check(
        session,
        account_id=account_id,
        actor_user_id=actor_user_id,
        actor_role=actor_role,
    )
    return {
        "account_id": str(account.id),
        "account_number": account.account_number,
        "currency": account.currency,
        "status": account.status,
        "balance": format(account.balance.normalize(), "f"),
        "consistency": "strong",
        "as_of": datetime.now(UTC).isoformat(),
    }


async def list_account_transfers(
    session: AsyncSession,
    *,
    account_id: UUID,
    actor_user_id: UUID,
    actor_role: UserRole,
    limit: int = 50,
    offset: int = 0,
) -> list[Transfer]:
    """Return paginated transfer history for an authorized account."""
    await get_account_with_access_check(
        session,
        account_id=account_id,
        actor_user_id=actor_user_id,
        actor_role=actor_role,
    )
    safe_limit = max(1, min(limit, 100))
    safe_offset = max(0, offset)
    stmt = (
        select(Transfer)
        .where(
            or_(
                Transfer.source_account_id == account_id,
                Transfer.destination_account_id == account_id,
            )
        )
        .order_by(Transfer.created_at.desc())
        .limit(safe_limit)
        .offset(safe_offset)
    )
    return list((await session.execute(stmt)).scalars().all())


async def get_statement_projection(
    session: AsyncSession,
    *,
    account_id: UUID,
    actor_user_id: UUID,
    actor_role: UserRole,
) -> dict[str, Any]:
    """Return eventually consistent CQRS statement projection with explicit freshness & lag."""
    account = await get_account_with_access_check(
        session,
        account_id=account_id,
        actor_user_id=actor_user_id,
        actor_role=actor_role,
    )

    projection = await session.get(AccountStatementProjection, account_id)

    primary_stats_stmt = select(
        func.count(Transfer.id),
        func.max(Transfer.created_at),
    ).where(
        or_(
            Transfer.source_account_id == account_id,
            Transfer.destination_account_id == account_id,
        )
    )
    primary_count, latest_transfer_at = (await session.execute(primary_stats_stmt)).one()

    projected_balance = projection.projected_balance if projection else Decimal("0.0000")
    projected_count = projection.posted_operations_count if projection else 0
    as_of = projection.last_event_at if projection else None

    is_stale = projected_count < primary_count
    if is_stale and latest_transfer_at is not None:
        ref_time = as_of or latest_transfer_at
        lag_seconds = max(0.001, (datetime.now(UTC) - ref_time).total_seconds())
    else:
        lag_seconds = 0.0

    record_projection_lag(projection_name="account_statement", lag_seconds=lag_seconds)

    return {
        "account_id": str(account.id),
        "currency": account.currency,
        "projected_balance": format(projected_balance.normalize(), "f"),
        "posted_operations_count": projected_count,
        "consistency": "eventual",
        "as_of": as_of.isoformat() if as_of else None,
        "projection_lag_seconds": round(lag_seconds, 4),
        "is_stale": is_stale,
        "warning": "Eventually consistent CQRS projection — never used for debit authorization.",
    }
