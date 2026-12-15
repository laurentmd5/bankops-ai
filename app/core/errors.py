"""Domain exception hierarchy and FastAPI error handlers."""

from __future__ import annotations

from fastapi import FastAPI, Request, status
from fastapi.responses import JSONResponse

from app.core.logging import get_correlation_id


class BankOpsError(Exception):
    """Base domain error with deterministic HTTP status and error code."""

    status_code: int = status.HTTP_400_BAD_REQUEST
    error_code: str = "BANKOPS_ERROR"

    def __init__(self, message: str, *, headers: dict[str, str] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.headers = headers or {}


class AuthenticationError(BankOpsError):
    status_code = status.HTTP_401_UNAUTHORIZED
    error_code = "AUTHENTICATION_FAILED"


class AuthorizationError(BankOpsError):
    status_code = status.HTTP_403_FORBIDDEN
    error_code = "FORBIDDEN"


class ResourceNotFoundError(BankOpsError):
    """Neutral error that avoids leaking whether a third-party resource exists."""

    status_code = status.HTTP_404_NOT_FOUND
    error_code = "RESOURCE_NOT_FOUND"


class ConflictError(BankOpsError):
    status_code = status.HTTP_409_CONFLICT
    error_code = "CONFLICT"


class InvalidAmountError(BankOpsError):
    status_code = status.HTTP_422_UNPROCESSABLE_CONTENT
    error_code = "INVALID_AMOUNT"


class CurrencyMismatchError(BankOpsError):
    status_code = status.HTTP_422_UNPROCESSABLE_CONTENT
    error_code = "CURRENCY_MISMATCH"


class InvalidAccountStateError(BankOpsError):
    status_code = status.HTTP_422_UNPROCESSABLE_CONTENT
    error_code = "INVALID_ACCOUNT_STATE"


class InsufficientFundsError(BankOpsError):
    status_code = status.HTTP_422_UNPROCESSABLE_CONTENT
    error_code = "INSUFFICIENT_FUNDS"


class InvalidTransferStateError(BankOpsError):
    status_code = status.HTTP_409_CONFLICT
    error_code = "INVALID_TRANSFER_STATE"


class IdempotencyInProgressError(BankOpsError):
    status_code = status.HTTP_409_CONFLICT
    error_code = "IDEMPOTENCY_IN_PROGRESS"

    def __init__(self, message: str = "Request with this Idempotency-Key is in progress.") -> None:
        super().__init__(message, headers={"Retry-After": "1"})


class IdempotencyPayloadMismatchError(BankOpsError):
    status_code = status.HTTP_422_UNPROCESSABLE_CONTENT
    error_code = "IDEMPOTENCY_PAYLOAD_MISMATCH"


class FraudRejectedError(BankOpsError):
    status_code = status.HTTP_422_UNPROCESSABLE_CONTENT
    error_code = "FRAUD_REJECTED"


class AccountingInvariantError(BankOpsError):
    status_code = status.HTTP_500_INTERNAL_SERVER_ERROR
    error_code = "ACCOUNTING_INVARIANT_VIOLATION"


class TransientDatabaseError(BankOpsError):
    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    error_code = "TRANSIENT_DATABASE_ERROR"


def register_exception_handlers(app: FastAPI) -> None:
    """Attach structured exception handlers to the FastAPI application."""

    @app.exception_handler(BankOpsError)
    async def handle_bankops_error(_request: Request, exc: BankOpsError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "error": {
                    "code": exc.error_code,
                    "message": exc.message,
                    "correlation_id": get_correlation_id(),
                }
            },
            headers=exc.headers,
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_error(_request: Request, _exc: Exception) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={
                "error": {
                    "code": "INTERNAL_SERVER_ERROR",
                    "message": "An unexpected internal error occurred.",
                    "correlation_id": get_correlation_id(),
                }
            },
        )
