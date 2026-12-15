"""Exact monetary types, currency precision rules, and canonical payload hashing."""

from __future__ import annotations

import hashlib
import json
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from typing import Any

from app.core.errors import InvalidAmountError


class Currency(StrEnum):
    """Supported synthetic currencies and their minor-unit precision."""

    EUR = "EUR"
    USD = "USD"
    XOF = "XOF"


CURRENCY_MINOR_UNITS: dict[Currency, int] = {
    Currency.EUR: 2,
    Currency.USD: 2,
    Currency.XOF: 0,
}

# Canonical storage scale in PostgreSQL NUMERIC(20, 4)
STORAGE_QUANT = Decimal("0.0001")


def validate_monetary_amount(raw_value: object, currency: Currency) -> Decimal:
    """Validate and normalize a strictly positive monetary amount for a currency.

    Rejects IEEE-754 floats, booleans, NaN/Infinity, zero/negative values, and
    values with more decimal places than allowed by the currency.
    """
    if isinstance(raw_value, (bool, float)):
        raise InvalidAmountError(
            "Monetary amounts must be exact decimals (string or Decimal), never float."
        )

    if isinstance(raw_value, Decimal):
        value = raw_value
    elif isinstance(raw_value, (int, str)):
        try:
            value = Decimal(str(raw_value).strip())
        except (InvalidOperation, ValueError) as exc:
            raise InvalidAmountError("Invalid decimal amount format.") from exc
    else:
        raise InvalidAmountError("Unsupported monetary amount type.")

    if not value.is_finite():
        raise InvalidAmountError("Monetary amount must be finite.")

    if value <= Decimal("0"):
        raise InvalidAmountError("Monetary amount must be strictly positive.")

    max_decimals = CURRENCY_MINOR_UNITS[currency]
    normalized = value.normalize()
    exponent = normalized.as_tuple().exponent
    if isinstance(exponent, int) and exponent < -max_decimals:
        raise InvalidAmountError(
            f"Amount exceeds allowed precision for {currency.value} "
            f"(max {max_decimals} decimal places)."
        )

    quant = Decimal(10) ** (-max_decimals)
    return value.quantize(quant)


def canonical_payload_hash(payload: dict[str, Any]) -> str:
    """Compute a deterministic SHA-256 hex digest of a command payload."""

    def _default(obj: Any) -> Any:
        if isinstance(obj, Decimal):
            return format(obj.normalize(), "f")
        if isinstance(obj, StrEnum):
            return obj.value
        return str(obj)

    serialized = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        default=_default,
        ensure_ascii=True,
    )
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()
