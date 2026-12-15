# Modèle de Postmortem Sans Blâme — BankOps AI

- **ID Incident** : `INC-YYYY-MM-DD-001`
- **Gravité** : `SEV-1` / `SEV-2` / `SEV-3`
- **Date & Durée** : `YYYY-MM-DD HH:MM UTC` → `HH:MM UTC` (Durée : `XX min`)
- **Auteur(s)** : *(Humain — validé après revue)*

## 1. Résumé exécutif & Impact
- Services et SLI/SLO impactés (disponibilité, latence P95, Error Budget consommé).
- **Intégrité du ledger** : Confirmée intacte (`reconcile_ledger().is_balanced == true`) / Écart détecté.

## 2. Chronologie factuelle (UTC)
| Heure (UTC) | Événement / Signal observé | Source (Grafana / Slack / Argo CD / Humain) |
|---|---|---|
| `HH:MM` | Déclenchement alerte Grafana → Slack | Grafana Alerting |
| `HH:MM` | Rapport d'investigation read-only BankOps SRE Agent | BankOps SRE Agent |
| `HH:MM` | Validation humaine et exécution du runbook `RB-xxx` | Opérateur SRE |
| `HH:MM` | Retour à la normale & réconciliation vérifiée | API `/admin/reconciliation` |

## 3. Facteurs contributifs (sans blâme)
- Cause technique racine.
- Ce qui a bien fonctionné (détection, garde-fous, runbook).
- Ce qui a freiné la détection ou la résolution.

## 4. Plan d'actions suivi
| Action | Type (Test QA / Code / Alerte / Runbook / ADR) | Responsable | Échéance | Statut |
|---|---|---|---|---|
| Ajouter un test de non-régression couvrant le scénario | Test QA | — | — | À faire |
