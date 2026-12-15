"""Unit tests for password hashing, JWT tokens, log redaction, and API schema guards."""

from __future__ import annotations

from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.errors import AuthenticationError
from app.core.logging import redact_dict
from app.core.security import (
    UserRole,
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)
from app.main import create_app


@pytest.mark.unit
def test_scrypt_password_hashing_and_verification() -> None:
    hashed = hash_password("Synthetic-Password-2026!")
    assert hashed.startswith("scrypt$")
    assert verify_password("Synthetic-Password-2026!", hashed) is True
    assert verify_password("Wrong-Password", hashed) is False


@pytest.mark.unit
def test_jwt_create_and_decode_roundtrip() -> None:
    uid = uuid4()
    token = create_access_token(uid, UserRole.AUDITOR)
    claims = decode_access_token(token)
    assert claims.sub == uid
    assert claims.role == UserRole.AUDITOR

    with pytest.raises(AuthenticationError):
        decode_access_token(token + "tampered")


@pytest.mark.unit
def test_log_redaction_strips_sensitive_keys() -> None:
    raw = {
        "authorization": "Bearer secret-jwt",
        "nested": {"password": "my-password", "safe_field": "ok"},
        "token": "abc",
    }
    redacted = redact_dict(raw)
    assert redacted["authorization"] == "[REDACTED]"
    assert redacted["token"] == "[REDACTED]"
    assert redacted["nested"]["password"] == "[REDACTED]"
    assert redacted["nested"]["safe_field"] == "ok"


@pytest.mark.unit
async def test_liveness_probe_and_simulator_header() -> None:
    app = create_app()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.get("/health/live")
    assert resp.status_code == 200
    assert resp.json() == {"status": "alive", "mode": "educational-simulator"}
    assert resp.headers["X-BankOps-Simulator"] == "educational-only"
    assert "X-Correlation-ID" in resp.headers


@pytest.mark.unit
async def test_transfer_schema_rejects_float_amount_before_db() -> None:
    app = create_app()
    token = create_access_token(uuid4(), UserRole.CUSTOMER)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.post(
            "/v1/transfers",
            headers={
                "Authorization": f"Bearer {token}",
                "Idempotency-Key": "idem-float-test",
            },
            json={
                "source_account_id": str(uuid4()),
                "destination_account_id": str(uuid4()),
                "amount": 10.5,
                "currency": "EUR",
            },
        )
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "INVALID_AMOUNT"
