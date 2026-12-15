# Rapport d'Audit Initial — BankOps AI (Lot 0)

> **Avertissement simulateur** : BankOps AI est un **simulateur bancaire éducatif et démonstrateur technique**. Aucune opération financière réelle, aucune donnée bancaire ou personnelle réelle, aucune prétention de conformité réglementaire (PCI DSS, DSP2, etc.).

- **Date de l'audit** : 15 décembre 2026
- **Périmètre audité** : Espace de travail `e:\BankOps`, état Git, outillage local Windows, cahier des charges (`BankOps_AI_Cahier_des_charges_technique.docx`), schéma d'architecture (`BankOps AI Hybrid Banking Architecture.png`).
- **Statut du dépôt** : Greenfield (aucun code applicatif ni infrastructure implémenté à ce stade).

---

## 1. Ce qui existe actuellement

| Élément | Chemin / Version | Statut | Observations |
|---|---|---|---|
| Cahier des charges v1.0 | `e:\BankOps\BankOps_AI_Cahier_des_charges_technique.docx` | Présent | Complet (18 sections, lots 0 à 11, cas FIN-001 à FIN-015, programme YouTube 14 épisodes). |
| Diagramme d'architecture visuel | `e:\BankOps\BankOps AI Hybrid Banking Architecture.png` | Présent | Infographie de synthèse (voir section 4 pour les écarts relevés). |
| Python | `3.13.3` | Installé | Compatible FastAPI, SQLAlchemy 2, Pydantic v2, Pytest, Hypothesis. |
| `uv` | `0.12.0` | Installé | Excellent outil moderne pour gestion reproductible des dépendances et environnements Python. |
| Git | `2.49.0.windows.1` | Installé | Disponible, mais aucun dépôt Git initialisé dans `e:\BankOps`. |
| Terraform | `1.12.1` | Installé | Fonctionnel mais en retard par rapport à la `1.17.3` (mise à jour recommandée avant le Lot 6). |
| WSL | `C:\WINDOWS\system32\wsl.exe` | Présent | Peut servir à héberger Docker Engine / PostgreSQL / Ansible si Docker Desktop n'est pas utilisé. |

---

## 2. Ce qui manque (bloquants et prérequis par lot)

| Élément manquant | Criticité | Lot concerné | Impact & Action requise |
|---|---|---|---|
| Initialisation Git & structure de dépôts (`bankops-ai` vs `bankops-ai-infrastructure`) | **Haute** | Lot 0 / 1 | Décider si `e:\BankOps` devient le dépôt `bankops-ai` ou un dossier parent contenant les deux dépôts. |
| **Docker** (Docker Desktop ou Docker Engine sous WSL2) | **Bloquante** | Lot 1 / 2 | Indispensable pour exécuter PostgreSQL 16+ et Redis en conteneurs locaux pour les tests de concurrence réels (le cahier des charges interdit de se limiter à SQLite). |
| PostgreSQL local (alternative temporaire à Docker) | Moyenne | Lot 1 / 2 | Non installé sur le PATH Windows (`psql` absent). Docker Compose est fortement préférable pour la reproductibilité. |
| `k6` | Basse (à ce stade) | Lot 9 | À installer ou exécuter via conteneur Docker au Lot 9. |
| `ansible`, `kubectl` | Basse (à ce stade) | Lots 6 / 7 | Ansible fonctionne nativement sous WSL2 Linux ; `kubectl` à installer au Lot 7. |
| Scaffolding applicatif (`pyproject.toml`, `app/`, `migrations/`, `tests/`, `compose.yaml`) | Normale | Lot 1 | À créer uniquement après validation du Lot 0. |

---

## 3. État d'avancement global (distinction stricte)

- **Implémenté** : Documentation Lot 0 uniquement (audit, C4/séquences, ADR 001 à 009, threat model, backlog).
- **Testé** : Aucun code ni test exécuté à ce stade.
- **Simulé** : Aucun.
- **À faire** : Lots 1 à 11 (à démarrer par le Lot 1 après validation humaine).

---

## 4. Incohérences et ambiguïtés relevées

L'audit croisé du cahier des charges DOCX et du schéma PNG a identifié 5 points à clarifier ou corriger :

1. **Double sens de l'acronyme « ODD »** :
   - Dans le cahier des charges (§6), **ODD** désigne **Observability-Driven Development**.
   - Dans le coin inférieur droit de l'infographie PNG, un bloc « Impact & ODD » cite les **Objectifs de Développement Durable de l'ONU (8, 9, 16)**.
   - *Recommandation* : Garder **ODD = Observability-Driven Development** dans tout le code, la doc et les cours, et si le lien avec les Objectifs de Développement Durable est mentionné en vidéo, l'écrire en toutes lettres pour éviter toute confusion pédagogique.
2. **PostgreSQL Réplique sur HomeLab** :
   - Le PNG montre `PostgreSQL (Réplique/Analytics)` sur la VM HomeLab.
   - Le cahier des charges (§2, §4.2) précise que le HomeLab héberge `Docker Compose, MinIO, générateur de données, analytics worker, Alloy` et ne doit jamais être sur le chemin critique.
   - *Recommandation* : Ne pas mettre en place de réplication synchrone PostgreSQL vers le HomeLab. Si une base analytics est ajoutée plus tard sur le HomeLab, elle sera alimentée de manière strictement asynchrone (export batch/MinIO ou consommateur de projection) afin de ne jamais impacter la base primaire AWS (ni risquer de bloquer les WAL en cas de coupure VPN).
