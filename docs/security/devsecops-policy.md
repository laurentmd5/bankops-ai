# Politique DevSecOps, Gates CI & Registre de Triage — BankOps AI (Lot 5)

Ce document formalise les contrôles de sécurité automatisés exécutés dans [.github/workflows/ci.yml](../../.github/workflows/ci.yml) ainsi que la politique de traitement des findings (Cahier des charges §9 & §10.1).

---

## 1. Gates CI bloquants

Aucune image Docker n'est publiée sur **GHCR** (`ghcr.io/laurentmd5/bankops-ai`) tant que **tous** les gates ci-dessous ne sont pas verts :

| Contrôle | Outil | Portée | Politique de blocage |
|---|---|---|---|
| **Qualité & types** | `ruff`, `mypy --strict` | `app/`, `workers/`, `tests/` | 0 erreur tolérée |
| **Migrations & Invariants** | `alembic upgrade head`, `pytest` (PostgreSQL 16) | `FIN-001` à `FIN-015`, concurrence, Hypothesis, API/RBAC/IDOR, ODD | 100 % des tests verts |
| **Secrets** | **Gitleaks** (`v8.24.2`) | Historique Git complet (`fetch-depth: 0`) | Bloquant dès 1 secret détecté ; rotation immédiate en cas de fuite |
| **SAST Python** | **Bandit** (`-ll -ii`) | `app/`, `workers/` | Bloquant sur Medium/High severity & confidence |
| **Dépendances** | **pip-audit** (`--strict`) | Dépendances de production verrouillées (`uv.lock`) | Bloquant sur toute CVE connue |
| **Durcissement conteneur** | Vérification UID runtime (`10001`) + multi-stage `python:3.13-slim` | `Dockerfile` | Bloquant si l'image tourne en `root` |
| **Scan image** | **Trivy** (`ignore-unfixed: true`) | Image `bankops-ai:ci-scan` | Bloquant sur `CRITICAL` / `HIGH` corrigibles |
| **SBOM** | **Syft** (`spdx-json`) | Image `bankops-ai:ci-scan` | Archivé 30 jours par commit SHA en artifact GitHub Actions |
| **Publication immuable** | **GHCR** | Push sur `main` uniquement | Tag `sha-<commit>` + digest SHA-256 inscrit dans le Job Summary |

---

## 2. Procédure de triage des findings

Les scans seuls ne suffisent pas : tout finding détecté doit être :
1. **Corrigé** dans la PR (mise à jour dépendance, correctif code ou image de base), **ou**
2. **Accepté temporairement** dans le registre ci-dessous avec **justification technique, date d'expiration (max 30 jours) et responsable**. Aucune exception permanente n'est autorisée.

### Registre des exceptions actives

| ID | Outil | Finding / CVE | Justification | Responsable | Expiration |
|---|---|---|---|---|---|
| *(Aucune exception active)* | — | — | — | — | — |
