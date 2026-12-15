# Observability Design Spec (ODD) — BankOps AI (Lot 3)

Ce document est le livrable de la phase **Design** du cycle **Observability-Driven Development (ODD)** (ADR-009). Il définit formellement les signaux émis par le cœur bancaire, les règles de cardinalité et la politique de filtrage PII/secrets.

---

## 1. Catalogue des métriques (OpenTelemetry → Prometheus / Mimir)

| Métrique | Type | Labels autorisés (faible cardinalité) | Description |
|---|---|---|---|
| `bankops_http_requests_total` | Counter | `method`, `route`, `status_class` | Nombre de requêtes HTTP par route normalisée (template FastAPI) et classe HTTP (`2xx`/`4xx`/`5xx`) |
| `bankops_http_request_duration_seconds` | Histogram | `method`, `route` | Latence HTTP par route normalisée (base SLI P95 < 300 ms) |
| `bankops_transfers_total` | Counter | `transfer_type`, `currency`, `outcome` | Nombre d'opérations financières par type, devise et issue métier |
| `bankops_transfer_duration_seconds` | Histogram | `transfer_type`, `currency` | Durée d'exécution transactionnelle des commandes financières |
| `bankops_idempotency_hits_total` | Counter | `command_type`, `result` | Détections d'idempotence (`replayed`, `in_progress_conflict`, `payload_mismatch`) |
| `bankops_db_retries_total` | Counter | `reason` | Retries SQL bornés sur contention (`deadlock_40P01`, `serialization_40001`) |
| `bankops_reconciliation_discrepancies_total` | Counter | `result` | Résultats du rapprochement ledger vs soldes (`balanced`, `unbalanced`) |

### Labels strictement interdits sur les métriques (garde-fou runtime)
Pour prévenir toute explosion de cardinalité (Mimir/Prometheus) et toute fuite de données :
`account_id`, `customer_id`, `user_id`, `transaction_id`, `transfer_id`, `idempotency_key`, `email`, `iban`, `account_number`, `token`, `trace_id`, `span_id`, `correlation_id`.

---

## 2. Traces distribuées (OpenTelemetry → Tempo)

- **Propagation** : W3C Trace Context (`traceparent` / `tracestate`). Le `trace_id` actif est retourné dans le header `X-Trace-ID` et injecté dans chaque log JSON.
- **Spans principaux** :
  - `HTTP <METHOD> <ROUTE_TEMPLATE>` (span serveur HTTP)
  - `banking.transfer`, `banking.deposit`, `banking.withdrawal`, `banking.reversal`
  - `banking.reconcile_ledger`
- **Attributs autorisés** : `http.request.method`, `http.route`, `http.response.status_code`, `banking.currency`, `banking.transfer_type`, `banking.idempotency_replayed`, `banking.fraud_rule_version`, `banking.reconciliation_balanced`.

---

## 3. Logs structurés & sécurité des télémétries

- Format JSON avec `timestamp`, `level`, `logger`, `message`, `correlation_id`, `trace_id`, `span_id`.
- **Redaction systématique** (application + Alloy au Lot 8) : `authorization`, `password`, `password_hash`, `secret`, `token`, `access_token`, `jwt`, `api_key`, `email`, `iban`, `account_number`, `full_name`, `bearer`.
- Toute donnée issue des logs ou traces est traitée comme **non fiable** par le futur agent AIOps (Lot 10).

---

## 4. Vérification automatisée (ODD Phase Testing)

Les tests `tests/observability/` vérifient de manière déterministe via `InMemorySpanExporter` et `InMemoryMetricReader` :
1. La propagation W3C `traceparent` et la corrélation `trace_id` entre spans, headers HTTP et logs JSON.
2. L'émission effective des métriques HTTP et métier sur les scénarios nominal, replay idempotent, fonds insuffisants, retry deadlock et réconciliation.
3. Le blocage runtime des labels à forte cardinalité.
4. L'absence stricte de PII/secrets dans les logs et attributs de spans.
