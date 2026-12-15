# RB-002 — Backlog Outbox, croissance DLQ ou lag CQRS élevé

- **Alertes associées** : `BankOpsOutboxBacklogOrDLQ`, `BankOpsCQRSProjectionLagHigh`
- **Impact** : Notifications retardées ou projection CQRS marquée `is_stale: true`. **Aucun impact sur l'intégrité des transferts déjà commités ni sur les lectures primaires (`consistency: "strong"`).**

## 1. Diagnostic
1. Vérifier que le worker `outbox_publisher` et le broker (si actif) sont joignables.
2. Lister les événements en échec dans `dead_letter_events` (lecture seule) :
```sql
SELECT id, outbox_event_id, consumer_name, event_type, attempts, left(error_message, 120), created_at
FROM dead_letter_events
WHERE replayed_at IS NULL
ORDER BY created_at ASC
LIMIT 50;
```

## 2. Remédiation humaine contrôlée
1. Corriger d'abord la cause racine (panne broker, timeout réseau, bug consumer).
2. Exécuter le rejeu audité (`replay_dead_letter_event`) avec un compte `admin` : chaque rejeu remet l'événement en `PENDING` et enregistre `DLQ_EVENT_REPLAYED` dans `audit_logs`.
3. Vérifier que `bankops_projection_lag_seconds` revient à `0` et que `GET /v1/accounts/{id}/statement-projection` affiche `is_stale: false`.
