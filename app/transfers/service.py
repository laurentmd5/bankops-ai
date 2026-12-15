"""ACID transfer orchestration, idempotency, deterministic locking, and bounded retries."""

from __future__ import annotations

import asyncio
import logging
import random
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import DBAPIError, OperationalError
from sqlalchemy.ext.asyncio import AsyncSession

from app.accounts.models import Account, AccountStatus, AccountType
from app.accounts.service import get_or_create_clearing_account
from app.audit.service import record_audit_log
from app.core.config import Settings, get_settings
from app.core.errors import (
    CurrencyMismatchError,
    FraudRejectedError,
    IdempotencyInProgressError,
    IdempotencyPayloadMismatchError,
    InsufficientFundsError,
    InvalidAccountStateError,
    InvalidTransferStateError,
    ResourceNotFoundError,
    TransientDatabaseError,
)
from app.core.money import Currency, canonical_payload_hash, validate_monetary_amount
from app.core.security import UserRole
from app.customers.models import Customer
from app.fraud.service import evaluate_transfer_risk
from app.ledger.service import post_double_entry
from app.observability.metrics import (
    record_db_retry,
    record_idempotency_hit,
    record_transfer_outcome,
)
from app.observability.telemetry import get_tracer, sanitize_span_attributes
from app.transfers.models import (
    IdempotencyKey,
    IdempotencyStatus,
    OutboxEvent,
    OutboxStatus,
    Transfer,
    TransferStatus,
    TransferType,
    can_transition_transfer,
)

logger = logging.getLogger(__name__)

TRANSIENT_PG_SQLSTATES = frozenset({"40P01", "40001"})


@dataclass(frozen=True)
class CommandResult:
    """Result of an idempotent financial command."""

    status_code: int
    body: dict[str, Any]
    replayed: bool = False


def is_transient_pg_error(exc: BaseException) -> bool:
    """Detect PostgreSQL deadlock_detected (40P01) or serialization_failure (40001)."""
    orig = getattr(exc, "orig", exc)
    sqlstate = getattr(orig, "sqlstate", None) or getattr(orig, "pgcode", None)
    return sqlstate in TRANSIENT_PG_SQLSTATES


async def execute_with_retry[T](
    session: AsyncSession,
    operation: Callable[[], Awaitable[T]],
    *,
    settings: Settings | None = None,
) -> T:
    """Execute an ACID DB operation with bounded exponential backoff + jitter on 40P01/40001."""
    cfg = settings or get_settings()
    last_error: BaseException | None = None

    for attempt in range(1, cfg.db_max_retries + 1):
        try:
            return await operation()
        except (OperationalError, DBAPIError) as exc:
            await session.rollback()
            if not is_transient_pg_error(exc):
                raise
            orig = getattr(exc, "orig", exc)
            sqlstate = getattr(orig, "sqlstate", None) or getattr(orig, "pgcode", None)
            reason = "deadlock_40P01" if sqlstate == "40P01" else "serialization_40001"
            record_db_retry(reason=reason)
            last_error = exc
            if attempt >= cfg.db_max_retries:
                break
            base_delay = 0.025 * (2 ** (attempt - 1))
            jitter = random.uniform(0.0, 0.025)  # noqa: S311
            delay = min(base_delay + jitter, 0.25)
            logger.warning(
                "Transient PostgreSQL contention detected; retrying transaction.",
                extra={"extra_fields": {"attempt": attempt, "delay_s": round(delay, 4)}},
            )
            await asyncio.sleep(delay)

    raise TransientDatabaseError(
        "Transaction failed after bounded retries due to database contention."
    ) from last_error


async def _configure_tx_timeouts(session: AsyncSession, settings: Settings) -> None:
    """Apply per-transaction PostgreSQL lock and statement timeouts."""
    await session.execute(text(f"SET LOCAL lock_timeout = '{settings.db_lock_timeout_ms}ms'"))
    await session.execute(
        text(f"SET LOCAL statement_timeout = '{settings.db_statement_timeout_ms}ms'")
    )


