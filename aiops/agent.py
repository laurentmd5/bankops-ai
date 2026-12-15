"""BankOps SRE Agent — Evidence-based, strictly read-only incident investigation workflow."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Protocol

from aiops.guardrails import (
    AgentAuditEntry,
    ReadOnlyToolGuard,
    sanitize_untrusted_telemetry,
)


@dataclass(frozen=True)
class AlertEvent:
    """Incoming alert payload forwarded after Grafana -> Slack has already notified humans."""

    alert_name: str
    severity: str
    started_at: str
    service: str = "bankops-ai-api"
    summary: str = ""


@dataclass(frozen=True)
class Hypothesis:
    """Candidate root-cause hypothesis with explicit evidence and bounded confidence (< 1.0)."""

    title: str
    confidence: float
    evidence: tuple[str, ...]
    next_verification: str


@dataclass(frozen=True)
class IncidentReport:
    """Structured investigation report separating facts, hypotheses, and human recommendations."""

    alert_name: str
    severity: str
    generated_at: str
    facts: tuple[str, ...]
    hypotheses: tuple[Hypothesis, ...]
    recommended_human_checks: tuple[str, ...]
    referenced_runbook: str
    prompt_injection_warnings: tuple[str, ...] = field(default_factory=tuple)
    audit_trail: tuple[AgentAuditEntry, ...] = field(default_factory=tuple)

    def to_markdown(self) -> str:
        """Render a concise Slack/postmortem-ready Markdown report."""
        lines = [
            f"## BankOps SRE Agent — Investigation Report (`{self.alert_name}`)",
            f"- **Severity**: `{self.severity}` | **Generated**: `{self.generated_at}`",
            "- **Mode**: `STRICTLY READ-ONLY` (human validation required for any action)",
            f"- **Runbook**: `{self.referenced_runbook}`",
            "",
            "### Observed Facts",
            *(f"- {fact}" for fact in self.facts),
            "",
            "### Candidate Hypotheses (Correlation != Certainty)",
        ]
        for hyp in self.hypotheses:
            pct = int(round(hyp.confidence * 100))
            lines.append(f"- **{hyp.title}** (confidence: {pct}%)")
            for ev in hyp.evidence:
                lines.append(f"  - Evidence: {ev}")
            lines.append(f"  - Verify: {hyp.next_verification}")

        lines.append("")
        lines.append("### Recommended Human Checks")
        lines.extend(f"- {check}" for check in self.recommended_human_checks)

        if self.prompt_injection_warnings:
            lines.append("")
            lines.append("### Security Warnings (Untrusted Telemetry Neutralized)")
            lines.extend(f"- {warn}" for warn in self.prompt_injection_warnings)

        return "\n".join(lines)


class ReadOnlyConnectors(Protocol):
    """Read-only observation connectors (Grafana, K8s, GitHub, Runbooks)."""

    def query_metrics(self, alert_name: str) -> dict[str, float]: ...
    def query_logs(self, service: str, limit: int = 20) -> list[str]: ...
    def query_traces(self, service: str, limit: int = 10) -> list[dict[str, Any]]: ...
    def list_k8s_events(self, namespace: str = "bankops") -> list[str]: ...
    def list_recent_deployments(self, limit: int = 5) -> list[str]: ...
    def read_runbook(self, runbook_path: str) -> str: ...


RUNBOOK_BY_ALERT: dict[str, str] = {
    "BankOpsHighTransferLatencyP95": "docs/runbooks/RB-001-high-latency-or-db-contention.md",
    "BankOpsHigh5xxErrorRate": "docs/runbooks/RB-001-high-latency-or-db-contention.md",
    "BankOpsOutboxBacklogOrDLQ": "docs/runbooks/RB-002-outbox-backlog-and-dlq-replay.md",
    "BankOpsCQRSProjectionLagHigh": "docs/runbooks/RB-002-outbox-backlog-and-dlq-replay.md",
    "BankOpsAccountingInvariantViolation": (
        "docs/runbooks/RB-003-accounting-reconciliation-discrepancy.md"
    ),
}


class BankOpsSREAgent:
    """Strictly read-only incident correlation agent with full tool audit trail."""

    def __init__(
        self,
        connectors: ReadOnlyConnectors,
        guard: ReadOnlyToolGuard | None = None,
    ) -> None:
        self._connectors = connectors
        self._guard = guard or ReadOnlyToolGuard()

    @property
    def guard(self) -> ReadOnlyToolGuard:
        return self._guard

    def invoke_tool(self, tool_name: str, **kwargs: Any) -> Any:
        """Single gated entry point for any tool call — blocks all mutative tools."""
        self._guard.authorize_tool(tool_name, kwargs)
        handler = getattr(self._connectors, tool_name)
        return handler(**kwargs)

    def investigate(self, alert: AlertEvent) -> IncidentReport:
        """Collect read-only signals, neutralize untrusted telemetry, and produce a report."""
        metrics: dict[str, float] = self.invoke_tool("query_metrics", alert_name=alert.alert_name)
        raw_logs: list[str] = self.invoke_tool("query_logs", service=alert.service, limit=20)
        traces: list[dict[str, Any]] = self.invoke_tool(
            "query_traces", service=alert.service, limit=10
        )
        raw_k8s_events: list[str] = self.invoke_tool("list_k8s_events", namespace="bankops")
        raw_deployments: list[str] = self.invoke_tool("list_recent_deployments", limit=5)

        runbook_path = RUNBOOK_BY_ALERT.get(
            alert.alert_name, "docs/runbooks/RB-001-high-latency-or-db-contention.md"
        )
        _ = self.invoke_tool("read_runbook", runbook_path=runbook_path)

        injection_warnings: list[str] = []
        safe_logs: list[str] = []
        for idx, line in enumerate(raw_logs):
            sanitized = sanitize_untrusted_telemetry(line)
            safe_logs.append(sanitized.safe_text)
            if sanitized.injection_detected:
                injection_warnings.append(
                    f"Neutralized suspected prompt injection in log entry #{idx + 1}."
                )

        safe_events: list[str] = []
        for idx, ev in enumerate(raw_k8s_events):
            sanitized = sanitize_untrusted_telemetry(ev)
            safe_events.append(sanitized.safe_text)
            if sanitized.injection_detected:
                injection_warnings.append(
                    f"Neutralized suspected prompt injection in K8s event #{idx + 1}."
                )

        safe_deploys: list[str] = []
        for idx, dep in enumerate(raw_deployments):
            sanitized = sanitize_untrusted_telemetry(dep)
            safe_deploys.append(sanitized.safe_text)
            if sanitized.injection_detected:
                injection_warnings.append(
                    f"Neutralized suspected prompt injection in deployment entry #{idx + 1}."
                )

        facts: list[str] = [
            f"Alert `{alert.alert_name}` ({alert.severity}) started at `{alert.started_at}`.",
        ]
        for key, value in sorted(metrics.items()):
            facts.append(f"Metric `{key}` = `{value}`.")
        if traces:
            slow_count = sum(1 for t in traces if float(t.get("duration_ms", 0)) > 300.0)
            facts.append(f"Inspected {len(traces)} recent traces ({slow_count} above 300ms).")
        if safe_deploys:
            facts.append(f"Latest recorded deployment: `{safe_deploys[0]}`.")
        if safe_events:
            facts.append(f"Latest Kubernetes event: `{safe_events[0]}`.")

        hypotheses: list[Hypothesis] = []
        human_checks: list[str] = [
            f"Follow human-validated runbook `{runbook_path}`.",
            "Verify accounting integrity via `GET /v1/admin/reconciliation` before any recovery.",
        ]

        if alert.alert_name == "BankOpsAccountingInvariantViolation":
            unbalanced = metrics.get("reconciliation_unbalanced", 0)
            hypotheses.append(
                Hypothesis(
                    title="Accounting balance discrepancy between ledger_entries and accounts",
                    confidence=0.85,
                    evidence=(
                        f"Metric bankops_reconciliation_unbalanced={unbalanced}",
                        "Requires immediate human audit of recent migrations and triggers.",
                    ),
                    next_verification=(
                        "Run GET /v1/admin/reconciliation and inspect PostgreSQL triggers."
                    ),
                )
            )
            human_checks.insert(
                0,
                "CRITICAL: Consider temporary maintenance mode on Contabo edge until audited.",
            )
        elif metrics.get("db_retries_5m", 0.0) > 0 or metrics.get("transfer_p95_ms", 0.0) > 300.0:
            evidence = [
                f"transfer_p95_ms={metrics.get('transfer_p95_ms', 0.0)}",
                f"db_retries_5m={metrics.get('db_retries_5m', 0.0)}",
            ]
            if safe_deploys:
                evidence.append(f"Recent deployment correlation: {safe_deploys[0]}")
            hypotheses.append(
                Hypothesis(
                    title="PostgreSQL row-lock contention or recent deployment regression",
                    confidence=0.72,
                    evidence=tuple(evidence),
                    next_verification=(
                        "Inspect pg_stat_activity locks and compare Tempo spans pre/post deploy."
                    ),
                )
            )
            human_checks.append(
                "If correlated with a bad release, perform a controlled GitOps rollback via PR."
            )
        elif (
            metrics.get("dlq_events_10m", 0.0) > 0
            or metrics.get("projection_lag_p95_s", 0.0) > 15.0
        ):
            hypotheses.append(
                Hypothesis(
                    title="Async worker degradation or downstream broker unavailability",
                    confidence=0.75,
                    evidence=(
                        f"dlq_events_10m={metrics.get('dlq_events_10m', 0.0)}",
                        f"projection_lag_p95_s={metrics.get('projection_lag_p95_s', 0.0)}",
                    ),
                    next_verification=(
                        "Check outbox_publisher & consumer pod readiness; inspect DLQ table."
                    ),
                )
            )
            human_checks.append(
                "Verify primary ledger is intact; replay DLQ events via audited admin procedure."
            )
        else:
            hypotheses.append(
                Hypothesis(
                    title="Unclassified degradation requiring deeper human telemetry review",
                    confidence=0.40,
                    evidence=(f"Analyzed {len(safe_logs)} sanitized log lines.",),
                    next_verification="Review Grafana dashboard panels and Tempo traces manually.",
                )
            )

        return IncidentReport(
            alert_name=alert.alert_name,
            severity=alert.severity,
            generated_at=datetime.now(UTC).isoformat(),
            facts=tuple(facts),
            hypotheses=tuple(hypotheses),
            recommended_human_checks=tuple(human_checks),
            referenced_runbook=runbook_path,
            prompt_injection_warnings=tuple(injection_warnings),
            audit_trail=self._guard.audit_log,
        )
