"""Unit tests for deterministic fraud rules and transfer status state machine."""

from __future__ import annotations

from decimal import Decimal
from uuid import uuid4

import pytest

from app.core.money import Currency
from app.fraud.service import RULE_VERSION, evaluate_transfer_risk
from app.transfers.models import TransferStatus, can_transition_transfer


@pytest.mark.unit
def test_fraud_allows_nominal_transfer() -> None:
    decision = evaluate_transfer_risk(
        amount=Decimal("250.00"),
        currency=Currency.EUR,
        source_account_id=uuid4(),
        destination_account_id=uuid4(),
    )
    assert decision.allowed is True
    assert decision.rule_version == RULE_VERSION
    assert decision.reasons == ()


@pytest.mark.unit
def test_fraud_rejects_self_transfer() -> None:
    acct_id = uuid4()
    decision = evaluate_transfer_risk(
        amount=Decimal("10.00"),
        currency=Currency.EUR,
        source_account_id=acct_id,
        destination_account_id=acct_id,
    )
    assert decision.allowed is False
    assert "SELF_TRANSFER_NOT_ALLOWED" in decision.reasons


@pytest.mark.unit
def test_fraud_rejects_excessive_amount() -> None:
    decision = evaluate_transfer_risk(
        amount=Decimal("250000.00"),
        currency=Currency.EUR,
        source_account_id=uuid4(),
        destination_account_id=uuid4(),
    )
    assert decision.allowed is False
    assert "AMOUNT_EXCEEDS_SINGLE_TRANSFER_LIMIT" in decision.reasons


@pytest.mark.unit
def test_transfer_state_transitions() -> None:
    assert can_transition_transfer(TransferStatus.PENDING, TransferStatus.POSTED) is True
    assert can_transition_transfer(TransferStatus.PENDING, TransferStatus.FAILED) is True
    assert can_transition_transfer(TransferStatus.POSTED, TransferStatus.REVERSED) is True

    # Illegal transitions must be impossible
    assert can_transition_transfer(TransferStatus.REVERSED, TransferStatus.POSTED) is False
    assert can_transition_transfer(TransferStatus.REVERSED, TransferStatus.REVERSED) is False
    assert can_transition_transfer(TransferStatus.FAILED, TransferStatus.POSTED) is False
    assert can_transition_transfer(TransferStatus.POSTED, TransferStatus.PENDING) is False
