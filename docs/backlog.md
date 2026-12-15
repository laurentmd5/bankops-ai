# Backlog Ordonné & Critères d'Acceptation — BankOps AI

> **Règle d'avancement** : Ne jamais passer au lot suivant si les critères de sortie du lot courant ne sont pas satisfaits ou si les écarts ne sont pas explicitement acceptés. Aucune dépense cloud avant validation du Lot 6.

---

## Lot 0 — Discovery, Audit, Architecture, ADR, Threat Model & Backlog *(En cours)*

- **Dépendances** : Aucune
- **Taille** : S
- **Livrables** :
  - `docs/audit-report.md` (audit dépôt, outillage local, incohérences, risques, hypothèses)
  - `docs/architecture/c4-and-sequences.md` (C4 niveaux 1-3 + 4 diagrammes de séquence)
  - `docs/adr/ADR-001..ADR-009`
  - `docs/threat-model/threat-model.md`
  - `docs/backlog.md`
- **Critère de sortie** : Validation humaine des décisions structurantes (structure de dépôts, stratégie Docker/PostgreSQL local, devises/précision, ADR-001 à ADR-009).

---

## Lot 1 — Banking Core & Ledger (Monolithe Modulaire FastAPI + PostgreSQL)

- **Dépendances** : Validation Lot 0 + PostgreSQL 16+ local (Docker Compose recommandé)
- **Taille** : L
- **Backlog détaillé** :
  1. **L1-01 (S)** : Scaffolding `bankops-ai` (`pyproject.toml` via `uv`, Ruff, mypy, Pytest, `compose.yaml` PostgreSQL 16 + Redis 7, `.env.example`, `.gitignore`, avertissement simulateur).
  2. **L1-02 (M)** : Configuration validée au démarrage (`pydantic-settings`), health endpoints `/health/live` et `/health/ready` (vérifiant PostgreSQL), logging JSON structuré avec `correlation_id`.
  3. **L1-03 (M)** : Modèle de données & migrations Alembic (testées depuis base vide) : `users`, `customers`, `accounts` (avec `CHECK balance >= 0` pour comptes clients et comptes système clearing), `transfers`, `ledger_entries` (avec trigger PostgreSQL d'immuabilité), `idempotency_keys` (contrainte `UNIQUE`), `outbox_events`, `audit_logs`.
  4. **L1-04 (M)** : Module `identity` & `customers` : authentification JWT, RBAC (`customer`, `admin`, `auditor`), isolement cross-compte sans fuite d'existence de compte tiers.
  5. **L1-05 (M)** : Module `accounts` : ouverture de compte (devise explicite + règles de précision), consultation solde primaire, changement de statut (`ACTIVE`, `FROZEN`, `CLOSED`).
  6. **L1-06 (L)** : Modules `transfers` + `ledger` + `fraud` (règles déterministes MVP) + `audit` :
     - Dépôt simulé, retrait simulé, transfert entre comptes, réversion par écriture compensatrice.
     - Transaction ACID unique, `Decimal`/`NUMERIC`, verrouillage déterministe `ORDER BY id ASC FOR UPDATE`, vérification d'équilibre partie double avant commit, persistance `idempotency_keys`, insertion `outbox_events` et `audit_logs`, retries bornés sur `40P01`/`40001`.
  7. **L1-07 (S)** : Service de rapprochement comptable (`reconcile_ledger`) vérifiant l'écart nul entre `accounts.balance` et la somme dérivée de `ledger_entries`.
- **Tests associés** : Unitaires (règles `Decimal`, transitions d'état, règles fraude), intégration PostgreSQL (migrations, contraintes, trigger immuabilité), FIN-001 (transfert nominal), FIN-009, FIN-010, FIN-011, FIN-012.
- **Critère de sortie** : `ruff`, `mypy` et tests métier fondamentaux **verts sur PostgreSQL réel** ; invariants comptables prouvés.

---

## Lot 2 — QA Bancaire Avancé (Idempotence, Concurrence, Propriétés, Contrats)

- **Dépendances** : Lot 1
- **Taille** : L
- **Backlog détaillé** :
  1. **L2-01 (M)** : Suite de tests d'idempotence (FIN-002 séquentiel, FIN-003 simultané N requêtes concurrentes, FIN-004 payload différent, FIN-007 simulation timeout après commit puis retry).
  2. **L2-02 (L)** : Suite de tests de concurrence réelle sur PostgreSQL via clients async/threads : FIN-005 (double transfert concurrent dépassant le solde → zéro solde négatif), transferts croisés `A -> B` et `B -> A` sans deadlock, FIN-008 (simulation `deadlock_detected` / `serialization_failure` + vérification retry borné sans doublon).
  3. **L2-03 (M)** : Test d'atomicité & rollback (FIN-006 : injection d'erreur après écriture débit mais avant crédit → rollback total vérifié sur toutes les tables).
  4. **L2-04 (M)** : Tests basés sur les propriétés avec **Hypothesis** (séquences aléatoires de dépôts/retraits/transferts/réversions vérifiant l'équilibre partie double par devise, l'exactitude des soldes et l'absence de transitions illégales).
  5. **L2-05 (S)** : Tests API/contrats (`HTTPX` + OpenAPI) et sécurité applicative (IDOR, accès non autorisé, messages d'erreur neutres, rate limiting).
- **Tests associés** : **FIN-001 à FIN-012** 100 % automatisés et exécutés sur PostgreSQL réel.
- **Critère de sortie** : Tous les cas FIN-001 à FIN-012 et les tests Hypothesis passent de manière reproductible sans flakiness.

---

## Lot 3 — Observability-Driven Development (ODD) Local

- **Dépendances** : Lot 2
- **Taille** : M
- **Backlog détaillé** :
  1. **L3-01 (M)** : Instrumentation OpenTelemetry (FastAPI, SQLAlchemy/psycopg, logs structurés avec `trace_id`/`span_id`, propagation W3C `traceparent`).
  2. **L3-02 (M)** : Métriques techniques & métier à faible cardinalité (`bankops_transfers_total`, `bankops_transfer_duration_seconds`, `bankops_idempotency_hits_total`, `bankops_db_retries_total`, `bankops_reconciliation_discrepancies_total`).
  3. **L3-03 (S)** : Scrubbing/filtrage PII, tokens et secrets sur les logs et attributs de spans.
  4. **L3-04 (M)** : **Tests automatisés d'observabilité** (`tests/observability/`) vérifiant la présence des métriques/traces/logs sur les scénarios nominal et erreur, la cardinalité des labels et l'absence de PII/JWT.
- **Critère de sortie** : Signaux OTel présents, vérifiés par tests automatisés en local et exempts de PII/secrets.

---

## Lot 4 — Async, Transactional Outbox, CQRS & Broker Progressif

- **Dépendances** : Lot 3
- **Taille** : L
- **Backlog détaillé** :
  1. **L4-01 (M)** : Worker `outbox_publisher` (`SELECT ... FOR UPDATE SKIP LOCKED`), métriques `outbox_pending_count` et `outbox_oldest_pending_age_seconds`.
  2. **L4-02 (M)** : `notification_consumer` idempotent (table `processed_events`), retries bornés avec backoff exponentiel + jitter, routage vers DLQ + procédure de rejeu audité.
  3. **L4-03 (M)** : `projection_consumer` alimentant des modèles de lecture CQRS (`account_statement_projections`), exposition de `as_of` et `projection_lag_seconds` dans les endpoints de lecture, interdiction vérifiée d'utiliser la projection pour autoriser un débit.
  4. **L4-04 (M — Optionnel selon validation ADR-007b)** : Intégration **RabbitMQ** en Docker Compose pour démontrer exchanges, routing keys par `account_id`, retries et DLQ native.
  5. **L4-05 (M)** : Tests **FIN-013** (message outbox livré plusieurs fois → aucun double effet), **FIN-014** (projection CQRS retardée explicitement détectée), **FIN-015** (panne broker/worker → transfert commité conservé, outbox préservée, alerte).
- **Critère de sortie** : FIN-013, FIN-014 et FIN-015 automatisés et verts ; zéro effet financier possible depuis un consumer asynchrone.

---

## Lot 5 — Containerisation & CI DevSecOps

- **Dépendances** : Lot 4
- **Taille** : M
- **Backlog détaillé** :
  1. **L5-01 (S)** : `Dockerfile` multi-stage, utilisateur non-root, dépendances verrouillées (`uv.lock`), arrêt gracieux (`SIGTERM`).
  2. **L5-02 (M)** : Workflows GitHub Actions : lint (`ruff`), types (`mypy`), tests unitaires/intégration/concurrence/observabilité avec services PostgreSQL & Redis.
  3. **L5-03 (M)** : Gates DevSecOps : Gitleaks (secrets), Semgrep & Bandit (SAST), `pip-audit` (dépendances), Trivy (image Docker), Syft (SBOM archivé), publication image immuable (GHCR par défaut).
- **Critère de sortie** : Pipeline CI vert avec gates bloquants explicites et registre de triage des findings.

---

## Lot 6 — Cloud Hybride, Réseau WireGuard & Backups *(Validation budget cloud requise)*

- **Dépendances** : Lot 5 + validation humaine budget cloud
- **Taille** : XL
- **Backlog détaillé** :
  1. **L6-01 (M)** : Création du dépôt `bankops-ai-infrastructure`, modules Terraform (AWS EC2, VPC/SG, EBS, état distant verrouillé), Checkov en CI.
  2. **L6-02 (L)** : Playbooks/rôles Ansible : durcissement OS, firewall, installation WireGuard `10.20.0.0/24` (Contabo `10.20.0.1` hub, AWS `10.20.0.2`, HomeLab `10.20.0.3` avec keepalive).
  3. **L6-03 (M)** : Contabo Edge : Docker Compose Caddy (TLS automatique, reverse proxy vers `10.20.0.2`, rate limit) + Alloy.
  4. **L6-04 (M)** : HomeLab VM : Docker Compose MinIO, générateur de données synthétiques, scripts de backup chiffré PostgreSQL AWS → MinIO et **test documenté de restauration** (RPO/RTO).
  5. **L6-05 (S)** : Scripts de nettoyage / arrêt contrôlé (`terraform destroy` / stop EC2) pour maîtrise des coûts.
- **Critère de sortie** : Trafic HTTPS via Contabo → WireGuard → AWS opérationnel, DB/Redis privés, HomeLab déconnectable sans impact transfert, restauration backup vérifiée.

---

## Lot 7 — Kubernetes (K3s) & GitOps (Argo CD)

- **Dépendances** : Lot 6
- **Taille** : L
- **Backlog détaillé** :
  1. **L7-01 (M)** : Installation K3s sur AWS EC2 via Ansible, NetworkPolicies, Pod Security, RBAC minimal.
  2. **L7-02 (M)** : Manifests Kustomize (`base`, overlays `dev`/`staging`/`demo`), probes liveness/readiness, requests/limits, gestion sécurisée des secrets hors Git.
  3. **L7-03 (M)** : Déploiement Argo CD + Application manifests, mise à jour tag/digest immuable depuis CI, smoke tests post-déploiement et démonstration de rollback Git contrôlé.
- **Critère de sortie** : Déploiement et rollback GitOps exécutés et documentés.

---

## Lot 8 — Observabilité Cloud (Alloy, Grafana Cloud, SLO, Alerting Slack)

- **Dépendances** : Lot 7
- **Taille** : M
- **Backlog détaillé** :
  1. **L8-01 (M)** : Déploiement Grafana Alloy sur Contabo, AWS K3s et HomeLab avec filtres PII/secrets vers Grafana Cloud (Mimir, Loki, Tempo, Pyroscope selon quotas).
  2. **L8-02 (M)** : Dashboards versionnés (service, parcours transfert, PostgreSQL, Outbox/CQRS, SLO & Error Budgets).
  3. **L8-03 (M)** : Alertes symptomatiques Grafana → Slack indépendantes de l'agent IA (disponibilité 99,5 %, P95 < 300 ms, erreurs 5xx < 1 %, âge Outbox, lag CQRS, écart réconciliation).
- **Critère de sortie** : Alertes testées de bout en bout vers Slack ; télémétrie vérifiée sans PII.

---

## Lot 9 — Performance, Profiling & Résilience (k6, Pyroscope, Game Days)

- **Dépendances** : Lot 8
- **Taille** : M
- **Backlog détaillé** :
  1. **L9-01 (M)** : Scripts k6 (`smoke`, `load`, `stress`, `spike`, `soak`) avec seuils P95/P99 et taux d'erreur ; corrélation avec profils Pyroscope.
  2. **L9-02 (M)** : Game Days contrôlés (latence DB, coupure broker/worker, coupure HomeLab, indisponibilité Redis, test SPOF documenté) + runbooks + postmortems sans blâme.
- **Critère de sortie** : Rapports k6, limites mesurées, runbooks et au moins un postmortem complet publiés.

---

## Lot 10 — AIOps : BankOps SRE Agent (Strictement Read-Only)

- **Dépendances** : Lot 8 / 9
- **Taille** : L
- **Backlog détaillé** :
  1. **L10-01 (M)** : Provisionnement des identités techniques read-only (Grafana SA viewer minimal, K8s RBAC `get/list/watch` sans `secrets`, GitHub read-only) + tests de refus sur actions mutatives.
  2. **L10-02 (L)** : Workflow Python d'investigation (collecte allowlistée, corrélation signaux/commits, séparation faits/hypothèses/confiance/recommandations, audit log des requêtes).
  3. **L10-03 (M)** : Défense prompt injection (télémétrie/Git traités comme données non fiables) + jeu d'évaluation documenté sur scénarios d'incident.
- **Critère de sortie** : Permissions read-only vérifiées techniquement, rapports d'incident générés sur déclenchement alerte, zéro action mutative possible.

---

## Lot 11 — Documentation Finale & Parcours Formation YouTube (14 Épisodes)

- **Dépendances** : Lots 1 à 10
- **Taille** : M
- **Backlog détaillé** :
  1. **L11-01 (M)** : README complet avec guide de démarrage 100 % local (Docker Compose) et avertissement simulateur.
  2. **L11-02 (M)** : Fiches et scripts reproductibles pour les 14 épisodes YouTube (`docs/tutorials/ep01..ep14`), captures anonymisées, bilan honnête des limites et SPOF.
- **Critère de sortie** : Un tiers peut cloner le dépôt et reproduire les démonstrations locales sans dépendance cloud.
