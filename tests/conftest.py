"""Shared pytest fixtures for PostgreSQL integration and banking invariant tests."""

from __future__ import annotations

import os
from collections.abc import AsyncIterator

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.accounts.models import Account  # noqa: F401
from app.audit.models import AuditLog  # noqa: F401
from app.core.database import Base
from app.customers.models import Customer  # noqa: F401
from app.identity.models import User  # noqa: F401
from app.ledger.models import LedgerEntry  # noqa: F401
from app.notifications.models import DeadLetterEvent, Notification, ProcessedEvent  # noqa: F401
from app.read_models.models import AccountStatementProjection  # noqa: F401
from app.transfers.models import IdempotencyKey, OutboxEvent, Transfer  # noqa: F401

IMMUTABILITY_TRIGGER_SQL = """
CREATE OR REPLACE FUNCTION bankops_prevent_mutation()
RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'Table % is append-only; UPDATE and DELETE are forbidden.', TG_TABLE_NAME;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_ledger_entries_immutable ON ledger_entries;
CREATE TRIGGER trg_ledger_entries_immutable
BEFORE UPDATE OR DELETE ON ledger_entries
FOR EACH ROW EXECUTE FUNCTION bankops_prevent_mutation();

DROP TRIGGER IF EXISTS trg_audit_logs_immutable ON audit_logs;
CREATE TRIGGER trg_audit_logs_immutable
BEFORE UPDATE OR DELETE ON audit_logs
FOR EACH ROW EXECUTE FUNCTION bankops_prevent_mutation();
"""


def _get_test_database_url() -> str:
    return os.environ.get(
        "TEST_DATABASE_URL",
        os.environ.get(
            "DATABASE_URL",
            "postgresql+psycopg://bankops:bankops_dev_password@localhost:5432/bankops",
        ),
    )


@pytest.fixture
async def pg_engine() -> AsyncIterator[AsyncEngine]:
    """Yield an AsyncEngine bound to a real PostgreSQL instance with clean schema."""
    url = _get_test_database_url()
    engine = create_async_engine(url, isolation_level="READ COMMITTED")
    try:
        async with engine.begin() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as exc:
        await engine.dispose()
        pytest.skip(f"PostgreSQL not reachable at {url}: {exc}")

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
        for statement in IMMUTABILITY_TRIGGER_SQL.strip().split(";\n\n"):
            if statement.strip():
                await conn.execute(text(statement))

    try:
        yield engine
    finally:
        await engine.dispose()


@pytest.fixture
async def db_session(pg_engine: AsyncEngine) -> AsyncIterator[AsyncSession]:
    """Yield an AsyncSession bound to the clean PostgreSQL test engine."""
    factory = async_sessionmaker(bind=pg_engine, expire_on_commit=False, autoflush=False)
    async with factory() as session:
        yield session
