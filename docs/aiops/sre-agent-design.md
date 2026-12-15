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

## 2. Garde-fous techniques imposés (TM-09 & TM-10)

1. **Allowlist d'outils en lecture seule** ([aiops/guardrails.py](../../aiops/guardrails.py)) : tout appel hors `READ_ONLY_TOOL_ALLOWLIST` (ex. `restart_pod`, `execute_shell`, `write_db`, `kubectl_exec`, `terraform_apply`) lève `ForbiddenToolError` et est journalisé comme `DENIED`.
2. **RBAC Kubernetes techniquement borné** ([aiops/rbac/k8s-readonly-rbac.yaml](../../aiops/rbac/k8s-readonly-rbac.yaml)) : uniquement `get`, `list`, `watch` sur `pods`, `events`, `services`, `configmaps`, `deployments`, `replicasets`, `statefulsets`. **Aucun accès `secrets` ni `pods/exec`**.
3. **Défense contre la Prompt Injection** : les logs, traces, événements K8s et commits Git sont neutralisés par `sanitize_untrusted_telemetry()` et signalés dans `prompt_injection_warnings`.
4. **Honnêteté épistémique** : séparation explicite entre **faits observés**, **hypothèses candidates** (confiance bornée `< 1.0`) et **vérifications humaines recommandées**.
