"""SRE MCP tools backed by versioned SLOs, Grafana alert rules, and service dependency map."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from mcp_server.security import McpAuditLogger, assert_no_pii_in_payload

REPO_ROOT = Path(__file__).resolve().parents[2]


def get_slo_status_data(audit: McpAuditLogger, repo_root: Path = REPO_ROOT) -> dict[str, Any]:
    """Return versioned SLI/SLO definitions and absolute accounting invariants."""
    slo_path = repo_root / "observability" / "slo" / "slos.yaml"
    data: dict[str, Any] = yaml.safe_load(slo_path.read_text(encoding="utf-8"))
    result = {
        "service": data.get("service", "bankops-ai-api"),
        "window": data.get("window", "30d"),
        "invariants": data.get("invariants", []),
        "slos": data.get("slos", []),
    }
    assert_no_pii_in_payload(result)
    audit.record(
        primitive="tool",
        name="get_slo_status",
        status="ALLOWED",
        reason="Read versioned SLO specification.",
    )
    return result


def get_active_alert_rules_data(
    audit: McpAuditLogger, repo_root: Path = REPO_ROOT
) -> dict[str, Any]:
    """Return versioned Grafana -> Slack symptomatic alert rules."""
    alerts_path = repo_root / "observability" / "alerts" / "grafana-alerts.yaml"
    data: dict[str, Any] = yaml.safe_load(alerts_path.read_text(encoding="utf-8"))
    rules = data.get("groups", [{}])[0].get("rules", [])
    summary = [
        {
            "title": r.get("title"),
            "severity": r.get("labels", {}).get("severity"),
            "route": r.get("labels", {}).get("route"),
            "runbook_url": r.get("annotations", {}).get("runbook_url"),
        }
        for r in rules
    ]
    result = {"alert_rule_count": len(summary), "rules": summary}
    assert_no_pii_in_payload(result)
    audit.record(
        primitive="tool",
        name="get_active_alert_rules",
        status="ALLOWED",
        reason="Read versioned Grafana alerting rules.",
    )
    return result


def get_service_dependencies_data(audit: McpAuditLogger) -> dict[str, Any]:
    """Return BankOps AI hybrid dependency topology with CAP & SPOF annotations (ADR-005/008)."""
    result: dict[str, Any] = {
        "topology": "hybrid-3-zone",
        "services": [
            {
                "name": "contabo-caddy-edge",
                "vpn_ip": "10.20.0.1",
                "critical_path": True,
                "spof": True,
                "depends_on": ["aws-k3s-bankops-api"],
            },
            {
                "name": "aws-k3s-bankops-api",
                "vpn_ip": "10.20.0.2",
                "critical_path": True,
                "spof": True,
                "cap_policy": "CP-strong-consistency-for-ledger",
                "depends_on": ["postgresql-primary", "redis-non-authoritative"],
            },
            {
                "name": "postgresql-primary",
                "vpn_ip": "10.20.0.2",
                "critical_path": True,
                "spof": True,
                "role": "accounting-source-of-truth",
                "depends_on": [],
            },
            {
                "name": "homelab-minio-analytics",
                "vpn_ip": "10.20.0.3",
                "critical_path": False,
                "spof": False,
                "cap_policy": "AP-decoupled-never-blocks-transfers",
                "depends_on": [],
            },
        ],
    }
    assert_no_pii_in_payload(result)
    audit.record(
        primitive="tool",
        name="get_service_dependencies",
        status="ALLOWED",
        reason="Read BankOps AI service dependency topology.",
    )
    return result
