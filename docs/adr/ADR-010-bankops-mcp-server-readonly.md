# ADR-010 : BankOps MCP Server strictement Read-Only (et séparation avec Grafana MCP)

- **Statut** : Accepté
- **Date** : 2026-12-15

## Contexte
L'agent AIOps (`BankOps SRE Agent`) doit consulter des signaux techniques (métriques, logs, traces, K8s) et des indicateurs métier bancaires (intégrité du ledger, santé de l'Outbox/DLQ, lag CQRS, SLO, Runbooks, ADR) sans multiplier les intégrations ad hoc dans son code de raisonnement et sans jamais disposer de privilèges d'écriture.

## Décision
1. **Séparation des responsabilités MCP** :
   - **Grafana MCP Server (existant/officiel)** : utilisé pour les requêtes Grafana natives (Mimir, Loki, Tempo, Pyroscope). Nous ne réimplémentons pas Grafana.
   - **BankOps MCP Server (`mcp_server/` dans le dépôt unifié `bankops-ai`)** : expose exclusivement le **contexte métier fintech agrégé** (ledger, réconciliation, outbox, lag CQRS), les **outils SRE BankOps** (SLO, règles d'alerte, graphe de dépendances), les **Resources documentaires** (Runbooks, ADR) et les **Prompts d'investigation**.
2. **Lecture seule imposée techniquement** :
   - Aucune interface mutative n'est enregistrée dans le serveur MCP (pas de transfert, pas de SQL libre, pas de `kubectl delete/exec`, pas de shell, pas de Terraform).
   - Aucune donnée personnelle client (PII : `email`, `iban`, `account_number`, `full_name`, `token`) n'est exposée : uniquement des agrégats, compteurs et statuts.
   - Confinement strict des chemins (`Path.resolve()`) sur les ressources documentaires pour bloquer tout *path traversal*.
   - Journal d'audit de chaque appel d'outil/ressource (`ALLOWED`/`DENIED`).
3. **Transport & exposition réseau** :
   - `stdio` pour le développement local et les tests.
   - `streamable-http` pour le déploiement distant, **strictement confiné au réseau privé** (intra-K3s / WireGuard `10.20.0.0/24`), jamais exposé publiquement sur Contabo Caddy.
4. **Organisation du dépôt** :
   - Hébergé dans le dépôt général `bankops-ai` (`mcp_server/`) afin de partager les schémas, la documentation, la CI DevSecOps et les tests sans fragmentation prématurée.

## Conséquences
- **Positives** : Standardisation des outils de l'agent AIOps, zéro duplication de Grafana, forte valeur pédagogique YouTube sur MCP sécurisé en fintech.
- **Négatives / Compromis** : Ajout du SDK `mcp` dans les dépendances de production (audité en continu par `pip-audit` et `Trivy`).
