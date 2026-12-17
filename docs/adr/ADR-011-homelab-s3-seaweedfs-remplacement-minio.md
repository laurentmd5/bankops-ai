# ADR-011 : Remplacement de MinIO par SeaweedFS (S3 Open Source) sur le HomeLab

- **Statut** : Accepté
- **Date** : 2026-12-17

## Contexte
L'architecture initiale mentionnait MinIO sur la VM HomeLab (`10.20.0.3`) pour stocker les sauvegardes chiffrées PostgreSQL et les jeux de données synthétiques. L'édition communautaire open-source de MinIO n'étant plus disponible / maintenue dans des conditions adaptées à un laboratoire éducatif reproductible, une alternative véritablement open-source et compatible S3 est requise.

## Décision
Adopter **SeaweedFS** (`chrislusf/seaweedfs`, licence **Apache-2.0**) comme stockage objet compatible S3 sur la VM HomeLab (`10.20.0.3`) :
1. **Licence permissive** : Apache-2.0, sans restriction commerciale pour les démonstrations et étudiants.
2. **Compatibilité S3 native** : utilisable directement avec `aws s3` / `rclone` / `boto3` via un simple endpoint `http://10.20.0.3:8333` (ou TLS interne).
3. **Simplicité pédagogique** : démarre en un seul conteneur Docker Compose (`weed server -s3`) sans phase de bootstrap de layout complexe.
4. **Règle d'isolation inchangée (ADR-008)** : SeaweedFS sur le HomeLab n'est **jamais** sur le chemin critique des transferts bancaires.

## Alternatives considérées
- **Garage (`dxflrs/garage`, AGPLv3)** : Très léger en Rust et excellent pour le multi-sites, mais nécessite un bootstrap manuel de layout (`garage layout assign/apply`) qui alourdit la reproductibilité rapide sur YouTube. Reste une excellente alternative documentée.
- **AWS S3 natif uniquement** : Rejeté comme unique stockage car il supprimerait le cas d'usage pédagogique du flux hybride AWS → WireGuard → HomeLab.

## Conséquences
- **Positives** : 100 % open-source pérenne, zéro coût cloud supplémentaire pour les archives/datasets, reproductible en une commande Docker Compose.
- **Négatives / Compromis** : Mise à jour des schémas et scripts de backup (`infra/homelab/`) vers SeaweedFS S3 (port `8333`).
