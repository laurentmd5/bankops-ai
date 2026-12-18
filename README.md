# BankOps AI

> **AVERTISSEMENT — SIMULATEUR ÉDUCATIF UNIQUEMENT**  
> **BankOps AI** est un laboratoire technique et pédagogique destiné à démontrer l'ingénierie logicielle fintech, le QA automatisé, le DevSecOps, le Cloud hybride, l'Observability-Driven Development (ODD), le SRE et l'AIOps strictement en lecture seule.  
> **Aucune opération financière réelle, aucune donnée bancaire ou personnelle réelle, aucune prétention de conformité réglementaire (PCI DSS / DSP2).** Toutes les données utilisées sont 100 % synthétiques.

[![CI](https://github.com/laurentmd5/bankops-ai/actions/workflows/ci.yml/badge.svg)](https://github.com/laurentmd5/bankops-ai/actions/workflows/ci.yml)

---

## Vision & principes directeurs

1. **Intégrité comptable d'abord** : `Decimal` + `NUMERIC(20,4)` (jamais `float`), ledger en partie double immuable, PostgreSQL comme unique source de vérité, transactions SQL ACID, idempotence persistée avec contrainte `UNIQUE` DB.
2. **Architecture progressive** : monolithe modulaire FastAPI d'abord, Transactional Outbox avant broker, CQRS progressif avec fraîcheur/lag explicite, zéro sur-ingénierie prématurée.
3. **QA au-delà des tests unitaires** : invariants financiers (`FIN-001` à `FIN-015`), concurrence réelle sur PostgreSQL, tests basés sur les propriétés (`Hypothesis`), contrats API, sécurité, observabilité et performance (`k6`).
4. **ODD, SRE & AIOps read-only** : OpenTelemetry + Grafana Alloy + Grafana Cloud, alertes Slack indépendantes de l'IA, et futur agent SRE strictement en lecture seule.

---

## Documentation d'architecture & gouvernance

| Document | Contenu |
|---|---|
| [Rapport d'audit initial (Lot 0)](docs/audit-report.md) | État du dépôt, outillage, risques, hypothèses et estimations |
| [Diagrammes C4 & Séquences](docs/architecture/c4-and-sequences.md) | C4 niveaux 1–3 + séquences transfert nominal, retry idempotent, rollback et Outbox |
| [Guide technique Lot 1 — Banking Core](docs/architecture/banking-core-guide.md) | Modèle de données (ER), contraintes/triggers PostgreSQL, contrats API v1 et invariants |
| [Stratégie QA Bancaire Avancé (Lot 2)](docs/qa/lot-2-qa-strategy.md) | Matrice FIN-001..FIN-012, concurrence PostgreSQL, Hypothesis, contrats HTTPX & sécurité |
| [Observability Design Spec — ODD (Lot 3)](docs/observability/odd-design-spec.md) | Catalogue métriques/traces/logs OpenTelemetry, cardinalité et politique anti-PII |
| [Guide Async, Transactional Outbox & CQRS (Lot 4)](docs/architecture/async-outbox-cqrs-guide.md) | Outbox `SKIP LOCKED`, consumers idempotents, DLQ, lag CQRS et cas FIN-013..FIN-015 |
| [Politique DevSecOps & Triage (Lot 5)](docs/security/devsecops-policy.md) | Dockerfile non-root, Gitleaks, Bandit, pip-audit, Trivy, SBOM Syft et publication GHCR |
| [SLO, Alertes Grafana, Dashboards & Alloy](observability/slo/slos.yaml) | SLI/SLO (99,5 %, P95 < 300 ms, 5xx < 1 %), alertes Slack indépendantes, config Alloy anti-PII |
| [Suite Performance k6](k6/load.js) | Profils `smoke`, `load`, `stress`, `spike`, `soak` alignés sur les SLO |
| [Runbooks SRE & Postmortem](docs/runbooks/RB-001-high-latency-or-db-contention.md) | Procédures d'incident (`RB-001` à `RB-004`) et modèle de postmortem sans blâme |
| [BankOps SRE Agent — AIOps Read-Only (Lot 10)](docs/aiops/sre-agent-design.md) | Allowlist read-only, corrélation alert storm, priorisation `P0`–`P3`, call-chain RCA, RBAC K8s |
| [BankOps MCP Server (ADR-010)](mcp_server/server.py) | Passerelle MCP Python read-only (Tools Banking/SRE agrégés, Resources Runbooks/ADR, anti path-traversal & anti-PII) |
| [Guide de Déploiement Hybride (Lots 6–7)](infra/docs/deployment-guide.md) | Déploiement complet AWS Terraform + Ansible/WireGuard + Contabo Caddy + HomeLab SeaweedFS + K3s/Argo CD |
| [Architecture Decision Records (ADR)](docs/adr/README.md) | ADR-001 à ADR-011 (monolithe, ledger, concurrence, idempotence, CAP, CQRS, Outbox, hybride, ODD, MCP, SeaweedFS) |
| [Threat Model](docs/threat-model/threat-model.md) | Analyse STRIDE, menaces fintech/ledger, AIOps/prompt injection et frontières de confiance |
| [Backlog ordonné (Lots 0 à 11)](docs/backlog.md) | Plan de réalisation incrémental, dépendances, critères de sortie et tests associés |

---

## Architecture du dépôt (`bankops-ai`)

```text
bankops-ai/
├── app/
│   ├── api/            # Routes REST v1, schémas Pydantic v2, dépendances Auth/RBAC/Idempotency
│   ├── core/           # Config validée, DB async (psycopg v3), monnaie Decimal, sécurité, logs JSON
│   ├── identity/       # Utilisateurs synthétiques, scrypt, JWT, RBAC (customer/admin/auditor)
│   ├── customers/      # Profils clients synthétiques
│   ├── accounts/       # Comptes clients & comptes système clearing, contrôle IDOR
│   ├── transfers/      # Orchestrateur ACID, Idempotency-Key, verrous ordonnés, retries, Outbox
│   ├── ledger/         # Journal immuable en partie double & service de réconciliation
│   ├── fraud/          # Règles déterministes antifraude (versionnées)
│   ├── read_models/    # Query side CQRS (Phase 1 : lectures primaires fortement cohérentes)
│   ├── audit/          # Journal d'audit append-only
│   ├── notifications/  # Module asynchrone (Lot 4)
│   └── observability/  # Instrumentation OpenTelemetry ODD (Lot 3)
├── migrations/         # Migrations Alembic + triggers PostgreSQL d'immuabilité
├── tests/
│   ├── unit/               # Tests unitaires rapides sans dépendance externe
│   └── banking_invariants/ # Tests PostgreSQL réels (FIN-001..FIN-012, triggers, IDOR)
├── docs/               # Audit, C4, guides, ADR, threat model, backlog
├── .github/workflows/  # CI GitHub Actions (PostgreSQL 16 + Redis 7)
├── compose.yaml        # Stack locale PostgreSQL 16 + Redis 7
└── pyproject.toml      # Dépendances gérées par uv, Ruff, Mypy strict, Pytest
```

---

## Démarrage rapide

### Prérequis
- Python **3.13+** et [`uv`](https://docs.astral.sh/uv/)
- Docker Compose (optionnel en local ; les tests PostgreSQL s'exécutent automatiquement dans **GitHub Actions**)

### 1. Installer les dépendances
```bash
uv sync
```

### 2. Vérifications locales rapides (sans PostgreSQL)
```bash
uv run ruff check .
uv run mypy app tests
uv run pytest -v tests/unit
```

### 3. Suite complète avec PostgreSQL réel (local ou CI)
```bash
docker compose up -d
uv run alembic upgrade head
uv run pytest -v
```

### 4. Lancer l'API en local
```bash
cp .env.example .env
uv run uvicorn app.main:app --reload
# Documentation OpenAPI interactive : http://127.0.0.1:8000/docs
```

---

## Feuille de route par lots

| Lot | Périmètre | Statut |
|---|---|---|
| **Lot 0** | Discovery, Audit, C4, ADR-001..009, Threat Model, Backlog | Validé |
| **Lot 1** | Banking Core & Ledger (FastAPI, PostgreSQL, Alembic, triggers, CI) | Validé (CI PostgreSQL 16 vert) |
| **Lot 2** | QA bancaire avancé (FIN-003, FIN-005, FIN-007, FIN-008, Hypothesis, contrats) | Validé (46/46 CI PostgreSQL 16 vert) |
| **Lot 3** | Observability-Driven Development (ODD) local (OpenTelemetry, tests signaux) | Validé (51/51 CI PostgreSQL 16 vert) |
| **Lot 4** | Async & CQRS (Outbox publisher, consumers idempotents, lag, FIN-013..015) | Validé (54/54 CI PostgreSQL 16 vert) |
| **Lot 5** | Containerisation non-root & CI DevSecOps (Gitleaks, Bandit, pip-audit, Trivy, Syft, GHCR) | Validé (CVE OS & pip corrigées) |
| **Lot 6–7** | Cloud hybride & GitOps (`infra/` : Terraform AWS, Ansible/WireGuard, Contabo Caddy, HomeLab SeaweedFS, K3s Kustomize, Argo CD, Checkov CI) | Implémenté (IaC seul, aucun `terraform apply` ni dépense cloud) |
| **Lot 8–9** | Configs Grafana/Alloy/SLO/Slack, suite `k6` & Runbooks SRE | Configs, `k6` & runbooks versionnés et testés (déploiement cloud au Lot 6–8) |
| **Lot 10** | BankOps SRE Agent (AIOps strictement read-only) | Implémenté & évalué (allowlist, RBAC K8s, anti prompt-injection) |
| **Lot 11** | Parcours formation YouTube en français (14 épisodes reproductibles) | À faire |
