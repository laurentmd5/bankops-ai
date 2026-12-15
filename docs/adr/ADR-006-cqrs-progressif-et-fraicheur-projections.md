# ADR-006 : CQRS progressif et explicitation de la fraîcheur des projections

- **Statut** : Proposé (Validation Lot 0 requise)
- **Date** : 2026-12-15

## Contexte
Les opérations d'écriture (commandes financières ACID) et les opérations de lecture (historiques paginés, relevés, tableaux de bord, reporting) ont des contraintes très différentes. Introduire immédiatement deux bases de données séparées complexifierait inutilement le MVP, mais ignorer CQRS priverait le projet d'une séparation propre et de la démonstration pédagogique de la cohérence éventuelle.

## Décision
Adopter un **CQRS progressif en deux phases** :
1. **Phase 1 (Lot 1 — MVP)** : Séparation **logique** dans le code (`app/transfers/` + `app/ledger/` pour le *Command Side* vs `app/read_models/` pour le *Query Side*) sur la même base PostgreSQL. Les lectures critiques (`GetBalance`) interrogent directement la source primaire.
2. **Phase 2 (Lot 4 — Projections asynchrones)** : Introduire une table de projection dédiée (ex. `account_statement_projections` / `daily_account_summaries`) alimentée de façon asynchrone par le `projection_consumer` à partir des événements `outbox_events`.
3. **Fraîcheur et lag explicites (FIN-014)** :
   - Chaque réponse servie par une projection expose les métadonnées `consistency: "eventual"`, `as_of` (timestamp du dernier événement appliqué) et `projection_lag_seconds`.
   - Une métrique Prometheus `bankops_projection_lag_seconds` est exposée et alertée.
   - **Règle absolue** : Aucune projection asynchrone ne peut servir à valider les fonds ou autoriser un débit.

## Alternatives considérées
- **CQRS complet avec Event Sourcing pur dès le Lot 1** : Rejeté. Complexifie les requêtes de base et les tests de concurrence initiaux sans bénéfice immédiat pour le MVP.

## Conséquences
- **Positives** : Démarrage rapide et sûr au Lot 1, démonstration concrète du lag CQRS au Lot 4 (épisode YouTube 05), test automatisé FIN-014.
- **Négatives / Compromis** : Légère duplication de schéma entre le ledger normalisé et les tables de projection à partir du Lot 4.
