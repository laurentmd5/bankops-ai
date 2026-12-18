# Guide de Déploiement Hybride — BankOps AI (AWS + Contabo + HomeLab)

> **Avertissement coûts & sécurité** : Ce guide provisionne des ressources réelles payantes (AWS EC2/EBS/EIP et Contabo VPS). Toujours exécuter `terraform plan` avant `terraform apply`, activer une alerte de budget AWS, et utiliser `infra/scripts/destroy-lab.sh` dès la fin des sessions de démonstration.

---

## Estimation honnête des coûts mensuels (laboratoire 24/7)

| Zone | Ressources indicatives | Ordre de grandeur mensuel |
|---|---|---|
| **AWS (`eu-west-3`)** | 1× `t3.medium` + 60 Go EBS `gp3` chiffré + 1× EIP | ~35–42 € / mois (ou ~5 € si arrêté hors sessions de tournage) |
| **Contabo VPS** | VPS entrée de gamme (Caddy TLS + WireGuard Hub + Alloy) | ~5–8 € / mois |
| **HomeLab VM** | SeaweedFS S3 (Apache-2.0) + Alloy + Analytics | 0 € (matériel local) |
| **Grafana Cloud** | Plan Free Tier (Mimir, Loki, Tempo, Pyroscope, Alerting) | 0 € (dans les quotas gratuits) |
| **GitHub + GHCR** | Dépôt, GitHub Actions, images conteneurs | 0 € (dans les quotas gratuits) |

---

## Phase 0 — Prérequis opérateur

1. **Outils locaux** : `terraform` (>= 1.12), `ansible` (sous WSL2 Linux), `aws` CLI, `kubectl`, `k6`.
2. **Comptes prêts** :
   - Compte AWS + profil CLI configuré (`aws sts get-caller-identity`) + Key Pair EC2 créée (`bankops-demo-key`).
   - VPS Contabo actif avec IP publique fixe et nom de domaine pointant vers cette IP (enregistrement DNS `A`).
   - Stack Grafana Cloud créée (instance ID + OTLP endpoint + OTLP token read/write pour Alloy).
   - Webhook Slack créé pour `#bankops-alerts` (branché directement dans Grafana Alerting).
3. **Générer les 3 paires de clés WireGuard** (hors Git, à stocker dans Ansible Vault) :
   ```bash
   wg genkey | tee contabo.key | wg pubkey > contabo.pub
   wg genkey | tee aws.key     | wg pubkey > aws.pub
   wg genkey | tee homelab.key | wg pubkey > homelab.pub
   ```

---

## Phase 1 — Provisionner l'infrastructure AWS (Terraform)

```bash
cd infra/terraform/aws
cp terraform.tfvars.example terraform.tfvars
# Éditer terraform.tfvars : ami_id Ubuntu 24.04 eu-west-3, contabo_public_ip_cidr, admin_ssh_cidr, ssh_key_name

terraform init
terraform validate
terraform plan -out=tfplan
# Vérifier le plan : 0 exposition publique de PostgreSQL (5432) ou Redis (6379), IMDSv2 requis, EBS chiffré KMS
terraform apply tfplan
```

Noter la sortie `k3s_public_eip` pour la Phase 2.

---

## Phase 2 — Configurer OS, WireGuard `10.20.0.0/24` et K3s (Ansible)

```bash
cd infra/ansible
# Mettre à jour une copie locale (ignorée par Git) de inventory/hosts.ini avec les vraies IP
ansible-playbook -i inventory/hosts.local.ini playbooks/site.yml --ask-vault-pass
```

Vérifier le maillage WireGuard depuis Contabo (`10.20.0.1`) :
```bash
sudo wg show
ping -c 3 10.20.0.2   # AWS K3s Core
ping -c 3 10.20.0.3   # HomeLab VM (NAT initiator avec PersistentKeepalive=25)
```

---

## Phase 3 — Démarrer Contabo Edge (Caddy) et HomeLab (SeaweedFS S3)

### Sur Contabo (`10.20.0.1`)
```bash
cd infra/contabo
# Créer .env avec BANKOPS_PUBLIC_DOMAIN et les variables GRAFANA_CLOUD_*
docker compose up -d
```

### Sur HomeLab (`10.20.0.3` — strictement non critique)
```bash
cd infra/homelab
cp seaweedfs/s3.json.example seaweedfs/s3.json
# Remplacer accessKey / secretKey dans seaweedfs/s3.json (ignoré par Git)
docker compose up -d
```

---

## Phase 4 — Secrets Kubernetes hors Git & Déploiement GitOps (Argo CD)

Sur le nœud K3s AWS (`10.20.0.2`) :

1. Créer le namespace et les secrets **hors Git** (voir `infra/kubernetes/base/secrets.example.txt`) :
   ```bash
   kubectl apply -f infra/kubernetes/base/namespace.yaml
   kubectl -n bankops create secret generic bankops-postgres-secrets \
     --from-literal=password='<MOT_DE_PASSE_ALEATOIRE_FORT>'
   kubectl -n bankops create secret generic bankops-api-secrets \
     --from-literal=DATABASE_URL='postgresql+psycopg://bankops:<MOT_DE_PASSE_ALEATOIRE_FORT>@bankops-postgres:5432/bankops' \
     --from-literal=REDIS_URL='redis://bankops-redis:6379/0' \
     --from-literal=JWT_SECRET_KEY='<CLE_JWT_ALEATOIRE_64_CHARS>'
   ```
2. Installer Argo CD (namespace `argocd`, non exposé publiquement) et appliquer l'Application :
   ```bash
   kubectl create namespace argocd
   kubectl apply -n argocd -f https://raw.githubusercontent.com/argoproj/argo-cd/stable/manifests/install.yaml
   kubectl apply -f infra/argocd/applications/bankops-demo.yaml
   ```
   Argo CD exécute automatiquement le hook `PreSync` (`bankops-alembic-migrate`), puis déploie `bankops-postgres`, `bankops-redis` et `bankops-api` (`UID 10001`, `readOnlyRootFilesystem: true`).

---

## Phase 5 — Vérifications post-déploiement (Smoke, Réconciliation & Résilience)

```bash
# 1. Probes via Contabo HTTPS -> WireGuard -> AWS K3s
curl -sSf https://api.bankops-demo.example.com/health/live
curl -sSf https://api.bankops-demo.example.com/health/ready

# 2. Smoke test synthétique k6
BANKOPS_BASE_URL=https://api.bankops-demo.example.com k6 run k6/smoke.js

# 3. Vérifier l'intégrité comptable (jeton admin/auditor)
curl -sSf -H "Authorization: Bearer <ADMIN_JWT>" \
  https://api.bankops-demo.example.com/v1/admin/reconciliation

# 4. Vérifier l'isolation HomeLab : arrêter SeaweedFS sur 10.20.0.3 et confirmer que les transferts restent 201 OK
```

---

## Phase 6 — Maîtrise des coûts (Nettoyage fin de session)

```bash
bash infra/scripts/destroy-lab.sh
```
