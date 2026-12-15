# ADR-008 : Topologie cloud hybride (Contabo Edge + AWS K3s + HomeLab non-critique)

- **Statut** : Proposé (Validation Lot 0 requise — Aucune dépense cloud avant validation Lot 6)
- **Date** : 2026-12-15

## Contexte
BankOps AI vise à démontrer une infrastructure hybride réaliste (Terraform, Ansible, WireGuard, Caddy, K3s, Argo CD) avec maîtrise des coûts et honnêteté architecturale sur les points de défaillance uniques (SPOF).

## Décision
1. **Trois zones aux responsabilités strictement séparées** :
   - **Contabo VPS (`10.20.0.1`)** : Point d'entrée public unique. Docker Compose avec **Caddy** (TLS automatique, reverse proxy, rate limiting edge) + **WireGuard Hub** + Grafana Alloy. Aucune base de données primaire.
   - **AWS EC2 (`10.20.0.2`)** : Cœur applicatif. Cluster **K3s** mono-nœud hébergeant FastAPI, Workers, **PostgreSQL primaire** (volume EBS chiffré), Redis, moteur antifraude, **Argo CD** et Grafana Alloy. Aucune exposition publique directe de PostgreSQL ou Redis.
   - **HomeLab VM (`10.20.0.3`)** : Laboratoire non critique. Docker Compose avec **MinIO** (stockage backups chiffrés et datasets synthétiques), générateur de données, analytics worker et Alloy. **Jamais sur le chemin critique des transferts.**
2. **Réseau privé WireGuard (`10.20.0.0/24`)** :
   - Contabo est hub VPN ; le HomeLab initie la connexion sortante avec `PersistentKeepalive = 25` pour traverser le NAT domestique.
   - **Interdiction d'étirer un cluster Kubernetes** sur les trois sites (latence WAN et split-brain etcd/k3s).
3. **Outillage IaC & GitOps** :
   - **Terraform** provisionne les ressources cloud (EC2, VPC/SG, EBS, DNS, etc.).
   - **Ansible** configure les OS, firewalls (UFW/iptables), WireGuard, Caddy et l'installation de K3s.
   - **Argo CD** synchronise les manifests Kubernetes (Kustomize overlays `dev`/`staging`/`demo`) depuis le dépôt `bankops-ai-infrastructure`.
   - **Registre d'images** : **GHCR** recommandé par défaut (coût nul, intégration GitHub Actions native), ECR en alternative documentée.
4. **SPOF explicitement documentés et assumés au MVP** :
   - Contabo VPS (point d'entrée + hub VPN),
   - EC2 AWS unique (K3s mono-nœud),
   - PostgreSQL primaire unique (mitigé par backups chiffrés réguliers + tests de restauration documentés RPO/RTO).

## Alternatives considérées
- **Cluster K3s multi-sites Contabo + AWS + HomeLab** : Rejeté (instabilité WAN, faux sentiment de haute disponibilité).
- **Tout héberger sur AWS (ALB + EKS + RDS Multi-AZ)** : Rejeté pour des raisons de coût pédagogique et de perte du volet hybride WireGuard/HomeLab.

## Conséquences
- **Positives** : Architecture hybride démontrable à coût maîtrisé, séparation nette des responsabilités, honnêteté SRE sur les SPOF.
- **Négatives / Compromis** : Pas de haute disponibilité active-active au MVP ; dépendance au tunnel WireGuard Contabo ↔ AWS pour le trafic entrant.
