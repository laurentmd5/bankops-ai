"""Unit tests for bounded PostgreSQL retry handling on 40P01 / 40001 (FIN-008)."""

from __future__ import annotations

from unittest.mock import AsyncMock

import pytest
from sqlalchemy.exc import OperationalError

from app.core.config import Settings
from app.core.errors import TransientDatabaseError
from app.transfers.service import execute_with_retry


class _FakePgOrig(Exception):
    def __init__(self, sqlstate: str) -> None:
        super().__init__(f"PG error {sqlstate}")
        self.sqlstate = sqlstate


@pytest.mark.unit
async def test_execute_with_retry_succeeds_after_transient_deadlock() -> None:
    session = AsyncMock()
    attempts = 0

    async def flaky_op() -> str:
        nonlocal attempts
        attempts += 1
        if attempts < 3:
            raise OperationalError("SELECT 1", {}, _FakePgOrig("40P01"))
        return "ok"

    result = await execute_with_retry(session, flaky_op, settings=Settings(db_max_retries=3))
    assert result == "ok"
    assert attempts == 3
    assert session.rollback.await_count == 2


@pytest.mark.unit
async def test_execute_with_retry_exhausts_and_raises_transient_error() -> None:
    session = AsyncMock()

    async def always_deadlock() -> str:
        raise OperationalError("SELECT 1", {}, _FakePgOrig("40001"))

    with pytest.raises(TransientDatabaseError):
        await execute_with_retry(session, always_deadlock, settings=Settings(db_max_retries=2))

    assert session.rollback.await_count == 2


@pytest.mark.unit
async def test_execute_with_retry_does_not_retry_non_transient_error() -> None:
    session = AsyncMock()
    attempts = 0

    async def syntax_error() -> str:
        nonlocal attempts
        attempts += 1
        raise OperationalError("SELECT 1", {}, _FakePgOrig("42601"))

    with pytest.raises(OperationalError):
        await execute_with_retry(session, syntax_error, settings=Settings(db_max_retries=3))

    assert attempts == 1
