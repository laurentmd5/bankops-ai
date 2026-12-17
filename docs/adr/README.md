# Architecture Decision Records (ADR) — BankOps AI

Tous les ADR ci-dessous ont été **validés et acceptés** à l'issue du Lot 0.

| ID | Titre | Statut | Lot cible |
|---|---|---|---|
| [ADR-001](ADR-001-monolithe-modulaire-fastapi.md) | Monolithe modulaire FastAPI (Python 3.13 + SQLAlchemy 2) | Accepté | Lot 1 |
| [ADR-002](ADR-002-postgresql-ledger-double-entry.md) | PostgreSQL comme source de vérité et Ledger en partie double immuable | Accepté | Lot 1 |
| [ADR-003](ADR-003-strategie-concurrence-isolation-verrous.md) | Stratégie de concurrence, isolation SQL, verrouillage déterministe et retries | Accepté | Lot 1 / 2 |
| [ADR-004](ADR-004-idempotence-anti-double-debit.md) | Idempotence persistée en base de données et prévention du double débit | Accepté | Lot 1 / 2 |
| [ADR-005](ADR-005-cap-coherence-disponibilite-par-operation.md) | Arbitrages du théorème CAP par opération et dégradation contrôlée | Accepté | Lot 1 / 4 / 9 |
| [ADR-006](ADR-006-cqrs-progressif-et-fraicheur-projections.md) | CQRS progressif et explicitation de la fraîcheur des projections | Accepté | Lot 1 / 4 |
| [ADR-007](ADR-007-transactional-outbox-et-broker-progressif.md) | Transactional Outbox PostgreSQL puis RabbitMQ optionnel (pas de Kafka au MVP) | Accepté | Lot 4 |
| [ADR-008](ADR-008-topologie-hybride-aws-contabo-homelab.md) | Topologie cloud hybride (Contabo Edge + AWS K3s + HomeLab non-critique) | Accepté (GHCR retenu) | Lot 6 / 7 |
| [ADR-009](ADR-009-odd-opentelemetry-alloy-grafana-cloud.md) | Observability-Driven Development (ODD) avec OpenTelemetry, Alloy et Grafana Cloud | Accepté | Lot 3 / 8 |
| [ADR-010](ADR-010-bankops-mcp-server-readonly.md) | BankOps MCP Server strictement Read-Only vs Grafana MCP Server | Accepté | Lot 10ter |
| [ADR-011](ADR-011-homelab-s3-seaweedfs-remplacement-minio.md) | Remplacement de MinIO par SeaweedFS (S3 Open Source Apache-2.0) sur le HomeLab | Accepté | Lot 6 |
