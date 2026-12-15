"""Security and contract tests for BankOps MCP Server (strictly read-only, ADR-010)."""

from __future__ import annotations

from typing import Any

import pytest

from mcp_server.prompts.incident_investigation import build_incident_investigation_prompt
from mcp_server.resources.knowledge import (
    list_adrs,
    list_runbooks,
    read_adr_safe,
    read_runbook_safe,
)
from mcp_server.security import (
    MCP_READ_ONLY_TOOLS,
    McpAuditLogger,
    McpSecurityPolicyError,
    assert_no_pii_in_payload,
)
from mcp_server.server import create_mcp_server
from mcp_server.tools.banking import run_banking_tool
from mcp_server.tools.sre import (
    get_active_alert_rules_data,
    get_service_dependencies_data,
    get_slo_status_data,
)


class _FakeBankingProvider:
    async def ledger_integrity(self) -> dict[str, Any]:
        return {
            "is_balanced": True,
            "accounts_checked": 42,
            "discrepancy_count": 0,
            "unbalanced_currencies": [],
        }

    async def outbox_health(self) -> dict[str, Any]:
        return {
            "pending_count": 0,
            "published_count": 120,
            "dead_letter_open_count": 0,
            "oldest_pending_age_seconds": 0.0,
        }

    async def cqrs_projection_lag(self) -> dict[str, Any]:
        return {
            "projections_count": 42,
            "pending_outbox_events": 0,
            "estimated_lag_seconds": 0.0,
            "is_stale": False,
        }


class _LeakyBankingProvider(_FakeBankingProvider):
    async def ledger_integrity(self) -> dict[str, Any]:
        return {"is_balanced": True, "email": "alice@synthetic.bankops.local"}


@pytest.mark.unit
@pytest.mark.security
async def test_mcp_server_registers_only_allowlisted_readonly_tools() -> None:
    mcp, _audit = create_mcp_server(banking_provider=_FakeBankingProvider())
    tools = await mcp.list_tools()
    tool_names = {t.name for t in tools}

    assert tool_names == MCP_READ_ONLY_TOOLS
    forbidden_verbs = ("delete", "create", "update", "transfer", "restart", "exec", "shell", "drop")
    for name in tool_names:
        assert not any(verb in name.lower() for verb in forbidden_verbs)


@pytest.mark.unit
@pytest.mark.security
async def test_mcp_banking_tools_return_aggregates_and_block_pii_leakage() -> None:
    audit = McpAuditLogger()
    provider = _FakeBankingProvider()

    ledger = await run_banking_tool("get_ledger_integrity_status", provider, audit)
    outbox = await run_banking_tool("get_outbox_health", provider, audit)
    lag = await run_banking_tool("get_cqrs_projection_lag", provider, audit)

    assert ledger["is_balanced"] is True
    assert outbox["dead_letter_open_count"] == 0
    assert lag["is_stale"] is False
    assert len(audit.records) == 3
    assert all(r.status == "ALLOWED" for r in audit.records)

    with pytest.raises(McpSecurityPolicyError, match="forbidden PII/secret key"):
        await run_banking_tool("get_ledger_integrity_status", _LeakyBankingProvider(), audit)

    with pytest.raises(McpSecurityPolicyError):
        assert_no_pii_in_payload({"nested": {"iban": "FR7600000000000000000000000"}})


@pytest.mark.unit
def test_mcp_sre_tools_and_prompt_work_on_versioned_repo_artifacts() -> None:
    audit = McpAuditLogger()
    slos = get_slo_status_data(audit)
    alerts = get_active_alert_rules_data(audit)
    deps = get_service_dependencies_data(audit)

    assert slos["service"] == "bankops-ai-api"
    assert alerts["alert_rule_count"] >= 5
    assert deps["topology"] == "hybrid-3-zone"
    assert any(
        s["name"] == "homelab-minio-analytics" and s["critical_path"] is False
        for s in deps["services"]
    )

    prompt = build_incident_investigation_prompt("BankOpsHighTransferLatencyP95", "warning")
    assert "STRICTLY READ-ONLY" in prompt
    assert "UNTRUSTED DATA" in prompt
    assert "get_ledger_integrity_status" in prompt


@pytest.mark.unit
@pytest.mark.security
@pytest.mark.parametrize(
    "bad_path",
    [
        "../../.env",
        "../audit-report.md",
        "/etc/passwd",
        "..\\..\\pyproject.toml",
        "nonexistent.md",
    ],
)
def test_mcp_knowledge_resources_block_path_traversal_and_log_denied(bad_path: str) -> None:
    audit = McpAuditLogger()
    with pytest.raises(McpSecurityPolicyError):
        read_runbook_safe(bad_path, audit=audit)

    assert len(audit.records) == 1
    assert audit.records[0].status == "DENIED"


@pytest.mark.unit
def test_mcp_knowledge_resources_list_and_read_valid_runbooks_and_adrs() -> None:
    audit = McpAuditLogger()
    runbooks = list_runbooks()
    adrs = list_adrs()

    assert "RB-001-high-latency-or-db-contention.md" in runbooks
    assert "ADR-010-bankops-mcp-server-readonly.md" in adrs

    rb_text = read_runbook_safe("RB-003-accounting-reconciliation-discrepancy.md", audit=audit)
    adr_text = read_adr_safe("ADR-010-bankops-mcp-server-readonly.md", audit=audit)
    assert "SEV-1" in rb_text
    assert "ADR-010" in adr_text
    assert all(r.status == "ALLOWED" for r in audit.records)
