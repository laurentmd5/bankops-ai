"""PostgreSQL banking invariant tests (FIN-001, 002, 004, 006, 010, 011, 012)."""

from __future__ import annotations

from decimal import Decimal

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.accounts.models import AccountStatus
from app.accounts.service import create_customer_account, update_account_status
from app.core.errors import (
    CurrencyMismatchError,
    IdempotencyPayloadMismatchError,
    InsufficientFundsError,
    InvalidAccountStateError,
    InvalidTransferStateError,
    ResourceNotFoundError,
)
from app.core.money import Currency
from app.core.security import UserRole
from app.identity.service import register_user
from app.ledger.models import LedgerEntry
from app.ledger.service import reconcile_ledger
from app.transfers.models import OutboxEvent, Transfer
from app.transfers.service import create_deposit, create_transfer, reverse_transfer


@pytest.mark.integration
@pytest.mark.banking_invariants
async def test_fin_001_nominal_transfer_and_fin_012_reconciliation(
    db_session: AsyncSession,
) -> None:
    user_a, cust_a = await register_user(
        db_session,
        email="alice@synthetic.bankops.local",
        password="SyntheticPassword123!",
        full_name="Alice Synthetic",
    )
    _user_b, cust_b = await register_user(
        db_session,
        email="bob@synthetic.bankops.local",
        password="SyntheticPassword123!",
        full_name="Bob Synthetic",
    )
    acct_a = await create_customer_account(
        db_session, actor_user_id=user_a.id, customer_id=cust_a.id, currency=Currency.EUR
    )
    acct_b = await create_customer_account(
        db_session, actor_user_id=_user_b.id, customer_id=cust_b.id, currency=Currency.EUR
    )

    await create_deposit(
        db_session,
        actor_user_id=user_a.id,
        actor_role=UserRole.CUSTOMER,
        idempotency_key="dep-1",
        account_id=acct_a.id,
        raw_amount="500.00",
        currency=Currency.EUR,
    )

    res = await create_transfer(
        db_session,
        actor_user_id=user_a.id,
        actor_role=UserRole.CUSTOMER,
        idempotency_key="trf-1",
        source_account_id=acct_a.id,
        destination_account_id=acct_b.id,
        raw_amount="125.50",
        currency=Currency.EUR,
        reference="Invoice 001",
    )
    assert res.status_code == 201
    assert res.replayed is False
    assert res.body["status"] == "POSTED"

    await db_session.refresh(acct_a)
    await db_session.refresh(acct_b)
    assert acct_a.balance == Decimal("374.5000")
    assert acct_b.balance == Decimal("125.5000")

    outbox_count = (await db_session.execute(select(func.count(OutboxEvent.id)))).scalar_one()
    assert outbox_count == 2  # deposit + transfer

    report = await reconcile_ledger(db_session)
    assert report.is_balanced is True
    assert report.discrepancies == ()
    assert report.total_debits_by_currency["EUR"] == report.total_credits_by_currency["EUR"]


@pytest.mark.integration
@pytest.mark.banking_invariants
async def test_fin_002_sequential_idempotency_and_fin_004_payload_mismatch(
    db_session: AsyncSession,
) -> None:
    user_a, cust_a = await register_user(
        db_session,
        email="idem-a@synthetic.bankops.local",
        password="SyntheticPassword123!",
        full_name="Idem A",
    )
    user_b, cust_b = await register_user(
        db_session,
        email="idem-b@synthetic.bankops.local",
        password="SyntheticPassword123!",
        full_name="Idem B",
    )
    acct_a = await create_customer_account(
        db_session, actor_user_id=user_a.id, customer_id=cust_a.id, currency=Currency.EUR
    )
    acct_b = await create_customer_account(
        db_session, actor_user_id=user_b.id, customer_id=cust_b.id, currency=Currency.EUR
    )
    user_a_id = user_a.id
    acct_a_id = acct_a.id
    acct_b_id = acct_b.id

    await create_deposit(
        db_session,
        actor_user_id=user_a_id,
        actor_role=UserRole.CUSTOMER,
        idempotency_key="dep-idem",
        account_id=acct_a_id,
        raw_amount="200.00",
        currency=Currency.EUR,
    )

    first = await create_transfer(
        db_session,
        actor_user_id=user_a_id,
        actor_role=UserRole.CUSTOMER,
        idempotency_key="same-key-001",
        source_account_id=acct_a_id,
        destination_account_id=acct_b_id,
        raw_amount="50.00",
        currency=Currency.EUR,
    )
    second = await create_transfer(
        db_session,
        actor_user_id=user_a_id,
        actor_role=UserRole.CUSTOMER,
        idempotency_key="same-key-001",
        source_account_id=acct_a_id,
        destination_account_id=acct_b_id,
        raw_amount="50.00",
        currency=Currency.EUR,
    )
    assert second.replayed is True
    assert second.body == first.body

    with pytest.raises(IdempotencyPayloadMismatchError):
        await create_transfer(
            db_session,
            actor_user_id=user_a_id,
            actor_role=UserRole.CUSTOMER,
            idempotency_key="same-key-001",
            source_account_id=acct_a_id,
            destination_account_id=acct_b_id,
            raw_amount="75.00",
            currency=Currency.EUR,
        )

    await db_session.refresh(acct_a)
    assert acct_a.balance == Decimal("150.0000")


