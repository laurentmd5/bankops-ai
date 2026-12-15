"""Hypothesis property-based tests executing random operation sequences on real PostgreSQL."""

from __future__ import annotations

import contextlib
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from app.accounts.models import Account
from app.accounts.service import create_customer_account
from app.core.errors import InsufficientFundsError
from app.core.money import Currency
from app.core.security import UserRole
from app.identity.service import register_user
from app.ledger.service import reconcile_ledger
from app.transfers.models import Transfer
from app.transfers.service import (
    create_deposit,
    create_transfer,
    create_withdrawal,
    reverse_transfer,
)

# Operation tuple: (op_type, actor_index 0|1, cents_amount)
_op_strategy = st.tuples(
    st.sampled_from(["DEPOSIT", "TRANSFER", "WITHDRAWAL", "REPLAY_LAST", "REVERSE_LAST"]),
    st.integers(min_value=0, max_value=1),
    st.integers(min_value=1, max_value=50000),  # 0.01 .. 500.00 EUR
)


@pytest.mark.integration
@pytest.mark.banking_invariants
@pytest.mark.property
@settings(
    max_examples=15,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
@given(operations=st.lists(_op_strategy, min_size=3, max_size=12))
async def test_property_random_transaction_sequences_preserve_ledger_invariants(
    pg_engine: AsyncEngine,
    operations: list[tuple[str, int, int]],
) -> None:
    """After any random sequence of operations, double-entry balance and non-negative rules hold."""
    factory = async_sessionmaker(bind=pg_engine, expire_on_commit=False, autoflush=False)
    run_tag = uuid4().hex[:10]

    async with factory() as session:
        u0, c0 = await register_user(
            session,
            email=f"hyp-{run_tag}-0@synthetic.bankops.local",
            password="SyntheticPassword123!",
            full_name="Hyp User 0",
        )
        u1, c1 = await register_user(
            session,
            email=f"hyp-{run_tag}-1@synthetic.bankops.local",
            password="SyntheticPassword123!",
            full_name="Hyp User 1",
        )
        a0 = await create_customer_account(
            session, actor_user_id=u0.id, customer_id=c0.id, currency=Currency.EUR
        )
        a1 = await create_customer_account(
            session, actor_user_id=u1.id, customer_id=c1.id, currency=Currency.EUR
        )
        users = [u0.id, u1.id]
        accounts = [a0.id, a1.id]

        last_transfer_cmd: tuple[UUID, str, UUID, UUID, str] | None = None
        posted_transfer_ids: list[tuple[UUID, UUID]] = []

        for idx, (op, actor_idx, cents) in enumerate(operations):
            amount_str = format(Decimal(cents) / Decimal("100"), "f")
            actor_id = users[actor_idx]
            src_id = accounts[actor_idx]
            dst_id = accounts[1 - actor_idx]
            idem_key = f"hyp-{run_tag}-{idx}"

            if op == "DEPOSIT":
                await create_deposit(
                    session,
                    actor_user_id=actor_id,
                    actor_role=UserRole.CUSTOMER,
                    idempotency_key=idem_key,
                    account_id=src_id,
                    raw_amount=amount_str,
                    currency=Currency.EUR,
                )
            elif op == "TRANSFER":
                try:
                    res = await create_transfer(
                        session,
                        actor_user_id=actor_id,
                        actor_role=UserRole.CUSTOMER,
                        idempotency_key=idem_key,
                        source_account_id=src_id,
                        destination_account_id=dst_id,
                        raw_amount=amount_str,
                        currency=Currency.EUR,
                    )
                    last_transfer_cmd = (actor_id, idem_key, src_id, dst_id, amount_str)
                    posted_transfer_ids.append((actor_id, UUID(res.body["id"])))
                except InsufficientFundsError:
                    pass
            elif op == "WITHDRAWAL":
                with contextlib.suppress(InsufficientFundsError):
                    await create_withdrawal(
                        session,
                        actor_user_id=actor_id,
                        actor_role=UserRole.CUSTOMER,
                        idempotency_key=idem_key,
                        account_id=src_id,
                        raw_amount=amount_str,
                        currency=Currency.EUR,
                    )
            elif op == "REPLAY_LAST" and last_transfer_cmd is not None:
                count_before = (
                    await session.execute(select(func.count(Transfer.id)))
                ).scalar_one()
                r_actor, r_key, r_src, r_dst, r_amt = last_transfer_cmd
                replayed = await create_transfer(
                    session,
                    actor_user_id=r_actor,
                    actor_role=UserRole.CUSTOMER,
                    idempotency_key=r_key,
                    source_account_id=r_src,
                    destination_account_id=r_dst,
                    raw_amount=r_amt,
                    currency=Currency.EUR,
                )
                count_after = (
                    await session.execute(select(func.count(Transfer.id)))
                ).scalar_one()
                assert replayed.replayed is True
                assert count_after == count_before
            elif op == "REVERSE_LAST" and posted_transfer_ids:
                rev_actor, rev_trf_id = posted_transfer_ids.pop()
                with contextlib.suppress(InsufficientFundsError):
                    await reverse_transfer(
                        session,
                        actor_user_id=rev_actor,
                        actor_role=UserRole.CUSTOMER,
                        idempotency_key=f"rev-{idem_key}",
                        transfer_id=rev_trf_id,
                    )

        # Invariant assertions across the entire ledger and customer accounts
        acct0 = await session.get(Account, accounts[0])
        acct1 = await session.get(Account, accounts[1])
        assert acct0 is not None and acct0.balance >= Decimal("0.0000")
        assert acct1 is not None and acct1.balance >= Decimal("0.0000")

        report = await reconcile_ledger(session)
        assert report.is_balanced is True
        assert report.discrepancies == ()
        assert report.unbalanced_currencies == ()
