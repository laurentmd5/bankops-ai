"""BankOps MCP Server entrypoint (FastMCP — stdio local or private streamable-http)."""

from __future__ import annotations

from typing import Any

from mcp.server.mcpserver import MCPServer

from app.core.database import get_session_factory
from mcp_server.prompts.incident_investigation import build_incident_investigation_prompt
from mcp_server.resources.knowledge import (
    list_adrs,
    list_runbooks,
    read_adr_safe,
    read_runbook_safe,
)
from mcp_server.security import McpAuditLogger
from mcp_server.tools.banking import (
    BankingDiagnosticsProvider,
    PostgresBankingDiagnosticsProvider,
    run_banking_tool,
)
from mcp_server.tools.sre import (
    get_active_alert_rules_data,
    get_service_dependencies_data,
    get_slo_status_data,
)


def create_mcp_server(
    *,
    banking_provider: BankingDiagnosticsProvider | None = None,
    audit_logger: McpAuditLogger | None = None,
) -> tuple[MCPServer, McpAuditLogger]:
    """Build and wire the strictly read-only BankOps MCP Server."""
    audit = audit_logger or McpAuditLogger()
    provider = banking_provider or PostgresBankingDiagnosticsProvider(get_session_factory())

    mcp = MCPServer(
        name="bankops-mcp-server",
        instructions=(
            "BankOps AI strictly read-only MCP gateway. Exposes aggregated fintech health, "
            "SLO/alert metadata, service topology, and confined runbook/ADR resources. "
            "No PII, no mutative operations."
        ),
    )

    @mcp.tool()
    async def get_ledger_integrity_status() -> dict[str, Any]:
        """Return aggregated double-entry ledger reconciliation status (zero PII)."""
        return await run_banking_tool("get_ledger_integrity_status", provider, audit)

    @mcp.tool()
    async def get_outbox_health() -> dict[str, Any]:
        """Return Transactional Outbox backlog, oldest pending age, and open DLQ count."""
        return await run_banking_tool("get_outbox_health", provider, audit)

    @mcp.tool()
    async def get_cqrs_projection_lag() -> dict[str, Any]:
        """Return CQRS statement projection count, staleness flag, and estimated lag."""
        return await run_banking_tool("get_cqrs_projection_lag", provider, audit)

    @mcp.tool()
    def get_slo_status() -> dict[str, Any]:
        """Return versioned BankOps AI SLI/SLO targets and 100% accounting invariants."""
        return get_slo_status_data(audit)

    @mcp.tool()
    def get_active_alert_rules() -> dict[str, Any]:
        """Return versioned Grafana -> Slack symptomatic alerting rules."""
        return get_active_alert_rules_data(audit)

    @mcp.tool()
    def get_service_dependencies() -> dict[str, Any]:
        """Return hybrid topology dependencies with CAP policies and SPOF flags."""
        return get_service_dependencies_data(audit)

    @mcp.resource("bankops://runbooks/index")
    def runbooks_index() -> str:
        """List available SRE runbooks."""
        return "\n".join(list_runbooks())

    @mcp.resource("bankops://runbooks/{filename}")
    def runbook_content(filename: str) -> str:
        """Read a specific SRE runbook (confined strictly under docs/runbooks/)."""
        return read_runbook_safe(filename, audit=audit)

    @mcp.resource("bankops://adr/index")
    def adr_index() -> str:
        """List available Architecture Decision Records (ADRs)."""
        return "\n".join(list_adrs())

    @mcp.resource("bankops://adr/{filename}")
    def adr_content(filename: str) -> str:
        """Read a specific ADR (confined strictly under docs/adr/)."""
        return read_adr_safe(filename, audit=audit)

    @mcp.prompt()
    def incident_investigation(alert_name: str, severity: str = "warning") -> str:
        """Standardized read-only SRE incident investigation prompt."""
        return build_incident_investigation_prompt(alert_name=alert_name, severity=severity)

    return mcp, audit


def main() -> None:
    """Run BankOps MCP Server over stdio (local/agent subprocess mode)."""
    server, _ = create_mcp_server()
    server.run(transport="stdio")


if __name__ == "__main__":
    main()
