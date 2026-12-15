"""FastAPI dependencies for authentication, RBAC, and Idempotency-Key header."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Annotated

from fastapi import Depends, Header
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.errors import AuthenticationError, AuthorizationError, BankOpsError
from app.core.security import TokenClaims, UserRole, decode_access_token

_bearer_scheme = HTTPBearer(auto_error=False)


async def get_current_claims(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer_scheme)],
) -> TokenClaims:
    """Validate Bearer JWT token and return typed claims."""
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise AuthenticationError("Missing Bearer authentication token.")
    return decode_access_token(credentials.credentials)


def require_roles(
    *allowed: UserRole,
) -> Callable[[TokenClaims], Awaitable[TokenClaims]]:
    """Dependency factory enforcing RBAC role membership."""

    async def _check(claims: Annotated[TokenClaims, Depends(get_current_claims)]) -> TokenClaims:
        if claims.role not in allowed:
            raise AuthorizationError("Insufficient permissions for this operation.")
        return claims

    return _check


async def require_idempotency_key(
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> str:
    """Enforce mandatory non-empty Idempotency-Key header on mutative financial commands."""
    if idempotency_key is None or not idempotency_key.strip():
        raise BankOpsError("Missing required Idempotency-Key header.")
    cleaned = idempotency_key.strip()
    if len(cleaned) > 128:
        raise BankOpsError("Idempotency-Key header exceeds maximum length of 128 characters.")
    return cleaned