async def _reserve_idempotency_key(
    session: AsyncSession,
    *,
    actor_id: UUID,
    command_type: str,
    idempotency_key: str,
    request_hash: str,
    settings: Settings,
) -> tuple[IdempotencyKey | None, CommandResult | None]:
    """Atomically reserve an idempotency key or return an existing completed result.

    Returns (reserved_record, None) if this caller won the reservation, or
    (None, CommandResult) if a completed response should be replayed.
    Raises IdempotencyPayloadMismatchError or IdempotencyInProgressError on conflicts.
    """
    now = datetime.now(UTC)
    expires_at = now + timedelta(hours=settings.idempotency_ttl_hours)

    insert_stmt = (
        pg_insert(IdempotencyKey)
        .values(
            actor_id=actor_id,
            command_type=command_type,
            idempotency_key=idempotency_key,
            request_hash=request_hash,
            status=IdempotencyStatus.IN_PROGRESS.value,
            created_at=now,
            expires_at=expires_at,
        )
        .on_conflict_do_nothing(
            index_elements=["actor_id", "command_type", "idempotency_key"],
        )
        .returning(IdempotencyKey.id)
    )
    inserted_id = (await session.execute(insert_stmt)).scalar_one_or_none()

    if inserted_id is not None:
        record = await session.get(IdempotencyKey, inserted_id)
        return record, None

    existing_stmt = select(IdempotencyKey).where(
        IdempotencyKey.actor_id == actor_id,
        IdempotencyKey.command_type == command_type,
        IdempotencyKey.idempotency_key == idempotency_key,
    )
    existing = (await session.execute(existing_stmt)).scalar_one()

    if existing.request_hash != request_hash:
        record_idempotency_hit(command_type=command_type, result="payload_mismatch")
        raise IdempotencyPayloadMismatchError(
            "Idempotency-Key was already used with a different request payload."
        )

    if existing.status == IdempotencyStatus.COMPLETED.value and existing.response_body is not None:
        record_idempotency_hit(command_type=command_type, result="replayed")
        return None, CommandResult(
            status_code=existing.response_status_code or 201,
            body=existing.response_body,
            replayed=True,
        )

    record_idempotency_hit(command_type=command_type, result="in_progress_conflict")
    raise IdempotencyInProgressError()


async def _lock_accounts_deterministically(
    session: AsyncSession,
    account_ids: tuple[UUID, UUID],
) -> dict[UUID, Account]:
    """Lock accounts in deterministic ascending ID order to eliminate cyclic deadlocks."""
    ordered_ids = sorted(set(account_ids))
    stmt = (
        select(Account)
        .where(Account.id.in_(ordered_ids))
        .order_by(Account.id.asc())
        .with_for_update()
    )
    accounts = (await session.execute(stmt)).scalars().all()
    return {acct.id: acct for acct in accounts}


def _serialize_transfer(transfer: Transfer) -> dict[str, Any]:
    return {
        "id": str(transfer.id),
        "transfer_type": transfer.transfer_type,
        "source_account_id": str(transfer.source_account_id),
        "destination_account_id": str(transfer.destination_account_id),
        "amount": format(transfer.amount.normalize(), "f"),
        "currency": transfer.currency,
        "status": transfer.status,
        "reversed_transfer_id": (
            str(transfer.reversed_transfer_id) if transfer.reversed_transfer_id else None
        ),
        "reference": transfer.reference,
        "fraud_rule_version": transfer.fraud_rule_version,
        "created_at": transfer.created_at.isoformat(),
    }


async def _get_actor_customer_id(session: AsyncSession, actor_user_id: UUID) -> UUID | None:
    stmt = select(Customer.id).where(Customer.user_id == actor_user_id)
    return (await session.execute(stmt)).scalar_one_or_none()