@pytest.mark.integration
@pytest.mark.banking_invariants
async def test_fin_006_rollback_between_debit_and_credit(db_session: AsyncSession) -> None:
    user_a, cust_a = await register_user(
        db_session,
        email="rb-a@synthetic.bankops.local",
        password="SyntheticPassword123!",
        full_name="Rollback A",
    )
    user_b, cust_b = await register_user(
        db_session,
        email="rb-b@synthetic.bankops.local",
        password="SyntheticPassword123!",
        full_name="Rollback B",
    )
    acct_a = await create_customer_account(
        db_session, actor_user_id=user_a.id, customer_id=cust_a.id, currency=Currency.EUR
    )
    acct_b = await create_customer_account(
        db_session, actor_user_id=user_b.id, customer_id=cust_b.id, currency=Currency.EUR
    )
    await create_deposit(
        db_session,
        actor_user_id=user_a.id,
        actor_role=UserRole.CUSTOMER,
        idempotency_key="dep-rb",
        account_id=acct_a.id,
        raw_amount="100.00",
        currency=Currency.EUR,
    )

    entries_before = (await db_session.execute(select(func.count(LedgerEntry.id)))).scalar_one()

    async def fail_after_debit() -> None:
        raise RuntimeError("Simulated crash between debit and credit")

    with pytest.raises(RuntimeError, match="Simulated crash"):
        await create_transfer(
            db_session,
            actor_user_id=user_a.id,
            actor_role=UserRole.CUSTOMER,
            idempotency_key="trf-crash",
            source_account_id=acct_a.id,
            destination_account_id=acct_b.id,
            raw_amount="40.00",
            currency=Currency.EUR,
            after_debit_hook=fail_after_debit,
        )

    await db_session.rollback()
    entries_after = (await db_session.execute(select(func.count(LedgerEntry.id)))).scalar_one()
    assert entries_after == entries_before

    await db_session.refresh(acct_a)
    await db_session.refresh(acct_b)
    assert acct_a.balance == Decimal("100.0000")
    assert acct_b.balance == Decimal("0.0000")
    assert (await reconcile_ledger(db_session)).is_balanced is True


@pytest.mark.integration
@pytest.mark.banking_invariants
async def test_fin_010_frozen_account_currency_mismatch_and_idor(
    db_session: AsyncSession,
) -> None:
    admin, _ = await register_user(
        db_session,
        email="admin@synthetic.bankops.local",
        password="SyntheticPassword123!",
        full_name="Admin User",
        role=UserRole.ADMIN,
    )
    user_a, cust_a = await register_user(
        db_session,
        email="a10@synthetic.bankops.local",
        password="SyntheticPassword123!",
        full_name="User A10",
    )
    user_b, cust_b = await register_user(
        db_session,
        email="b10@synthetic.bankops.local",
        password="SyntheticPassword123!",
        full_name="User B10",
    )
    acct_a_eur = await create_customer_account(
        db_session, actor_user_id=user_a.id, customer_id=cust_a.id, currency=Currency.EUR
    )
    acct_b_usd = await create_customer_account(
        db_session, actor_user_id=user_b.id, customer_id=cust_b.id, currency=Currency.USD
    )
    acct_b_eur = await create_customer_account(
        db_session, actor_user_id=user_b.id, customer_id=cust_b.id, currency=Currency.EUR
    )
    admin_id = admin.id
    user_a_id = user_a.id
    user_b_id = user_b.id
    acct_a_eur_id = acct_a_eur.id
    acct_b_usd_id = acct_b_usd.id
    acct_b_eur_id = acct_b_eur.id

    await create_deposit(
        db_session,
        actor_user_id=user_a_id,
        actor_role=UserRole.CUSTOMER,
        idempotency_key="dep-a10",
        account_id=acct_a_eur_id,
        raw_amount="100.00",
        currency=Currency.EUR,
    )

    # Currency mismatch
    with pytest.raises(CurrencyMismatchError):
        await create_transfer(
            db_session,
            actor_user_id=user_a_id,
            actor_role=UserRole.CUSTOMER,
            idempotency_key="trf-curr-mismatch",
            source_account_id=acct_a_eur_id,
            destination_account_id=acct_b_usd_id,
            raw_amount="10.00",
            currency=Currency.EUR,
        )

    # IDOR: user_b tries to debit user_a's account -> neutral 404
    with pytest.raises(ResourceNotFoundError):
        await create_transfer(
            db_session,
            actor_user_id=user_b_id,
            actor_role=UserRole.CUSTOMER,
            idempotency_key="trf-idor",
            source_account_id=acct_a_eur_id,
            destination_account_id=acct_b_eur_id,
            raw_amount="10.00",
            currency=Currency.EUR,
        )

    # Insufficient funds
    with pytest.raises(InsufficientFundsError):
        await create_transfer(
            db_session,
            actor_user_id=user_a_id,
            actor_role=UserRole.CUSTOMER,
            idempotency_key="trf-nsf",
            source_account_id=acct_a_eur_id,
            destination_account_id=acct_b_eur_id,
            raw_amount="999.00",
            currency=Currency.EUR,
        )

    # Frozen destination account
    await update_account_status(
        db_session,
        account_id=acct_b_eur_id,
        new_status=AccountStatus.FROZEN,
        actor_user_id=admin_id,
        actor_role=UserRole.ADMIN,
    )
    with pytest.raises(InvalidAccountStateError):
        await create_transfer(
            db_session,
            actor_user_id=user_a_id,
            actor_role=UserRole.CUSTOMER,
            idempotency_key="trf-frozen",
            source_account_id=acct_a_eur_id,
            destination_account_id=acct_b_eur_id,
            raw_amount="10.00",
            currency=Currency.EUR,
        )


