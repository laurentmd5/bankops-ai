"""Unit tests for monetary precision, currency rules (FIN-009), and canonical hashing."""

from __future__ import annotations

from decimal import Decimal

import pytest

from app.core.errors import InvalidAmountError
from app.core.money import Currency, canonical_payload_hash, validate_monetary_amount


@pytest.mark.unit
@pytest.mark.parametrize(
    ("raw", "currency", "expected"),
    [
        ("100.50", Currency.EUR, Decimal("100.50")),
        ("0.01", Currency.USD, Decimal("0.01")),
        (Decimal("25.10"), Currency.EUR, Decimal("25.10")),
        ("5000", Currency.XOF, Decimal("5000")),
        (1500, Currency.XOF, Decimal("1500")),
        ("10.00", Currency.XOF, Decimal("10")),
    ],
)
def test_validate_monetary_amount_valid(raw: object, currency: Currency, expected: Decimal) -> None:
    assert validate_monetary_amount(raw, currency) == expected


@pytest.mark.unit
@pytest.mark.parametrize(
    ("raw", "currency"),
    [
        (0, Currency.EUR),
        ("0", Currency.USD),
        ("-10.00", Currency.EUR),
        (Decimal("-1"), Currency.XOF),
        (10.5, Currency.EUR),  # float must be rejected
        (True, Currency.EUR),  # bool must be rejected
        ("10.005", Currency.EUR),  # > 2 decimals for EUR
        ("10.5", Currency.XOF),  # > 0 decimals for XOF
        ("NaN", Currency.EUR),
        ("Infinity", Currency.USD),
        ("abc", Currency.EUR),
    ],
)
def test_validate_monetary_amount_rejects_invalid_fin_009(raw: object, currency: Currency) -> None:
    with pytest.raises(InvalidAmountError):
        validate_monetary_amount(raw, currency)


@pytest.mark.unit
def test_canonical_payload_hash_is_deterministic_and_sensitive() -> None:
    h1 = canonical_payload_hash({"b": Decimal("10.50"), "a": "EUR"})
    h2 = canonical_payload_hash({"a": "EUR", "b": Decimal("10.5")})
    h3 = canonical_payload_hash({"a": "EUR", "b": Decimal("10.51")})
    assert h1 == h2
    assert h1 != h3
