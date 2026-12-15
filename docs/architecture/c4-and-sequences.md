# Architecture C4 & Diagrammes de Séquence — BankOps AI

Ce document présente l'architecture cible de **BankOps AI** selon le modèle **C4** (Context, Container, Component) ainsi que les **4 diagrammes de séquence critiques** du cœur bancaire :
1. Transfert nominal (ACID + Ledger en partie double + Outbox)
2. Retry idempotent (séquentiel, concurrent et conflit de payload)
3. Rollback atomique sur erreur entre débit et crédit
4. Traitement asynchrone Transactional Outbox & consommateur idempotent

---

## 1. C4 — Niveau 1 : Diagramme de Contexte (System Context)

```mermaid
flowchart LR
    Client["Client Web / Mobile / API<br/>(Utilisateurs synthétiques & scripts démo)"]
    Operator["Ingénieur SRE / Formateur<br/>(Validation humaine & runbooks)"]

    BankOps["BankOps AI<br/>(Plateforme bancaire simulée<br/>& laboratoire ODD/SRE/AIOps)"]

    GrafanaCloud["Grafana Cloud<br/>(Mimir, Loki, Tempo, Pyroscope, Alerting)"]
    Slack["Slack<br/>(#bankops-alerts, #incidents)"]
    GitHub["GitHub<br/>(Repos App & GitOps, Actions, GHCR)"]

    Client -->|"HTTPS (TLS 1.3)"| BankOps
    BankOps -->|"Télémétrie filtrée (OTLP/TLS)"| GrafanaCloud
    GrafanaCloud -->|"Alertes symptomatiques natives"| Slack
    GrafanaCloud -->|"Webhook alerte (read-only trigger)"| BankOps
    BankOps -->|"Rapport d'investigation AIOps"| Slack
    GitHub -->|"CI/CD & GitOps Sync"| BankOps
    Operator -->|"Validation, Runbooks, GitOps Rollback"| GitHub
    Operator -->|"Lecture dashboards & alertes"| GrafanaCloud
    Operator -->|"Coordination incidents"| Slack
```

---

## 2. C4 — Niveau 2 : Diagramme de Conteneurs (Hybrid Cloud Topology)

> **Règle d'isolation** : Le HomeLab n'est jamais sur le chemin critique des transferts. Aucun cluster Kubernetes n'est étiré entre les trois sites.

```mermaid
flowchart TB
    User["Clients / k6 / Swagger"]

    subgraph Contabo["Contabo VPS — Edge & VPN Hub (10.20.0.1)"]
        Caddy["Caddy Reverse Proxy<br/>(TLS Auto, Rate Limit)"]
        WG_Hub["WireGuard Hub<br/>(10.20.0.0/24)"]
        Alloy_C["Grafana Alloy"]
    end

    subgraph AWS["AWS EC2 — Cœur Applicatif K3s (10.20.0.2)"]
        WG_AWS["WireGuard Peer"]
        API["Banking API<br/>(FastAPI Monolithe Modulaire)"]
        Workers["Async Workers<br/>(Outbox Publisher, Notifications, Projections)"]
        PG[("PostgreSQL Primaire<br/>Source de vérité Ledger + Outbox")]
        Redis[("Redis<br/>Rate Limit & Cache non-autoritaire")]
        ArgoCD["Argo CD<br/>(GitOps Sync)"]
        Alloy_A["Grafana Alloy"]
        Agent["BankOps SRE Agent<br/>(Strictly Read-Only)"]
    end

    subgraph HomeLab["HomeLab VM — Non-Critique (10.20.0.3)"]
        WG_HL["WireGuard Peer"]
        MinIO[("MinIO<br/>Backups chiffrés & Datasets")]
        Analytics["Analytics & Data Generator<br/>(Async / Batch)"]
        Alloy_H["Grafana Alloy"]
    end

    subgraph External["Services Externes"]
        Grafana["Grafana Cloud<br/>(Mimir / Loki / Tempo / Pyroscope)"]
        Slack["Slack"]
    end

    User -->|"HTTPS 443"| Caddy
    Caddy -->|"WireGuard 10.20.0.2"| WG_Hub
    WG_Hub <-->|"Tunnel chiffré"| WG_AWS
    WG_Hub <-->|"Tunnel chiffré (initié par HomeLab)"| WG_HL

    WG_AWS --> API
    API -->|"ACID SQL"| PG
    API -->|"Cache / Rate limit"| Redis
    Workers -->|"Poll / Listen Outbox"| PG
    Workers -.->|"Export asynchrone"| MinIO
    PG -.->|"Backups chiffrés"| MinIO

    Alloy_C -->|"OTLP/TLS"| Grafana
    Alloy_A -->|"OTLP/TLS"| Grafana
    Alloy_H -->|"OTLP/TLS"| Grafana
    Grafana -->|"Alertes indépendantes"| Slack
    Agent -->|"Read-Only APIs"| Grafana
    Agent -->|"Rapport d'analyse"| Slack
```

