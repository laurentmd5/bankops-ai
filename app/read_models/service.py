"""CQRS Query Side (Phase 1): strongly consistent primary reads with explicit metadata."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.accounts.service import get_account_with_access_check
from app.core.security import UserRole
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
