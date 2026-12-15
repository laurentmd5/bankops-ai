"""Double-entry ledger posting and accounting reconciliation service."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from decimal import Decimal
from uuid import UUID

from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.accounts.models import Account
from app.core.errors import AccountingInvariantError
from app.core.money import STORAGE_QUANT, Currency
from app.ledger.models import LedgerDirection, LedgerEntry
from app.observability.metrics import record_reconciliation_result
from app.observability.telemetry import get_tracer, sanitize_span_attributes


@dataclass(frozen=True)
class AccountDiscrepancy:
    """Detected mismatch between materialized account balance and ledger sum."""

    account_id: UUID
    currency: str
    materialized_balance: Decimal
    ledger_balance: Decimal
    difference: Decimal


@dataclass(frozen=True)
class ReconciliationReport:
    """Full accounting reconciliation summary (FIN-012)."""

    accounts_checked: int
    total_debits_by_currency: dict[str, Decimal]
    total_credits_by_currency: dict[str, Decimal]
    unbalanced_currencies: tuple[str, ...]
    discrepancies: tuple[AccountDiscrepancy, ...]

    @property
    def is_balanced(self) -> bool:
        return len(self.unbalanced_currencies) == 0 and len(self.discrepancies) == 0


async def post_double_entry(
    session: AsyncSession,
    *,
    transfer_id: UUID,
    debit_account: Account,
    credit_account: Account,
    amount: Decimal,
    currency: Currency,
    after_debit_hook: Callable[[], Awaitable[None]] | None = None,
) -> tuple[LedgerEntry, LedgerEntry]:
    """Post a balanced DEBIT/CREDIT pair and assert double-entry invariants before commit.

    Note: `after_debit_hook` is an internal testing hook (never exposed over HTTP) used
    by FIN-006 to simulate a failure between debit and credit writes and prove atomic rollback.
    """
    if amount <= Decimal("0"):
        raise AccountingInvariantError("Ledger entry amount must be strictly positive.")
    if debit_account.id == credit_account.id:
        raise AccountingInvariantError("Debit and credit accounts must be distinct.")
    if debit_account.currency != currency.value or credit_account.currency != currency.value:
        raise AccountingInvariantError("Ledger entries cannot mix currencies.")

    normalized_amount = amount.quantize(STORAGE_QUANT)

    debit_entry = LedgerEntry(
        transfer_id=transfer_id,
        account_id=debit_account.id,
        direction=LedgerDirection.DEBIT.value,
        amount=normalized_amount,
        currency=currency.value,
    )
    session.add(debit_entry)
    await session.flush()

    if after_debit_hook is not None:
        await after_debit_hook()

    credit_entry = LedgerEntry(
        transfer_id=transfer_id,
        account_id=credit_account.id,
        direction=LedgerDirection.CREDIT.value,
        amount=normalized_amount,
        currency=currency.value,
    )
    session.add(credit_entry)
    await session.flush()

    # Explicit in-transaction double-entry invariant check
    entries = (debit_entry, credit_entry)
    total_debit = sum(
        (e.amount for e in entries if e.direction == LedgerDirection.DEBIT.value),
        Decimal("0.0000"),
    )
    total_credit = sum(
        (e.amount for e in entries if e.direction == LedgerDirection.CREDIT.value),
        Decimal("0.0000"),
    )
    if total_debit != total_credit:
        raise AccountingInvariantError(
            f"Unbalanced double-entry transaction: debit={total_debit} credit={total_credit}"
        )

    debit_account.balance = (debit_account.balance - normalized_amount).quantize(STORAGE_QUANT)
    credit_account.balance = (credit_account.balance + normalized_amount).quantize(STORAGE_QUANT)
    await session.flush()

    return debit_entry, credit_entry


async def reconcile_ledger(session: AsyncSession) -> ReconciliationReport:
    """Verify global double-entry balance per currency and per-account materialized balances."""
    currency_stmt = select(
        LedgerEntry.currency,
        func.coalesce(
            func.sum(
                case(
                    (LedgerEntry.direction == LedgerDirection.DEBIT.value, LedgerEntry.amount),
                    else_=Decimal("0.0000"),
                )
            ),
            Decimal("0.0000"),
        ).label("total_debits"),
        func.coalesce(
            func.sum(
                case(
                    (LedgerEntry.direction == LedgerDirection.CREDIT.value, LedgerEntry.amount),
                    else_=Decimal("0.0000"),
                )
            ),
            Decimal("0.0000"),
        ).label("total_credits"),
    ).group_by(LedgerEntry.currency)

    currency_rows = (await session.execute(currency_stmt)).all()
    total_debits: dict[str, Decimal] = {}
    total_credits: dict[str, Decimal] = {}
    unbalanced: list[str] = []

    for curr, debits, credits in currency_rows:
        d = Decimal(debits).quantize(STORAGE_QUANT)
        c = Decimal(credits).quantize(STORAGE_QUANT)
        total_debits[curr] = d
        total_credits[curr] = c
        if d != c:
            unbalanced.append(curr)

    account_ledger_stmt = select(
        LedgerEntry.account_id,
        func.coalesce(
            func.sum(
                case(
                    (LedgerEntry.direction == LedgerDirection.CREDIT.value, LedgerEntry.amount),
                    else_=-LedgerEntry.amount,
                )
            ),
            Decimal("0.0000"),
        ).label("net_balance"),
    ).group_by(LedgerEntry.account_id)

    ledger_by_account: dict[UUID, Decimal] = {
        row.account_id: Decimal(row.net_balance).quantize(STORAGE_QUANT)
        for row in (await session.execute(account_ledger_stmt)).all()
    }

    accounts = (await session.execute(select(Account))).scalars().all()
    discrepancies: list[AccountDiscrepancy] = []
    for account in accounts:
        derived = ledger_by_account.get(account.id, Decimal("0.0000"))
        materialized = Decimal(account.balance).quantize(STORAGE_QUANT)
        if derived != materialized:
            discrepancies.append(
                AccountDiscrepancy(
                    account_id=account.id,
                    currency=account.currency,
                    materialized_balance=materialized,
                    ledger_balance=derived,
                    difference=(materialized - derived).quantize(STORAGE_QUANT),
                )
            )

    report = ReconciliationReport(
        accounts_checked=len(accounts),
        total_debits_by_currency=total_debits,
        total_credits_by_currency=total_credits,
        unbalanced_currencies=tuple(sorted(unbalanced)),
        discrepancies=tuple(discrepancies),
    )
    tracer = get_tracer("bankops.ledger")
    with tracer.start_as_current_span("banking.reconcile_ledger") as span:
        span.set_attributes(
            sanitize_span_attributes(
                {
                    "banking.accounts_checked": report.accounts_checked,
                    "banking.reconciliation_balanced": report.is_balanced,
                    "banking.discrepancy_count": len(report.discrepancies),
                }
            )
        )
    record_reconciliation_result(is_balanced=report.is_balanced)
    return report