@pytest.mark.integration
@pytest.mark.banking_invariants
async def test_fin_011_compensating_reversal_and_ledger_immutability_trigger(
    db_session: AsyncSession,
) -> None:
    user_a, cust_a = await register_user(
        db_session,
        email="rev-a@synthetic.bankops.local",
        password="SyntheticPassword123!",
        full_name="Rev A",
    )
    user_b, cust_b = await register_user(
        db_session,
        email="rev-b@synthetic.bankops.local",
        password="SyntheticPassword123!",
        full_name="Rev B",
    )
    acct_a = await create_customer_account(
        db_session, actor_user_id=user_a.id, customer_id=cust_a.id, currency=Currency.XOF
    )
    acct_b = await create_customer_account(
        db_session, actor_user_id=user_b.id, customer_id=cust_b.id, currency=Currency.XOF
    )
    await create_deposit(
        db_session,
        actor_user_id=user_a.id,
        actor_role=UserRole.CUSTOMER,
        idempotency_key="dep-rev",
        account_id=acct_a.id,
        raw_amount="10000",
        currency=Currency.XOF,
    )
    posted = await create_transfer(
        db_session,
        actor_user_id=user_a.id,
        actor_role=UserRole.CUSTOMER,
        idempotency_key="trf-rev",
        source_account_id=acct_a.id,
        destination_account_id=acct_b.id,
        raw_amount="4000",
        currency=Currency.XOF,
    )
    orig_id = (
        await db_session.execute(select(Transfer.id).where(Transfer.id == posted.body["id"]))
    ).scalar_one()

    rev = await reverse_transfer(
        db_session,
        actor_user_id=user_a.id,
        actor_role=UserRole.CUSTOMER,
        idempotency_key="rev-key-1",
        transfer_id=orig_id,
        reason="Duplicate invoice",
    )
    assert rev.status_code == 201
    assert rev.body["transfer_type"] == "REVERSAL"
    assert rev.body["reversed_transfer_id"] == str(orig_id)

    # Double reversal with a new idempotency key must be rejected
    with pytest.raises(InvalidTransferStateError):
        await reverse_transfer(
            db_session,
            actor_user_id=user_a.id,
            actor_role=UserRole.CUSTOMER,
            idempotency_key="rev-key-2",
            transfer_id=orig_id,
            reason="Second attempt",
        )

    await db_session.refresh(acct_a)
    await db_session.refresh(acct_b)
    assert acct_a.balance == Decimal("10000.0000")
    assert acct_b.balance == Decimal("0.0000")
    assert (await reconcile_ledger(db_session)).is_balanced is True

    # Prove PostgreSQL trigger blocks UPDATE / DELETE on ledger_entries
    with pytest.raises(DBAPIError, match="append-only"):
        await db_session.execute(text("UPDATE ledger_entries SET amount = 1"))
    await db_session.rollback()

    with pytest.raises(DBAPIError, match="append-only"):
        await db_session.execute(text("DELETE FROM ledger_entries"))
    await db_session.rollback()
