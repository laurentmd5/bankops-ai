"""Confined read-only Knowledge Resources (Runbooks & ADRs) with path-traversal protection."""

from __future__ import annotations

from pathlib import Path

from mcp_server.security import McpAuditLogger, safe_resolve_under

REPO_ROOT = Path(__file__).resolve().parents[2]


def list_runbooks(repo_root: Path = REPO_ROOT) -> list[str]:
    """List available SRE runbook filenames."""
    runbooks_dir = repo_root / "docs" / "runbooks"
    return sorted(p.name for p in runbooks_dir.glob("*.md") if p.is_file())


def read_runbook_safe(
    filename: str,
    *,
    audit: McpAuditLogger,
    repo_root: Path = REPO_ROOT,
) -> str:
    """Read a runbook strictly confined under docs/runbooks/."""
    target = safe_resolve_under(
        repo_root / "docs" / "runbooks",
        filename,
        audit=audit,
        resource_name=f"runbook:{filename}",
    )
    return target.read_text(encoding="utf-8")


def list_adrs(repo_root: Path = REPO_ROOT) -> list[str]:
    """List available ADR markdown filenames."""
    adr_dir = repo_root / "docs" / "adr"
    return sorted(p.name for p in adr_dir.glob("*.md") if p.is_file())


def read_adr_safe(
    filename: str,
    *,
    audit: McpAuditLogger,
    repo_root: Path = REPO_ROOT,
) -> str:
    """Read an ADR strictly confined under docs/adr/."""
    target = safe_resolve_under(
        repo_root / "docs" / "adr",
        filename,
        audit=audit,
        resource_name=f"adr:{filename}",
    )
    return target.read_text(encoding="utf-8")