async def create_transfer(
    session: AsyncSession,
    *,
    actor_user_id: UUID,
    actor_role: UserRole,
    idempotency_key: str,
    source_account_id: UUID,
    destination_account_id: UUID,
    raw_amount: object,
    currency: Currency,
    reference: str = "",
    settings: Settings | None = None,
    after_debit_hook: Callable[[], Awaitable[None]] | None = None,
) -> CommandResult:
    """Execute an ACID double-entry transfer between two accounts."""
    cfg = settings or get_settings()
    amount = validate_monetary_amount(raw_amount, currency)
    decision = evaluate_transfer_risk(
        amount=amount,
        currency=currency,
        source_account_id=source_account_id,
        destination_account_id=destination_account_id,
    )
    if not decision.allowed:
        raise FraudRejectedError(f"Transfer rejected by risk rules: {', '.join(decision.reasons)}")

    req_hash = canonical_payload_hash(
        {
            "source_account_id": str(source_account_id),
            "destination_account_id": str(destination_account_id),
            "amount": amount,
            "currency": currency.value,
            "reference": reference,
        }
    )

    async def _run() -> CommandResult:
        await _configure_tx_timeouts(session, cfg)
        idem_record, replay = await _reserve_idempotency_key(
            session,
            actor_id=actor_user_id,
            command_type="TRANSFER",
            idempotency_key=idempotency_key,
            request_hash=req_hash,
            settings=cfg,
        )
        if replay is not None:
            await session.rollback()
            return replay

        locked = await _lock_accounts_deterministically(
            session, (source_account_id, destination_account_id)
        )
        source = locked.get(source_account_id)
        destination = locked.get(destination_account_id)
        if source is None or destination is None:
            await session.rollback()
            raise ResourceNotFoundError("Account not found.")

        if actor_role != UserRole.ADMIN:
            customer_id = await _get_actor_customer_id(session, actor_user_id)
            if customer_id is None or source.customer_id != customer_id:
                await session.rollback()
                raise ResourceNotFoundError("Account not found.")

        if source.status != AccountStatus.ACTIVE.value:
            await session.rollback()
            raise InvalidAccountStateError("Source account is not active.")
        if destination.status != AccountStatus.ACTIVE.value:
            await session.rollback()
            raise InvalidAccountStateError("Destination account is not active.")

        if source.currency != currency.value or destination.currency != currency.value:
            await session.rollback()
            raise CurrencyMismatchError("Source, destination, and transfer currencies must match.")

        if source.account_type == AccountType.CUSTOMER.value and source.balance < amount:
            await session.rollback()
            raise InsufficientFundsError("Insufficient funds on source account.")

        transfer = Transfer(
            transfer_type=TransferType.TRANSFER.value,
            source_account_id=source.id,
            destination_account_id=destination.id,
            amount=amount,
            currency=currency.value,
            status=TransferStatus.POSTED.value,
            reference=reference[:140],
            fraud_rule_version=decision.rule_version,
            created_by_user_id=actor_user_id,
        )
        session.add(transfer)
        await session.flush()

        await post_double_entry(
            session,
            transfer_id=transfer.id,
            debit_account=source,
            credit_account=destination,
            amount=amount,
            currency=currency,
            after_debit_hook=after_debit_hook,
        )

        body = _serialize_transfer(transfer)

        session.add(
            OutboxEvent(
                aggregate_type="transfer",
                aggregate_id=transfer.id,
                event_type="transfer.posted",
                payload=body,
                status=OutboxStatus.PENDING.value,
            )
        )
        record_audit_log(
            session,
            actor_id=actor_user_id,
            action="TRANSFER_POSTED",
            entity_type="transfer",
            entity_id=transfer.id,
            details={"currency": currency.value, "transfer_type": transfer.transfer_type},
        )

        if idem_record is None:
            raise TransientDatabaseError("Idempotency reservation missing.")
        idem_record.status = IdempotencyStatus.COMPLETED.value
        idem_record.response_status_code = 201
        idem_record.response_body = body
        idem_record.resource_id = transfer.id

        await session.commit()
        return CommandResult(status_code=201, body=body, replayed=False)

    tracer = get_tracer("bankops.transfers")
    start = time.perf_counter()
    outcome = "error"
    with tracer.start_as_current_span("banking.transfer") as span:
        try:
            result = await execute_with_retry(session, _run, settings=cfg)
            outcome = "replayed" if result.replayed else "posted"
            span.set_attributes(
                sanitize_span_attributes(
                    {
                        "banking.transfer_type": TransferType.TRANSFER.value,
                        "banking.currency": currency.value,
                        "banking.idempotency_replayed": result.replayed,
                        "banking.fraud_rule_version": decision.rule_version,
                    }
                )
            )
            return result
        except InsufficientFundsError:
            outcome = "rejected_insufficient_funds"
            raise
        except IdempotencyPayloadMismatchError:
            outcome = "rejected_idempotency_mismatch"
            raise
        except IdempotencyInProgressError:
            outcome = "rejected_idempotency_in_progress"
            raise
        except CurrencyMismatchError:
            outcome = "rejected_currency_mismatch"
            raise
        except InvalidAccountStateError:
            outcome = "rejected_invalid_state"
            raise
        finally:
            record_transfer_outcome(
                transfer_type=TransferType.TRANSFER.value,
                currency=currency.value,
                outcome=outcome,
                duration_seconds=time.perf_counter() - start,
            )


