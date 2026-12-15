"""End-to-end HTTPX API contract and security tests (RBAC, IDOR, headers, pagination)."""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.database import get_db_session
from app.core.security import UserRole
from app.identity.service import register_user
from app.main import create_app


@pytest.fixture
async def api_client(pg_engine: AsyncEngine) -> AsyncIterator[AsyncClient]:
    """Yield an HTTPX AsyncClient wired to the FastAPI app and real PostgreSQL test engine."""
    app = create_app()
    factory = async_sessionmaker(bind=pg_engine, expire_on_commit=False, autoflush=False)

    async def _override_session() -> AsyncIterator[AsyncSession]:
        async with factory() as session:
            yield session

    app.dependency_overrides[get_db_session] = _override_session
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client


@pytest.mark.integration
@pytest.mark.api
@pytest.mark.security
async def test_end_to_end_api_contract_rbac_and_idor(
    api_client: AsyncClient,
    pg_engine: AsyncEngine,
) -> None:
    # Seed an admin user directly for reconciliation / status checks
    factory = async_sessionmaker(bind=pg_engine, expire_on_commit=False, autoflush=False)
    async with factory() as session:
        await register_user(
            session,
            email="admin-api@synthetic.bankops.local",
            password="AdminSyntheticPassword123!",
            full_name="Admin API",
            role=UserRole.ADMIN,
        )

    # 1. Register & login Alice and Bob
    r_alice = await api_client.post(
        "/v1/auth/register",
        json={
            "email": "alice-api@synthetic.bankops.local",
            "password": "AliceSyntheticPassword123!",
            "full_name": "Alice API",
        },
    )
    assert r_alice.status_code == 201

    r_bob = await api_client.post(
        "/v1/auth/register",
        json={
            "email": "bob-api@synthetic.bankops.local",
            "password": "BobSyntheticPassword123!",
            "full_name": "Bob API",
        },
    )
    assert r_bob.status_code == 201

    alice_token = (
        await api_client.post(
            "/v1/auth/login",
            json={
                "email": "alice-api@synthetic.bankops.local",
                "password": "AliceSyntheticPassword123!",
            },
        )
    ).json()["access_token"]
    bob_token = (
        await api_client.post(
            "/v1/auth/login",
            json={
                "email": "bob-api@synthetic.bankops.local",
                "password": "BobSyntheticPassword123!",
            },
        )
    ).json()["access_token"]
    admin_token = (
        await api_client.post(
            "/v1/auth/login",
            json={
                "email": "admin-api@synthetic.bankops.local",
                "password": "AdminSyntheticPassword123!",
            },
        )
    ).json()["access_token"]

    alice_h = {"Authorization": f"Bearer {alice_token}"}
    bob_h = {"Authorization": f"Bearer {bob_token}"}
    admin_h = {"Authorization": f"Bearer {admin_token}"}

    # 2. Open EUR accounts
    acct_a = (
        await api_client.post("/v1/accounts", headers=alice_h, json={"currency": "EUR"})
    ).json()
    acct_b = (await api_client.post("/v1/accounts", headers=bob_h, json={"currency": "EUR"})).json()

    # 3. Missing Idempotency-Key header is rejected cleanly with correlation_id
    missing_key_resp = await api_client.post(
        "/v1/deposits",
        headers=alice_h,
        json={"account_id": acct_a["id"], "amount": "200.00", "currency": "EUR"},
    )
    assert missing_key_resp.status_code == 400
    assert "correlation_id" in missing_key_resp.json()["error"]

    # 4. Deposit 200.00 EUR into Alice's account
    dep_resp = await api_client.post(
        "/v1/deposits",
        headers={**alice_h, "Idempotency-Key": "api-dep-1"},
        json={"account_id": acct_a["id"], "amount": "200.00", "currency": "EUR"},
    )
    assert dep_resp.status_code == 201
    assert dep_resp.headers["X-BankOps-Simulator"] == "educational-only"

    # 5. Transfer 60.25 EUR Alice -> Bob, then replay with same Idempotency-Key
    trf_payload = {
        "source_account_id": acct_a["id"],
        "destination_account_id": acct_b["id"],
        "amount": "60.25",
        "currency": "EUR",
        "reference": "API Contract Test",
    }
    trf_1 = await api_client.post(
        "/v1/transfers",
        headers={**alice_h, "Idempotency-Key": "api-trf-1"},
        json=trf_payload,
    )
    assert trf_1.status_code == 201
    assert "X-Idempotency-Replayed" not in trf_1.headers

    trf_2 = await api_client.post(
        "/v1/transfers",
        headers={**alice_h, "Idempotency-Key": "api-trf-1"},
        json=trf_payload,
    )
    assert trf_2.status_code == 201
    assert trf_2.headers["X-Idempotency-Replayed"] == "true"
    assert trf_2.json() == trf_1.json()

    # 6. Check primary balance & paginated transfer history
    bal_a = await api_client.get(f"/v1/accounts/{acct_a['id']}/balance", headers=alice_h)
    assert bal_a.status_code == 200
    assert bal_a.json()["balance"] == "139.75"
    assert bal_a.json()["consistency"] == "strong"

    hist_a = await api_client.get(
        f"/v1/accounts/{acct_a['id']}/transfers?limit=1&offset=0", headers=alice_h
    )
    assert hist_a.status_code == 200
    assert len(hist_a.json()) == 1

    # 7. Security: IDOR check (Bob cannot view Alice's account/balance -> neutral 404)
    idor_acct = await api_client.get(f"/v1/accounts/{acct_a['id']}", headers=bob_h)
    assert idor_acct.status_code == 404
    idor_bal = await api_client.get(f"/v1/accounts/{acct_a['id']}/balance", headers=bob_h)
    assert idor_bal.status_code == 404

    # 8. Security: RBAC check (Customer cannot access admin endpoints -> 403)
    rbac_reconcile = await api_client.get("/v1/admin/reconciliation", headers=alice_h)
    assert rbac_reconcile.status_code == 403
    rbac_status = await api_client.patch(
        f"/v1/accounts/{acct_a['id']}/status",
        headers=alice_h,
        json={"status": "FROZEN"},
    )
    assert rbac_status.status_code == 403

    # 9. Admin reconciliation confirms global balance
    rec_resp = await api_client.get("/v1/admin/reconciliation", headers=admin_h)
    assert rec_resp.status_code == 200
    assert rec_resp.json()["is_balanced"] is True
    assert rec_resp.json()["discrepancy_count"] == 0
