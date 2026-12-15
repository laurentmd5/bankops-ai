"""Unit tests validating SRE artifacts: SLOs, Grafana alerts, dashboards, Alloy, k6, runbooks."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.unit
@pytest.mark.observability
def test_slo_spec_declares_accounting_integrity_as_absolute_invariant() -> None:
    slo_path = REPO_ROOT / "observability" / "slo" / "slos.yaml"
    data = yaml.safe_load(slo_path.read_text(encoding="utf-8"))

    invariants = data["invariants"]
    assert any(
        inv["name"] == "accounting_double_entry_integrity" and inv["error_budget_allowed"] is False
        for inv in invariants
    )
    slo_names = {s["name"] for s in data["slos"]}
    assert {"api_availability", "transfer_latency_p95", "api_server_error_rate"}.issubset(slo_names)


@pytest.mark.unit
@pytest.mark.observability
def test_grafana_alerts_route_directly_to_slack_and_reference_existing_runbooks() -> None:
    alerts_path = REPO_ROOT / "observability" / "alerts" / "grafana-alerts.yaml"
    data = yaml.safe_load(alerts_path.read_text(encoding="utf-8"))

    rules = data["groups"][0]["rules"]
    titles = {r["title"] for r in rules}
    assert {
        "BankOpsAccountingInvariantViolation",
        "BankOpsHigh5xxErrorRate",
        "BankOpsHighTransferLatencyP95",
        "BankOpsOutboxBacklogOrDLQ",
        "BankOpsCQRSProjectionLagHigh",
    }.issubset(titles)

    for rule in rules:
        assert rule["labels"]["route"] == "slack-bankops-alerts"
        runbook_rel = rule["annotations"]["runbook_url"]
        assert (REPO_ROOT / runbook_rel).is_file(), f"Missing runbook: {runbook_rel}"


@pytest.mark.unit
@pytest.mark.observability
def test_grafana_dashboard_and_alloy_config_are_valid_and_secret_free() -> None:
    dashboard_path = REPO_ROOT / "observability" / "dashboards" / "bankops-overview.json"
    dashboard = json.loads(dashboard_path.read_text(encoding="utf-8"))
    assert dashboard["uid"] == "bankops-ai-overview"
    assert len(dashboard["panels"]) >= 6

    alloy_path = REPO_ROOT / "observability" / "alloy" / "config.alloy"
    alloy_text = alloy_path.read_text(encoding="utf-8")
    assert 'env("GRAFANA_CLOUD_OTLP_TOKEN")' in alloy_text
    assert 'key    = "authorization"' in alloy_text


@pytest.mark.unit
def test_k6_performance_suite_and_postmortem_template_exist() -> None:
    for script in ("common.js", "smoke.js", "load.js", "stress.js", "spike.js", "soak.js"):
        path = REPO_ROOT / "k6" / script
        assert path.is_file(), f"Missing k6 script: {script}"
        assert "http" in path.read_text(encoding="utf-8")

    assert (REPO_ROOT / "docs" / "runbooks" / "postmortem-template.md").is_file()