async def create_deposit(
    session: AsyncSession,
    *,
    actor_user_id: UUID,
    actor_role: UserRole,
    idempotency_key: str,
    account_id: UUID,
    raw_amount: object,
    currency: Currency,
    reference: str = "SIMULATED_DEPOSIT",
    settings: Settings | None = None,
) -> CommandResult:
    """Credit a customer account from the currency's SYSTEM_CLEARING account (double-entry)."""
    cfg = settings or get_settings()
    amount = validate_monetary_amount(raw_amount, currency)
    req_hash = canonical_payload_hash(
        {
            "account_id": str(account_id),
            "amount": amount,
            "currency": currency.value,
            "reference": reference,
        }
    )

    async def _run() -> CommandResult:
        await _configure_tx_timeouts(session, cfg)
        idem_record, replay = await _reserve_idempotency_key(
            session,
            actor_id=actor_user_id,
            command_type="DEPOSIT",
            idempotency_key=idempotency_key,
            request_hash=req_hash,
            settings=cfg,
        )
        if replay is not None:
            await session.rollback()
            return replay

        clearing = await get_or_create_clearing_account(session, currency)
        locked = await _lock_accounts_deterministically(session, (clearing.id, account_id))
        target = locked.get(account_id)
        clearing_locked = locked.get(clearing.id)
        if target is None or clearing_locked is None:
            await session.rollback()
            raise ResourceNotFoundError("Account not found.")

        if actor_role != UserRole.ADMIN:
            customer_id = await _get_actor_customer_id(session, actor_user_id)
            if customer_id is None or target.customer_id != customer_id:
                await session.rollback()
                raise ResourceNotFoundError("Account not found.")

        if target.status != AccountStatus.ACTIVE.value:
            await session.rollback()
            raise InvalidAccountStateError("Target account is not active.")
        if target.currency != currency.value:
            await session.rollback()
            raise CurrencyMismatchError("Deposit currency does not match account currency.")

        transfer = Transfer(
            transfer_type=TransferType.DEPOSIT.value,
            source_account_id=clearing_locked.id,
            destination_account_id=target.id,
            amount=amount,
            currency=currency.value,
            status=TransferStatus.POSTED.value,
            reference=reference[:140],
            created_by_user_id=actor_user_id,
        )
        session.add(transfer)
        await session.flush()

        await post_double_entry(
            session,
            transfer_id=transfer.id,
            debit_account=clearing_locked,
            credit_account=target,
            amount=amount,
            currency=currency,
        )

        body = _serialize_transfer(transfer)
        session.add(
            OutboxEvent(
                aggregate_type="transfer",
                aggregate_id=transfer.id,
                event_type="deposit.posted",
                payload=body,
                status=OutboxStatus.PENDING.value,
            )
        )
        record_audit_log(
            session,
            actor_id=actor_user_id,
            action="DEPOSIT_POSTED",
            entity_type="transfer",
            entity_id=transfer.id,
            details={"currency": currency.value},
        )

        if idem_record is None:
            raise TransientDatabaseError("Idempotency reservation missing.")
        idem_record.status = IdempotencyStatus.COMPLETED.value
        idem_record.response_status_code = 201
        idem_record.response_body = body
        idem_record.resource_id = transfer.id

        await session.commit()
        return CommandResult(status_code=201, body=body, replayed=False)

    tracer = get_tracer("bankops.transfers")
    start = time.perf_counter()
    outcome = "error"
    with tracer.start_as_current_span("banking.deposit") as span:
        try:
            result = await execute_with_retry(session, _run, settings=cfg)
            outcome = "replayed" if result.replayed else "posted"
            span.set_attributes(
                sanitize_span_attributes(
                    {
                        "banking.transfer_type": TransferType.DEPOSIT.value,
                        "banking.currency": currency.value,
                        "banking.idempotency_replayed": result.replayed,
                    }
                )
            )
            return result
        finally:
            record_transfer_outcome(
                transfer_type=TransferType.DEPOSIT.value,
                currency=currency.value,
                outcome=outcome,
                duration_seconds=time.perf_counter() - start,
            )


