# Threat Model Initial — BankOps AI (Lot 0)

> **Rappel** : BankOps AI est un simulateur éducatif utilisant exclusivement des données synthétiques. Ce threat model applique néanmoins les standards de sécurité fintech/DevSecOps à titre pédagogique et opérationnel.

---

## 1. Actifs critiques à protéger

1. **Intégrité du Ledger PostgreSQL** : Équilibre partie double, immuabilité des écritures, exactitude des soldes.
2. **Clés d'idempotence & unicité des transferts** : Prévention du double débit et du rejeu malveillant.
3. **Secrets & Identifiants** : Clés JWT, mots de passe DB, clés privées WireGuard, tokens Grafana Cloud / GitHub / Slack.
4. **Contrôle d'accès (AuthN/AuthZ)** : Isolement strict entre clients synthétiques, rôles `customer` vs `admin` vs `auditor`.
5. **Surface AIOps (BankOps SRE Agent)** : Garantie technique de lecture seule et protection contre la prompt injection via logs/traces/Git.
6. **Disponibilité des services critiques** : Protection de l'edge Contabo et de l'API AWS contre saturation/DDoS/tempêtes de retries.

---

## 2. Analyse des menaces (STRIDE + Fintech + AIOps)

| ID | Catégorie | Menace concrète | Impact | Mesures de mitigation | Lot de mise en œuvre |
|---|---|---|---|---|---|
| **TM-01** | Tampering / Fintech | **Double débit par race condition ou rejeu** (envois simultanés ou retry après timeout) | Critique | Contrainte `UNIQUE` PostgreSQL sur `idempotency_keys`, verrouillage `SELECT ... FOR UPDATE` ordonné, vérification `request_hash`, tests FIN-002..FIN-005 & FIN-007. | Lots 1 & 2 |
| **TM-02** | Tampering / Fintech | **Modification ou suppression d'écritures ledger** (bug applicatif ou accès DB abusif) | Critique | Immuabilité garantie par trigger PostgreSQL bloquant `UPDATE`/`DELETE` sur `ledger_entries`, réversions uniquement par écriture compensatrice (FIN-011), réconciliation périodique (FIN-012). | Lots 1 & 2 |
| **TM-03** | Tampering / Fintech | **Manipulation de montants / précision flottante / devises croisées** (montants négatifs, `0.001` EUR, `float` IEEE 754) | Haute | `Decimal` + `NUMERIC(20,4)`, validation stricte > 0 et précision par devise, rejet devises incompatibles, tests FIN-009/FIN-010 + Hypothesis. | Lots 1 & 2 |
| **TM-04** | Spoofing / Elevation | **Usurpation d'identité ou accès cross-compte (IDOR)** (un client lit ou débite le compte d'un autre client) | Critique | JWT signé avec expiration courte, contrôle systématique `account.owner_id == current_user.id` côté serveur, messages d'erreur neutres ne révélant pas l'existence d'un compte tiers (§3.1). | Lots 1 & 2 |
| **TM-05** | Information Disclosure | **Fuite de secrets ou données sensibles dans Git, logs ou traces OTel** | Haute | `.gitignore` strict, zéro secret en dur, redaction applicative + Alloy, Gitleaks en CI, tests d'observabilité vérifiant l'absence de tokens/PII dans les signaux. | Lots 1, 3, 5 |
| **TM-06** | Denial of Service | **Saturation API / DB par rafale de requêtes ou tempête de retries** | Moyenne | Rate limiting (Caddy edge + Redis applicatif), timeouts SQL (`lock_timeout`, `statement_timeout`), pool DB borné, retries avec backoff exponentiel + jitter. | Lots 1, 5, 6, 9 |
| **TM-07** | Network Exposure | **Exposition publique de PostgreSQL, Redis, Argo CD ou métriques internes** | Critique | Firewall strict (UFW/Security Groups), binding privé sur réseau interne K3s / WireGuard `10.20.0.0/24`, seul port `443` exposé sur Contabo Caddy. | Lots 6 & 7 |
| **TM-08** | Supply Chain | **Vulnérabilités dépendances Python, images Docker ou IaC** | Moyenne | Dépendances verrouillées (`uv.lock`), images Docker minimales non-root, Semgrep, Bandit, `pip-audit`, Trivy, Checkov, génération SBOM Syft en CI. | Lot 5 |
| **TM-09** | **AIOps / Prompt Injection** | **Logs, traces ou messages de commit contenant des instructions malveillantes** destinées à détourner le BankOps SRE Agent | Haute | Traitement strict des télémétries/Git comme **données non fiables** ; aucune exécution shell/kubectl/écriture ; allowlist stricte d'outils read-only ; séparation prompt système / données citées. | Lot 10 |
| **TM-10** | **AIOps / Privilege Escalation** | **Agent AIOps tentant une remédiation autonome** (restart pod, rollback, écriture DB) | Critique | Interdiction **technique** (pas seulement par prompt) : RBAC Kubernetes limité à `get/list/watch` sur namespaces autorisés sans accès `secrets`, Grafana service account viewer minimal, GitHub token read-only, aucun accès DB écriture. | Lot 10 |
| **TM-11** | Availability / SPOF | **Panne d'un SPOF (Contabo, EC2 unique, PostgreSQL, WireGuard, HomeLab)** | Haute | HomeLab découplé du chemin critique ; backups chiffrés PostgreSQL hors machine vers MinIO + tests de restauration réguliers ; runbooks et Game Days. | Lots 6 & 9 |

---

## 3. Surface d'attaque par frontière de confiance

1. **Frontière Internet ↔ Contabo Edge (`443/TCP`)** : TLS forcé, rate limiting, headers de sécurité, filtrage routes admin.
2. **Frontière Contabo ↔ AWS (`WireGuard 10.20.0.0/24`)** : Chiffrement WireGuard, `AllowedIPs` minimaux, ports K3s ingress uniquement.
3. **Frontière AWS ↔ HomeLab (`WireGuard 10.20.0.3`)** : Flux unidirectionnels maîtrisés (backups/analytics asynchrones uniquement), aucune autorisation d'écriture du HomeLab vers le ledger primaire.
4. **Frontière Application ↔ Grafana Cloud / Slack** : Export TLS sortant uniquement ; télémétries filtrées ; alertes critiques indépendantes de l'agent IA.
