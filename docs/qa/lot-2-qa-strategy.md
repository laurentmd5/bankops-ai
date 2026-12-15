# Stratégie QA Bancaire Avancé — Lot 2

Ce document synthétise la stratégie de test automatisé mise en œuvre dans le **Lot 2** pour démontrer la robustesse du cœur bancaire **BankOps AI** sur **PostgreSQL 16 réel** (exécuté en CI GitHub Actions).

---

## 1. Matrice de traçabilité des cas bancaires (FIN-001 à FIN-012)

| ID | Scénario | Couche | Fichier de test | Assertion clé |
|---|---|---|---|---|
| **FIN-001** | Transfert nominal entre deux comptes | PostgreSQL | `tests/banking_invariants/test_banking_core_pg.py` | Débit = crédit, soldes exacts, Outbox & Audit écrits |
| **FIN-002** | Même `Idempotency-Key` rejouée séquentiellement | PostgreSQL | `tests/banking_invariants/test_banking_core_pg.py` | 1 seule opération, réponse identique, `replayed=True` |
| **FIN-003** | Même `Idempotency-Key` envoyée simultanément (N=10) + état `IN_PROGRESS` | Concurrence PG | `tests/concurrency/test_concurrency_pg.py` | 1 seule écriture comptable, 1 non-replayed + 9 replayed, `409 Conflict` sur `IN_PROGRESS` |
| **FIN-004** | Même clé avec payload différent | PostgreSQL | `tests/banking_invariants/test_banking_core_pg.py` | Rejet déterministe `422 IDEMPOTENCY_PAYLOAD_MISMATCH`, 0 écriture |
| **FIN-005** | 10 transferts concurrents de 30 EUR sur solde 100 EUR | Concurrence PG | `tests/concurrency/test_concurrency_pg.py` | Exactement 3 `POSTED`, 7 `InsufficientFundsError`, solde final `10.0000` (jamais négatif) |
| **FIN-006** | Erreur simulée entre débit et crédit (`after_debit_hook`) | PostgreSQL | `tests/banking_invariants/test_banking_core_pg.py` | Rollback atomique complet, 0 ligne orpheline |
| **FIN-007** | Timeout client après commit puis retry | Concurrence PG | `tests/concurrency/test_concurrency_pg.py` | Restitution du résultat initial, aucun double débit |
| **FIN-008** | Deadlock `40P01` / `40001` simulé avec retry borné | Unit + PG | `tests/unit/test_retry_logic.py`, `tests/concurrency/test_concurrency_pg.py` | Rollback propre, retry borné avec backoff + jitter, 0 duplication |
| **FIN-009** | Montant zéro, négatif, `float`, NaN/Inf, précision excessive | Unit + Hypothesis | `tests/unit/test_money.py`, `tests/unit/test_property_money.py` | Rejet systématique `422 INVALID_AMOUNT` |
| **FIN-010** | Comptes gelés, devises incompatibles, IDOR | PostgreSQL | `tests/banking_invariants/test_banking_core_pg.py` | Rejet sans mouvement du ledger, 404 neutre en cas d'IDOR |
| **FIN-011** | Réversion compensatrice & immuabilité `ledger_entries` | PostgreSQL | `tests/banking_invariants/test_banking_core_pg.py` | Écriture compensatrice liée, double réversion bloquée, trigger bloque `UPDATE`/`DELETE` |
| **FIN-012** | Rapprochement ledger vs soldes matérialisés | PostgreSQL | `tests/banking_invariants/test_banking_core_pg.py` | `is_balanced == True`, `discrepancies == ()` |

---

## 2. Tests complémentaires ajoutés au Lot 2

1. **Prévention des deadlocks cycliques (`A -> B` vs `B -> A`)** : 20 transferts bidirectionnels simultanés dans `tests/concurrency/test_concurrency_pg.py` prouvent l'efficacité du verrouillage déterministe `ORDER BY id ASC FOR UPDATE` (ADR-003).
2. **Tests basés sur les propriétés (`Hypothesis`)** :
   - `tests/unit/test_property_money.py` : 200 exemples générés vérifiant l'exactitude `Decimal` par devise (`EUR`, `USD`, `XOF`) et le rejet de tout `float` ou montant non positif.
   - `tests/banking_invariants/test_property_ledger_pg.py` : séquences aléatoires de dépôts, transferts, retraits, replays idempotents et réversions sur PostgreSQL réel prouvant que `reconcile_ledger().is_balanced == True` et `balance >= 0` tiennent après **toute** séquence.
3. **Tests API/contrats HTTPX & sécurité applicative** :
   - `tests/api/test_api_contracts_and_security.py` : parcours complet HTTP (`/v1/auth/register` → `/login` → `/accounts` → `/deposits` → `/transfers` + replay header `X-Idempotency-Replayed: true` → `/balance` `consistency=strong` → pagination `/transfers?limit=1` → IDOR 404 neutre → RBAC 403 → réconciliation admin 200).

---

## 3. Exécution par marqueur Pytest

```bash
# Tests unitaires + propriétés monétaires (sans PostgreSQL)
uv run pytest -v -m unit

# Tests de concurrence PostgreSQL (FIN-003, FIN-005, FIN-007, FIN-008)
uv run pytest -v -m concurrency

# Tests de propriétés Hypothesis (Unit + PostgreSQL)
uv run pytest -v -m property

# Suite complète (exécutée automatiquement dans GitHub Actions)
uv run pytest -v
```