async def create_withdrawal(
    session: AsyncSession,
    *,
    actor_user_id: UUID,
    actor_role: UserRole,
    idempotency_key: str,
    account_id: UUID,
    raw_amount: object,
    currency: Currency,
    reference: str = "SIMULATED_WITHDRAWAL",
    settings: Settings | None = None,
) -> CommandResult:
    """Debit a customer account toward the currency's SYSTEM_CLEARING account (double-entry)."""
    cfg = settings or get_settings()
    amount = validate_monetary_amount(raw_amount, currency)
    req_hash = canonical_payload_hash(
        {
            "account_id": str(account_id),
            "amount": amount,
            "currency": currency.value,
            "reference": reference,
        }
    )

    async def _run() -> CommandResult:
        await _configure_tx_timeouts(session, cfg)
        idem_record, replay = await _reserve_idempotency_key(
            session,
            actor_id=actor_user_id,
            command_type="WITHDRAWAL",
            idempotency_key=idempotency_key,
            request_hash=req_hash,
            settings=cfg,
        )
        if replay is not None:
            await session.rollback()
            return replay

        clearing = await get_or_create_clearing_account(session, currency)
        locked = await _lock_accounts_deterministically(session, (account_id, clearing.id))
        source = locked.get(account_id)
        clearing_locked = locked.get(clearing.id)
        if source is None or clearing_locked is None:
            await session.rollback()
            raise ResourceNotFoundError("Account not found.")

        if actor_role != UserRole.ADMIN:
            customer_id = await _get_actor_customer_id(session, actor_user_id)
            if customer_id is None or source.customer_id != customer_id:
                await session.rollback()
                raise ResourceNotFoundError("Account not found.")

        if source.status != AccountStatus.ACTIVE.value:
            await session.rollback()
            raise InvalidAccountStateError("Source account is not active.")
        if source.currency != currency.value:
            await session.rollback()
            raise CurrencyMismatchError("Withdrawal currency does not match account currency.")
        if source.balance < amount:
            await session.rollback()
            raise InsufficientFundsError("Insufficient funds for withdrawal.")

        transfer = Transfer(
            transfer_type=TransferType.WITHDRAWAL.value,
            source_account_id=source.id,
            destination_account_id=clearing_locked.id,
            amount=amount,
            currency=currency.value,
            status=TransferStatus.POSTED.value,
            reference=reference[:140],
            created_by_user_id=actor_user_id,
        )
        session.add(transfer)
        await session.flush()

        await post_double_entry(
            session,
            transfer_id=transfer.id,
            debit_account=source,
            credit_account=clearing_locked,
            amount=amount,
            currency=currency,
        )

        body = _serialize_transfer(transfer)
        session.add(
            OutboxEvent(
                aggregate_type="transfer",
                aggregate_id=transfer.id,
                event_type="withdrawal.posted",
                payload=body,
                status=OutboxStatus.PENDING.value,
            )
        )
        record_audit_log(
            session,
            actor_id=actor_user_id,
            action="WITHDRAWAL_POSTED",
            entity_type="transfer",
            entity_id=transfer.id,
            details={"currency": currency.value},
        )

        if idem_record is None:
            raise TransientDatabaseError("Idempotency reservation missing.")
        idem_record.status = IdempotencyStatus.COMPLETED.value
        idem_record.response_status_code = 201
        idem_record.response_body = body
        idem_record.resource_id = transfer.id

        await session.commit()
        return CommandResult(status_code=201, body=body, replayed=False)

    tracer = get_tracer("bankops.transfers")
    start = time.perf_counter()
    outcome = "error"
    with tracer.start_as_current_span("banking.withdrawal") as span:
        try:
            result = await execute_with_retry(session, _run, settings=cfg)
            outcome = "replayed" if result.replayed else "posted"
            span.set_attributes(
                sanitize_span_attributes(
                    {
                        "banking.transfer_type": TransferType.WITHDRAWAL.value,
                        "banking.currency": currency.value,
                        "banking.idempotency_replayed": result.replayed,
                    }
                )
            )
            return result
        except InsufficientFundsError:
            outcome = "rejected_insufficient_funds"
            raise
        finally:
            record_transfer_outcome(
                transfer_type=TransferType.WITHDRAWAL.value,
                currency=currency.value,
                outcome=outcome,
                duration_seconds=time.perf_counter() - start,
            )


