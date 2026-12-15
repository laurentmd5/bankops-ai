"""Append-only audit logging service."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.models import AuditLog
from app.core.logging import get_correlation_id, redact_dict


def record_audit_log(
    session: AsyncSession,
    *,
    actor_id: UUID | None,
    action: str,
    entity_type: str,
    entity_id: str | UUID,
    details: dict[str, Any] | None = None,
) -> AuditLog:
    """Append an immutable audit log record to the active SQLAlchemy session."""
    entry = AuditLog(
        actor_id=actor_id,
        action=action,
        entity_type=entity_type,
        entity_id=str(entity_id),
        correlation_id=get_correlation_id(),
        details=redact_dict(details or {}),
    )
    session.add(entry)
    return entry
