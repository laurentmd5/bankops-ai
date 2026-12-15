"""Hypothesis property-based unit tests for monetary precision and accounting invariants."""

from __future__ import annotations

from decimal import Decimal

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from app.core.errors import InvalidAmountError
from app.core.money import CURRENCY_MINOR_UNITS, Currency, validate_monetary_amount


@pytest.mark.unit
@pytest.mark.property
@settings(max_examples=100, deadline=None)
@given(
    currency=st.sampled_from([Currency.EUR, Currency.USD, Currency.XOF]),
    minor_units=st.integers(min_value=1, max_value=10_000_000),
)
def test_property_valid_minor_units_roundtrip_without_precision_loss(
    currency: Currency,
    minor_units: int,
) -> None:
    decimals = CURRENCY_MINOR_UNITS[currency]
    amount = Decimal(minor_units) / (Decimal(10) ** decimals)
    validated = validate_monetary_amount(format(amount, "f"), currency)
    assert validated == amount
    assert validated > Decimal("0")


@pytest.mark.unit
@pytest.mark.property
@settings(max_examples=50, deadline=None)
@given(
    currency=st.sampled_from([Currency.EUR, Currency.USD, Currency.XOF]),
    value=st.floats(allow_nan=True, allow_infinity=True),
)
def test_property_all_floats_are_rejected(currency: Currency, value: float) -> None:
    with pytest.raises(InvalidAmountError):
        validate_monetary_amount(value, currency)


@pytest.mark.unit
@pytest.mark.property
@settings(max_examples=50, deadline=None)
@given(
    currency=st.sampled_from([Currency.EUR, Currency.USD, Currency.XOF]),
    non_positive=st.integers(min_value=-1_000_000, max_value=0),
)
def test_property_non_positive_amounts_are_rejected(
    currency: Currency,
    non_positive: int,
) -> None:
    with pytest.raises(InvalidAmountError):
        validate_monetary_amount(Decimal(non_positive), currency)
