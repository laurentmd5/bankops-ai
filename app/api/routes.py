"""Versioned v1 REST API routes for BankOps AI."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response, status
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.accounts.service import (
    create_customer_account,
    get_account_with_access_check,
    list_accounts_for_user,
    update_account_status,
)
from app.api.dependencies import get_current_claims, require_idempotency_key, require_roles
from app.api.schemas import (
    AccountResponse,
    BalanceResponse,
    CashOperationRequest,
    CreateAccountRequest,
    LoginRequest,
    ReconciliationResponse,
    RegisterRequest,
    RegisterResponse,
    ReverseTransferRequest,
    StatementProjectionResponse,
    TokenResponse,
    TransferRequest,
    TransferResponse,
    UpdateAccountStatusRequest,
)
from app.core.database import check_database_ready, get_db_session
from app.core.errors import ResourceNotFoundError
from app.core.security import TokenClaims, UserRole
from app.identity.service import authenticate_user, get_customer_by_user_id, register_user
from app.ledger.service import reconcile_ledger
from app.read_models.service import (
    get_primary_balance,
    get_statement_projection,
    list_account_transfers,
)
from app.transfers.service import (
    create_deposit,
    create_transfer,
    create_withdrawal,
    reverse_transfer,
)

health_router = APIRouter(tags=["health"])
v1_router = APIRouter(prefix="/v1")


@health_router.get("/health/live")
async def liveness() -> dict[str, str]:
    """Process liveness probe (no external dependency check)."""
    return {"status": "alive", "mode": "educational-simulator"}


@health_router.get("/health/ready")
async def readiness() -> Response:
    """Readiness probe verifying PostgreSQL primary connectivity."""
    db_ok = await check_database_ready()
    if not db_ok:
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"status": "not_ready", "dependencies": {"postgresql": "down"}},
        )
    return JSONResponse(
        status_code=status.HTTP_200_OK,
        content={"status": "ready", "dependencies": {"postgresql": "up"}},
    )


@v1_router.post("/auth/register", response_model=RegisterResponse, status_code=201, tags=["auth"])
async def register(
    payload: RegisterRequest,
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> RegisterResponse:
    user, customer = await register_user(
        session,
        email=payload.email,
        password=payload.password,
        full_name=payload.full_name,
    )
    return RegisterResponse(
        user_id=user.id,
        customer_id=customer.id,
        email=user.email,
        role=user.role,
        synthetic_kyc_ref=customer.synthetic_kyc_ref,
    )


@v1_router.post("/auth/login", response_model=TokenResponse, tags=["auth"])
async def login(
    payload: LoginRequest,
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> TokenResponse:
    _user, token = await authenticate_user(
        session, email=payload.email, password=payload.password
    )
    return TokenResponse(access_token=token)


@v1_router.post("/accounts", response_model=AccountResponse, status_code=201, tags=["accounts"])
async def open_account(
    payload: CreateAccountRequest,
    claims: Annotated[TokenClaims, Depends(get_current_claims)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> AccountResponse:
    customer = await get_customer_by_user_id(session, claims.sub)
    if customer is None:
        raise ResourceNotFoundError("Customer profile not found.")
    account = await create_customer_account(
        session,
        actor_user_id=claims.sub,
        customer_id=customer.id,
        currency=payload.currency,
    )
    return AccountResponse.model_validate(account)


@v1_router.get("/accounts", response_model=list[AccountResponse], tags=["accounts"])
async def list_accounts(
    claims: Annotated[TokenClaims, Depends(get_current_claims)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> list[AccountResponse]:
    accounts = await list_accounts_for_user(
        session, actor_user_id=claims.sub, actor_role=claims.role
    )
    return [AccountResponse.model_validate(acct) for acct in accounts]


@v1_router.get("/accounts/{account_id}", response_model=AccountResponse, tags=["accounts"])
async def get_account(
    account_id: UUID,
    claims: Annotated[TokenClaims, Depends(get_current_claims)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> AccountResponse:
    account = await get_account_with_access_check(
        session,
        account_id=account_id,
        actor_user_id=claims.sub,
        actor_role=claims.role,
    )
    return AccountResponse.model_validate(account)


@v1_router.get("/accounts/{account_id}/balance", response_model=BalanceResponse, tags=["accounts"])
async def get_balance(
    account_id: UUID,
    claims: Annotated[TokenClaims, Depends(get_current_claims)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> BalanceResponse:
    data = await get_primary_balance(
        session,
        account_id=account_id,
        actor_user_id=claims.sub,
        actor_role=claims.role,
    )
    return BalanceResponse.model_validate(data)


@v1_router.get(
    "/accounts/{account_id}/statement-projection",
    response_model=StatementProjectionResponse,
    tags=["accounts"],
)
async def get_projection(
    account_id: UUID,
    claims: Annotated[TokenClaims, Depends(get_current_claims)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> StatementProjectionResponse:
    data = await get_statement_projection(
        session,
        account_id=account_id,
        actor_user_id=claims.sub,
        actor_role=claims.role,
    )
    return StatementProjectionResponse.model_validate(data)


@v1_router.get(
    "/accounts/{account_id}/transfers", response_model=list[TransferResponse], tags=["accounts"]
)
async def get_account_transfers(
    account_id: UUID,
    claims: Annotated[TokenClaims, Depends(get_current_claims)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[TransferResponse]:
    transfers = await list_account_transfers(
        session,
        account_id=account_id,
        actor_user_id=claims.sub,
        actor_role=claims.role,
        limit=limit,
        offset=offset,
    )
    return [
        TransferResponse(
            id=str(t.id),
            transfer_type=t.transfer_type,
            source_account_id=str(t.source_account_id),
            destination_account_id=str(t.destination_account_id),
            amount=format(t.amount.normalize(), "f"),
            currency=t.currency,
            status=t.status,
            reversed_transfer_id=str(t.reversed_transfer_id) if t.reversed_transfer_id else None,
            reference=t.reference,
            fraud_rule_version=t.fraud_rule_version,
            created_at=t.created_at.isoformat(),
        )
        for t in transfers
    ]


@v1_router.patch(
    "/accounts/{account_id}/status", response_model=AccountResponse, tags=["admin"]
)
async def change_account_status(
    account_id: UUID,
    payload: UpdateAccountStatusRequest,
    claims: Annotated[TokenClaims, Depends(require_roles(UserRole.ADMIN))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> AccountResponse:
    account = await update_account_status(
        session,
        account_id=account_id,
        new_status=payload.status,
        actor_user_id=claims.sub,
        actor_role=claims.role,
    )
    return AccountResponse.model_validate(account)


@v1_router.post("/deposits", response_model=TransferResponse, status_code=201, tags=["transfers"])
async def deposit(
    payload: CashOperationRequest,
    idempotency_key: Annotated[str, Depends(require_idempotency_key)],
    claims: Annotated[TokenClaims, Depends(get_current_claims)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> JSONResponse:
    result = await create_deposit(
        session,
        actor_user_id=claims.sub,
        actor_role=claims.role,
        idempotency_key=idempotency_key,
        account_id=payload.account_id,
        raw_amount=payload.amount,
        currency=payload.currency,
        reference=payload.reference or "SIMULATED_DEPOSIT",
    )
    headers = {"X-Idempotency-Replayed": "true"} if result.replayed else {}
    return JSONResponse(status_code=result.status_code, content=result.body, headers=headers)


@v1_router.post(
    "/withdrawals", response_model=TransferResponse, status_code=201, tags=["transfers"]
)
async def withdrawal(
    payload: CashOperationRequest,
    idempotency_key: Annotated[str, Depends(require_idempotency_key)],
    claims: Annotated[TokenClaims, Depends(get_current_claims)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> JSONResponse:
    result = await create_withdrawal(
        session,
        actor_user_id=claims.sub,
        actor_role=claims.role,
        idempotency_key=idempotency_key,
        account_id=payload.account_id,
        raw_amount=payload.amount,
        currency=payload.currency,
        reference=payload.reference or "SIMULATED_WITHDRAWAL",
    )
    headers = {"X-Idempotency-Replayed": "true"} if result.replayed else {}
    return JSONResponse(status_code=result.status_code, content=result.body, headers=headers)


@v1_router.post("/transfers", response_model=TransferResponse, status_code=201, tags=["transfers"])
async def transfer(
    payload: TransferRequest,
    idempotency_key: Annotated[str, Depends(require_idempotency_key)],
    claims: Annotated[TokenClaims, Depends(get_current_claims)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> JSONResponse:
    result = await create_transfer(
        session,
        actor_user_id=claims.sub,
        actor_role=claims.role,
        idempotency_key=idempotency_key,
        source_account_id=payload.source_account_id,
        destination_account_id=payload.destination_account_id,
        raw_amount=payload.amount,
        currency=payload.currency,
        reference=payload.reference,
    )
    headers = {"X-Idempotency-Replayed": "true"} if result.replayed else {}
    return JSONResponse(status_code=result.status_code, content=result.body, headers=headers)


@v1_router.post(
    "/transfers/{transfer_id}/reverse",
    response_model=TransferResponse,
    status_code=201,
    tags=["transfers"],
)
async def reverse(
    transfer_id: UUID,
    payload: ReverseTransferRequest,
    idempotency_key: Annotated[str, Depends(require_idempotency_key)],
    claims: Annotated[TokenClaims, Depends(get_current_claims)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> JSONResponse:
    result = await reverse_transfer(
        session,
        actor_user_id=claims.sub,
        actor_role=claims.role,
        idempotency_key=idempotency_key,
        transfer_id=transfer_id,
        reason=payload.reason,
    )
    headers = {"X-Idempotency-Replayed": "true"} if result.replayed else {}
    return JSONResponse(status_code=result.status_code, content=result.body, headers=headers)


@v1_router.get(
    "/admin/reconciliation",
    response_model=ReconciliationResponse,
    tags=["admin"],
)
async def run_reconciliation(
    _claims: Annotated[TokenClaims, Depends(require_roles(UserRole.ADMIN, UserRole.AUDITOR))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> ReconciliationResponse:
    report = await reconcile_ledger(session)
    return ReconciliationResponse(
        is_balanced=report.is_balanced,
        accounts_checked=report.accounts_checked,
        total_debits_by_currency={
            k: format(v.normalize(), "f") for k, v in report.total_debits_by_currency.items()
        },
        total_credits_by_currency={
            k: format(v.normalize(), "f") for k, v in report.total_credits_by_currency.items()
        },
        unbalanced_currencies=list(report.unbalanced_currencies),
        discrepancy_count=len(report.discrepancies),
    )
