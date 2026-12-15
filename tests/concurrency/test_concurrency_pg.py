"""Real PostgreSQL concurrency tests: FIN-003, FIN-005, FIN-007, FIN-008 & deadlock freedom."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.accounts.models import Account
from app.accounts.service import create_customer_account
from app.core.config import Settings
from app.core.errors import IdempotencyInProgressError, InsufficientFundsError
from app.core.money import Currency, canonical_payload_hash
from app.core.security import UserRole
from app.identity.service import register_user
from app.ledger.models import LedgerEntry
from app.ledger.service import reconcile_ledger
from app.transfers.models import IdempotencyKey, IdempotencyStatus, Transfer
from app.transfers.service import CommandResult, create_deposit, create_transfer


async def _setup_funded_pair(
    factory: async_sessionmaker[AsyncSession],
    *,
    prefix: str,
    initial_a: str,
    initial_b: str = "0.00",
    currency: Currency = Currency.EUR,
) -> tuple[UUID, UUID, UUID, UUID]:
    """Create two synthetic users and accounts with initial balances via double-entry deposits."""
    async with factory() as session:
        user_a, cust_a = await register_user(
            session,
            email=f"{prefix}-a@synthetic.bankops.local",
            password="SyntheticPassword123!",
            full_name=f"{prefix} Alice",
        )
        user_b, cust_b = await register_user(
            session,
            email=f"{prefix}-b@synthetic.bankops.local",
            password="SyntheticPassword123!",
            full_name=f"{prefix} Bob",
        )
        acct_a = await create_customer_account(
            session, actor_user_id=user_a.id, customer_id=cust_a.id, currency=currency
        )
        acct_b = await create_customer_account(
            session, actor_user_id=user_b.id, customer_id=cust_b.id, currency=currency
        )
        user_a_id, user_b_id = user_a.id, user_b.id
        acct_a_id, acct_b_id = acct_a.id, acct_b.id

        if Decimal(initial_a) > 0:
            await create_deposit(
                session,
                actor_user_id=user_a_id,
                actor_role=UserRole.CUSTOMER,
                idempotency_key=f"init-{prefix}-a",
                account_id=acct_a_id,
                raw_amount=initial_a,
                currency=currency,
            )
        if Decimal(initial_b) > 0:
            await create_deposit(
                session,
                actor_user_id=user_b_id,
                actor_role=UserRole.CUSTOMER,
                idempotency_key=f"init-{prefix}-b",
                account_id=acct_b_id,
                raw_amount=initial_b,
                currency=currency,
            )
        return user_a_id, user_b_id, acct_a_id, acct_b_id


@pytest.mark.integration
@pytest.mark.concurrency
@pytest.mark.banking_invariants
async def test_fin_003_concurrent_same_idempotency_key_single_posting(
    pg_engine: AsyncEngine,
) -> None:
    """FIN-003: N simultaneous requests with the same Idempotency-Key produce 1 ledger posting."""
    factory = async_sessionmaker(bind=pg_engine, expire_on_commit=False, autoflush=False)
    user_a_id, _user_b_id, acct_a_id, acct_b_id = await _setup_funded_pair(
        factory, prefix="fin003", initial_a="500.00"
    )

    async def worker() -> CommandResult:
        async with factory() as session:
            return await create_transfer(
                session,
                actor_user_id=user_a_id,
                actor_role=UserRole.CUSTOMER,
                idempotency_key="concurrent-idem-key-003",
                source_account_id=acct_a_id,
                destination_account_id=acct_b_id,
                raw_amount="75.00",
                currency=Currency.EUR,
                reference="Concurrent storm",
            )

    results = await asyncio.gather(*(worker() for _ in range(10)))

    transfer_ids = {r.body["id"] for r in results}
    assert len(transfer_ids) == 1
    assert sum(1 for r in results if not r.replayed) == 1
    assert sum(1 for r in results if r.replayed) == 9

    async with factory() as verify_session:
        acct_a = await verify_session.get(Account, acct_a_id)
        acct_b = await verify_session.get(Account, acct_b_id)
        assert acct_a is not None and acct_a.balance == Decimal("425.0000")
        assert acct_b is not None and acct_b.balance == Decimal("75.0000")

        transfer_count = (
            await verify_session.execute(
                select(func.count(Transfer.id)).where(Transfer.transfer_type == "TRANSFER")
            )
        ).scalar_one()
        assert transfer_count == 1
        assert (await reconcile_ledger(verify_session)).is_balanced is True


@pytest.mark.integration
@pytest.mark.concurrency
@pytest.mark.banking_invariants
async def test_fin_003_in_progress_key_returns_409_conflict(pg_engine: AsyncEngine) -> None:
    """FIN-003 (in-progress state): A key currently IN_PROGRESS rejects cleanly with 409."""
    factory = async_sessionmaker(bind=pg_engine, expire_on_commit=False, autoflush=False)
    user_a_id, _user_b_id, acct_a_id, acct_b_id = await _setup_funded_pair(
        factory, prefix="fin003ip", initial_a="200.00"
    )

    req_hash = canonical_payload_hash(
        {
            "source_account_id": str(acct_a_id),
            "destination_account_id": str(acct_b_id),
            "amount": Decimal("25.00"),
            "currency": Currency.EUR.value,
            "reference": "",
        }
    )
    now = datetime.now(UTC)
    async with factory() as seed_session:
        seed_session.add(
            IdempotencyKey(
                actor_id=user_a_id,
                command_type="TRANSFER",
                idempotency_key="stuck-in-progress-key",
                request_hash=req_hash,
                status=IdempotencyStatus.IN_PROGRESS.value,
                created_at=now,
                expires_at=now + timedelta(hours=24),
            )
        )
        await seed_session.commit()

    async with factory() as session:
        with pytest.raises(IdempotencyInProgressError) as exc_info:
            await create_transfer(
                session,
                actor_user_id=user_a_id,
                actor_role=UserRole.CUSTOMER,
                idempotency_key="stuck-in-progress-key",
                source_account_id=acct_a_id,
                destination_account_id=acct_b_id,
                raw_amount="25.00",
                currency=Currency.EUR,
            )
        assert exc_info.value.status_code == 409
        assert exc_info.value.headers.get("Retry-After") == "1"


@pytest.mark.integration
@pytest.mark.concurrency
@pytest.mark.banking_invariants
async def test_fin_005_concurrent_transfers_exceeding_balance_never_overdraw(
    pg_engine: AsyncEngine,
) -> None:
    """FIN-005: 10 concurrent 30 EUR transfers on 100 EUR -> 3 posted, 7 NSF, balance 10."""
    factory = async_sessionmaker(bind=pg_engine, expire_on_commit=False, autoflush=False)
    user_a_id, _user_b_id, acct_a_id, acct_b_id = await _setup_funded_pair(
        factory, prefix="fin005", initial_a="100.00"
    )

    async def attempt(idx: int) -> str:
        async with factory() as session:
            try:
                await create_transfer(
                    session,
                    actor_user_id=user_a_id,
                    actor_role=UserRole.CUSTOMER,
                    idempotency_key=f"concurrent-nsf-{idx}",
                    source_account_id=acct_a_id,
                    destination_account_id=acct_b_id,
                    raw_amount="30.00",
                    currency=Currency.EUR,
                )
                return "POSTED"
            except InsufficientFundsError:
                return "NSF"

    outcomes = await asyncio.gather(*(attempt(i) for i in range(10)))
    assert outcomes.count("POSTED") == 3
    assert outcomes.count("NSF") == 7

    async with factory() as verify_session:
        acct_a = await verify_session.get(Account, acct_a_id)
        acct_b = await verify_session.get(Account, acct_b_id)
        assert acct_a is not None and acct_a.balance == Decimal("10.0000")
        assert acct_b is not None and acct_b.balance == Decimal("90.0000")
        assert (await reconcile_ledger(verify_session)).is_balanced is True


@pytest.mark.integration
@pytest.mark.concurrency
@pytest.mark.banking_invariants
async def test_bidirectional_concurrent_transfers_avoid_deadlock(pg_engine: AsyncEngine) -> None:
    """ADR-003: Deterministic ORDER BY id ASC FOR UPDATE prevents A->B / B->A cyclic deadlocks."""
    factory = async_sessionmaker(bind=pg_engine, expire_on_commit=False, autoflush=False)
    user_a_id, user_b_id, acct_a_id, acct_b_id = await _setup_funded_pair(
        factory, prefix="bidir", initial_a="200.00", initial_b="200.00"
    )

    async def a_to_b(idx: int) -> CommandResult:
        async with factory() as session:
            return await create_transfer(
                session,
                actor_user_id=user_a_id,
                actor_role=UserRole.CUSTOMER,
                idempotency_key=f"a2b-{idx}",
                source_account_id=acct_a_id,
                destination_account_id=acct_b_id,
                raw_amount="5.00",
                currency=Currency.EUR,
            )

    async def b_to_a(idx: int) -> CommandResult:
        async with factory() as session:
            return await create_transfer(
                session,
                actor_user_id=user_b_id,
                actor_role=UserRole.CUSTOMER,
                idempotency_key=f"b2a-{idx}",
                source_account_id=acct_b_id,
                destination_account_id=acct_a_id,
                raw_amount="5.00",
                currency=Currency.EUR,
            )

    tasks = [a_to_b(i) for i in range(10)] + [b_to_a(i) for i in range(10)]
    results = await asyncio.gather(*tasks)
    assert len(results) == 20
    assert all(r.status_code == 201 for r in results)

    async with factory() as verify_session:
        acct_a = await verify_session.get(Account, acct_a_id)
        acct_b = await verify_session.get(Account, acct_b_id)
        assert acct_a is not None and acct_a.balance == Decimal("200.0000")
        assert acct_b is not None and acct_b.balance == Decimal("200.0000")
        assert (await reconcile_ledger(verify_session)).is_balanced is True


@pytest.mark.integration
@pytest.mark.concurrency
@pytest.mark.banking_invariants
async def test_fin_007_client_timeout_after_commit_then_retry_no_double_debit(
    pg_engine: AsyncEngine,
) -> None:
    """FIN-007: Client drops connection after DB commit and retries -> original replayed."""
    factory = async_sessionmaker(bind=pg_engine, expire_on_commit=False, autoflush=False)
    user_a_id, _user_b_id, acct_a_id, acct_b_id = await _setup_funded_pair(
        factory, prefix="fin007", initial_a="300.00"
    )

    # First call commits in PostgreSQL, but we simulate client never receiving the response
    async with factory() as session1:
        committed_result = await create_transfer(
            session1,
            actor_user_id=user_a_id,
            actor_role=UserRole.CUSTOMER,
            idempotency_key="timeout-after-commit-key",
            source_account_id=acct_a_id,
            destination_account_id=acct_b_id,
            raw_amount="80.00",
            currency=Currency.EUR,
            reference="Timeout scenario",
        )

    # Client retries with a brand new session and identical Idempotency-Key + payload
    async with factory() as session2:
        retry_result = await create_transfer(
            session2,
            actor_user_id=user_a_id,
            actor_role=UserRole.CUSTOMER,
            idempotency_key="timeout-after-commit-key",
            source_account_id=acct_a_id,
            destination_account_id=acct_b_id,
            raw_amount="80.00",
            currency=Currency.EUR,
            reference="Timeout scenario",
        )

    assert retry_result.replayed is True
    assert retry_result.body == committed_result.body

    async with factory() as verify_session:
        acct_a = await verify_session.get(Account, acct_a_id)
        acct_b = await verify_session.get(Account, acct_b_id)
        assert acct_a is not None and acct_a.balance == Decimal("220.0000")
        assert acct_b is not None and acct_b.balance == Decimal("80.0000")
        assert (await reconcile_ledger(verify_session)).is_balanced is True


class _SimulatedPgDeadlock(Exception):
    sqlstate = "40P01"


@pytest.mark.integration
@pytest.mark.concurrency
@pytest.mark.banking_invariants
async def test_fin_008_deadlock_retry_recovers_cleanly_without_duplication(
    pg_engine: AsyncEngine,
) -> None:
    """FIN-008: Simulated PG 40P01 deadlock rolls back cleanly and succeeds on bounded retry."""
    factory = async_sessionmaker(bind=pg_engine, expire_on_commit=False, autoflush=False)
    user_a_id, _user_b_id, acct_a_id, acct_b_id = await _setup_funded_pair(
        factory, prefix="fin008", initial_a="150.00"
    )

    hook_calls = 0

    async def inject_deadlock_once() -> None:
        nonlocal hook_calls
        hook_calls += 1
        if hook_calls == 1:
            raise OperationalError("simulated deadlock", {}, _SimulatedPgDeadlock())

    async with factory() as session:
        result = await create_transfer(
            session,
            actor_user_id=user_a_id,
            actor_role=UserRole.CUSTOMER,
            idempotency_key="deadlock-retry-key",
            source_account_id=acct_a_id,
            destination_account_id=acct_b_id,
            raw_amount="45.00",
            currency=Currency.EUR,
            settings=Settings(db_max_retries=3),
            after_debit_hook=inject_deadlock_once,
        )

    assert hook_calls == 2
    assert result.status_code == 201
    assert result.replayed is False

    async with factory() as verify_session:
        acct_a = await verify_session.get(Account, acct_a_id)
        acct_b = await verify_session.get(Account, acct_b_id)
        assert acct_a is not None and acct_a.balance == Decimal("105.0000")
        assert acct_b is not None and acct_b.balance == Decimal("45.0000")

        # Exactly 4 ledger entries total: 2 for initial deposit + 2 for the retried transfer
        entry_count = (
            await verify_session.execute(select(func.count(LedgerEntry.id)))
        ).scalar_one()
        assert entry_count == 4
        assert (await reconcile_ledger(verify_session)).is_balanced is True
