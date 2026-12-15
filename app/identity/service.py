"""Identity & synthetic customer registration and authentication service."""

from __future__ import annotations

import secrets
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import record_audit_log
from app.core.errors import AuthenticationError, ConflictError
from app.core.security import UserRole, create_access_token, hash_password, verify_password
from app.customers.models import Customer
from app.identity.models import User


async def register_user(
    session: AsyncSession,
    *,
    email: str,
    password: str,
    full_name: str,
    role: UserRole = UserRole.CUSTOMER,
) -> tuple[User, Customer]:
    """Create a synthetic user and associated customer profile atomically."""
    normalized_email = email.strip().lower()
    user = User(
        email=normalized_email,
        password_hash=hash_password(password),
        role=role.value,
        is_active=True,
    )
    session.add(user)
    try:
        await session.flush()
    except IntegrityError as exc:
        await session.rollback()
        raise ConflictError("An account with this synthetic email already exists.") from exc

    customer = Customer(
        user_id=user.id,
        full_name=full_name.strip(),
        synthetic_kyc_ref=f"SYN-KYC-{secrets.token_hex(6).upper()}",
    )
    session.add(customer)
    await session.flush()

    record_audit_log(
        session,
        actor_id=user.id,
        action="USER_REGISTERED",
        entity_type="user",
        entity_id=user.id,
        details={"role": role.value},
    )
    await session.commit()
    return user, customer


async def authenticate_user(
    session: AsyncSession,
    *,
    email: str,
    password: str,
) -> tuple[User, str]:
    """Verify synthetic user credentials and issue a signed JWT."""
    normalized_email = email.strip().lower()
    stmt = select(User).where(User.email == normalized_email)
    user = (await session.execute(stmt)).scalar_one_or_none()
    if user is None or not user.is_active or not verify_password(password, user.password_hash):
        raise AuthenticationError("Invalid credentials.")

    token = create_access_token(user.id, UserRole(user.role))
    return user, token


async def get_customer_by_user_id(session: AsyncSession, user_id: UUID) -> Customer | None:
    """Return the Customer profile associated with a User ID."""
    stmt = select(Customer).where(Customer.user_id == user_id)
    return (await session.execute(stmt)).scalar_one_or_none()
