"""Deterministic fraud and risk rules evaluated before posting transfers."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from uuid import UUID

from app.core.money import Currency

RULE_VERSION = "rules-v1"

MAX_SINGLE_OPERATION_AMOUNT: dict[Currency, Decimal] = {
    Currency.EUR: Decimal("100000.00"),
    Currency.USD: Decimal("100000.00"),
    Currency.XOF: Decimal("65000000"),
}


@dataclass(frozen=True)
class FraudDecision:
    """Explicit fraud assessment with rule version, score, and reasons."""

    allowed: bool
    rule_version: str
    score: Decimal
    reasons: tuple[str, ...]


def evaluate_transfer_risk(
    *,
    amount: Decimal,
    currency: Currency,
    source_account_id: UUID,
    destination_account_id: UUID,
) -> FraudDecision:
    """Evaluate deterministic risk rules (always active even if ML scoring is unavailable)."""
    reasons: list[str] = []
    score = Decimal("0.05")

    if source_account_id == destination_account_id:
        reasons.append("SELF_TRANSFER_NOT_ALLOWED")
        score = Decimal("1.00")

    max_allowed = MAX_SINGLE_OPERATION_AMOUNT[currency]
    if amount > max_allowed:
        reasons.append("AMOUNT_EXCEEDS_SINGLE_TRANSFER_LIMIT")
        score = Decimal("0.95")

    return FraudDecision(
        allowed=len(reasons) == 0,
        rule_version=RULE_VERSION,
        score=score,
        reasons=tuple(reasons),
    )
