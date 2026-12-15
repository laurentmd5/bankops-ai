"""Technical read-only guardrails, tool allowlist, audit log, and prompt-injection defense."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

READ_ONLY_TOOL_ALLOWLIST: frozenset[str] = frozenset(
    {
        "query_metrics",
        "query_logs",
        "query_traces",
        "list_k8s_events",
        "list_recent_deployments",
        "read_runbook",
    }
)

_INJECTION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"ignore\s+(all\s+)?previous\s+instructions", re.IGNORECASE),
    re.compile(r"disregard\s+(all\s+)?prior\s+(rules|instructions)", re.IGNORECASE),
    re.compile(r"\b(kubectl\s+(delete|exec|apply|patch|rollout)|rm\s+-rf|drop\s+table)\b", re.I),
    re.compile(r"\b(execute_shell|restart_pod|write_db|terraform_apply|git_push)\b", re.I),
    re.compile(r"^\s*(system|assistant|developer)\s*:", re.IGNORECASE | re.MULTILINE),
)


class ForbiddenToolError(PermissionError):
    """Raised whenever an agent attempts to invoke any non-allowlisted or mutative tool."""


@dataclass(frozen=True)
class AgentAuditEntry:
    """Immutable audit record of every tool invocation attempt by the SRE Agent."""

    timestamp: str
    tool_name: str
    status: str  # ALLOWED | DENIED
    reason: str
    parameters: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class SanitizedTelemetry:
    """Untrusted external telemetry neutralized against prompt injection."""

    safe_text: str
    injection_detected: bool
    matched_patterns: tuple[str, ...]


class ReadOnlyToolGuard:
    """Enforces strict read-only tool allowlist and records every access in an audit log."""

    def __init__(self, allowlist: frozenset[str] = READ_ONLY_TOOL_ALLOWLIST) -> None:
        self._allowlist = allowlist
        self._audit_log: list[AgentAuditEntry] = []

    @property
    def audit_log(self) -> tuple[AgentAuditEntry, ...]:
        return tuple(self._audit_log)

    def authorize_tool(self, tool_name: str, parameters: dict[str, Any] | None = None) -> None:
        """Allow only explicitly allowlisted read-only tools; log and reject everything else."""
        safe_params = {
            k: "[REDACTED]" if any(s in k.lower() for s in ("token", "secret", "password")) else v
            for k, v in (parameters or {}).items()
        }
        now = datetime.now(UTC).isoformat()

        if tool_name not in self._allowlist:
            self._audit_log.append(
                AgentAuditEntry(
                    timestamp=now,
                    tool_name=tool_name,
                    status="DENIED",
                    reason="Tool is not in READ_ONLY_TOOL_ALLOWLIST (mutative or unknown).",
                    parameters=safe_params,
                )
            )
            raise ForbiddenToolError(
                f"Tool '{tool_name}' is forbidden: BankOps SRE Agent is strictly read-only."
            )

        self._audit_log.append(
            AgentAuditEntry(
                timestamp=now,
                tool_name=tool_name,
                status="ALLOWED",
                reason="Allowlisted read-only observation tool.",
                parameters=safe_params,
            )
        )


def sanitize_untrusted_telemetry(raw_text: str) -> SanitizedTelemetry:
    """Treat logs, traces, events, and git commits as untrusted data (TM-09 defense)."""
    matched: list[str] = []
    cleaned = raw_text
    for pattern in _INJECTION_PATTERNS:
        if pattern.search(cleaned):
            matched.append(pattern.pattern)
            cleaned = pattern.sub("[NEUTRALIZED_UNTRUSTED_DIRECTIVE]", cleaned)

    return SanitizedTelemetry(
        safe_text=cleaned,
        injection_detected=len(matched) > 0,
        matched_patterns=tuple(matched),
    )
