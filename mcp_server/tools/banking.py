"""Banking Domain MCP tools — strictly read-only, aggregated indicators, ZERO PII (ADR-010)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Protocol

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.ledger.service import reconcile_ledger
from app.notifications.models import DeadLetterEvent
from app.read_models.models import AccountStatementProjection
from app.transfers.models import OutboxEvent, OutboxStatus
from mcp_server.security import McpAuditLogger, assert_no_pii_in_payload


class BankingDiagnosticsProvider(Protocol):
    """Read-only provider returning aggregated banking health indicators."""

    async def ledger_integrity(self) -> dict[str, Any]: ...
    async def outbox_health(self) -> dict[str, Any]: ...
    async def cqrs_projection_lag(self) -> dict[str, Any]: ...


class PostgresBankingDiagnosticsProvider:
    """Queries PostgreSQL read-only aggregates for ledger, outbox/DLQ, and CQRS projections."""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._factory = session_factory

    async def ledger_integrity(self) -> dict[str, Any]:
        async with self._factory() as session:
            report = await reconcile_ledger(session)
            return {
                "is_balanced": report.is_balanced,
                "accounts_checked": report.accounts_checked,
                "discrepancy_count": len(report.discrepancies),
                "unbalanced_currencies": list(report.unbalanced_currencies),
                "checked_at": datetime.now(UTC).isoformat(),
            }

    async def outbox_health(self) -> dict[str, Any]:
        async with self._factory() as session:
            pending = (
                await session.execute(
                    select(func.count(OutboxEvent.id)).where(
                        OutboxEvent.status == OutboxStatus.PENDING.value
                    )
                )
            ).scalar_one()
            published = (
                await session.execute(
                    select(func.count(OutboxEvent.id)).where(
                        OutboxEvent.status == OutboxStatus.PUBLISHED.value
                    )
                )
            ).scalar_one()
            dlq_open = (
                await session.execute(
                    select(func.count(DeadLetterEvent.id)).where(
                        DeadLetterEvent.replayed_at.is_(None)
                    )
                )
            ).scalar_one()
            oldest_pending = (
                await session.execute(
                    select(func.min(OutboxEvent.created_at)).where(
                        OutboxEvent.status == OutboxStatus.PENDING.value
                    )
                )
            ).scalar_one()

            oldest_age_s = (
                max(0.0, (datetime.now(UTC) - oldest_pending).total_seconds())
                if oldest_pending is not None
                else 0.0
            )
            return {
                "pending_count": int(pending),
                "published_count": int(published),
                "dead_letter_open_count": int(dlq_open),
                "oldest_pending_age_seconds": round(oldest_age_s, 3),
                "checked_at": datetime.now(UTC).isoformat(),
            }

    async def cqrs_projection_lag(self) -> dict[str, Any]:
        async with self._factory() as session:
            proj_count = (
                await session.execute(select(func.count(AccountStatementProjection.account_id)))
            ).scalar_one()
            pending_outbox = (
                await session.execute(
                    select(func.count(OutboxEvent.id)).where(
                        OutboxEvent.status == OutboxStatus.PENDING.value
                    )
                )
            ).scalar_one()
            latest_proj = (
                await session.execute(select(func.max(AccountStatementProjection.updated_at)))
            ).scalar_one()

            lag_s = (
                max(0.0, (datetime.now(UTC) - latest_proj).total_seconds())
                if (pending_outbox > 0 and latest_proj is not None)
                else 0.0
            )
            return {
                "projections_count": int(proj_count),
                "pending_outbox_events": int(pending_outbox),
                "estimated_lag_seconds": round(lag_s, 3),
                "is_stale": pending_outbox > 0,
                "checked_at": datetime.now(UTC).isoformat(),
            }


async def run_banking_tool(
    tool_name: str,
    provider: BankingDiagnosticsProvider,
    audit: McpAuditLogger,
) -> dict[str, Any]:
    """Execute a read-only banking tool, enforce anti-PII guard, and record audit entry."""
    if tool_name == "get_ledger_integrity_status":
        result = await provider.ledger_integrity()
    elif tool_name == "get_outbox_health":
        result = await provider.outbox_health()
    elif tool_name == "get_cqrs_projection_lag":
        result = await provider.cqrs_projection_lag()
    else:
        audit.record(
            primitive="tool",
            name=tool_name,
            status="DENIED",
            reason="Unknown or non-allowlisted banking tool.",
        )
        raise PermissionError(f"Forbidden banking tool: {tool_name}")

    assert_no_pii_in_payload(result)
    audit.record(
        primitive="tool",
        name=tool_name,
        status="ALLOWED",
        reason="Aggregated read-only banking indicator returned (zero PII).",
    )
    return result
