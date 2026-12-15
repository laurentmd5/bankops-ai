# Guide Technique — Lot 1 : Banking Core & Ledger

Ce document détaille l'implémentation du cœur bancaire (`Lot 1`) : modèle de données PostgreSQL, mécanismes de protection comptable, contrats API v1 et couverture des cas de test.

---

## 1. Modèle de données (Diagramme ER)

```mermaid
erDiagram
    USERS ||--|| CUSTOMERS : "1:1"
    CUSTOMERS ||--o{ ACCOUNTS : "possède"
    ACCOUNTS ||--o{ TRANSFERS : "source / destination"
    TRANSFERS ||--|{ LEDGER_ENTRIES : "génère (DEBIT + CREDIT)"
    TRANSFERS ||--o| TRANSFERS : "reversed_transfer_id"
    USERS ||--o{ TRANSFERS : "created_by"

    USERS {
        uuid id PK
        string email UK
        string password_hash
        string role
        boolean is_active
    }
    CUSTOMERS {
        uuid id PK
        uuid user_id FK
        string full_name
        string synthetic_kyc_ref UK
    }
    ACCOUNTS {
        uuid id PK
        uuid customer_id FK
        string account_number UK
        string account_type
        string currency
        string status
        numeric balance "NUMERIC(20,4)"
    }
    TRANSFERS {
        uuid id PK
        string transfer_type
        uuid source_account_id FK
        uuid destination_account_id FK
        numeric amount "NUMERIC(20,4)"
        string currency
        string status
        uuid reversed_transfer_id FK
    }
    LEDGER_ENTRIES {
        uuid id PK
        uuid transfer_id FK
        uuid account_id FK
        string direction "DEBIT | CREDIT"
        numeric amount "NUMERIC(20,4)"
        string currency
    }
    IDEMPOTENCY_KEYS {
        uuid id PK
        uuid actor_id
        string command_type
        string idempotency_key
        string request_hash
        string status
        jsonb response_body
    }
    OUTBOX_EVENTS {
        uuid id PK
        string aggregate_type
        uuid aggregate_id
        string event_type
        jsonb payload
        string status
    }
    AUDIT_LOGS {
        uuid id PK
        uuid actor_id
        string action
        string entity_type
        string entity_id
        string correlation_id
        jsonb details
    }
```

---

## 2. Garde-fous imposés au niveau PostgreSQL (dernier rempart)

Conformément aux [ADR-002](../adr/ADR-002-postgresql-ledger-double-entry.md), [ADR-003](../adr/ADR-003-strategie-concurrence-isolation-verrous.md) et [ADR-004](../adr/ADR-004-idempotence-anti-double-debit.md), l'intégrité ne repose pas uniquement sur le code Python :

1. **Immuabilité comptable et d'audit** : les triggers `trg_ledger_entries_immutable` et `trg_audit_logs_immutable` (fonction PL/pgSQL `bankops_prevent_mutation()`) bloquent tout `UPDATE` ou `DELETE` sur `ledger_entries` et `audit_logs`.
2. **Solde client non négatif** : contrainte `CHECK (account_type = 'SYSTEM_CLEARING' OR balance >= 0)` sur `accounts`.
3. **Montants strictement positifs & comptes distincts** : `CHECK (amount > 0)` et `CHECK (source_account_id <> destination_account_id)`.
4. **Idempotence atomique** : contrainte `UNIQUE (actor_id, command_type, idempotency_key)` sur `idempotency_keys` réservée via `INSERT ... ON CONFLICT DO NOTHING`.
5. **Verrouillage déterministe & retries bornés** : verrouillage `SELECT ... FROM accounts WHERE id IN (...) ORDER BY id ASC FOR UPDATE` sous `READ COMMITTED`, `lock_timeout` / `statement_timeout` par transaction, et retry borné (backoff exponentiel + jitter) sur `40P01` et `40001`.