---

## 3. C4 — Niveau 3 : Diagramme de Composants (Monolithe Modulaire FastAPI)

```mermaid
flowchart TB
    HTTP["FastAPI Router Layer (app/api)<br/>Auth JWT, Validation Pydantic, Idempotency Header"]

    subgraph Core["Cœur Transactionnel (Command Side — Cohérence Forte)"]
        Identity["Identity & Access<br/>JWT, RBAC, Scopes"]
        Customers["Customers<br/>Profils synthétiques"]
        Accounts["Accounts<br/>Statuts, devises, verrouillage"]
        Transfers["Transfers Orchestrator<br/>Idempotence, limites, ACID"]
        Fraud["Fraud & Risk<br/>Règles déterministes + score ML"]
        Ledger["Ledger Engine<br/>Double-entry immuable, invariants"]
        Audit["Admin & Audit<br/>Journal append-only"]
    end

    subgraph Query["Modèle de Lecture (Query Side — CQRS Progressif)"]
        ReadModels["Read Models / Reporting<br/>Soldes, relevés, fraîcheur/lag"]
    end

    subgraph Async["Traitement Asynchrone"]
        Outbox["Transactional Outbox<br/>Table PG + Publisher Worker"]
        Notif["Notifications Consumer<br/>Idempotent, Retries, DLQ"]
        Proj["Projection Consumer<br/>MAJ Read Models, Lag metric"]
    end

    Obs["Observability (ODD)<br/>OpenTelemetry Traces, Metrics, Structured Logs"]
    PG[("PostgreSQL<br/>ACID Source of Truth")]
    Redis[("Redis<br/>Rate limiting / Cache non-comptable")]

    HTTP --> Identity
    HTTP --> Accounts
    HTTP --> Transfers
    HTTP --> ReadModels

    Transfers --> Fraud
    Transfers --> Accounts
    Transfers --> Ledger
    Transfers --> Audit
    Transfers --> Outbox

    Ledger --> PG
    Accounts --> PG
    Outbox --> PG
    Audit --> PG
    ReadModels --> PG
    HTTP --> Redis

    Outbox --> Notif
    Outbox --> Proj
    Proj --> PG

    Core -.-> Obs
    Query -.-> Obs
    Async -.-> Obs
```

---

## 4. Séquences Critiques du Cœur Bancaire

### 4.1 Transfert nominal (ACID, verrous ordonnés, partie double, Outbox)

```mermaid
sequenceDiagram
    autonumber
    actor Client
    participant API as FastAPI (Transfers)
    participant Fraud as Fraud & Risk
    participant PG as PostgreSQL (Source of Truth)

    Client->>API: POST /v1/transfers<br/>Header: Idempotency-Key: K1<br/>Body: {from: A, to: B, amount: 100.00, currency: EUR}
    API->>API: AuthN/AuthZ + Validation (Decimal, >0, précision devise)
    API->>Fraud: Évaluer règles déterministes (limites, vélocité)
    Fraud-->>API: ALLOW (rule_version, score)

    API->>PG: BEGIN TRANSACTION (READ COMMITTED)
    API->>PG: INSERT INTO idempotency_keys (key=K1, actor, payload_hash, status='IN_PROGRESS')<br/>ON CONFLICT DO NOTHING
    Note over API,PG: Contrainte UNIQUE DB garantit un seul vainqueur

    API->>PG: SELECT * FROM accounts WHERE id IN (min(A,B), max(A,B))<br/>ORDER BY id ASC FOR UPDATE
    Note over API,PG: Verrouillage déterministe par ID croissant pour éviter les deadlocks

    API->>API: Vérifier statuts actifs, même devise, solde(A) >= 100.00
    API->>PG: INSERT INTO transfers (id=T1, status='POSTED', ...)
    API->>PG: INSERT INTO ledger_entries:<br/>(T1, A, DEBIT, 100.00, EUR)<br/>(T1, B, CREDIT, 100.00, EUR)
    API->>PG: UPDATE accounts SET balance = balance - 100.00 WHERE id = A<br/>UPDATE accounts SET balance = balance + 100.00 WHERE id = B
    Note over API,PG: Invariant vérifié : SUM(debit) == SUM(credit) == 100.00
    API->>PG: INSERT INTO outbox_events (type='transfer.posted', aggregate_id=T1, payload)
    API->>PG: INSERT INTO audit_logs (action='TRANSFER_POSTED', ...)
    API->>PG: UPDATE idempotency_keys SET status='COMPLETED', response_code=201, response_body=...
    API->>PG: COMMIT

    PG-->>API: OK
    API-->>Client: 201 Created {transfer_id: T1, status: POSTED}
```

### 4.2 Retry idempotent (séquentiel, concurrent et conflit de payload)

