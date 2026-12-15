"""Account models with database-enforced non-negative customer balance invariant."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from enum import StrEnum
from uuid import UUID, uuid4

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Numeric, String
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class AccountType(StrEnum):
    """Distinguishes standard customer accounts from system clearing accounts."""

    CUSTOMER = "CUSTOMER"
    SYSTEM_CLEARING = "SYSTEM_CLEARING"


class AccountStatus(StrEnum):
    """Lifecycle status of an account."""

    ACTIVE = "ACTIVE"
    FROZEN = "FROZEN"
    CLOSED = "CLOSED"


class Account(Base):
    """Synthetic bank account with materialized balance updated in ACID ledger transactions."""

    __tablename__ = "accounts"
    __table_args__ = (
        CheckConstraint(
            "account_type = 'SYSTEM_CLEARING' OR balance >= 0",
            name="ck_accounts_non_negative_customer_balance",
        ),
        CheckConstraint(
            "status IN ('ACTIVE', 'FROZEN', 'CLOSED')",
            name="ck_accounts_valid_status",
        ),
        CheckConstraint(
            "account_type IN ('CUSTOMER', 'SYSTEM_CLEARING')",
            name="ck_accounts_valid_type",
        ),
        Index("ix_accounts_customer_currency", "customer_id", "currency"),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    customer_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("customers.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    account_number: Mapped[str] = mapped_column(String(34), unique=True, nullable=False)
    account_type: Mapped[str] = mapped_column(
        String(32), nullable=False, default=AccountType.CUSTOMER.value
    )
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=AccountStatus.ACTIVE.value
    )
    balance: Mapped[Decimal] = mapped_column(
        Numeric(20, 4), nullable=False, default=Decimal("0.0000")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC)
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(UTC),
        onupdate=lambda: datetime.now(UTC),
    )
