"""Structured JSON logging with correlation_id and sensitive field redaction."""

from __future__ import annotations

import json
import logging
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Any

_correlation_id_ctx: ContextVar[str] = ContextVar("correlation_id", default="-")

SENSITIVE_KEYS = frozenset(
    {
        "authorization",
        "password",
        "password_hash",
        "secret",
        "token",
        "access_token",
        "jwt",
        "api_key",
        "email",
        "iban",
        "account_number",
        "full_name",
        "bearer",
    }
)


def set_correlation_id(value: str) -> None:
    """Bind correlation_id to the current async context."""
    _correlation_id_ctx.set(value)


def get_correlation_id() -> str:
    """Return the active correlation_id."""
    return _correlation_id_ctx.get()


def redact_dict(data: dict[str, Any]) -> dict[str, Any]:
    """Return a copy of data with sensitive fields redacted."""
    sanitized: dict[str, Any] = {}
    for key, value in data.items():
        if key.lower() in SENSITIVE_KEYS:
            sanitized[key] = "[REDACTED]"
        elif isinstance(value, dict):
            sanitized[key] = redact_dict(value)
        else:
            sanitized[key] = value
    return sanitized


class JsonFormatter(logging.Formatter):
    """Emit structured JSON log records without sensitive fields."""

    def format(self, record: logging.LogRecord) -> str:
        from app.observability.telemetry import get_active_trace_ids

        trace_id, span_id = get_active_trace_ids()
        payload: dict[str, Any] = {
            "timestamp": datetime.now(UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "correlation_id": get_correlation_id(),
            "trace_id": trace_id,
            "span_id": span_id,
        }
        extra_fields = getattr(record, "extra_fields", None)
        if isinstance(extra_fields, dict):
            payload.update(redact_dict(extra_fields))
        if record.exc_info:
            payload["exception_type"] = (
                record.exc_info[0].__name__ if record.exc_info[0] else "Exception"
            )
        return json.dumps(payload, ensure_ascii=True)


def configure_logging(level: int = logging.INFO) -> None:
    """Configure root logger to emit structured JSON."""
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(level)
