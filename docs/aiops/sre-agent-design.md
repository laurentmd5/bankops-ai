# BankOps SRE Agent — Architecture AIOps Strictement Read-Only (Lot 10)

Le **BankOps SRE Agent** est un assistant d'investigation d'incidents spécialisé pour BankOps AI. Il complète Grafana Assistant sans jamais le remplacer, et n'est **jamais** placé sur le chemin critique de l'alerting (Grafana → Slack reste 100 % indépendant).

---

## 1. Flux d'incident contrôlé

```mermaid
sequenceDiagram
    autonumber
    participant G as Grafana Alerting
    participant S as Slack (#bankops-alerts)
    participant A as BankOps SRE Agent (Read-Only)
    participant H as Opérateur SRE Humain

    G->>S: Alerte symptomatique immédiate (indépendante de l'IA)
    G-->>A: Webhook événement d'alerte
    A->>A: Allowlist stricte (query_metrics/logs/traces, list_k8s_events, read_runbook)
    A->>A: Sanitisation anti prompt-injection (données non fiables)
    A->>S: Rapport structuré (Faits, Hypothèses + confiance < 100%, Runbook, Audit Trail)
    H->>H: Vérification humaine & exécution du runbook / rollback GitOps
```

---

## 2. Capacités clés (Alert Fatigue, Priorisation Bancaire & RCA)

1. **Réduction de l'Alert Fatigue (`investigate_alert_storm`)** : regroupe `N` alertes symptômes en cascade en **1 seul incident corrélé** (avec taux de réduction de bruit mesuré, ex. `8 alertes → 1 incident = -87,5 %`).
2. **Priorisation métier bancaire (`P0`–`P3`)** ([aiops/correlation.py](../../aiops/correlation.py)) :
   - `P0` : atteinte à l'intégrité du ledger (`BankOpsAccountingInvariantViolation`).
   - `P1` : impact direct sur les transferts / 5xx / latence P95.
   - `P2` : dégradation asynchrone tolérable (Outbox, DLQ, lag CQRS).
   - `P3` : services non critiques (HomeLab / analytics) sans impact sur le cœur bancaire.
3. **RCA accélérée par chaîne d'appels (`find_call_chain_bottleneck`)** : parcourt les arbres de spans OpenTelemetry (ex. `contabo-caddy → bankops-api → postgresql-primary:SELECT accounts FOR UPDATE`), croise avec les déploiements récents et produit une **synthèse exécutive Slack** en 3 lignes (toujours avec confiance bornée `< 100 %` et validation humaine obligatoire).

---

## 3. Garde-fous techniques imposés (TM-09 & TM-10)

1. **Allowlist d'outils en lecture seule** ([aiops/guardrails.py](../../aiops/guardrails.py)) : tout appel hors `READ_ONLY_TOOL_ALLOWLIST` (ex. `restart_pod`, `execute_shell`, `write_db`, `kubectl_exec`, `terraform_apply`) lève `ForbiddenToolError` et est journalisé comme `DENIED`.
2. **RBAC Kubernetes techniquement borné** ([aiops/rbac/k8s-readonly-rbac.yaml](../../aiops/rbac/k8s-readonly-rbac.yaml)) : uniquement `get`, `list`, `watch` sur `pods`, `events`, `services`, `configmaps`, `deployments`, `replicasets`, `statefulsets`. **Aucun accès `secrets` ni `pods/exec`**.
3. **Défense contre la Prompt Injection** : les logs, traces, événements K8s et commits Git sont neutralisés par `sanitize_untrusted_telemetry()` et signalés dans `prompt_injection_warnings`.
4. **Honnêteté épistémique** : séparation explicite entre **faits observés**, **hypothèses candidates** (confiance bornée `< 1.0`) et **vérifications humaines recommandées**.