---

## 3. Contrats API REST v1

Toutes les réponses incluent `X-Correlation-ID` et `X-BankOps-Simulator: educational-only`. Les montants financiers doivent être transmis en chaîne décimale exacte (ex. `"125.50"`) ou entier (pour `XOF`) ; les `float` JSON sont explicitement rejetés (`422 INVALID_AMOUNT`).

| Méthode & Route | Auth / Rôle | Header obligatoire | Description |
|---|---|---|---|
| `GET /health/live` | Public | — | Probe liveness du processus |
| `GET /health/ready` | Public | — | Probe readiness vérifiant PostgreSQL (`SELECT 1`) |
| `POST /v1/auth/register` | Public | — | Création utilisateur synthétique + profil client |
| `POST /v1/auth/login` | Public | — | Authentification et émission JWT |
| `POST /v1/accounts` | JWT | — | Ouverture d'un compte (`EUR`, `USD`, `XOF`) |
| `GET /v1/accounts` | JWT | — | Liste des comptes autorisés |
| `GET /v1/accounts/{id}` | JWT | — | Détail d'un compte (404 neutre en cas d'IDOR) |
| `GET /v1/accounts/{id}/balance` | JWT | — | Lecture du solde primaire (`consistency: "strong"`) |
| `GET /v1/accounts/{id}/transfers` | JWT | — | Historique paginé des opérations (`limit`, `offset`) |
| `PATCH /v1/accounts/{id}/status` | `admin` | — | Changement de statut (`ACTIVE`, `FROZEN`, `CLOSED`) |
| `POST /v1/deposits` | JWT | `Idempotency-Key` | Dépôt simulé en partie double (via `SYSTEM_CLEARING`) |
| `POST /v1/withdrawals` | JWT | `Idempotency-Key` | Retrait simulé en partie double |
| `POST /v1/transfers` | JWT | `Idempotency-Key` | Transfert ACID entre deux comptes |
| `POST /v1/transfers/{id}/reverse` | JWT | `Idempotency-Key` | Réversion par écriture compensatrice |
| `GET /v1/admin/reconciliation` | `admin` / `auditor` | — | Rapprochement global ledger vs soldes matérialisés |

---

## 4. Couverture des cas FIN-xxx (Lot 1)

| Cas | Couverture | Fichier de test | Exécution |
|---|---|---|---|
| `FIN-001` | Transfert nominal + partie double + Outbox | `tests/banking_invariants/test_banking_core_pg.py` | CI PostgreSQL |
| `FIN-002` | Idempotence séquentielle | `tests/banking_invariants/test_banking_core_pg.py` | CI PostgreSQL |
| `FIN-004` | Même clé + payload différent → rejet 422 | `tests/banking_invariants/test_banking_core_pg.py` | CI PostgreSQL |
| `FIN-006` | Rollback atomique entre débit et crédit | `tests/banking_invariants/test_banking_core_pg.py` | CI PostgreSQL |
| `FIN-008` | Retries bornés sur `40P01` / `40001` (unitaire) | `tests/unit/test_retry_logic.py` | Local & CI |
| `FIN-009` | Montants invalides, `float`, précision devise | `tests/unit/test_money.py` | Local & CI |
| `FIN-010` | Comptes gelés, devises incompatibles, IDOR | `tests/banking_invariants/test_banking_core_pg.py` | CI PostgreSQL |
| `FIN-011` | Réversion compensatrice & trigger immuabilité | `tests/banking_invariants/test_banking_core_pg.py` | CI PostgreSQL |
| `FIN-012` | Rapprochement ledger vs soldes matérialisés | `tests/banking_invariants/test_banking_core_pg.py` | CI PostgreSQL |
| `FIN-003`, `FIN-005`, `FIN-007`, `FIN-008` (PG), `Hypothesis` | Concurrence réelle & propriétés | **Planifié au Lot 2** | — |
