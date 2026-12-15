# RB-004 — Panne d'un SPOF & procédure de restauration PostgreSQL

## 1. Inventaire des SPOF assumés au MVP (ADR-008)

| Composant SPOF | Effet d'une panne | Comportement attendu (CAP) |
|---|---|---|
| **Contabo VPS** (`10.20.0.1`) | Perte de l'entrée HTTPS publique & hub WireGuard | API inaccessible de l'extérieur ; données PostgreSQL intactes sur AWS. |
| **AWS EC2 unique** (`10.20.0.2`) | Arrêt K3s + API + PostgreSQL primaire | Refus total des écritures (Cohérence forte privilégiée) ; restauration via backup chiffré. |
| **HomeLab VM** (`10.20.0.3`) | Indisponibilité MinIO / analytics | **Zéro impact** sur les transferts et l'API bancaire. |

## 2. Procédure de restauration PostgreSQL (Test RPO / RTO)
1. Récupérer le dernier dump chiffré depuis MinIO (`s3://bankops-backups/postgres/`) ou le stockage secondaire.
2. Déchiffrer dans un répertoire temporaire protégé (`chmod 700`), vérifier l'empreinte SHA-256.
3. Restaurer dans une instance PostgreSQL cible propre (`pg_restore --clean --if-exists`).
4. Exécuter `uv run alembic current` puis `GET /v1/admin/reconciliation` pour prouver `is_balanced == true` avant toute réouverture du trafic.
5. Consigner le RPO et le RTO mesurés dans le rapport de Game Day.
