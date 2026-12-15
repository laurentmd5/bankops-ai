# RB-003 — Écart de réconciliation comptable (CRITIQUE — Invariant absolu)

- **Alerte associée** : `BankOpsAccountingInvariantViolation`
- **Gravité** : **SEV-1 CRITIQUE**. L'intégrité du ledger est un invariant absolu (100 %), jamais un simple Error Budget.

## 1. Actions immédiates
1. Déclarer immédiatement l'incident dans `#bankops-incidents`.
2. Exécuter `GET /v1/admin/reconciliation` avec un jeton `auditor` ou `admin` et conserver le rapport horodaté.
3. Geler temporairement les commandes mutatives (mode maintenance sur Caddy Edge) le temps d'identifier l'origine de l'écart.

## 2. Investigation
1. Vérifier que les triggers `trg_ledger_entries_immutable` et `trg_audit_logs_immutable` sont toujours actifs sur PostgreSQL.
2. Comparer `accounts.balance` avec `SUM(CREDIT) - SUM(DEBIT)` sur `ledger_entries` pour les comptes listés dans `discrepancies`.
3. Auditer les commits et migrations récemment déployés via GitHub / Argo CD.

## 3. Règle absolue de correction
- **Ne jamais** exécuter `UPDATE` ou `DELETE` sur `ledger_entries`.
- Toute correction comptable passe par une **écriture compensatrice traçable** et un **postmortem sans blâme** obligatoire.
