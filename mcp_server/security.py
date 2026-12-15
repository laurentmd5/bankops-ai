"""MCP Security Layer: read-only allowlist, path-traversal confinement, PII guard, audit log."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

MCP_READ_ONLY_TOOLS: frozenset[str] = frozenset(
    {
        "get_ledger_integrity_status",
        "get_outbox_health",
        "get_cqrs_projection_lag",
        "get_slo_status",
        "get_active_alert_rules",
        "get_service_dependencies",
    }
)

FORBIDDEN_PII_KEYS: frozenset[str] = frozenset(
    {
        "email",
        "password",
        "password_hash",
        "iban",
        "account_number",
        "full_name",
        "token",
        "access_token",
        "secret",
        "authorization",
        "api_key",
    }
)


class McpSecurityPolicyError(PermissionError):
    """Raised when an MCP request violates read-only, path-confinement, or anti-PII policy."""


@dataclass(frozen=True)
class McpAuditRecord:
    """Append-only audit record for every MCP tool or resource access."""

    timestamp: str
    primitive: str  # tool | resource | prompt
    name: str
    status: str  # ALLOWED | DENIED
    reason: str
    metadata: dict[str, Any] = field(default_factory=dict)


class McpAuditLogger:
    """In-memory audit log for MCP server calls (exportable to structured JSON logs)."""

    def __init__(self) -> None:
        self._records: list[McpAuditRecord] = []

    @property
    def records(self) -> tuple[McpAuditRecord, ...]:
        return tuple(self._records)

    def record(
        self,
        *,
        primitive: str,
        name: str,
        status: str,
        reason: str,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        self._records.append(
            McpAuditRecord(
                timestamp=datetime.now(UTC).isoformat(),
                primitive=primitive,
                name=name,
                status=status,
                reason=reason,
                metadata=metadata or {},
            )
        )


def safe_resolve_under(
    base_dir: Path,
    filename: str,
    *,
    audit: McpAuditLogger | None = None,
    resource_name: str = "knowledge_resource",
) -> Path:
    """Confine file reads strictly inside base_dir to prevent path traversal (e.g. ../../.env)."""
    if not filename or "/" in filename or "\\" in filename or ".." in filename:
        if audit is not None:
            audit.record(
                primitive="resource",
                name=resource_name,
                status="DENIED",
                reason="Path traversal characters detected.",
                metadata={"requested": filename},
            )
        raise McpSecurityPolicyError(f"Forbidden path requested: '{filename}'.")

    resolved_base = base_dir.resolve()
    candidate = (resolved_base / filename).resolve()
    if resolved_base not in candidate.parents or not candidate.is_file():
        if audit is not None:
            audit.record(
                primitive="resource",
                name=resource_name,
                status="DENIED",
                reason="Resolved path escapes allowed directory or does not exist.",
                metadata={"requested": filename},
            )
        raise McpSecurityPolicyError(f"Resource '{filename}' is outside allowed scope or missing.")

    if audit is not None:
        audit.record(
            primitive="resource",
            name=resource_name,
            status="ALLOWED",
            reason="Confined read-only knowledge resource.",
            metadata={"filename": filename},
        )
    return candidate


def assert_no_pii_in_payload(payload: Any) -> None:
    """Recursively verify that no PII or secret keys exist in an MCP response payload."""
    if isinstance(payload, dict):
        for key, value in payload.items():
            if str(key).lower() in FORBIDDEN_PII_KEYS:
                raise McpSecurityPolicyError(
                    f"MCP response blocked: forbidden PII/secret key '{key}' detected."
                )
            assert_no_pii_in_payload(value)
    elif isinstance(payload, (list, tuple)):
        for item in payload:
            assert_no_pii_in_payload(item)
