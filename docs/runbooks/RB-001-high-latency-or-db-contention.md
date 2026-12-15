# RB-001 — Latence élevée (P95 > 300 ms) ou contention PostgreSQL

- **Alertes associées** : `BankOpsHighTransferLatencyP95`, `BankOpsHigh5xxErrorRate`
- **Impact** : Dégradation du SLI latence ou erreurs `503 TRANSIENT_DATABASE_ERROR`.

## 1. Vérifications immédiates (lecture seule)
1. Ouvrir le dashboard Grafana `BankOps AI — Banking Core, SLO & Async Overview`.
2. Vérifier `bankops_db_retries_total{reason="deadlock_40P01" | "serialization_40001"}`.
3. Inspecter les traces lentes dans Tempo (`banking.transfer` > 300 ms) pour distinguer contention sur un compte chaud vs saturation du pool DB.
4. Vérifier `GET /health/ready` et l'état du pod PostgreSQL sur K3s AWS.

## 2. Diagnostic PostgreSQL (lecture seule)
```sql
SELECT pid, state, wait_event_type, wait_event, now() - query_start AS duration, left(query, 120)
FROM pg_stat_activity
WHERE datname = 'bankops' AND state <> 'idle'
ORDER BY duration DESC;
```

## 3. Actions humaines possibles (après validation)
- Si un client génère une rafale anormale : activer/durcir le rate limiting sur Caddy (Contabo Edge).
- Si une régression applicative vient d'être déployée : effectuer un **rollback Git contrôlé** sur `bankops-ai-infrastructure` (synchronisé par Argo CD).
- Ne **jamais** désactiver les verrous `FOR UPDATE` ni la contrainte d'idempotence pour « gagner » de la latence.
