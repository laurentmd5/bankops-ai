"""Pydantic v2 HTTP request and response schemas."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.accounts.models import AccountStatus
from app.core.errors import InvalidAmountError
from app.core.money import Currency


def _reject_float_amount(value: object) -> object:
    if isinstance(value, (float, bool)):
        raise InvalidAmountError(
            "Amount must be provided as an exact decimal string (e.g. '100.50'), never a float."
        )
    return value


class RegisterRequest(BaseModel):
    email: str = Field(min_length=5, max_length=255)
    password: str = Field(min_length=10, max_length=128)
    full_name: str = Field(min_length=2, max_length=200)


class RegisterResponse(BaseModel):
    user_id: UUID
    customer_id: UUID
    email: str
    role: str
    synthetic_kyc_ref: str


class LoginRequest(BaseModel):
    email: str = Field(min_length=5, max_length=255)
    password: str = Field(min_length=1, max_length=128)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"  # noqa: S105


class CreateAccountRequest(BaseModel):
    currency: Currency


class UpdateAccountStatusRequest(BaseModel):
    status: AccountStatus


class AccountResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    account_number: str
    account_type: str
    currency: str
    status: str
    balance: Decimal
    created_at: datetime


class BalanceResponse(BaseModel):
    account_id: str
    account_number: str
    currency: str
    status: str
    balance: str
    consistency: str
    as_of: str


class StatementProjectionResponse(BaseModel):
    account_id: str
    currency: str
    projected_balance: str
    posted_operations_count: int
    consistency: str
    as_of: str | None
    projection_lag_seconds: float
    is_stale: bool
    warning: str


class TransferRequest(BaseModel):
    source_account_id: UUID
    destination_account_id: UUID
    amount: str | int | Decimal
    currency: Currency
    reference: str = Field(default="", max_length=140)

    @field_validator("amount", mode="before")
    @classmethod
    def check_no_float(cls, value: object) -> object:
        return _reject_float_amount(value)


class CashOperationRequest(BaseModel):
    account_id: UUID
    amount: str | int | Decimal
    currency: Currency
    reference: str = Field(default="", max_length=140)

    @field_validator("amount", mode="before")
    @classmethod
    def check_no_float(cls, value: object) -> object:
        return _reject_float_amount(value)


class ReverseTransferRequest(BaseModel):
    reason: str = Field(default="COMPENSATING_REVERSAL", min_length=2, max_length=140)


class TransferResponse(BaseModel):
    id: str
    transfer_type: str
    source_account_id: str
    destination_account_id: str
    amount: str
    currency: str
    status: str
    reversed_transfer_id: str | None = None
    reference: str
    fraud_rule_version: str
    created_at: str


class ReconciliationResponse(BaseModel):
    is_balanced: bool
    accounts_checked: int
    total_debits_by_currency: dict[str, str]
    total_credits_by_currency: dict[str, str]
    unbalanced_currencies: list[str]
    discrepancy_count: int