```mermaid
sequenceDiagram
    autonumber
    actor Client1 as Client (Requête 1 / Retry)
    actor Client2 as Client (Requête 2 simultanée)
    participant API as FastAPI (Transfers)
    participant PG as PostgreSQL

    par Requêtes simultanées avec même Idempotency-Key = K1
        Client1->>API: POST /v1/transfers (Key: K1, Payload P1)
        Client2->>API: POST /v1/transfers (Key: K1, Payload P1)
    end

    API->>PG: R1: INSERT idempotency_keys (K1, hash(P1), IN_PROGRESS) -> SUCCÈS
    API->>PG: R2: INSERT idempotency_keys (K1, hash(P1), IN_PROGRESS) -> CONFLIT UNIQUE

    alt R2 lit l'entrée K1 encore IN_PROGRESS
        PG-->>API: status='IN_PROGRESS', payload_hash=hash(P1)
        API-->>Client2: 409 Conflict (IDEMPOTENCY_IN_PROGRESS, Retry-After)
    end

    API->>PG: R1 exécute transfert ACID + UPDATE K1 status='COMPLETED' + COMMIT
    API-->>Client1: 201 Created {transfer_id: T1}

    Note over Client1,API: Scénario Timeout après commit puis Retry séquentiel
    Client1->>API: Retry POST /v1/transfers (Key: K1, Payload P1)
    API->>PG: SELECT * FROM idempotency_keys WHERE key=K1
    PG-->>API: status='COMPLETED', payload_hash=hash(P1), response_body={T1}
    API-->>Client1: 201 Created {transfer_id: T1} (Aucune nouvelle écriture ledger)

    Note over Client1,API: Scénario même clé K1 avec Payload différent P2
    Client1->>API: POST /v1/transfers (Key: K1, Payload P2 != P1)
    API->>PG: SELECT * FROM idempotency_keys WHERE key=K1
    PG-->>API: payload_hash=hash(P1) != hash(P2)
    API-->>Client1: 422 / 409 IDEMPOTENCY_PAYLOAD_MISMATCH (Rejet déterministe)
```

### 4.3 Rollback atomique sur erreur entre débit et crédit (FIN-006)

```mermaid
sequenceDiagram
    autonumber
    actor Client
    participant API as FastAPI (Transfers)
    participant PG as PostgreSQL

    Client->>API: POST /v1/transfers (Key: K2, A -> B, 50.00 EUR)
    API->>PG: BEGIN TRANSACTION
    API->>PG: INSERT idempotency_keys (K2, IN_PROGRESS)
    API->>PG: SELECT ... FROM accounts WHERE id IN (A, B) ORDER BY id FOR UPDATE
    API->>PG: INSERT ledger_entries (A, DEBIT, 50.00)
    API->>PG: INSERT ledger_entries (B, CREDIT, 50.00) -> ERREUR SIMULÉE / CONTRAINTE DB
    PG-->>API: Exception SQL / IntegrityError
    API->>PG: ROLLBACK
    Note over PG: Aucun débit, aucun crédit, aucun transfert,<br/>aucune ligne outbox, aucune clé K2 verrouillée en COMPLETED
    API-->>Client: 500 Internal Server Error (trace_id inclus, sans détail interne sensible)
```

### 4.4 Traitement Transactional Outbox & consommateur idempotent (FIN-013, FIN-015)

```mermaid
sequenceDiagram
    autonumber
    participant PG as PostgreSQL (Outbox & Consumer Dedup)
    participant Pub as Outbox Publisher Worker
    participant Broker as Broker (ou Queue Interne / RabbitMQ)
    participant Cons as Notification / Projection Consumer
    participant DLQ as Dead Letter Queue

    loop Polling / LISTEN périodique
        Pub->>PG: SELECT * FROM outbox_events WHERE status='PENDING'<br/>ORDER BY created_at LIMIT N FOR UPDATE SKIP LOCKED
        PG-->>Pub: Event E1 (transfer.posted, T1)
        Pub->>Broker: Publish(E1, message_id=E1.id, routing_key=account_id)
        Broker-->>Pub: ACK
        Pub->>PG: UPDATE outbox_events SET status='PUBLISHED', published_at=NOW()
    end

    Note over Broker,Cons: Livraison At-Least-Once (E1 livré 2 fois suite à coupure réseau)
    Broker->>Cons: Deliver(E1) [Tentative 1]
    Cons->>PG: INSERT INTO processed_events (consumer='notif', event_id=E1.id) ON CONFLICT DO NOTHING
    Cons->>Cons: Envoyer notification simulée (aucun effet financier)
    Cons-->>Broker: ACK

    Broker->>Cons: Deliver(E1) [Doublon]
    Cons->>PG: INSERT INTO processed_events (consumer='notif', event_id=E1.id) ON CONFLICT DO NOTHING
    PG-->>Cons: 0 row inserted (déjà traité)
    Cons-->>Broker: ACK (Ignoré proprement)

    Note over Cons,DLQ: Si erreur persistante après N retries (backoff + jitter)
    Broker->>Cons: Deliver(E2) -> Échec répété
    Cons->>DLQ: Route vers DLQ + Métrique dlq_depth++ + Alerte
```
