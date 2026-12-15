"""Accounts lifecycle and access control service."""

from __future__ import annotations

import secrets
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.accounts.models import Account, AccountStatus, AccountType
from app.audit.service import record_audit_log
from app.core.errors import AuthorizationError, ResourceNotFoundError
from app.core.money import Currency
from app.core.security import UserRole
from app.customers.models import Customer


def _generate_synthetic_account_number(currency: Currency) -> str:
    return f"BKOP-{currency.value}-{secrets.token_hex(6).upper()}"


async def create_customer_account(
    session: AsyncSession,
    *,
    actor_user_id: UUID,
    customer_id: UUID,
    currency: Currency,
) -> Account:
    """Open a new ACTIVE synthetic customer account with zero balance."""
    account = Account(
        customer_id=customer_id,
        account_number=_generate_synthetic_account_number(currency),
        account_type=AccountType.CUSTOMER.value,
        currency=currency.value,
        status=AccountStatus.ACTIVE.value,
        balance=Decimal("0.0000"),
    )
    session.add(account)
    await session.flush()

    record_audit_log(
        session,
        actor_id=actor_user_id,
        action="ACCOUNT_OPENED",
        entity_type="account",
        entity_id=account.id,
        details={"currency": currency.value},
    )
    await session.commit()
    return account


async def get_or_create_clearing_account(
    session: AsyncSession,
    currency: Currency,
) -> Account:
    """Return (or create inside current transaction) the system clearing account for a currency."""
    account_number = f"SYS-CLEARING-{currency.value}"
    stmt = select(Account).where(Account.account_number == account_number)
    account = (await session.execute(stmt)).scalar_one_or_none()
    if account is not None:
        return account

    account = Account(
        customer_id=None,
        account_number=account_number,
        account_type=AccountType.SYSTEM_CLEARING.value,
        currency=currency.value,
        status=AccountStatus.ACTIVE.value,
        balance=Decimal("0.0000"),
    )
    session.add(account)
    await session.flush()
    return account


async def get_account_with_access_check(
    session: AsyncSession,
    *,
    account_id: UUID,
    actor_user_id: UUID,
    actor_role: UserRole,
) -> Account:
    """Fetch an account while preventing IDOR leaks of third-party account existence."""
    stmt = select(Account).where(Account.id == account_id)
    account = (await session.execute(stmt)).scalar_one_or_none()
    if account is None:
        raise ResourceNotFoundError("Account not found.")

    if actor_role in (UserRole.ADMIN, UserRole.AUDITOR):
        return account

    cust_stmt = select(Customer.id).where(Customer.user_id == actor_user_id)
    customer_id = (await session.execute(cust_stmt)).scalar_one_or_none()
    if customer_id is None or account.customer_id != customer_id:
        # Neutral 404 prevents leaking whether the account exists (Spec §3.1)
        raise ResourceNotFoundError("Account not found.")

    return account


async def list_accounts_for_user(
    session: AsyncSession,
    *,
    actor_user_id: UUID,
    actor_role: UserRole,
) -> list[Account]:
    """List accounts owned by the current customer (or all customer accounts for admin/auditor)."""
    if actor_role in (UserRole.ADMIN, UserRole.AUDITOR):
        stmt = (
            select(Account)
            .where(Account.account_type == AccountType.CUSTOMER.value)
            .order_by(Account.created_at.desc())
        )
        return list((await session.execute(stmt)).scalars().all())

    cust_stmt = select(Customer.id).where(Customer.user_id == actor_user_id)
    customer_id = (await session.execute(cust_stmt)).scalar_one_or_none()
    if customer_id is None:
        return []

    stmt = (
        select(Account)
        .where(Account.customer_id == customer_id)
        .order_by(Account.created_at.desc())
    )
    return list((await session.execute(stmt)).scalars().all())


async def update_account_status(
    session: AsyncSession,
    *,
    account_id: UUID,
    new_status: AccountStatus,
    actor_user_id: UUID,
    actor_role: UserRole,
) -> Account:
    """Change account status (ADMIN only) with append-only audit entry."""
    if actor_role != UserRole.ADMIN:
        raise AuthorizationError("Only administrators can modify account status.")

    stmt = select(Account).where(Account.id == account_id).with_for_update()
    account = (await session.execute(stmt)).scalar_one_or_none()
    if account is None:
        raise ResourceNotFoundError("Account not found.")

    previous_status = account.status
    account.status = new_status.value
    record_audit_log(
        session,
        actor_id=actor_user_id,
        action="ACCOUNT_STATUS_CHANGED",
        entity_type="account",
        entity_id=account.id,
        details={"from": previous_status, "to": new_status.value},
    )
    await session.commit()
    return account
