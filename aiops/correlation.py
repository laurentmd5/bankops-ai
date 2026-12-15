"""Alert storm correlation, banking business prioritization (P0-P3), and trace call-chain RCA."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Any


class BusinessPriority(StrEnum):
    """Banking business-impact priority tiers."""

    P0_LEDGER_INTEGRITY = "P0"
    P1_TRANSFER_IMPACT = "P1"
    P2_ASYNC_DEGRADED = "P2"
    P3_NON_CRITICAL = "P3"


_PRIORITY_RANK: dict[BusinessPriority, int] = {
    BusinessPriority.P0_LEDGER_INTEGRITY: 0,
    BusinessPriority.P1_TRANSFER_IMPACT: 1,
    BusinessPriority.P2_ASYNC_DEGRADED: 2,
    BusinessPriority.P3_NON_CRITICAL: 3,
}

_IMPACT_BY_PRIORITY: dict[BusinessPriority, str] = {
    BusinessPriority.P0_LEDGER_INTEGRITY: (
        "CRITICAL: Direct threat to double-entry accounting integrity (100% invariant)."
    ),
    BusinessPriority.P1_TRANSFER_IMPACT: (
        "HIGH: Direct impact on simulated transfer success rate or P95 latency SLO."
    ),
    BusinessPriority.P2_ASYNC_DEGRADED: (
        "MEDIUM: Async notifications or CQRS projections degraded; primary ledger unaffected."
    ),
    BusinessPriority.P3_NON_CRITICAL: (
        "LOW: Non-critical service (HomeLab/analytics) degraded; zero impact on banking core."
    ),
}


def classify_business_priority(alert_name: str, service: str = "") -> BusinessPriority:
    """Classify an alert by banking business impact rather than raw technical noise."""
    lower_alert = alert_name.lower()
    lower_service = service.lower()

    if "accounting" in lower_alert or "reconciliation" in lower_alert or "ledger" in lower_alert:
        return BusinessPriority.P0_LEDGER_INTEGRITY

    if "homelab" in lower_service or "analytics" in lower_service or "homelab" in lower_alert:
        return BusinessPriority.P3_NON_CRITICAL

    if any(k in lower_alert for k in ("5xx", "latency", "transfer", "availability", "db")):
        return BusinessPriority.P1_TRANSFER_IMPACT

    if any(k in lower_alert for k in ("outbox", "dlq", "cqrs", "projection", "notification")):
        return BusinessPriority.P2_ASYNC_DEGRADED

    return BusinessPriority.P3_NON_CRITICAL


@dataclass(frozen=True)
class TraceBottleneck:
    """Deepest failing or slowest leaf span identified along a distributed call chain."""

    trace_id: str
    service: str
    operation: str
    duration_ms: float
    status: str
    call_path: tuple[str, ...]


def find_call_chain_bottleneck(traces: list[dict[str, Any]]) -> TraceBottleneck | None:
    """Traverse distributed OpenTelemetry trace trees to pinpoint the upstream root bottleneck."""
    best: TraceBottleneck | None = None
    best_score: tuple[int, float] = (-1, -1.0)

    for trace in traces:
        trace_id = str(trace.get("trace_id", "unknown"))
        spans = trace.get("spans")
        if not isinstance(spans, list) or not spans:
            continue

        by_id: dict[str, dict[str, Any]] = {
            str(s.get("span_id", idx)): s for idx, s in enumerate(spans) if isinstance(s, dict)
        }
        parent_ids = {
            str(s["parent_span_id"])
            for s in by_id.values()
            if s.get("parent_span_id") is not None
        }

        # Leaf spans represent the deepest downstream dependency calls (e.g., PostgreSQL lock/query)
        leaf_spans = [s for sid, s in by_id.items() if sid not in parent_ids] or list(
            by_id.values()
        )

        for leaf in leaf_spans:
            status = str(leaf.get("status", "OK")).upper()
            duration_ms = float(leaf.get("duration_ms", 0.0))
            is_error = 1 if status == "ERROR" else 0
            score = (is_error, duration_ms)
            if score > best_score:
                # Reconstruct root -> leaf call path
                path: list[str] = []
                cursor: dict[str, Any] | None = leaf
                visited: set[str] = set()
                while cursor is not None:
                    cid = str(cursor.get("span_id", ""))
                    if cid in visited:
                        break
                    visited.add(cid)
                    svc = str(cursor.get("service", "unknown"))
                    op = str(cursor.get("operation", "unknown"))
                    path.append(f"{svc}:{op}")
                    parent_ref = cursor.get("parent_span_id")
                    cursor = by_id.get(str(parent_ref)) if parent_ref is not None else None
                path.reverse()

                best_score = score
                best = TraceBottleneck(
                    trace_id=trace_id,
                    service=str(leaf.get("service", "unknown")),
                    operation=str(leaf.get("operation", "unknown")),
                    duration_ms=duration_ms,
                    status=status,
                    call_path=tuple(path),
                )

    return best


def priority_rank(priority: BusinessPriority) -> int:
    """Return numeric sort rank (0 = highest priority P0)."""
    return _PRIORITY_RANK[priority]


def business_impact_for(priority: BusinessPriority) -> str:
    """Return human-readable banking business impact summary for a priority tier."""
    return _IMPACT_BY_PRIORITY[priority]
