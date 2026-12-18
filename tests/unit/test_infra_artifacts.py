"""Unit tests validating Lots 6 & 7 IaC artifacts (Terraform, Ansible, SeaweedFS, K8s, Argo CD)."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
INFRA_ROOT = REPO_ROOT / "infra"


@pytest.mark.unit
@pytest.mark.security
def test_terraform_aws_enforces_imdsv2_kms_and_no_public_db_or_ssh() -> None:
    tf_main = (INFRA_ROOT / "terraform" / "aws" / "main.tf").read_text(encoding="utf-8")
    non_comment = "\n".join(
        line for line in tf_main.splitlines() if not line.lstrip().startswith("#")
    )
    assert 'http_tokens                 = "required"' in non_comment
    assert "enable_key_rotation     = true" in non_comment
    assert "encrypted             = true" in non_comment
    assert "5432" not in non_comment  # PostgreSQL never exposed in AWS SG
    assert "6379" not in non_comment  # Redis never exposed in AWS SG


@pytest.mark.unit
def test_ansible_wireguard_mesh_and_single_site_k3s_topology() -> None:
    inventory = (INFRA_ROOT / "ansible" / "inventory" / "hosts.ini").read_text(encoding="utf-8")
    assert "10.20.0.1/24" in inventory
    assert "10.20.0.2/24" in inventory
    assert "10.20.0.3/24" in inventory
    assert "10.20.0.0/24" in inventory

    wg_tpl = (
        INFRA_ROOT / "ansible" / "roles" / "wireguard" / "templates" / "wg0.conf.j2"
    ).read_text(encoding="utf-8")
    assert "PersistentKeepalive = 25" in wg_tpl
    assert "vault_wireguard_private_key" in wg_tpl

    playbook = yaml.safe_load(
        (INFRA_ROOT / "ansible" / "playbooks" / "site.yml").read_text(encoding="utf-8")
    )
    k3s_plays = [p for p in playbook if "k3s" in str(p.get("name", "")).lower()]
    assert len(k3s_plays) == 1
    assert k3s_plays[0]["hosts"] == "aws_k3s"


@pytest.mark.unit
def test_homelab_uses_seaweedfs_not_minio_and_has_encrypted_backup_scripts() -> None:
    compose = yaml.safe_load(
        (INFRA_ROOT / "homelab" / "compose.yaml").read_text(encoding="utf-8")
    )
    services = compose["services"]
    assert "seaweedfs" in services
    assert "minio" not in services
    assert "chrislusf/seaweedfs" in services["seaweedfs"]["image"]
    assert any("10.20.0.3:8333" in p for p in services["seaweedfs"]["ports"])

    backup_sh = (INFRA_ROOT / "homelab" / "backup" / "pg-backup-to-s3.sh").read_text(
        encoding="utf-8"
    )
    restore_sh = (INFRA_ROOT / "homelab" / "backup" / "pg-restore-verify.sh").read_text(
        encoding="utf-8"
    )
    assert "openssl enc -aes-256-cbc" in backup_sh
    assert "pg_restore" in restore_sh


@pytest.mark.unit
@pytest.mark.security
def test_kubernetes_deployment_and_argocd_enforce_hardening_and_gitops() -> None:
    dep = yaml.safe_load(
        (INFRA_ROOT / "kubernetes" / "base" / "deployment.yaml").read_text(encoding="utf-8")
    )
    pod_spec = dep["spec"]["template"]["spec"]
    assert pod_spec["automountServiceAccountToken"] is False
    assert pod_spec["securityContext"]["runAsNonRoot"] is True
    assert pod_spec["securityContext"]["runAsUser"] == 10001

    container = pod_spec["containers"][0]
    assert not container["image"].endswith(":latest")
    sc = container["securityContext"]
    assert sc["readOnlyRootFilesystem"] is True
    assert sc["allowPrivilegeEscalation"] is False
    assert "ALL" in sc["capabilities"]["drop"]
    assert container["livenessProbe"]["httpGet"]["path"] == "/health/live"
    assert container["readinessProbe"]["httpGet"]["path"] == "/health/ready"

    netpol = yaml.safe_load(
        (INFRA_ROOT / "kubernetes" / "base" / "networkpolicy.yaml").read_text(encoding="utf-8")
    )
    assert netpol["kind"] == "NetworkPolicy"

    argo = yaml.safe_load(
        (INFRA_ROOT / "argocd" / "applications" / "bankops-demo.yaml").read_text(encoding="utf-8")
    )
    assert argo["spec"]["source"]["repoURL"] == "https://github.com/laurentmd5/bankops-ai.git"
    assert argo["spec"]["source"]["path"] == "infra/kubernetes/overlays/demo"

    # Verify PostgreSQL StatefulSet, Redis, Alembic PreSync Job, and Deployment Guide exist
    pg_docs = list(
        yaml.safe_load_all(
            (INFRA_ROOT / "kubernetes" / "base" / "postgres.yaml").read_text(encoding="utf-8")
        )
    )
    assert any(d and d.get("kind") == "StatefulSet" for d in pg_docs)
    assert any(d and d.get("kind") == "NetworkPolicy" for d in pg_docs)

    redis_docs = list(
        yaml.safe_load_all(
            (INFRA_ROOT / "kubernetes" / "base" / "redis.yaml").read_text(encoding="utf-8")
        )
    )
    assert any(d and d.get("kind") == "Deployment" for d in redis_docs)

    mig_job = yaml.safe_load(
        (INFRA_ROOT / "kubernetes" / "base" / "migration-job.yaml").read_text(encoding="utf-8")
    )
    assert mig_job["metadata"]["annotations"]["argocd.argoproj.io/hook"] == "PreSync"
    assert (INFRA_ROOT / "docs" / "deployment-guide.md").is_file()