3. **Registre de conteneurs (`GHCR` vs `ECR`)** :
   - Le PNG mentionne `Docker + ECR`, tandis que le cahier des charges (§2, §15) laisse le choix ouvert entre `GHCR` et `ECR`.
   - *Recommandation* : Commencer par **GHCR** (gratuit pour dépôt public/privé dans les quotas GitHub, zéro coût AWS supplémentaire, intégration native GitHub Actions) et garder ECR en option documentée si besoin d'IAM AWS pur.
4. **Coquilles textuelles sur l'infographie PNG** :
   - Quelques artefacts de génération d'image sont visibles (`Hybrid Cloud Bànnking`, `Observability-Driven Dmentment`, `Mimi (Méetriques)`).
   - *Recommandation* : Ne pas réutiliser telle quelle pour les miniatures/supports YouTube sans retouche, ou s'appuyer sur les diagrammes Mermaid/C4 versionnés dans `docs/architecture/`.
5. **Architecture de dépôts (`e:\BankOps`)** :
   - Le cahier des charges recommande deux dépôts (`bankops-ai` et `bankops-ai-infrastructure`), alors que l'espace de travail actuel est un dossier unique `e:\BankOps`.
   - *Recommandation* : Confirmer avant le Lot 1 si `e:\BankOps` devient le dépôt `bankops-ai` (et `bankops-ai-infrastructure` est créé à côté plus tard) ou si `e:\BankOps` est le dossier parent contenant `bankops-ai/` et `bankops-ai-infrastructure/`.

---

## 5. Risques majeurs identifiés

| ID | Risque | Probabilité | Impact | Mitigation prévue |
|---|---|---|---|---|
| R-01 | **Absence de Docker local** empêchant d'exécuter les tests de concurrence sur PostgreSQL réel | Haute (actuellement absent) | Critique | Installer Docker Desktop ou activer Docker Engine dans WSL2 avant le Lot 1/2. |
| R-02 | **Sur-ingénierie prématurée** (Kafka, microservices, K3s multi-cluster) diluant l'intégrité du ledger | Moyenne | Haute | Monolithe modulaire FastAPI + PostgreSQL ACID + Outbox table d'abord (ADR-001, ADR-007). |
| R-03 | **Faille d'intégrité comptable sous concurrence** (double débit, solde négatif, deadlock non géré) | Moyenne | Critique | Verrouillage déterministe `SELECT ... FOR UPDATE`, contrainte unique DB sur idempotence, tests FIN-001..FIN-012 + Hypothesis sur PostgreSQL réel. |
| R-04 | **Dérive des coûts cloud** (EC2, EBS, transfert inter-régions, quotas Grafana Cloud) | Moyenne | Moyenne | Lots 1 à 5 100 % locaux ; scripts `terraform destroy` et budgets/alertes de facturation avant Lot 6. |
| R-05 | **SPOF non assumés** (Contabo edge, EC2 unique, PostgreSQL primaire unique, tunnel WireGuard) | Certaine (par design MVP) | Haute | Documenter explicitement les SPOF, tester les sauvegardes/restaurations et démontrer les pannes en Game Days (Lot 9). |
| R-06 | **Fuite de PII/secrets ou prompt injection** dans l'agent AIOps | Moyenne | Haute | Données 100 % synthétiques, scrubbing OTel/Alloy, RBAC read-only technique, allowlist stricte d'outils (Lot 10). |

---

## 6. Hypothèses de travail

- **H1** : Le développement des Lots 1 à 5 se fait intégralement en local (Windows + WSL2/Docker), sans aucune dépense cloud.
- **H2** : Python `3.13` + `uv` est la toolchain de référence pour `bankops-ai` (à verrouiller via `.python-version` et `uv.lock`).
- **H3** : Devise par défaut pour les exemples pédagogiques : `XOF` (Franc CFA, 0 décimale ou 2 selon convention — à confirmer) et `EUR` / `USD` (2 décimales), stockées en `NUMERIC(20, 4)` avec validation stricte de la précision mineure par devise.
- **H4** : Aucune dépense cloud (AWS, Contabo, Grafana Cloud payant) ne sera engagée avant validation explicite au moment du Lot 6.

---

## 7. Estimation macroscopique par lot (taille relative)

| Lot | Intitulé | Taille relative | Prérequis clé |
|---|---|---|---|
| **Lot 0** | Discovery, Audit, C4, ADR, Threat Model, Backlog | S | Aucun (en cours) |
| **Lot 1** | Banking Core & Ledger (FastAPI + PostgreSQL + Alembic) | L | Validation Lot 0 + Docker/PostgreSQL |
| **Lot 2** | QA Bancaire Avancé (FIN-001..FIN-012, Hypothesis, Concurrence) | L | Lot 1 |
| **Lot 3** | ODD Local (OpenTelemetry, métriques/logs/traces, tests signaux) | M | Lot 2 |
| **Lot 4** | Async & CQRS (Outbox, workers, projections, lag, FIN-013..FIN-015) | L | Lot 3 |
| **Lot 5** | Containerisation & CI DevSecOps (Docker non-root, GitHub Actions) | M | Lot 4 |
| **Lot 6** | Cloud Hybride & WireGuard (Terraform, Ansible, Contabo, AWS, HomeLab) | XL | Lot 5 + validation budget cloud |
| **Lot 7** | Kubernetes (K3s) & GitOps (Argo CD) | L | Lot 6 |
| **Lot 8** | Observabilité Cloud (Alloy, Grafana Cloud, SLO, Alertes Slack) | M | Lot 7 |
| **Lot 9** | Performance & Résilience (k6, Pyroscope, Game Days, SPOF) | M | Lot 8 |
| **Lot 10** | Agent AIOps Read-Only (BankOps SRE Agent + évaluations) | L | Lot 8/9 |
| **Lot 11** | Documentation finale & Parcours Formation YouTube (14 modules) | M | Tous lots |
