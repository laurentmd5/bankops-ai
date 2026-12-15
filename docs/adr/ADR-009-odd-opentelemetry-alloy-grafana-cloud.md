# ADR-009 : Observability-Driven Development (ODD) avec OpenTelemetry, Alloy et Grafana Cloud

- **Statut** : Proposé (Validation Lot 0 requise)
- **Date** : 2026-12-15

## Contexte
L'observabilité dans BankOps AI n'est pas un ajout post-déploiement : elle fait partie intégrante de la conception (ODD) et sert de socle factuel aux SLI/SLO, aux alertes Slack et au futur agent AIOps read-only.

## Décision
1. **Cycle ODD intégré à chaque lot** : Chaque fonctionnalité définit ses signaux (métriques, logs structurés, traces) avant implémentation et inclut des **tests automatisés d'observabilité** vérifiant leur émission, la propagation `trace_id` et l'absence de PII.
2. **Instrumentation standardisée OpenTelemetry (OTel)** :
   - Traces distribuées : propagation W3C Trace Context (`traceparent`), spans HTTP FastAPI, spans SQLAlchemy/PostgreSQL, spans Outbox/Workers.
   - Métriques techniques + métier agrégées (ex. `bankops_transfers_total{status, currency}`, `bankops_transfer_duration_seconds`, `bankops_idempotency_hits_total`, `bankops_db_retries_total`, `bankops_outbox_oldest_pending_age_seconds`, `bankops_projection_lag_seconds`).
   - Logs JSON structurés corrélés (`trace_id`, `span_id`, `correlation_id`, `service`, `env`).
3. **Règles strictes de cardinalité et sécurité des télémétries** :
   - **Interdiction absolue** de mettre `account_id`, `customer_id`, `transaction_id`, `idempotency_key`, `email`, `token` ou `trace_id` en labels de métriques Prometheus.
   - Filtrage/redaction systématique (dans l'application et dans Grafana Alloy) des headers `Authorization`, JWT, mots de passe et champs sensibles avant export.
4. **Collecte & Backend progressifs** :
   - **Lot 3 (Local)** : Export OTLP local (collecteur léger / console / in-memory exporter pour les tests Pytest d'observabilité) sans dépendance cloud.
   - **Lot 8 (Cloud)** : **Grafana Alloy** sur chaque nœud (Contabo, AWS, HomeLab) exportant via OTLP/TLS vers **Grafana Cloud** (Mimir, Loki, Tempo, Pyroscope selon quotas du plan gratuit/choisi).
5. **Alerting indépendant de l'IA** : Les alertes symptomatiques (disponibilité, latence P95, erreurs 5xx, saturation DB, âge Outbox, lag CQRS, dérive réconciliation) partent directement de **Grafana Alerting → Slack**, indépendamment de l'agent AIOps.

## Alternatives considérées
- **Stack Prometheus + Loki + Tempo auto-hébergée sur AWS EC2** : Rejeté au MVP pour éviter de saturer la RAM de l'instance EC2 applicative et pour démontrer l'intégration Grafana Cloud + Pyroscope du cahier des charges.

## Conséquences
- **Positives** : Télémétrie portable (standard OTel), zéro dépendance vendeur dans le code applicatif, tests d'observabilité exécutables en CI locale.
- **Négatives / Compromis** : Vigilance requise sur les quotas Grafana Cloud (séries actives Mimir, volume de logs Loki, sampling Tempo).
