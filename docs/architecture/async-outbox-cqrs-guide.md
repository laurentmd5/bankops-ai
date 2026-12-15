# Guide Technique — Lot 4 : Transactional Outbox, CQRS & Consumers Idempotents

Ce document décrit l'architecture asynchrone et CQRS implémentée au **Lot 4** conformément aux [ADR-006](../adr/ADR-006-cqrs-progressif-et-fraicheur-projections.md) et [ADR-007](../adr/ADR-007-transactional-outbox-et-broker-progressif.md).

---

## 1. Flux Transactional Outbox → Consumers Idempotents

```mermaid
flowchart LR
    API["Banking API (Command Side)"] -->|"1 seule TX SQL ACID"| PG_TX[("PostgreSQL<br/>transfers + ledger_entries + outbox_events")]
    Pub["Outbox Publisher<br/>(FOR UPDATE SKIP LOCKED)"] -->|"Poll PENDING"| PG_TX
    Pub -->|"At-least-once"| Bus["EventPublisher<br/>(InMemory / RabbitMQ futur)"]
    Pub -->|"Échec > max_attempts"| DLQ[("dead_letter_events")]
    Admin["Admin / Runbook"] -->|"Rejeu audité (audit_logs)"| DLQ
    Bus --> Notif["notification_consumer<br/>(processed_events UNIQUE)"]
    Bus --> Proj["projection_consumer<br/>(processed_events UNIQUE)"]
    Notif --> NotifTbl[("notifications<br/>0 effet financier")]
    Proj --> ProjTbl[("account_statement_projections<br/>consistency: eventual")]
```

---

## 2. Garanties vérifiées (FIN-013, FIN-014, FIN-015)

| Cas | Scénario | Garantie démontrée |
|---|---|---|
| **FIN-013** | Message outbox livré 3 fois aux consumers | Déduplication atomique via `processed_events` (`UNIQUE (consumer_name, event_id)`) : 1 seule notification, projection exacte sans double comptage, **zéro effet financier** sur `ledger_entries`. |
| **FIN-014** | Projection CQRS en retard après un transfert commité | `GET /v1/accounts/{id}/statement-projection` expose `consistency="eventual"`, `is_stale=True` et `projection_lag_seconds > 0`. Les débits lisent toujours la table primaire `accounts` sous verrou `FOR UPDATE`. |
| **FIN-015** | Panne totale du broker / worker | Le transfert déjà commité reste `POSTED` et réconcilié ; l'événement est conservé dans `outbox_events`, bascule dans `dead_letter_events` après dépassement des retries bornés, et peut être rejoué avec trace dans `audit_logs`. |

---

## 3. Choix du broker (ADR-007)

Conformément à l'ADR-007, le Lot 4 implémente l'abstraction `EventPublisher` adossée à la table PostgreSQL `outbox_events` (zéro dépendance broker supplémentaire en CI). RabbitMQ pourra être branché sur le même protocole `EventPublisher` pour la démonstration pédagogique dédiée (épisode 06), sans modifier le cœur transactionnel.