async def reverse_transfer(
    session: AsyncSession,
    *,
    actor_user_id: UUID,
    actor_role: UserRole,
    idempotency_key: str,
    transfer_id: UUID,
    reason: str = "COMPENSATING_REVERSAL",
    settings: Settings | None = None,
) -> CommandResult:
    """Reverse a POSTED transfer via a compensating ledger entry (never mutating ledger_entries)."""
    cfg = settings or get_settings()
    req_hash = canonical_payload_hash({"transfer_id": str(transfer_id), "reason": reason})

    async def _run() -> CommandResult:
        await _configure_tx_timeouts(session, cfg)
        idem_record, replay = await _reserve_idempotency_key(
            session,
            actor_id=actor_user_id,
            command_type="REVERSAL",
            idempotency_key=idempotency_key,
            request_hash=req_hash,
            settings=cfg,
        )
        if replay is not None:
            await session.rollback()
            return replay

        orig_stmt = select(Transfer).where(Transfer.id == transfer_id).with_for_update()
        original = (await session.execute(orig_stmt)).scalar_one_or_none()
        if original is None:
            await session.rollback()
            raise ResourceNotFoundError("Transfer not found.")

        if actor_role != UserRole.ADMIN and original.created_by_user_id != actor_user_id:
            await session.rollback()
            raise ResourceNotFoundError("Transfer not found.")

        current_status = TransferStatus(original.status)
        if not can_transition_transfer(current_status, TransferStatus.REVERSED):
            await session.rollback()
            raise InvalidTransferStateError(
                f"Cannot reverse transfer in status {current_status.value}."
            )

        locked = await _lock_accounts_deterministically(
            session, (original.source_account_id, original.destination_account_id)
        )
        orig_source = locked[original.source_account_id]
        orig_dest = locked[original.destination_account_id]
        currency = Currency(original.currency)

        if (
            orig_dest.account_type == AccountType.CUSTOMER.value
            and orig_dest.balance < original.amount
        ):
            await session.rollback()
            raise InsufficientFundsError(
                "Destination account has insufficient funds for compensating reversal."
            )

        original.status = TransferStatus.REVERSED.value
        reversal = Transfer(
            transfer_type=TransferType.REVERSAL.value,
            source_account_id=orig_dest.id,
            destination_account_id=orig_source.id,
            amount=original.amount,
            currency=original.currency,
            status=TransferStatus.POSTED.value,
            reversed_transfer_id=original.id,
            reference=reason[:140],
            created_by_user_id=actor_user_id,
        )
        session.add(reversal)
        await session.flush()

        await post_double_entry(
            session,
            transfer_id=reversal.id,
            debit_account=orig_dest,
            credit_account=orig_source,
            amount=original.amount,
            currency=currency,
        )

        body = _serialize_transfer(reversal)
        session.add(
            OutboxEvent(
                aggregate_type="transfer",
                aggregate_id=reversal.id,
                event_type="transfer.reversed",
                payload=body,
                status=OutboxStatus.PENDING.value,
            )
        )
        record_audit_log(
            session,
            actor_id=actor_user_id,
            action="TRANSFER_REVERSED",
            entity_type="transfer",
            entity_id=reversal.id,
            details={"reversed_transfer_id": str(original.id), "reason": reason[:140]},
        )

        if idem_record is None:
            raise TransientDatabaseError("Idempotency reservation missing.")
        idem_record.status = IdempotencyStatus.COMPLETED.value
        idem_record.response_status_code = 201
        idem_record.response_body = body
        idem_record.resource_id = reversal.id

        await session.commit()
        return CommandResult(status_code=201, body=body, replayed=False)

    tracer = get_tracer("bankops.transfers")
    start = time.perf_counter()
    outcome = "error"
    currency_label = "UNKNOWN"
    with tracer.start_as_current_span("banking.reversal") as span:
        try:
            result = await execute_with_retry(session, _run, settings=cfg)
            outcome = "replayed" if result.replayed else "posted"
            currency_label = str(result.body.get("currency", "UNKNOWN"))
            span.set_attributes(
                sanitize_span_attributes(
                    {
                        "banking.transfer_type": TransferType.REVERSAL.value,
                        "banking.currency": currency_label,
                        "banking.idempotency_replayed": result.replayed,
                    }
                )
            )
            return result
        except InsufficientFundsError:
            outcome = "rejected_insufficient_funds"
            raise
        except InvalidTransferStateError:
            outcome = "rejected_invalid_state"
            raise
        finally:
            record_transfer_outcome(
                transfer_type=TransferType.REVERSAL.value,
                currency=currency_label,
                outcome=outcome,
                duration_seconds=time.perf_counter() - start,
            )
