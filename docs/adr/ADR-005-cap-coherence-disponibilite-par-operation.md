# ADR-005 : Arbitrages du théorème CAP par opération

- **Statut** : Proposé (Validation Lot 0 requise)
- **Date** : 2026-12-15

## Contexte
Dans une architecture distribuée hybride (Contabo + AWS + HomeLab + Grafana Cloud), les partitions réseau sont inévitables. Qualifier globalement l'application de « CP » ou « AP » est techniquement inexact : l'arbitrage Cohérence vs Disponibilité doit être défini par opération et par dépendance.

## Décision
Documenter et implémenter le comportement de chaque famille d'opérations en cas de partition réseau ou d'indisponibilité d'une dépendance :

| Opération / Composant | Priorité en partition | Comportement attendu en cas de panne / partition |
|---|---|---|
| **Transferts, dépôts, retraits, réversions** | **Cohérence forte (C)** | Si PostgreSQL primaire est injoignable → **refus explicite (`503 Service Unavailable`)**. Jamais d'acceptation optimiste hors-ligne sur un solde potentiellement obsolète. |
| **Lecture de solde critique** (`GET /accounts/{id}/balance?consistency=strong`) | **Cohérence forte (C)** | Lecture directe sur PostgreSQL primaire. Si indisponible → `503`. |
| **Consultation historique / reporting** (projection CQRS) | **Disponibilité + Cohérence éventuelle (A/EC)** | Lecture sur projection avec exposition explicite de `as_of` / `projection_lag_seconds`. Ne sert jamais à autoriser un débit. |
| **Notifications** (email/Slack/webhook simulés) | **Disponibilité (A)** | Événement conservé dans l'Outbox PostgreSQL ; livraison différée avec retries bornés et DLQ. |
| **Analytics & HomeLab (MinIO / datasets)** | **Disponibilité / Découplage total** | Coupure VPN Contabo ↔ HomeLab : **aucun impact** sur les transferts ni sur l'API bancaire. |
| **Redis (rate limit / cache)** | **Dégradation contrôlée** | Si Redis est indisponible : bascule vers fallback local conservateur pour le rate limiting (ou refus sur endpoints critiques selon politique configurée) ; **aucun impact** sur l'exactitude comptable. |
| **Moteur Antifraude / ML externe** | **Dégradation contrôlée** | Règles déterministes locales toujours actives (montant max, statut compte). Si le scoring ML est injoignable : politique explicite configurable (`fail-closed` au-dessus d'un seuil de montant élevé, `fail-open` avec flag d'audit `FRAUD_SCORE_UNAVAILABLE` pour petits montants simulés). |

## Alternatives considérées
- **Accepter les transferts en file d'attente lorsque PostgreSQL est indisponible (mode AP)** : Rejeté, car cela expose au double débit et aux découverts non contrôlés lors de la réconciliation.

## Conséquences
- **Positives** : Discours pédagogique rigoureux sur CAP (épisode YouTube 04), comportements de panne testables en Game Days (Lot 9).
- **Négatives / Compromis** : La disponibilité en écriture dépend directement de PostgreSQL primaire sur AWS (SPOF assumé et documenté au MVP).
